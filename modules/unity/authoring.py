"""
Agent-assisted authoring: the Foundation Model proposes a domain structure from a short business
brief and the tables, and drafts Pages from free text or documents. Nothing is applied until a
person accepts it; without a model, a keyword heuristic and a page template are used instead.
"""
from __future__ import annotations

import json
import re
from typing import Callable

DOMAIN_PROMPT = """You design the business domains of a company's data ontology.
Return ONLY JSON: {"domains": [{"name": str, "parent": str|null, "description": str, "classes": [str]}]}.
Use 3 to 8 top-level domains, subdomains only where clearly useful. Every class must appear in exactly one
domain. Use only class names from the list. Short business names (e.g. "Sales", "Supply chain")."""

PAGE_PROMPT = """You write a governed wiki page (Markdown) for a company's data ontology from the source text.
It must help people and SQL-writing agents use the data correctly. Sections: ## What it means,
## How to calculate it (only if the source says how; use the given classes/columns), ## Watch out for,
## Source. Be concrete and brief (under 300 words). Do not invent facts that are not in the source."""


def _json(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.S)
    return json.loads(m.group(0)) if m else {}


def propose_domains(onto: dict, brief: str = "", chat_fn: Callable | None = None) -> list[dict]:
    """[{name, parent, description, classes}] — from the model when chat_fn is given, else the heuristic."""
    from .. import governance as gv
    classes = list(onto.get("classes", {}))
    if chat_fn is not None and classes:
        lines = [f"- {c}: {(onto['classes'][c].get('description') or '')[:120]}" for c in classes[:300]]
        try:
            out = _json(chat_fn(DOMAIN_PROMPT, f"Business brief: {brief or '(none)'}\n\nClasses:\n" + "\n".join(lines),
                                max_tokens=1500))
            doms = []
            for d in out.get("domains") or []:
                name = str(d.get("name") or "").strip()
                if name:
                    doms.append({"name": name, "parent": (d.get("parent") or None), "description": d.get("description") or "",
                                 "classes": [c for c in d.get("classes") or [] if c in onto["classes"]]})
            if doms:
                return doms
        except Exception:  # noqa: BLE001
            pass
    import copy
    probe = copy.deepcopy(onto)
    for c in probe.get("classes", {}).values():
        c.pop("domains", None)
    sugg = gv.suggest_domains(probe, overwrite=True, max_per_class=1)
    groups: dict[str, list[str]] = {}
    for cid, ds in sugg.items():
        if ds:
            groups.setdefault(ds[0], []).append(cid)
    return [{"name": n, "parent": None, "description": f"Tables about {n.lower()}", "classes": sorted(cs)}
            for n, cs in sorted(groups.items())]


def apply_domains(onto: dict, proposal: list[dict], by: str = "") -> int:
    """Create the proposed domains and put their classes in them. Returns the number of domains."""
    from .. import governance as gv
    names = {d["name"] for d in proposal}
    for d in proposal:                       # parents first
        if not d.get("parent") or d["parent"] not in names:
            gv.upsert_domain(onto, d["name"], None, d.get("description") or "", by)
    for d in proposal:
        if d.get("parent") and d["parent"] in names:
            gv.upsert_domain(onto, d["name"], d["parent"], d.get("description") or "", by)
    for d in proposal:
        for c in d.get("classes") or []:
            cur = onto["classes"].get(c, {}).get("domains") or []
            gv.set_class_domains(onto, c, list(dict.fromkeys(cur + [d["name"]])))
    gv.inherit_metric_domains(onto)
    return len(proposal)


def draft_page_from_text(onto: dict, title: str, source_text: str, domain: str | None = None,
                         chat_fn: Callable | None = None) -> str:
    """Markdown body for a new page drafted from free text / a document."""
    from .. import governance as gv
    if chat_fn is not None:
        try:
            from ..ask import ontology_context
            scoped = gv.scope(onto, domain) if domain else onto
            body = chat_fn(PAGE_PROMPT, f"Page title: {title}\n\nSource text:\n{source_text[:12000]}\n\nOntology:\n"
                           + ontology_context(scoped)[:15000], max_tokens=1000)
            return re.sub(r"^```(?:markdown|md)?|```$", "", body.strip(), flags=re.M).strip()
        except Exception:  # noqa: BLE001
            pass
    excerpt = source_text.strip()[:2000]
    return (f"# {title}\n\n## What it means\n\n{excerpt or '_Explain the business concept in plain words._'}\n\n"
            "## How to calculate it\n\n_Add the SQL or metric that implements it._\n\n## Watch out for\n\n"
            "- _Edge cases, exclusions, common mistakes._\n\n## Source\n\n- Drafted from pasted text")
