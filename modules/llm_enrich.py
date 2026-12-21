"""
Optional LLM pass (Databricks Foundation Model endpoint) that turns the
structural ontology into a business semantic layer, grounded in docs the user
uploads (data dictionary, KPI definitions, code lists, wiki pages...).

Fills — never overwrites what a person wrote or what came from the schema (except a database comment that only
repeats the name, which Auto Ontology counts as missing):
  classes / properties : description, synonyms
  value_meanings       : code -> business meaning   (e.g. line_cd  M -> Mountain)
  rules                : business rules + SQL hint  (e.g. fiscal year starts 1 July)
  metrics              : KPI name + SQL expression  (e.g. AOV = SUM(subtotal)/COUNT(order))
Every item it adds carries `provenance`: "docs/<file>" when the docs support it, else "llm".

Evidence check (modules/grounding.py): a "docs/<file>" claim is believed only when the sentence the model quotes
in "evidence" is found in that file; the item then keeps {file, line, quote}. Code meanings, rules and metrics need
such a quote; whatever cannot be proven goes to onto["held"] for the ✅ Review queue instead of into the model.
Answers are cached by a hash of the prompt (modules/llm_cache.py), so a second run on the same input is free.
"""
from __future__ import annotations

import json
import os
import re

FM_ENDPOINT = os.getenv("FM_ENDPOINT_NAME", "databricks-meta-llama-3-3-70b-instruct")
# The grain / column / variant-table rules in SYSTEM_PROMPT are adapted from auto-ontology-mcp's TERM_RULES
# (Apache-2.0, ported from NVIDIA Auto Ontology's term extractor); see NOTICE.
MAX_DOC_CHARS = 60_000

SYSTEM_PROMPT = """You are a senior data modeller turning a database ontology into a business \
semantic layer for Text-to-SQL. You get (1) a compact ontology of classes, properties and \
relationships mapped to SQL tables/columns and (2) optional company documents.

Rules:
- Use only the class, property and column names you were given. Never invent tables or columns.
- Prefer facts from the documents. Set "provenance" to "docs/<file name>" when a document \
supports an item, otherwise "llm".
- Whenever provenance is "docs/<file name>", put in "evidence" the exact sentence or table row from that \
document that supports the item, copied word for word (at most 200 characters). Items without a quote that \
can be found in the document are not used. Code meanings, rules and metrics are only used with such a quote.
- Synonyms are business words people would type in a question (3-8 per item, lower case).
- Class descriptions: one or two sentences of business meaning that say what one row is (the grain, e.g. "One \
row per order line") and which population it covers. Use the sample values as evidence; do not speculate.
- Property descriptions: one factual sentence for columns whose meaning is not obvious from the name; mention the \
units, codes and formats you can see in the samples.
- When a table name marks it as a variant of another table (archive, history, hist, staging, deleted, temp), \
say so at the start of its description.
- Rules and metrics need valid SQL fragments using the given source table/column names.
- Only add value meanings for the coded columns listed under "coded_columns".
- Respond with ONLY JSON, no prose and no markdown fences, in exactly this shape:
{"classes": {"<Class>": {"description": "...", "synonyms": ["..."], "provenance": "...", "evidence": "..."}},
 "data_properties": {"<Class>.<property>": {"description": "...", "synonyms": ["..."], "provenance": "...", "evidence": "..."}},
 "object_properties": {"<property>": {"description": "..."}},
 "value_meanings": [{"class": "<Class>", "property": "<property>", "values": {"<code>": "<meaning>"}, "provenance": "...", "evidence": "..."}],
 "rules": [{"name": "snake_case", "description": "...", "applies_to": ["<Class>"], "sql_hint": "...", "synonyms": ["..."], "provenance": "...", "evidence": "..."}],
 "metrics": [{"name": "snake_case", "description": "...", "base_class": "<Class>", "sql": "...", "synonyms": ["..."], "provenance": "...", "evidence": "..."}]}"""


