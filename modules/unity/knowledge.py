"""
One knowledge index over the ontology, ranked by OntoRank.

Unity Ontology keeps two kinds of knowledge side by side:

  modeled  governed definitions people own: Pages, Metric Views (metrics), certified tables,
           rules and registered actions
  learned  Ontology Snippets built automatically from queries and documents; raw "bronze"
           knowledge that stewards review and promote into Pages

`index(onto)` turns both into uniform knowledge items; `search(onto, question)` ranks them with
OntoRank:

  score = relevance(question, item) x (0.5 + authority(item))

  relevance  weighted word overlap with the item's title (x3), synonyms (x3), domains (x1) and text (x1),
             normalised by question length; 0 drops the item when a question is given
  authority  governed beats learned: certified page 1.0, certified metric .95, certified table .9,
             draft metric .65, rule .65, draft page .6, table .55, action .6, agent-drafted page .4,
             learned snippet .2 + .5 x its own authority (never above a certified definition),
             document snippet .3 - .5; nudged by agent / user feedback (+-0.1 at most);
             deprecated knowledge is never returned

Every item keeps its provenance (where it came from, who made or certified it, when) and the
Unity Catalog tables it depends on, so results can be filtered to what the caller may read:
learned snippets inherit the permissions of their source tables, and drafts are only visible
to their owner.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Callable, Iterable

from . import ensure

TIER_GOVERNED, TIER_LEARNED = "governed", "learned"

BASE_AUTHORITY = {
    ("page", "certified"): 1.0, ("metric", "certified"): 0.95, ("class", "certified"): 0.9,
    ("rule", "certified"): 0.9, ("action", "certified"): 0.85,
    ("metric", "draft"): 0.65, ("rule", "draft"): 0.65, ("page", "draft"): 0.6, ("class", "draft"): 0.55,
    ("action", "draft"): 0.6,
}
AGENT_PAGE_AUTHORITY = 0.4
STOP = {"the", "and", "for", "with", "what", "which", "how", "many", "much", "per", "by", "of", "in", "on",
        "is", "are", "was", "were", "show", "list", "give", "me", "our", "all", "from", "to", "a", "an", "last",
        "this", "that", "each", "top", "who", "when", "where", "does", "do", "did", "it", "its", "be", "as",
        "at", "or", "vs", "than"}


def words(text: str) -> list[str]:
    """Lower-case word stems: CamelCase and snake_case split, plural 's' dropped, stop words out."""
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(text or ""))
    out = []
    for w in re.findall(r"[a-z0-9]+", s.lower()):
        if len(w) < 2 or w in STOP:
            continue
        if w.endswith("ies") and len(w) > 4:
            w = w[:-3] + "y"
        elif w.endswith("s") and not w.endswith("ss") and len(w) > 3:
            w = w[:-1]
        out.append(w)
    return out


def _base(kind: str, status: str) -> float:
    return BASE_AUTHORITY.get((kind, status), BASE_AUTHORITY.get((kind, "draft"), 0.5))


def _status(x: dict) -> str:
    return (x.get("certification") or {}).get("status") or x.get("status") or "draft"


def _class_tables(onto: dict, classes: Iterable[str]) -> list[str]:
    out = []
    for c in classes or []:
        cl = onto.get("classes", {}).get(c) or {}
        t = cl.get("source_fqn") or cl.get("source_table")
        if t:
            out.append(str(t))
    return list(dict.fromkeys(out))


def _link_classes(links: Iterable[str]) -> list[str]:
    return [x.split(":", 1)[1] for x in links or [] if str(x).startswith("class:")]


def index(onto: dict) -> list[dict]:
    """Every piece of knowledge in the ontology as a uniform item (deprecated and promoted left out)."""
    ensure(onto)
    items: list[dict] = []
    for p in onto.get("pages", []):
        st = p.get("status", "draft")
        if st == "deprecated":
            continue
        agent = str(p.get("provenance") or "").startswith("agent")
        cls = _link_classes(p.get("links"))
        items.append({
            "ref": f"page:{p['id']}", "kind": "page", "tier": TIER_GOVERNED, "title": p.get("title") or p["id"],
            "text": p.get("body") or "", "synonyms": p.get("synonyms") or [], "domains": p.get("domains") or [],
            "status": st, "owner": p.get("owner"),
            "base": AGENT_PAGE_AUTHORITY if agent and st != "certified" else _base("page", st),
            "classes": cls, "tables": _class_tables(onto, cls),
            "provenance": {"source": p.get("provenance") or "manual", "by": p.get("certified_by") or p.get("owner"),
                           "at": p.get("certified_at") or p.get("updated_at"),
                           "databricks": p.get("databricks_name")}})
    for m in onto.get("metrics", []):
        st = m.get("status", "draft")
        if st == "deprecated":
            continue
        cls = [m.get("base_class")] if m.get("base_class") else []
        items.append({
            "ref": f"metric:{m['name']}", "kind": "metric", "tier": TIER_GOVERNED, "title": m["name"],
            "text": f"{m.get('description') or ''}\nSQL: {m.get('sql') or ''}", "sql": m.get("sql"),
            "synonyms": m.get("synonyms") or [], "domains": m.get("domains") or [], "status": st,
            "owner": m.get("owner"), "base": _base("metric", st), "classes": cls,
            "tables": _class_tables(onto, cls),
            "provenance": {"source": m.get("provenance") or "modeled", "by": m.get("certified_by") or m.get("owner"),
                           "at": m.get("certified_at"), "learned_from": m.get("learned_from")}})
    for cid, c in onto.get("classes", {}).items():
        st = _status(c)
        if st == "deprecated":
            continue
        cols = ", ".join(list(c.get("data_properties", {}))[:40])
        cert = c.get("certification") or {}
        items.append({
            "ref": f"class:{cid}", "kind": "class", "tier": TIER_GOVERNED, "title": cid,
            "text": f"{c.get('description') or ''}\nColumns: {cols}", "synonyms": c.get("synonyms") or [],
            "domains": c.get("domains") or [], "status": st, "owner": cert.get("owner"),
            "base": _base("class", st), "classes": [cid], "tables": _class_tables(onto, [cid]),
            "provenance": {"source": c.get("source_fqn") or c.get("source_table") or "model",
                           "by": cert.get("certified_by") or cert.get("owner"), "at": cert.get("certified_at")}})
    for r in onto.get("rules", []):
        st = r.get("status", "draft")
        if st == "deprecated":
            continue
        cls = list(r.get("applies_to") or [])
        items.append({
            "ref": f"rule:{r['name']}", "kind": "rule", "tier": TIER_GOVERNED, "title": r["name"],
            "text": f"{r.get('description') or ''}\nSQL: {r.get('sql_hint') or ''}",
            "synonyms": r.get("synonyms") or [], "domains": r.get("domains") or [], "status": st,
            "owner": r.get("owner"), "base": _base("rule", st), "classes": cls,
            "tables": _class_tables(onto, cls),
            "provenance": {"source": r.get("provenance") or "modeled", "by": r.get("owner"),
                           "learned_from": r.get("learned_from")}})
    for a in onto.get("actions", []):
        st = a.get("status", "draft")
        if st == "deprecated":
            continue
        cls = list(a.get("classes") or [])
        items.append({
            "ref": f"action:{a['name']}", "kind": "action", "tier": TIER_GOVERNED, "title": a["name"],
            "text": f"{a.get('description') or ''}\n{a.get('kind', '')}: {a.get('target') or ''}",
            "synonyms": a.get("synonyms") or [], "domains": a.get("domains") or [], "status": st,
            "owner": a.get("owner"), "base": _base("action", st), "classes": cls,
            "tables": _class_tables(onto, cls),
            "provenance": {"source": "action registry", "by": a.get("owner"), "at": a.get("updated_at")}})
    for s in onto.get("snippets", []):
        if s.get("status") in ("dismissed", "promoted"):
            continue
        cls = list(s.get("classes") or [])
        title = s.get("name") or s.get("text", "")[:80]
        items.append({
            "ref": f"snippet:{s['id']}", "kind": "snippet", "tier": TIER_LEARNED, "title": title,
            "text": s.get("text", "") + ("\n" + " ".join(s.get("comments") or []) if s.get("comments") else ""),
            "sql": s.get("text"), "snippet_kind": s.get("kind"),
            "synonyms": [k.replace("_", " ") for k in (s.get("names") or {})], "domains": s.get("domains") or [],
            "status": "learned", "owner": next(iter(s.get("users") or {}), None),
            "base": 0.2 + 0.5 * float(s.get("authority") or 0), "classes": cls, "tables": _class_tables(onto, cls),
            "provenance": {"source": "query history", "by": ", ".join(list(s.get("users") or {})[:3]),
                           "at": s.get("last_seen"), "uses": s.get("uses"), "assets": s.get("assets") or []}})
    for s in onto.get("doc_snippets", []):
        if s.get("status") in ("dismissed", "promoted"):
            continue
        cls = list(s.get("classes") or [])
        items.append({
            "ref": f"doc:{s['id']}", "kind": "doc_snippet", "tier": TIER_LEARNED, "title": s.get("term") or s["id"],
            "text": s.get("text", ""), "synonyms": s.get("synonyms") or [], "domains": s.get("domains") or [],
            "status": "learned", "owner": s.get("author"), "base": 0.3 + 0.2 * float(s.get("confidence") or 0.5),
            "classes": cls, "tables": _class_tables(onto, cls),
            "provenance": {"source": s.get("source") or "document", "by": s.get("author"), "at": s.get("learned_at"),
                           "location": s.get("location")}})
    fb = feedback_scores(onto)
    for it in items:
        it["authority"] = round(min(1.0, max(0.0, it["base"] + fb.get(it["ref"], 0.0))), 3)
    return items


def feedback_scores(onto: dict) -> dict[str, float]:
    """Usefulness feedback from agents (MCP) and people: +-0.1 at most per item."""
    up, down = Counter(), Counter()
    for f in onto.get("agent_feedback", []):
        for ref in f.get("used") or []:
            if f.get("useful") is False:
                down[ref] += 1
            else:
                up[ref] += 1
    out = {}
    for ref in set(up) | set(down):
        out[ref] = max(-0.1, min(0.1, 0.03 * math.log1p(up[ref]) * 2 - 0.05 * down[ref]))
    return out


def relevance(qwords: list[str], item: dict) -> float:
    if not qwords:
        return 1.0
    q = set(qwords)
    title = set(words(item.get("title")))
    syn = set(w for s in item.get("synonyms") or [] for w in words(s))
    dom = set(w for d in item.get("domains") or [] for w in words(d))
    text = set(words((item.get("text") or "")[:4000]))
    hit = 3 * len(q & title) + 3 * len(q & syn) + len(q & dom) + len(q & text)
    if not hit:
        return 0.0
    return round(hit / (3 * len(q)), 3)


def search(onto: dict, question: str = "", domain: str | None = None, limit: int = 10,
           kinds: Iterable[str] | None = None, user: str | None = None,
           can_read: Callable[[str], bool] | None = None, items: list[dict] | None = None) -> list[dict]:
    """OntoRank: the most relevant, most authoritative knowledge for a question.

    domain    only knowledge in that domain or its subdomains (unassigned knowledge is left out)
    user      drafts owned by someone else are hidden from this user (None = show all drafts)
    can_read  fqn -> bool; knowledge that depends on a table the caller cannot read is left out
    """
    from .. import governance as gv
    items = index(onto) if items is None else items
    q = words(question)
    doms = gv.subdomains(onto, domain) if domain else None
    kinds = set(kinds) if kinds else None
    out = []
    for it in items:
        if kinds and it["kind"] not in kinds:
            continue
        if doms is not None and not (set(it.get("domains") or []) & doms):
            continue
        if not visible(it, user, can_read):
            continue
        rel = relevance(q, it)
        if q and rel <= 0:
            continue
        score = round(min(rel, 1.5) * (0.5 + it["authority"]), 4)
        out.append({**it, "relevance": rel, "score": score})
    out.sort(key=lambda x: (-x["score"], x["tier"] != TIER_GOVERNED, x["title"]))
    return out[:limit]


def visible(item: dict, user: str | None = None, can_read: Callable[[str], bool] | None = None) -> bool:
    """Drafts are only visible to their owner (when the caller is known); knowledge built on a table
    the caller cannot read is hidden (learned snippets inherit their source tables' permissions)."""
    if user and item["kind"] == "page" and item["status"] == "draft" and item.get("owner") \
            and item["owner"] != user:
        return False
    if can_read is not None:
        for t in item.get("tables") or []:
            if "." in t and not can_read(t):
                return False
    return True


def brief(item: dict, full: bool = False, max_chars: int = 600) -> dict:
    """What an agent or the UI gets for one result: provenance always included."""
    out = {"ref": item["ref"], "kind": item["kind"], "tier": item["tier"], "title": item["title"],
           "status": item["status"], "domains": item.get("domains") or [], "synonyms": item.get("synonyms") or [],
           "authority": item.get("authority"), "score": item.get("score"),
           "provenance": {k: v for k, v in (item.get("provenance") or {}).items() if v}}
    text = item.get("text") or ""
    out["text"] = text if full else (text[:max_chars] + ("…" if len(text) > max_chars else ""))
    if item.get("sql"):
        out["sql"] = item["sql"]
    if item.get("tables"):
        out["tables"] = item["tables"]
    return out


def context_block(results: list[dict], max_chars: int = 500) -> list[dict]:
    """Ranked knowledge in a compact form for a model prompt."""
    out = []
    for r in results:
        x = {"ref": r["ref"], "kind": r["kind"], "title": r["title"], "authority": r["authority"]}
        if r["tier"] == TIER_GOVERNED and r["status"] == "certified":
            x["certified"] = True
        text = (r.get("text") or "").strip()
        if text:
            x["text"] = text[:max_chars]
        out.append(x)
    return out


def cite(onto: dict, question: str, sql: str | None, results: list[dict] | None = None, limit: int = 12) -> list[str]:
    """Which knowledge an answer actually used (cited): ranked items whose metric SQL, snippet SQL,
    tables or names appear in the final SQL, plus governed pages/metrics about the question's terms."""
    results = results if results is not None else search(onto, question, limit=25)
    s = re.sub(r"[\s`\"\[\]]+", " ", (sql or "").lower())
    flat = s.replace(" ", "")
    cited = []
    for r in results:
        used = False
        if r["kind"] in ("metric", "snippet") and r.get("sql"):
            expr = re.sub(r"[\s`\"\[\]]+", "", str(r["sql"]).lower())
            expr = re.sub(r"\b[a-z_][a-z0-9_]*\.", "", expr)         # alias / class qualifiers differ
            used = bool(expr) and expr in re.sub(r"\b[a-z_][a-z0-9_]*\.", "", flat)
        if not used and r["kind"] in ("class",):
            for t in r.get("tables") or []:
                if t.lower().split(".")[-1] in s.split() or t.lower() in s:
                    used = True
        if not used and r["kind"] in ("page", "rule", "doc_snippet", "metric") and r["relevance"] >= 0.3:
            used = True                                               # it explains a term the question used
        if used:
            cited.append(r["ref"])
        if len(cited) >= limit:
            break
    return cited


def by_ref(onto: dict, ref: str, items: list[dict] | None = None) -> dict | None:
    for it in items if items is not None else index(onto):
        if it["ref"] == ref:
            return it
    return None
