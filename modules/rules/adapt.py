"""
Dynamic adaptation: how a rule set adjusts to the metadata that is loaded.

1. `auto` variables are worked out from the metadata (table prefixes, key suffixes, audit columns, catalog,
   source dialect), each with a one-line reason.
2. Every rule gets a status for this input: active (n matches), no match, not applicable (the input has no
   elements of its kind, or `applies_to` leaves this input out) or disabled.
3. Suggestions: ready-made rules (and type_map rows) for patterns in this metadata that the set does not cover
   yet, e.g. raw types no type_map row knows, flag columns stored as numbers, unmapped SAP BO tables.
"""
from __future__ import annotations

import re
from collections import Counter

from . import metadata as md

KEY_TOKENS = ("ID", "KEY", "CODE", "NO", "NUM", "NBR", "SK", "NUMBER")
ELEMENT_LABEL = {"table": "tables", "column": "columns", "join": "joins", "object": "SAP BO business objects",
                 "model": "model"}


# =========================================================================== auto variables
def _table_prefixes(meta):
    names = [t["name"] for t in meta["tables"]]
    if len(names) < 2:
        return [], "fewer than two tables"
    cnt = Counter()
    for n in names:
        m = re.match(r"^([A-Za-z]{1,6}_)", n)
        if m and len(n) > len(m.group(1)):
            cnt[m.group(1).upper()] += 1
    keep = [p for p, k in cnt.most_common() if k >= 2 and k / len(names) >= 0.25]
    if not keep:
        return [], f"no prefix shared by at least a quarter of the {len(names)} tables"
    return keep, ", ".join(f"{p} on {cnt[p]} of {len(names)} tables" for p in keep)


def _key_suffixes(meta):
    cnt = Counter()
    for t in meta["tables"]:
        for c in t["columns"]:
            m = re.search(r"_([A-Za-z]+)$", c["name"])
            if m and m.group(1).upper() in KEY_TOKENS:
                cnt["_" + m.group(1).upper()] += 1
    keep = [s for s, k in cnt.most_common() if k >= 2]
    return keep, (", ".join(f"{s} ×{cnt[s]}" for s in keep) if keep else "no key-like column suffix used twice")


def _audit_columns(meta):
    tables = meta["tables"]
    if len(tables) < 3:
        return [], "needs at least three tables"
    joined = {c.upper() for j in meta["joins"] for c in j["from_columns"] + j["to_columns"]}
    cnt = Counter(c["name"].upper() for t in tables for c in t["columns"])
    keep = [n for n, k in cnt.items() if k / len(tables) >= 0.6 and n not in joined
            and not re.search(r"(_ID|_KEY|_CODE)$", n)]
    return keep, (f"{', '.join(keep)} on at least 60% of the tables and never joined" if keep
                  else "no column repeats on most tables")


def _catalog(meta):
    cats = Counter(str(t.get("source") or "").split(".")[0] for t in meta["tables"]
                   if str(t.get("source") or "").count(".") == 2)
    if not cats:
        return None, "no three-part table source"
    c, k = cats.most_common(1)[0]
    return c, f"{k} of {len(meta['tables'])} tables read from {c}"


def _dialect(meta):
    d = meta.get("dialect") or ("databricks" if meta["kind"] != "sap_bo" else "oracle")
    return d, ("SAP BO connection" if meta["kind"] == "sap_bo" and meta.get("dialect") else "input default")


DETECTORS = {"table_prefixes": _table_prefixes, "key_suffixes": _key_suffixes, "audit_columns": _audit_columns,
             "catalog": _catalog, "source_dialect": _dialect}


def resolve_vars(spec: dict, meta: dict) -> tuple[dict, dict]:
    """(values, why). A value of `auto` is detected; anything else is kept as written ("pinned")."""
    vals, why = {}, {}
    for k, v in (spec or {}).items():
        if v == "auto":
            det = DETECTORS.get(k)
            if det is None:
                vals[k], why[k] = None, "no detector for this name; set a value"
            else:
                vals[k], why[k] = det(meta)
        else:
            vals[k], why[k] = v, "pinned in the rule set"
    return vals, why


def pin_vars(rules: dict, meta: dict) -> dict:
    """The rule set with every `auto` replaced by what was detected (to freeze it for this input)."""
    vals, _ = resolve_vars(rules.get("vars") or {}, meta)
    out = dict(rules)
    out["vars"] = {k: (vals[k] if v == "auto" else v) for k, v in (rules.get("vars") or {}).items()}
    return out


# =========================================================================== rule status
def _count(meta, el):
    return {"table": len(meta["tables"]), "column": sum(len(t["columns"]) for t in meta["tables"]),
            "join": len(meta["joins"]), "object": len(meta["objects"]), "model": 1}[el]