# --------------------------------------------------------------------------- #
# Model call
# --------------------------------------------------------------------------- #
def chat(system: str, user: str, max_tokens: int = 4000, endpoint: str | None = None,
         cache: bool = False) -> str:
    """One call to the Foundation Model endpoint. `cache=True` answers repeated prompts from modules/llm_cache."""
    def call() -> str:
        from databricks.sdk import WorkspaceClient
        from databricks.sdk.service.serving import ChatMessage, ChatMessageRole

        resp = WorkspaceClient().serving_endpoints.query(
            name=endpoint or FM_ENDPOINT,
            messages=[ChatMessage(role=ChatMessageRole.SYSTEM, content=system),
                      ChatMessage(role=ChatMessageRole.USER, content=user)],
            max_tokens=max_tokens, temperature=0,
        )
        return resp.choices[0].message.content.strip()

    if not cache:
        return call()
    from . import llm_cache
    return llm_cache.cached_call(endpoint or FM_ENDPOINT, system, user, max_tokens, call)


SECTIONS = ("classes", "data_properties", "object_properties", "value_meanings", "rules", "metrics")


def parse_json(text: str, sections: tuple = ()) -> dict:
    """The model's JSON object. Tolerates prose around it, a stray quote after a closing brace and trailing
    commas; when it still does not parse, each expected top-level section is read on its own, so a slip between
    sections (an extra brace, a stray quote) loses nothing."""
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    start, end = text.find("{"), text.rfind("}")
    tries = [text, text[start:end + 1]]
    tries += [re.sub(r",\s*([}\]])", r"\1", re.sub(r'([}\]])"(\s*[,}\]])', r"\1\2", t)) for t in tries]
    for t in tries:
        try:
            return json.loads(t)
        except json.JSONDecodeError as e:
            err = e
    found, dec = {}, json.JSONDecoder()
    for key in sections:
        m = re.search(rf'"{key}"\s*:\s*', text)
        if m:
            try:
                found[key] = dec.raw_decode(text, m.end())[0]
            except json.JSONDecodeError:
                pass
    if found:
        return found
    raise err


# --------------------------------------------------------------------------- #
# Enrichment
# --------------------------------------------------------------------------- #
def _compact(onto: dict, class_names: list[str]) -> dict:
    classes = {}
    for cid in class_names:
        c = onto["classes"][cid]
        classes[cid] = {
            "table": c.get("source_table"),
            "description": c.get("description"),
            "properties": {
                pid: {k: v for k, v in {
                    "column": p.get("source_column"), "type": p.get("range"),
                    "samples": p.get("samples") or p.get("allowed_values"), "date_format": p.get("date_format"),
                    "description": p.get("description")}.items() if v}
                for pid, p in c["data_properties"].items()},
        }
    rels = {pid: f'{p["domain"]} -> {p["range"]} ({p["cardinality"]}) join {p.get("join")}'
            for pid, p in onto["object_properties"].items()
            if p["domain"] in class_names and p.get("join")}
    coded = [{"class": vm["class"], "property": vm["property"], "codes": list(vm["values"])}
             for vm in onto.get("value_meanings", []) if vm["class"] in class_names]
    return {"classes": classes, "relationships": rels, "coded_columns": coded}


def _docs_block(docs: dict[str, str]) -> str:
    out, budget = [], MAX_DOC_CHARS
    for name, text in docs.items():
        chunk = text[: max(0, budget)]
        if not chunk:
            break
        out.append(f"### docs/{name}\n{chunk}")
        budget -= len(chunk)
    return "\n\n".join(out)


