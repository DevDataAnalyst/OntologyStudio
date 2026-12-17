"""
Ontology Manager: the control plane for building, governing and improving the ontology.

  domain_view     one domain at a time: governed and learned knowledge side by side, traceable to sources,
                  plus knowledge not assigned to any domain yet
  health          conversations, conversations that needed the ontology (retrieved knowledge) and that
                  cited it in the final answer; per domain; most-cited knowledge; top contributors
  insights        domains to create, high-authority assets to add to domains, assets to share more
                  widely, knowledge gaps; each with estimated monthly conversations affected; accept/dismiss
  sources         every source feeding the ontology with its last run, processed / skipped / failed counts
  stewardship     delegated by domain: stewards per domain (inherited by subdomains) plus global curators;
                  when enforced, only they can publish or certify that domain's knowledge
  agent inbox     pages drafted by agents through MCP and the feedback agents send back
  actions         business operations (e.g. approve a refund) registered next to domains, pages and metrics

Conversations are Ask traces (Monitor) and MCP calls from agents; both record which knowledge they
retrieved (`assets.retrieved`) and which the answer cited (`assets.cited`).
"""
from __future__ import annotations

import re
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from . import ensure
from . import knowledge as kn


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(ts) -> datetime | None:
    if not ts:
        return None
    s = str(ts).replace("Z", "").replace("T", " ")[:19]
    try:
        return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        try:
            return datetime.strptime(s[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            return None


# --------------------------------------------------------------------------- #
# Conversations: Ask traces + agent (MCP) feedback, in one shape
# --------------------------------------------------------------------------- #
def conversations(onto: dict, traces: list[dict] | None = None) -> list[dict]:
    """[{id, ts, user, channel, domain, question, retrieved: [refs], cited: [refs], useful}]"""
    out = []
    for t in traces or []:
        if t.get("mode") == "baseline":
            continue
        a = t.get("assets") or {}
        retrieved = list(a.get("retrieved") or [])
        if not retrieved:          # older traces: what went into the prompt
            retrieved = [f"metric:{m}" for m in a.get("metrics") or []] + \
                [f"page:{p}" for p in a.get("page_ids") or []] + [f"class:{c}" for c in a.get("sql_classes") or []]
        out.append({"id": t.get("id"), "ts": t.get("ts"), "user": t.get("user"), "channel": "ask",
                    "domain": t.get("domain") if t.get("domain") not in (None, "All") else None,
                    "question": t.get("question"), "retrieved": retrieved, "cited": list(a.get("cited") or []),
                    "useful": None if t.get("feedback") is None else t.get("feedback") == "up"})
    for f in onto.get("agent_feedback", []):
        out.append({"id": f.get("id"), "ts": f.get("at"), "user": f.get("user"), "channel": f"agent:{f.get('agent') or 'mcp'}",
                    "domain": f.get("domain"), "question": f.get("question"), "retrieved": list(f.get("retrieved") or f.get("used") or []),
                    "cited": list(f.get("used") or []), "useful": f.get("useful")})
    return out


def _monthly(n: int, convs: list[dict]) -> int:
    """Scale a count over the observed window to an estimate per 30 days."""
    ts = [d for d in (_parse(c.get("ts")) for c in convs) if d]
    if not ts:
        return n
    days = max(1.0, (max(ts) - min(ts)).total_seconds() / 86400)
    return int(round(n * (30.0 / days))) if days > 30 else n


# --------------------------------------------------------------------------- #
# Domain view
# --------------------------------------------------------------------------- #
def domain_view(onto: dict, domain: str | None, include_sub: bool = True) -> dict:
    """{"governed": [items], "learned": [items], "stewards": [...]} for a domain; domain=None gives the
    knowledge that is not assigned to any domain yet."""
    from .. import governance as gv
    ensure(onto)
    items = kn.index(onto)
    if domain is None:
        sel = [i for i in items if not i.get("domains")]
    else:
        doms = gv.subdomains(onto, domain) if include_sub else {domain}
        sel = [i for i in items if set(i.get("domains") or []) & doms]
    sel.sort(key=lambda i: (-i["authority"], i["title"]))
    return {"governed": [i for i in sel if i["tier"] == kn.TIER_GOVERNED],
            "learned": [i for i in sel if i["tier"] == kn.TIER_LEARNED],
            "stewards": stewards_of(onto, domain) if domain else []}


def domain_tree(onto: dict) -> list[dict]:
    """Domains with their knowledge counts (direct + subdomains), parents before children."""
    from .. import governance as gv
    items = kn.index(onto)
    rows = []
    parents = {d["name"]: d.get("parent") for d in onto.get("domains", [])}

    def depth(n, seen=()):
        p = parents.get(n)
        return 0 if not p or p in seen else 1 + depth(p, seen + (n,))
    for d in onto.get("domains", []):
        doms = gv.subdomains(onto, d["name"])
        mine = [i for i in items if set(i.get("domains") or []) & doms]
        rows.append({"domain": d["name"], "path": gv.domain_path(onto, d["name"]), "depth": depth(d["name"]),
                     "governed": sum(1 for i in mine if i["tier"] == kn.TIER_GOVERNED),
                     "learned": sum(1 for i in mine if i["tier"] == kn.TIER_LEARNED),
                     "certified": sum(1 for i in mine if i["status"] == "certified"),
                     "stewards": ", ".join(stewards_of(onto, d["name"])), "inferred": bool(d.get("inferred"))})
    rows.sort(key=lambda r: r["path"])
    return rows


# --------------------------------------------------------------------------- #
# Health
# --------------------------------------------------------------------------- #
def health(onto: dict, traces: list[dict] | None = None, days: int | None = None) -> dict:
    from .. import governance as gv
    convs = conversations(onto, traces)
    if days:
        cut = datetime.now(timezone.utc) - timedelta(days=days)
        convs = [c for c in convs if (_parse(c.get("ts")) or cut) >= cut]
    total = len(convs)
    needed = [c for c in convs if c["retrieved"]]
    cited = [c for c in convs if c["cited"]]
    items = {i["ref"]: i for i in kn.index(onto)}
    cite_count = Counter(r for c in convs for r in c["cited"])
    top = [{"ref": r, "title": items[r]["title"] if r in items else r, "kind": r.split(":", 1)[0],
            "tier": items[r]["tier"] if r in items else "?", "citations": n,
            "domains": ", ".join(items[r].get("domains") or []) if r in items else ""}
           for r, n in cite_count.most_common(15)]
    per_domain = []
    for d in gv.domain_names(onto):
        doms = gv.subdomains(onto, d)

        def in_dom(refs):
            return any(set((items.get(r) or {}).get("domains") or []) & doms for r in refs)
        ret = sum(1 for c in convs if c.get("domain") in doms or in_dom(c["retrieved"]))
        cit = sum(1 for c in convs if in_dom(c["cited"]))
        dom_cites = Counter(r for c in convs for r in c["cited"] if set((items.get(r) or {}).get("domains") or []) & doms)
        per_domain.append({"domain": d, "retrieved": ret, "cited": cit,
                           "most_cited": ", ".join(items[r]["title"] for r, _ in dom_cites.most_common(3) if r in items),
                           "top_contributors": ", ".join(p for p, _ in contributors(onto, d, cite_count)[:3])})
    useful = [c for c in convs if c["useful"] is not None]
    return {"conversations": total, "needed_ontology": len(needed), "cited_ontology": len(cited),
            "citation_rate": round(len(cited) / total, 3) if total else 0.0,
            "helpful_rate": round(sum(1 for c in useful if c["useful"]) / len(useful), 3) if useful else None,
            "by_channel": dict(Counter(c["channel"].split(":")[0] for c in convs)),
            "most_cited": top, "per_domain": per_domain,
            "contributors": [{"person": p, "score": round(s, 2)} for p, s in contributors(onto, None, cite_count)[:10]]}


def contributors(onto: dict, domain: str | None, cite_count: Counter | None = None) -> list[tuple[str, float]]:
    """People whose knowledge the ontology holds, weighted by authority and by how often it is cited:
    page owners / certifiers, metric owners, snippet authors, document uploaders."""
    from .. import governance as gv
    cite_count = cite_count or Counter()
    doms = gv.subdomains(onto, domain) if domain else None
    pts: Counter = Counter()
    for it in kn.index(onto):
        if doms is not None and not (set(it.get("domains") or []) & doms):
            continue
        w = it["authority"] * (1 + cite_count.get(it["ref"], 0))
        people = []
        if it["kind"] == "snippet":
            snip = next((s for s in onto.get("snippets", []) if f"snippet:{s['id']}" == it["ref"]), {})
            people = [u for u in (snip.get("users") or {}) if u not in ("file", "unknown", "ask-user")]
        else:
            people = [p for p in {it.get("owner"), (it.get("provenance") or {}).get("by")} if p]
        for p in people:
            for one in re.split(r",\s*", str(p)):
                if one:
                    pts[one] += w
    return pts.most_common()


# --------------------------------------------------------------------------- #
# Insights
# --------------------------------------------------------------------------- #
def insights(onto: dict, traces: list[dict] | None = None, min_authority: float = 0.6) -> list[dict]:
    """Recommendations, highest estimated impact first. Each: {id, type, title, why, impact, action}."""
    from .. import governance as gv
    ensure(onto)
    convs = conversations(onto, traces)
    dismissed = set(onto.get("insights_dismissed") or [])
    class_hits: Counter = Counter()
    for t in traces or []:
        for c in (t.get("assets") or {}).get("sql_classes") or []:
            class_hits[c] += 1
    ref_hits = Counter(r for c in convs for r in c["retrieved"])
    out: list[dict] = []

    # 1. domains to create: unassigned classes grouped by the domain the keyword heuristic proposes
    import copy
    probe = copy.deepcopy(onto)
    unassigned = set(gv.unassigned_classes(onto))
    if unassigned:
        sugg = gv.suggest_domains(probe, overwrite=False)
        groups: dict[str, list[str]] = defaultdict(list)
        for cid, doms in sugg.items():
            if cid in unassigned and doms:
                groups[doms[0]].append(cid)
        for name, cls in groups.items():
            existing = name in gv.domain_names(onto)
            iid = f"{'assign' if existing else 'domain'}:{name}"
            impact = _monthly(sum(class_hits[c] for c in cls), convs)
            out.append({"id": iid, "type": "add to domain" if existing else "domain to create",
                        "title": (f"Add {len(cls)} table(s) to {name}" if existing else f"Create domain '{name}'"),
                        "why": f"{', '.join(sorted(cls)[:8])} share {name.lower()} vocabulary and have no domain yet.",
                        "impact": impact, "action": {"op": "assign_classes", "domain": name, "classes": sorted(cls)}})

    # 2. high-authority assets to add to domains
    items = kn.index(onto)
    for it in items:
        if it.get("domains") or it["authority"] < min_authority or it["kind"] == "class":
            continue
        cls_doms = list(dict.fromkeys(d for c in it.get("classes") or []
                                      for d in onto.get("classes", {}).get(c, {}).get("domains") or []))
        target = cls_doms[0] if cls_doms else None
        out.append({"id": f"asset:{it['ref']}", "type": "asset to add",
                    "title": f"Add {it['kind']} '{it['title'][:50]}' to {target or 'a domain'}",
                    "why": f"Authority {it['authority']:.2f} but in no domain, so domain-scoped agents never see it.",
                    "impact": _monthly(ref_hits[it["ref"]] + sum(class_hits[c] for c in it.get("classes") or []), convs),
                    "action": {"op": "assign_ref", "ref": it["ref"], "domain": target}})

    # 3. share more widely: agents tried to use an authoritative asset the caller could not read
    denied = Counter()
    for a in onto.get("agent_audit", []):
        for ref in a.get("denied") or []:
            denied[ref] += 1
    for ref, n in denied.most_common(10):
        it = kn.by_ref(onto, ref, items)
        if it is None:
            continue
        out.append({"id": f"share:{ref}", "type": "share more widely",
                    "title": f"Share {it['kind']} '{it['title'][:50]}' more widely",
                    "why": f"Agents tried to use it {n}× for people without access to "
                           f"{', '.join(it.get('tables') or []) or 'its source'}. Grant SELECT to the groups that ask.",
                    "impact": _monthly(n, convs), "action": {"op": "grant_hint", "ref": ref, "tables": it.get("tables") or []}})
    #    and certified knowledge cited from other domains' conversations
    for it in items:
        if it["status"] != "certified" or not it.get("domains"):
            continue
        outside = sum(1 for c in convs if it["ref"] in c["cited"] and c.get("domain")
                      and c["domain"] not in it["domains"])
        if outside >= 2:
            out.append({"id": f"share-domain:{it['ref']}", "type": "share more widely",
                        "title": f"Also put '{it['title'][:50]}' in other domains",
                        "why": f"Cited {outside}× in conversations scoped to other domains.",
                        "impact": _monthly(outside, convs), "action": {"op": "none"}})

    # 4. knowledge gaps: frequently asked terms without a governed definition
    for g in knowledge_gaps(onto, traces):
        out.append({"id": f"gap:{g['term']}", "type": "knowledge gap",
                    "title": f"Define '{g['term']}'", "why": f"Asked {g['count']}× ({g['example']!r}) with no governed "
                    "page or metric for it" + (f"; {g['bad']} answer(s) refused or marked wrong." if g["bad"] else "."),
                    "impact": _monthly(g["count"], convs),
                    "action": {"op": "draft_page", "term": g["term"], "questions": g["questions"]}})
    out = [o for o in out if o["id"] not in dismissed]
    out.sort(key=lambda o: (-o["impact"], o["type"], o["title"]))
    return out


def knowledge_gaps(onto: dict, traces: list[dict] | None = None, min_count: int = 2) -> list[dict]:
    """Words and word pairs from questions that no governed title or synonym covers."""
    governed = set()
    for it in kn.index(onto):
        if it["tier"] == kn.TIER_GOVERNED and it["kind"] != "class":
            governed |= set(kn.words(it["title"])) | {w for s in it.get("synonyms") or [] for w in kn.words(s)}
    schema = set()
    for cid, c in onto.get("classes", {}).items():
        schema |= set(kn.words(cid)) | {w for p in c.get("data_properties", {}) for w in kn.words(p)}
        schema |= {w for s in c.get("synonyms") or [] for w in kn.words(s)}
    counts, bad, examples, qs = Counter(), Counter(), {}, defaultdict(list)
    for t in traces or []:
        if t.get("mode") == "baseline" or not t.get("question"):
            continue
        ws = [w for w in kn.words(t["question"]) if not w.isdigit()]
        terms = set()
        for i, w in enumerate(ws):
            if w not in governed and w not in schema and len(w) > 3:
                terms.add(w)
            if i + 1 < len(ws) and not ({w, ws[i + 1]} <= governed):
                pair = f"{w} {ws[i + 1]}"
                if not ({w, ws[i + 1]} <= schema):
                    terms.add(pair)
        for term in terms:
            counts[term] += 1
            examples.setdefault(term, t["question"])
            if len(qs[term]) < 5:
                qs[term].append(t["question"])
            if t.get("status") in ("refused", "error") or t.get("feedback") == "down":
                bad[term] += 1
    out = [{"term": k, "count": n, "bad": bad[k], "example": examples[k], "questions": qs[k]}
           for k, n in counts.items() if n >= min_count]
    # a pair beats its words when it is as frequent
    pairs = {o["term"] for o in out if " " in o["term"]}
    out = [o for o in out if " " in o["term"] or not any(o["term"] in p.split() and counts[p] >= o["count"] for p in pairs)]
    out.sort(key=lambda o: (-(o["count"] + o["bad"]), o["term"]))
    return out[:20]


def accept_insight(onto: dict, insight: dict, by: str = "") -> str:
    from .. import governance as gv
    a = insight.get("action") or {}
    op = a.get("op")
    if op == "assign_classes":
        if a["domain"] not in gv.domain_names(onto):
            gv.upsert_domain(onto, a["domain"], description="Created from an Ontology Manager insight", owner=by)
        for c in a["classes"]:
            cur = onto["classes"].get(c, {}).get("domains") or []
            gv.set_class_domains(onto, c, list(dict.fromkeys(cur + [a["domain"]])))
        gv.inherit_metric_domains(onto)
        msg = f"Put {len(a['classes'])} table(s) in {a['domain']}"
    elif op == "assign_ref":
        if not a.get("domain"):
            raise ValueError("Pick a domain for this asset first.")
        assign_ref(onto, a["ref"], [a["domain"]])
        msg = f"Added {a['ref']} to {a['domain']}"
    elif op == "draft_page":
        body = (f"# {a['term'].title()}\n\n## What it means\n\n_Define {a['term']} for the business._\n\n"
                "## Questions people asked\n\n" + "\n".join(f"- {q}" for q in a.get("questions") or []))
        pid = gv.upsert_page(onto, a["term"].title(), body, owner=by, provenance="insight:knowledge-gap")
        msg = f"Drafted page '{pid}' for steward review"
    else:
        msg = "Noted"
    dismiss_insight(onto, insight["id"])
    return msg


def dismiss_insight(onto: dict, insight_id: str) -> None:
    ensure(onto)
    if insight_id not in onto["insights_dismissed"]:
        onto["insights_dismissed"].append(insight_id)


def assign_ref(onto: dict, ref: str, domains: list[str]) -> None:
    from .. import governance as gv
    kind, key = ref.split(":", 1)
    for d in domains:
        if d not in gv.domain_names(onto):
            gv.upsert_domain(onto, d)
    if kind == "class":
        gv.set_class_domains(onto, key, domains)
        return
    coll, field = {"page": ("pages", "id"), "metric": ("metrics", "name"), "rule": ("rules", "name"),
                   "snippet": ("snippets", "id"), "doc": ("doc_snippets", "id"), "action": ("actions", "name")}[kind]
    for x in onto.get(coll, []):
        if x.get(field) == key:
            x["domains"] = list(dict.fromkeys((x.get("domains") or []) + domains))
            x.pop("domains_inherited", None)


# --------------------------------------------------------------------------- #
# Source management
# --------------------------------------------------------------------------- #
SOURCE_KINDS = {
    "uc_query_history": "Unity Catalog query history (system.query.history)",
    "query_log": "Uploaded query log (.sql / .csv)",
    "documents": "Documents (Markdown, text, PDF)",
    "glossary": "Business glossary (CSV)",
    "powerbi": "Power BI semantic model",
    "sapbo": "SAP BusinessObjects universe / reports",
    "ossie": "Apache Ossie model",
    "rdf_owl": "RDF / OWL ontology",
    "okf": "Open Knowledge Format bundle",
    "mcp_agents": "Agents over MCP (drafts + feedback)",
    "databricks_pages": "Databricks Unity Ontology Pages",
    "uc_tags": "Unity Catalog tags",
}


def record_run(onto: dict, kind: str, name: str, processed: int = 0, skipped: int = 0, failed: int = 0,
               notes: str = "", by: str = "") -> dict:
    """Log one ingestion run and update the source's status (the Sources view)."""
    ensure(onto)
    sid = f"{kind}:{name}"
    run = {"id": uuid.uuid4().hex[:10], "source": sid, "at": now(), "processed": processed, "skipped": skipped,
           "failed": failed, "notes": notes[:500], "by": by or None,
           "status": "failed" if failed and not processed else ("partial" if failed or skipped else "ok")}
    onto["ingest_runs"].insert(0, run)
    del onto["ingest_runs"][200:]
    src = next((s for s in onto["sources"] if s["id"] == sid), None)
    if src is None:
        src = {"id": sid, "kind": kind, "name": name, "enabled": True, "added_at": now()}
        onto["sources"].append(src)
    src.update({"last_run": run["at"], "last_status": run["status"], "processed": processed, "skipped": skipped,
                "failed": failed})
    return run


def sources_table(onto: dict) -> list[dict]:
    ensure(onto)
    rows = []
    for s in onto["sources"]:
        runs = [r for r in onto["ingest_runs"] if r["source"] == s["id"]]
        rows.append({"source": s["name"], "type": SOURCE_KINDS.get(s["kind"], s["kind"]),
                     "status": {"ok": "🟢 ok", "partial": "🟡 partial", "failed": "🔴 failed"}.get(
                         s.get("last_status"), "⚪ never run"),
                     "last run": s.get("last_run"), "processed": s.get("processed", 0), "skipped": s.get("skipped", 0),
                     "failed": s.get("failed", 0), "runs": len(runs), "enabled": s.get("enabled", True)})
    return rows


# --------------------------------------------------------------------------- #
# Stewardship (delegated by domain)
# --------------------------------------------------------------------------- #
def stewards_of(onto: dict, domain: str | None) -> list[str]:
    """The domain's stewards, plus those of its parent domains (stewardship is inherited)."""
    if not domain:
        return []
    parents = {d["name"]: d.get("parent") for d in onto.get("domains", [])}
    out, seen, d = [], set(), domain
    while d and d not in seen:
        seen.add(d)
        out += (onto.get("stewards") or {}).get(d) or []
        d = parents.get(d)
    return list(dict.fromkeys(out))


def set_stewards(onto: dict, domain: str, people: list[str]) -> None:
    ensure(onto)
    onto["stewards"][domain] = [p.strip() for p in people if p and p.strip()]
    if not onto["stewards"][domain]:
        onto["stewards"].pop(domain)


def can_manage_stewardship(onto: dict, user: str | None) -> bool:
    """Who may change stewards, curators or enforcement: anyone until enforced, then curators only."""
    return not onto.get("stewardship_enforced") or bool(user and user in (onto.get("curators") or []))


def can_publish(onto: dict, user: str | None, domains: list[str] | None) -> bool:
    """Who may publish / certify knowledge in these domains. Open until stewardship is enforced."""
    if not onto.get("stewardship_enforced"):
        return True
    if user and user in (onto.get("curators") or []):
        return True
    if not domains:
        return bool(user and user in (onto.get("curators") or []))
    return bool(user) and all(user in stewards_of(onto, d) for d in domains)


# --------------------------------------------------------------------------- #
# Agent contributions (MCP): drafted pages + feedback
# --------------------------------------------------------------------------- #
def agent_drafts(onto: dict) -> list[dict]:
    return [p for p in onto.get("pages", []) if str(p.get("provenance") or "").startswith("agent")
            and p.get("status") == "draft"]


def merge_contributions(onto: dict, records: list[dict]) -> dict:
    """Apply contributions an MCP server collected (JSON lines in its inbox):
    {"type": "page", ...} drafts, {"type": "feedback", ...} and {"type": "audit", ...} entries.
    Already-merged ids are skipped, so the same inbox can be merged again."""
    from .. import governance as gv
    ensure(onto)
    have = {f.get("id") for f in onto["agent_feedback"]} | {a.get("id") for a in onto["agent_audit"]} | \
        {p.get("contribution_id") for p in onto["pages"] if p.get("contribution_id")}
    n = Counter()
    for r in records:
        if not isinstance(r, dict) or r.get("id") in have:
            continue
        t = r.get("type")
        if t == "page":
            pid = gv.upsert_page(onto, r.get("title") or "Untitled", r.get("body") or "", domains=r.get("domains") or [],
                                 owner=r.get("user") or "", status="draft",
                                 provenance=f"agent:{r.get('agent') or 'mcp'}", synonyms=r.get("synonyms") or [],
                                 links=r.get("links") or [])
            page = next(p for p in onto["pages"] if p["id"] == pid)
            page["contribution_id"] = r.get("id")
            page["description"] = r.get("description")
            n["pages"] += 1
        elif t == "feedback":
            onto["agent_feedback"].append({k: r.get(k) for k in ("id", "at", "agent", "user", "question", "used",
                                                                  "retrieved", "useful", "note", "domain")})
            n["feedback"] += 1
        elif t == "audit":
            onto["agent_audit"].append({k: r.get(k) for k in ("id", "at", "agent", "user", "tool", "args", "returned",
                                                              "denied", "ok")})
            n["audit"] += 1
    del onto["agent_audit"][:-2000]
    if sum(n.values()):
        record_run(onto, "mcp_agents", "MCP inbox", processed=sum(n.values()),
                   notes=", ".join(f"{v} {k}" for k, v in n.items()))
    return dict(n)


def agent_usage(onto: dict) -> list[dict]:
    """Per agent: calls, tools used, distinct users, denied items (central visibility of agent access)."""
    by = defaultdict(lambda: {"calls": 0, "tools": Counter(), "users": set(), "denied": 0, "errors": 0, "last": None})
    for a in onto.get("agent_audit", []):
        x = by[a.get("agent") or "unknown"]
        x["calls"] += 1
        x["tools"][a.get("tool")] += 1
        x["users"].add(a.get("user"))
        x["denied"] += len(a.get("denied") or [])
        x["errors"] += 0 if a.get("ok", True) else 1
        x["last"] = max(x["last"] or "", a.get("at") or "")
    return [{"agent": k, "calls": v["calls"], "tools": ", ".join(f"{t} ({n})" for t, n in v["tools"].most_common()),
             "users": len(v["users"] - {None}), "denied items": v["denied"], "errors": v["errors"], "last call": v["last"]}
            for k, v in sorted(by.items(), key=lambda kv: -kv[1]["calls"])]


# --------------------------------------------------------------------------- #
# Actions: business operations registered next to the knowledge
# --------------------------------------------------------------------------- #
ACTION_KINDS = ["sql", "job", "serving_endpoint", "app_url", "manual"]


def upsert_action(onto: dict, name: str, description: str, kind: str = "manual", target: str = "",
                  inputs: list[str] | None = None, domains: list[str] | None = None, classes: list[str] | None = None,
                  requires_approval: bool = True, owner: str = "", status: str = "draft",
                  synonyms: list[str] | None = None) -> str:
    from .. import governance as gv
    ensure(onto)
    key = re.sub(r"\W+", "_", name.strip().lower()).strip("_")
    if not key:
        raise ValueError("An action needs a name.")
    if kind not in ACTION_KINDS:
        raise ValueError(f"kind must be one of {ACTION_KINDS}")
    if status not in gv.STATUSES:
        raise ValueError(f"status must be one of {gv.STATUSES}")
    if kind == "sql" and target and not re.match(r"^\s*(select|with|call|update|insert|merge)\b", target, re.I):
        raise ValueError("A SQL action's target must be a SQL statement.")
    for d in domains or []:
        if d not in gv.domain_names(onto):
            gv.upsert_domain(onto, d)
    cur = next((a for a in onto["actions"] if a["name"] == key), None)
    if cur is None:
        cur = {"name": key, "created_at": now()}
        onto["actions"].append(cur)
    cur.update({"label": name.strip(), "description": description.strip(), "kind": kind, "target": target.strip(),
                "inputs": [i.strip() for i in inputs or [] if i.strip()], "domains": list(dict.fromkeys(domains or [])),
                "classes": list(dict.fromkeys(classes or [])), "requires_approval": bool(requires_approval),
                "owner": owner or None, "status": status, "synonyms": [s.strip() for s in synonyms or [] if s.strip()],
                "updated_at": now()})
    return key


def delete_action(onto: dict, name: str) -> None:
    onto["actions"] = [a for a in onto.get("actions", []) if a["name"] != name]
