"""
Sync Pages with Databricks Unity Ontology through the Ontology Management API (Knowledge Pages).

  POST   /api/2.0/knowledge/pages                 create  {domain: "domains/<id>", display_name, body,
                                                           synonyms, description, state: DRAFT|PUBLISHED}
  PATCH  /api/2.0/knowledge/pages/<id>?update_mask=...
  GET    /api/2.0/knowledge/pages?page_size=&page_token=
  (https://docs.databricks.com/api/knowledge/v1/page)

Pages belong to Databricks domains, which this API addresses by id. Map each studio domain to a
Databricks domain id once (Ontology Manager > Unity sync); the mapping is stored with the model.
Certified pages go up as PUBLISHED, drafts as DRAFT, deprecated pages are skipped. The remote
`name` (pages/<id>) is kept on the page, so the next push updates instead of duplicating.

The API is new (Dec 2026): if the workspace does not have it yet, calls fail with a clear message
and nothing in the model changes.
"""
from __future__ import annotations

import uuid

API = "/api/2.0/knowledge/pages"


def _client(client=None):
    if client is not None:
        return client
    from databricks.sdk import WorkspaceClient
    return WorkspaceClient()


def _domain_ref(onto: dict, page: dict) -> str | None:
    m = onto.get("databricks_domains") or {}
    for d in page.get("domains") or []:
        if m.get(d):
            v = str(m[d])
            return v if v.startswith("domains/") else f"domains/{v}"
    return None


def payload(onto: dict, page: dict) -> dict | None:
    dom = _domain_ref(onto, page)
    if dom is None or page.get("status") == "deprecated":
        return None
    return {"domain": dom, "display_name": (page.get("title") or page["id"])[:200], "body": page.get("body") or "",
            "synonyms": [s[:200] for s in (page.get("synonyms") or [])[:50]],
            "description": page.get("description") or "",
            "state": "PUBLISHED" if page.get("status") == "certified" else "DRAFT"}


def push_pages(onto: dict, page_ids: list[str] | None = None, client=None, dry_run: bool = False) -> list[dict]:
    """Create or update pages in Databricks. Returns one row per page: {page, action, result}."""
    rows = []
    api = None if dry_run else _client(client).api_client
    for p in onto.get("pages", []):
        if page_ids is not None and p["id"] not in page_ids:
            continue
        body = payload(onto, p)
        if body is None:
            rows.append({"page": p["id"], "action": "skipped",
                         "result": "deprecated" if p.get("status") == "deprecated" else "no Databricks domain mapped"})
            continue
        if dry_run:
            rows.append({"page": p["id"], "action": "update" if p.get("databricks_name") else "create", "result": body})
            continue
        try:
            if p.get("databricks_name"):
                mask = ",".join(k for k in body if k != "domain")
                res = api.do("PATCH", f"/api/2.0/knowledge/{p['databricks_name']}", query={"update_mask": mask}, body=body)
                rows.append({"page": p["id"], "action": "updated", "result": p["databricks_name"]})
            else:
                res = api.do("POST", API, query={"request_id": str(uuid.uuid4())}, body=body)
                p["databricks_name"] = (res or {}).get("name")
                rows.append({"page": p["id"], "action": "created", "result": p.get("databricks_name")})
        except Exception as e:  # noqa: BLE001
            rows.append({"page": p["id"], "action": "error", "result": str(e)[:300]})
    return rows


def list_remote(client=None, limit: int = 1000) -> list[dict]:
    api = _client(client).api_client
    out, token = [], None
    while len(out) < limit:
        q = {"page_size": 100}
        if token:
            q["page_token"] = token
        res = api.do("GET", API, query=q) or {}
        out += res.get("pages") or []
        token = res.get("next_page_token")
        if not token:
            break
    return out[:limit]


def pull_pages(onto: dict, remote: list[dict], by: str = "") -> dict:
    """Bring Databricks pages into the model (matched by remote name, then by title)."""
    from .. import governance as gv
    rev = {str(v if str(v).startswith("domains/") else f"domains/{v}"): k
           for k, v in (onto.get("databricks_domains") or {}).items() if v}
    n = {"created": 0, "updated": 0}
    for r in remote:
        name = r.get("name")
        cur = next((p for p in onto.get("pages", []) if p.get("databricks_name") == name), None) or \
            next((p for p in onto.get("pages", []) if p.get("title", "").lower() == str(r.get("display_name", "")).lower()), None)
        dom = rev.get(r.get("domain") or "")
        pid = gv.upsert_page_or_draft(onto, r.get("display_name") or name or "Untitled", r.get("body") or "",
                             domains=[dom] if dom else (cur or {}).get("domains") or [],
                             owner=(r.get("owner_ids") or [by])[0] if r.get("owner_ids") else (cur or {}).get("owner") or by,
                             status="certified" if r.get("state") == "PUBLISHED" else "draft",
                             provenance="databricks", page_id=cur["id"] if cur else None,
                             synonyms=r.get("synonyms") or [], by=by)
        if pid is None:                          # a certified page here that this user may not change
            continue
        page = next(p for p in onto["pages"] if p["id"] == pid)
        page["databricks_name"] = name
        if r.get("description"):
            page["description"] = r["description"]
        n["updated" if cur else "created"] += 1
    return n