def enrich(onto: dict, docs: dict[str, str] | None = None, batch_size: int = 25,
           endpoint: str | None = None, progress=None, classes: list[str] | None = None) -> dict:
    """Mutates and returns `onto`. `docs` = {file name: text}; `classes` limits it to those classes (the
    modeling worklist drafts one table at a time). Only fills what is empty, so people's edits stay."""
    from .ontology_builder import refresh_index

    names = [c for c in classes or onto["classes"] if c in onto["classes"]]
    docs_text = _docs_block(docs or {})
    batches = [names[i:i + batch_size] for i in range(0, len(names), batch_size)] or [[]]
    totals = {"merged": 0, "proven": 0, "held": 0}
    for n, batch in enumerate(batches, 1):
        if progress:
            progress(n / len(batches), f"Enriching batch {n}/{len(batches)}")
        user = (f"ONTOLOGY:\n{json.dumps(_compact(onto, batch), default=str)}\n\n"
                f"DOCUMENTS:\n{docs_text or '(none provided)'}")
        try:
            result = parse_json(chat(SYSTEM_PROMPT, user, max_tokens=6000, endpoint=endpoint, cache=True), SECTIONS)
        except ValueError as e:                       # unreadable JSON: ask once more, saying what was wrong
            result = parse_json(chat(SYSTEM_PROMPT, f"{user}\n\nYour previous answer was not valid JSON ({e}). "
                                     "Answer again with ONLY valid JSON in the required shape; escape double quotes "
                                     "inside strings.", max_tokens=6000, endpoint=endpoint, cache=True),
                                SECTIONS)
        for k, v in _merge(onto, result, docs or {}).items():
            totals[k] += v
    onto.setdefault("ontology", {})["last_enrichment"] = totals
    return refresh_index(onto)


def lacks_description(item: dict, *names) -> bool:
    """No description, or one that only repeats the item's name (Auto Ontology's check): a column customer_id
    described as "Customer ID" is as undocumented as one with none, so enrichment may replace it."""
    def bare(text) -> str:
        return re.sub(r"[^a-z0-9]", "", str(text or "").lower())
    d = bare(item.get("description"))
    return not d or any(d == bare(n) for n in names if n)


def _fill(target: dict, src: dict, names: tuple = (), comment: str | None = None) -> bool:
    """Synonyms always; the description when there is none, or when it is a database comment that only
    repeats the name (`comment` is the source comment it was copied from), never what a person wrote.
    Returns whether anything changed."""
    if not src:
        return False
    changed = False
    if src.get("description") and (not target.get("description") or (
            target["description"] == comment and lacks_description(target, *names))):
        target["description"] = src["description"]
        changed = True
    if src.get("synonyms"):
        syn = sorted({*target.get("synonyms", []), *[str(x).lower() for x in src["synonyms"]]})
        if syn != sorted(target.get("synonyms", [])):
            target["synonyms"] = syn
            changed = True
    if changed and isinstance(src.get("evidence"), dict):
        target["evidence"] = src["evidence"]
    if changed and src.get("provenance") and "provenance" in target:
        if src["provenance"] not in str(target["provenance"]):
            target["provenance"] = f'{target["provenance"]}+{src["provenance"]}'
    return changed


def _targets(onto: dict, kind: str, target: str):
    """(dict to fill, names, comment) for a class / data_property; None when it does not exist."""
    classes = onto["classes"]
    if kind == "class" and target in classes:
        c = classes[target]
        return c, (target, c.get("label"), c.get("source_table")), \
            c.get("description") if "comment" in str(c.get("provenance") or "") else None
    if kind == "data_property":
        cid, _, pid = target.partition(".")
        if pid in classes.get(cid, {}).get("data_properties", {}):
            p = classes[cid]["data_properties"][pid]
            prof = (classes[cid].get("column_profile") or {}).get(str(p.get("source_column") or pid)) or {}
            return p, (pid, p.get("label"), p.get("source_column")), prof.get("comment")
    return None