def rule_status(rules: dict, meta: dict, stats: dict) -> list[dict]:
    rows = []
    for r in rules["rules"]:
        el, st = r.get("for"), stats.get(r["id"], {})
        n = _count(meta, el) if el in ELEMENT_LABEL else 0
        if not r.get("enabled", True):
            status, why = "disabled", "switched off"
        elif r.get("applies_to") and meta["kind"] not in r["applies_to"]:
            status, why = "not applicable", f"only for {', '.join(md.KINDS.get(a, a) for a in r['applies_to'])}"
        elif n == 0:
            status, why = "not applicable", f"this input has no {ELEMENT_LABEL.get(el, el)}"
        elif st.get("errors"):
            status, why = "error", f"{st['errors']} error(s); see findings"
        elif st.get("matched"):
            status, why = "active", f"matched {st['matched']} of {n} {ELEMENT_LABEL[el]}"
        else:
            status, why = "no match", f"none of the {n} {ELEMENT_LABEL[el]} meet its conditions"
        rows.append({"id": r["id"], "status": status, "why": why, "matched": st.get("matched", 0),
                     "applied": st.get("applied", 0), "errors": st.get("errors", 0)})
    return rows


# =========================================================================== suggestions
def _guess_type(raw: str) -> str:
    r = raw.upper()
    for pat, dt in ((r"BOOL|BIT|FLAG", "Boolean"), (r"TIMESTAMP.*(TZ|ZONE)", "DateTimeTz"),
                    (r"TIMESTAMP|DATETIME", "DateTime"), (r"DATE", "Date"), (r"TIME", "Time"),
                    (r"INT|SERIAL|COUNTER", "Integer"), (r"NUM|DEC|MONEY|CURRENCY", "Decimal"),
                    (r"FLOAT|DOUBLE|REAL", "Float"), (r"CHAR|TEXT|STR|UUID|GUID|XML|JSON", "String")):
        if re.search(pat, r):
            return dt
    return "Opaque"


