"""
The agent tools behind the MCP server (mcp_server/app.py), kept free of any MCP / web code so they
are easy to test and reuse:

  ontology_search            ranked knowledge for a question (OntoRank), with provenance
  ontology_get_asset_info    full content of a page, metric, table, rule, action or snippet
  ontology_list_domains      the domains the caller can see, with stewards and counts
  ontology_list_actions      registered business actions (what an agent may propose to do)
  ontology_create_page       save what the agent learned as a DRAFT page for a steward to review
  ontology_submit_feedback   which results the agent used and how useful they were

Every call runs for a caller (user + agent name), is filtered by what the caller may read, and
is audited (tool, arguments, refs returned, refs withheld for lack of access). Writes go to a
`sink` (the MCP server appends them to an inbox file in the Volume store; the studio merges the
inbox into the review queue), so agents can never publish directly. With read_only=True the two
write tools are refused, like a read-only policy on Databricks' MCP server.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Callable

from . import ensure
from . import knowledge as kn
from . import manager as mg


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class OntologyService:
    def __init__(self, onto: dict, sink: Callable[[dict], None] | None = None, read_only: bool = False,
                 allowed_agents: list[str] | None = None):
        self.onto = ensure(onto)
        self.sink = sink or (lambda rec: None)
        self.read_only = read_only
        self.allowed_agents = [a.strip().lower() for a in allowed_agents or [] if a.strip()]
        self._items = kn.index(self.onto)

    # ------------------------------------------------------------------ helpers
    def _check_agent(self, agent: str | None) -> None:
        if self.allowed_agents and (agent or "").strip().lower() not in self.allowed_agents:
            raise PermissionError(f"Agent '{agent or 'unknown'}' is not allowed to use this ontology. "
                                  "An admin can add it to ALLOWED_AGENTS.")

    def _audit(self, tool: str, user: str | None, agent: str | None, args: dict, returned: list[str],
               denied: list[str] | None = None, ok: bool = True) -> None:
        try:                                   # a lost audit record must not fail a read
            self.sink({"type": "audit", "id": uuid.uuid4().hex[:12], "at": _now(), "tool": tool, "user": user,
                       "agent": agent, "args": {k: v for k, v in args.items() if v not in (None, "", [])},
                       "returned": returned[:50], "denied": (denied or [])[:50], "ok": ok})
        except Exception as e:  # noqa: BLE001
            import logging
            logging.getLogger("ontology-mcp").warning("Audit record not written: %s", e)

    # ------------------------------------------------------------------ tools
    def search(self, query: str, domain: str | None = None, limit: int = 8, kinds: list[str] | None = None,
               user: str | None = None, agent: str | None = None, can_read: Callable[[str], bool] | None = None) -> dict:
        self._check_agent(agent)
        limit = max(1, min(int(limit or 8), 25))
        allowed = kn.search(self.onto, query, domain, limit, kinds, user, can_read, items=self._items)
        denied = []
        if can_read is not None:
            unfiltered = kn.search(self.onto, query, domain, limit, kinds, user, None, items=self._items)
            ok = {r["ref"] for r in allowed}
            denied = [r["ref"] for r in unfiltered if r["ref"] not in ok]
        sid = uuid.uuid4().hex[:10]
        self._audit("ontology_search", user, agent, {"query": query, "domain": domain, "kinds": kinds},
                    [r["ref"] for r in allowed], denied)
        return {"search_id": sid, "results": [kn.brief(r) for r in allowed],
                "note": ("Governed (certified) knowledge outranks learned snippets. Cite the refs you use and "
                         "report them with ontology_submit_feedback.") if allowed else
                        "No knowledge in the ontology matches. Say so instead of guessing, or draft a page with "
                        "ontology_create_page for a steward to review.",
                **({"withheld": len(denied)} if denied else {})}

    def get_asset_info(self, ref: str, user: str | None = None, agent: str | None = None,
                       can_read: Callable[[str], bool] | None = None) -> dict:
        self._check_agent(agent)
        it = kn.by_ref(self.onto, ref, self._items)
        if it is None:
            self._audit("ontology_get_asset_info", user, agent, {"ref": ref}, [], ok=False)
            return {"error": f"No knowledge item '{ref}'. Use a ref returned by ontology_search."}
        if not kn.visible(it, user, can_read):
            self._audit("ontology_get_asset_info", user, agent, {"ref": ref}, [], [ref])
            return {"error": f"You do not have access to '{ref}' or the tables it is built on."}
        out = kn.brief(it, full=True)
        kind, key = ref.split(":", 1)
        if kind == "class":
            c = self.onto["classes"][key]
            out["table"] = c.get("source_fqn") or c.get("source_table")
            out["columns"] = [{"name": p.get("source_column") or pid, "type": p.get("range") or p.get("sql_type"),
                               "description": p.get("description"), "synonyms": p.get("synonyms") or []}
                              for pid, p in c.get("data_properties", {}).items()]
            out["relationships"] = [
                {"to": p.get("range"), "cardinality": p.get("cardinality"),
                 "join": " AND ".join(f"{a} = {b}" for a, b in zip((p.get("join") or {}).get("from", []),
                                                                     (p.get("join") or {}).get("to", [])))}
                for p in self.onto.get("object_properties", {}).values() if p.get("domain") == key and p.get("join")]
            out["value_meanings"] = [v for v in self.onto.get("value_meanings") or [] if v.get("class") == key][:30]
        elif kind == "action":
            a = next(x for x in self.onto.get("actions", []) if x["name"] == key)
            out["action"] = {k: a.get(k) for k in ("kind", "target", "inputs", "requires_approval")}
        self._audit("ontology_get_asset_info", user, agent, {"ref": ref}, [ref])
        return out

    def list_domains(self, user: str | None = None, agent: str | None = None) -> dict:
        self._check_agent(agent)
        rows = mg.domain_tree(self.onto)
        out = [{"name": r["domain"], "path": r["path"],
                "description": next((d.get("description") for d in self.onto["domains"] if d["name"] == r["domain"]), None),
                "stewards": r["stewards"].split(", ") if r["stewards"] else [], "governed_items": r["governed"],
                "learned_items": r["learned"], "certified_items": r["certified"]} for r in rows]
        self._audit("ontology_list_domains", user, agent, {}, [f"domain:{d['name']}" for d in out])
        return {"domains": out}

    def list_actions(self, domain: str | None = None, user: str | None = None, agent: str | None = None) -> dict:
        self._check_agent(agent)
        from .. import governance as gv
        doms = gv.subdomains(self.onto, domain) if domain else None
        acts = [a for a in self.onto.get("actions", []) if a.get("status") != "deprecated"
                and (doms is None or set(a.get("domains") or []) & doms)]
        out = [{"ref": f"action:{a['name']}", "name": a.get("label") or a["name"], "description": a.get("description"),
                "kind": a.get("kind"), "inputs": a.get("inputs") or [], "requires_approval": a.get("requires_approval", True),
                "status": a.get("status")} for a in acts]
        self._audit("ontology_list_actions", user, agent, {"domain": domain}, [x["ref"] for x in out])
        return {"actions": out, "note": "Actions are proposals: a person approves and runs them."}

    def create_page(self, title: str, body: str, domain: str | None = None, synonyms: list[str] | None = None,
                    description: str | None = None, links: list[str] | None = None, user: str | None = None,
                    agent: str | None = None) -> dict:
        self._check_agent(agent)
        if self.read_only:
            return {"error": "This ontology is read-only for agents; ontology_create_page is disabled."}
        title, body = (title or "").strip(), (body or "").strip()
        if not title or not body:
            return {"error": "A page needs a title and a body."}
        if len(title) > 200:
            return {"error": "The title must be at most 200 characters."}
        from .. import governance as gv
        if domain and domain not in gv.domain_names(self.onto):
            return {"error": f"Unknown domain '{domain}'. Use ontology_list_domains."}
        rec = {"type": "page", "id": uuid.uuid4().hex[:12], "at": _now(), "agent": agent or "mcp", "user": user,
               "title": title, "body": body[:50000], "domains": [domain] if domain else [],
               "synonyms": [s for s in (synonyms or [])[:50] if isinstance(s, str)], "description": description,
               "links": [x for x in links or [] if isinstance(x, str)][:50]}
        try:
            self.sink(rec)
        except Exception as e:  # noqa: BLE001
            return {"error": f"The draft was NOT saved: {str(e)[:300]}"}
        self._audit("ontology_create_page", user, agent, {"title": title, "domain": domain}, [f"draft:{rec['id']}"])
        stewards = mg.stewards_of(self.onto, domain) if domain else []
        return {"draft_id": rec["id"], "state": "DRAFT",
                "message": "Saved as a draft page. A steward reviews it before agents can rely on it"
                           + (f" ({', '.join(stewards)})." if stewards else ".")}

    def submit_feedback(self, used: list[str], useful: bool = True, question: str | None = None,
                        note: str | None = None, search_id: str | None = None, domain: str | None = None,
                        user: str | None = None, agent: str | None = None) -> dict:
        self._check_agent(agent)
        if self.read_only:
            return {"error": "This ontology is read-only for agents; ontology_submit_feedback is disabled."}
        known = {i["ref"] for i in self._items}
        used = [r for r in used or [] if isinstance(r, str)][:50]
        unknown = [r for r in used if r not in known]
        rec = {"type": "feedback", "id": uuid.uuid4().hex[:12], "at": _now(), "agent": agent or "mcp", "user": user,
               "question": question, "used": [r for r in used if r in known], "useful": bool(useful),
               "note": (note or "")[:1000] or None, "search_id": search_id, "domain": domain}
        try:
            self.sink(rec)
        except Exception as e:  # noqa: BLE001
            return {"error": f"The feedback was NOT recorded: {str(e)[:300]}"}
        self._audit("ontology_submit_feedback", user, agent, {"used": used, "useful": useful}, rec["used"])
        return {"recorded": len(rec["used"]), **({"ignored_unknown_refs": unknown} if unknown else {})}


def apply_to(onto: dict) -> Callable[[dict], None]:
    """A sink that applies contributions straight to an in-memory ontology (studio / tests)."""
    def sink(rec: dict) -> None:
        mg.merge_contributions(onto, [rec])
    return sink