def merge_one(onto: dict, kind: str, target: str, src: dict, dry_run: bool = False) -> bool:
    """Apply one proposed item. kind: class | data_property | object_property | value_meaning | rule | metric.
    `dry_run` only says whether it would change anything. Returns whether it changed (or would change) the model."""
    import copy
    classes, ops = onto["classes"], onto["object_properties"]
    if kind in ("class", "data_property"):
        t = _targets(onto, kind, target)
        if not t:
            return False
        tgt, names, comment = t
        return _fill(copy.deepcopy(tgt) if dry_run else tgt, src, names, comment)
    if kind == "object_property":
        if target in ops and src.get("description") and not ops[target].get("description"):
            if not dry_run:
                ops[target]["description"] = src["description"]
            return True
        return False
    if kind == "value_meaning":
        tgt = next((v for v in onto.get("value_meanings", [])
                    if (v["class"], v["property"]) == (src.get("class"), src.get("property"))), None)
        if not tgt:
            return False
        todo = {str(c): m for c, m in (src.get("values") or {}).items()
                if str(c) in tgt["values"] and not tgt["values"][str(c)]}
        if todo and not dry_run:
            tgt["values"].update(todo)
            if src.get("provenance"):
                tgt["provenance"] = src["provenance"]
            if isinstance(src.get("evidence"), dict):
                tgt["evidence"] = src["evidence"]
        return bool(todo)
    if kind in ("rule", "metric"):
        key, required = ("rules", "sql_hint") if kind == "rule" else ("metrics", "sql")
        existing = {x["name"] for x in onto.get(key, [])}
        if not (src.get("name") and src.get(required) and src["name"] not in existing):
            return False
        refs = src.get("applies_to") or [src.get("base_class")]
        if not all(ref in classes for ref in refs if ref):
            return False
        if not dry_run:
            item = dict(src)
            if not isinstance(item.get("evidence"), dict):
                item.pop("evidence", None)
            onto.setdefault(key, []).append(item)
        return True
    return False


def _items(r: dict):
    """(kind, target, item) for every item in a model answer, in merge order."""
    for cid, src in (r.get("classes") or {}).items():
        yield "class", cid, src or {}
    for key, src in (r.get("data_properties") or {}).items():
        yield "data_property", key, src or {}
    for pid, src in (r.get("object_properties") or {}).items():
        yield "object_property", pid, src or {}
    for vm in r.get("value_meanings") or []:
        yield "value_meaning", f'{vm.get("class")}.{vm.get("property")}', vm
    for kind, sec in (("rule", "rules"), ("metric", "metrics")):
        for item in r.get(sec) or []:
            yield kind, str(item.get("name")), item


def _merge(onto: dict, r: dict, docs: dict[str, str] | None = None, check: bool = True) -> dict:
    """Merge a model answer. With `check`, every item first passes the evidence check (modules/grounding):
    proven items keep {file, line, quote}; unproven ones that would change the model go to onto["held"].
    Returns counts {"merged", "proven", "held"}."""
    from . import grounding
    counts = {"merged": 0, "proven": 0, "held": 0}
    for kind, target, src in _items(r):
        if not isinstance(src, dict):
            continue
        if check and kind != "object_property":
            keep, reason, ev = grounding.verdict(kind, src, docs)
            if not keep:
                if merge_one(onto, kind, target, src, dry_run=True):
                    before = len(onto.get("held") or [])
                    grounding.hold(onto, kind, target, {k: v for k, v in src.items()}, reason)
                    counts["held"] += len(onto["held"]) - before      # the same proposal twice is one entry
                continue
            if ev:
                src = {**src, "provenance": f"docs/{ev['file']}", "evidence": ev}
            else:
                src = {k: v for k, v in src.items() if k != "evidence"}
                if src.get("provenance") in (None, ""):
                    src["provenance"] = "llm"
        if merge_one(onto, kind, target, src):
            counts["merged"] += 1
            counts["proven"] += bool(isinstance(src.get("evidence"), dict))
    return counts