def suggestions(rules: dict, meta: dict, result=None) -> list[dict]:
    """Rules (or type_map rows) this metadata calls for that the set does not have yet."""
    ids = {r["id"] for r in rules["rules"]}
    out = []

    def add(sid, title, reason, evidence, rule=None, type_row=None):
        if sid in ids:
            return
        out.append({"id": sid, "title": title, "reason": reason, "evidence": evidence[:8], "count": len(evidence),
                    "rule": rule, "type_map": type_row})

    # 1. raw types no type_map row knows
    from .engine import Engine
    eng = Engine(rules, {**meta, "tables": [dict(t, columns=[dict(c) for c in t["columns"]]) for t in meta["tables"]],
                         "objects": [dict(o) for o in meta["objects"]]})
    unknown = Counter()
    for t in meta["tables"]:
        for c in t["columns"]:
            raw = c.get("uc_type") or c.get("type")
            if raw and not eng.map_type(raw):
                unknown[re.sub(r"\(.*", "", str(raw)).strip().upper()] += 1
    for raw, k in unknown.most_common():
        dt = _guess_type(raw)
        add(f"type-{raw.lower()}", f"Map source type {raw} to {dt}",
            f"{k} column(s) have type {raw}, which no type_map row covers, so their fields get no datatype.",
            [raw], type_row={"match": f"^{re.escape(raw)}\\b", "datatype": dt})

    cols = [(t, c) for t in meta["tables"] for c in t["columns"]]
    # 2. flags stored as numbers or characters
    flags = [f"{t['name']}.{c['name']}" for t, c in cols
             if re.search(r"(^IS_|^HAS_|_FLAG$|_FLG$|_IND$|_YN$)", c["name"], re.I)
             and eng.map_type(c.get("uc_type") or c.get("type")) not in ("Boolean",)]
    if flags:
        add("flag-columns-boolean", "Flag columns (IS_ / HAS_ / _FLAG / _IND) are Boolean",
            f"{len(flags)} flag-like column(s) are stored as numbers or text.", flags,
            rule={"id": "flag-columns-boolean", "title": "Flag columns are Boolean", "for": "column",
                  "when": {"name": {"matches": "(^IS_|^HAS_|_FLAG$|_FLG$|_IND$|_YN$)"}},
                  "then": {"field": {"datatype": "Boolean"}}})
    # 3. dates kept as text
    dates = [f"{t['name']}.{c['name']}" for t, c in cols
             if re.search(r"(DATE|_DT$|_TS$|TIMESTAMP)", c["name"], re.I)
             and eng.map_type(c.get("uc_type") or c.get("type")) in ("String", "Integer", None)]
    if dates:
        add("text-dates-are-time", "Date-named columns stored as text or numbers are time dimensions",
            f"{len(dates)} column(s) look like dates but are not typed as dates.", dates,
            rule={"id": "text-dates-are-time", "title": "Date-named text columns are time dimensions",
                  "for": "column", "when": {"name": {"matches": "(DATE|_DT$|_TS$|TIMESTAMP)"},
                                            "datatype": {"in": ["String", "Integer"]}},
                  "then": {"field": {"is_time": True, "description": "{{ column.description | default("
                                     "'Date stored as text; cast it before date arithmetic.') }}"}}})
    # 4. SAP BO tables with no Unity Catalog table
    unmapped = [t["name"] for t in meta["tables"] if meta["kind"] == "sap_bo" and not t.get("mapped")]
    if unmapped:
        add("map-unmapped-tables", "Point unmapped SAP BO tables at a Unity Catalog schema",
            f"{len(unmapped)} table(s) have no row in mapping.json, so their source is a placeholder. Set the "
            "catalog and schema in this rule.", unmapped,
            rule={"id": "map-unmapped-tables", "title": "Unmapped SAP BO tables read from one schema",
                  "for": "table", "applies_to": ["sap_bo"], "when": {"mapped": False},
                  "then": {"dataset": {"source": "my_catalog.my_schema.{{ table.name | lower }}"}}})
    # 5. objects with prompts or @functions the engine resolves as parameters
    prompts = [o["name"] for o in meta["objects"] if "@Prompt" in (o.get("bo_functions") or [])]
    if prompts:
        add("flag-prompted-objects", "Flag objects that hold @Prompt",
            f"{len(prompts)} object(s) ask the user for a value; Ossie has no prompts, so they become :parameters.",
            prompts, rule={"id": "flag-prompted-objects", "title": "Flag objects with @Prompt", "for": "object",
                           "when": {"bo_functions": {"contains": "@Prompt"}},
                           "then": {"flag": {"severity": "warning",
                                             "message": "'{{ object.name }}' holds @Prompt; check its :parameter."}}})
    # 6. hidden objects while the skip rule is off
    hidden = [o["name"] for o in meta["objects"] if o.get("hidden")]
    skip_on = any(r["id"] == "skip-hidden-objects" and r.get("enabled", True) for r in rules["rules"])
    if hidden and not skip_on:
        add("skip-hidden-objects-on", "Leave out hidden SAP BO objects",
            f"{len(hidden)} object(s) are hidden in the universe; they still become metrics or fields.", hidden,
            rule={"id": "skip-hidden-objects-on", "title": "Leave out hidden SAP BO objects", "for": "object",
                  "when": {"hidden": True}, "then": {"skip": True}})
    # 7. tables with no primary key at all
    nokey = [t["name"] for t in meta["tables"] if not t["primary_key"]]
    if result is not None:
        have = {d["nonportable_extensions"][0]["data"].get("table") for d in result.ossie["datasets"]
                if d.get("primary_key") and d.get("nonportable_extensions")}
        nokey = [n for n in nokey if n not in have]
    if nokey:
        add("first-key-column-is-pk", "Use the first key-like column as the primary key",
            f"{len(nokey)} table(s) end up with no primary key; relationships to them can't be checked.", nokey,
            rule={"id": "first-key-column-is-pk", "title": "First key-like column is the primary key",
                  "for": "column", "when": {"table.primary_key": {"empty": True}, "position": 0,
                                            "name": {"ends_with": "{{ vars.key_suffixes }}"}},
                  "then": {"primary_key": True}})
    # 8. catalog input with numeric columns but no metrics at all
    if result is not None and meta["kind"] != "sap_bo":
        n_metrics = len(result.ossie.get("metrics") or []) + sum(len(d.get("metrics") or [])
                                                                 for d in result.ossie["datasets"])
        nums = [f"{t['name']}.{c['name']}" for t, c in cols
                if eng.map_type(c.get("uc_type") or c.get("type")) in ("Decimal", "Float")]
        if not n_metrics and nums:
            add("sum-numeric-columns", "Add SUM metrics for numeric columns",
                "No fact tables were found (there are no joins), so no metrics were made.", nums,
                rule={"id": "sum-numeric-columns", "title": "Numeric columns get a SUM metric", "for": "column",
                      "when": {"datatype": {"in": ["Decimal", "Float"]}, "is_key": False},
                      "then": {"metric": {"scope": "dataset", "name": "total_{{ column.field }}",
                                          "expression": "SUM({{ column.field }})"}}})
    return out


def report(rules: dict, meta: dict, result) -> dict:
    """Everything the Rule Engine tab shows about how the set fits this input."""
    return {"vars": [{"name": k, "value": result.vars.get(k), "how": "auto" if v == "auto" else "pinned",
                      "why": result.vars_why.get(k)} for k, v in (rules.get("vars") or {}).items()],
            "status": rule_status(rules, meta, result.stats),
            "suggestions": suggestions(rules, meta, result)}
