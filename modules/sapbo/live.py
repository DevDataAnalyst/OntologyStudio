"""
Live SAP BusinessObjects extraction: build an extract bundle straight from a BO server, so nobody has to package
and upload a .zip.

Two routes, which can be combined:

1. **REST** (no install, runs in the app): logon with ``/biprws/logon/long``, list universes
   (``/biprws/sl/v1/universes``, or a CMS query like the Starschema extractor's ``getAllUniverses``), read the
   Business Layer outline (``/biprws/sl/v1/universes/{id}``), and the Web Intelligence documents built on it
   (``/biprws/raylight/v1/documents/...``: data providers, query plan SQL, variables, report elements).
2. **Semantic Layer Java SDK** (``tools/sapbo-sl-extractor``, adapted from
   https://github.com/starschema/business-objects-universe-extractor): runs where the BO client tools are
   installed, retrieves the ``.unx`` from the CMS, loads its ``.blx``/``.dfx`` and writes ``universe.json`` with the
   Data Foundation (tables, joins, contexts) and the object SQL that REST doesn't expose. Its output is read from
   a Unity Catalog Volume or a folder, not uploaded by hand. The original Starschema JSON output is read too.

``extract()`` returns a bundle (the same dict ``bundle.load`` returns), so the rest of the SAP BO pipeline, 🔎
Analyze Metadata and the Rule Engine work on it unchanged. The REST response shapes vary between BI 4.2 and 4.3
(single elements as objects, values as ``{"$": ...}``, attributes as ``@name``), so every reader here is tolerant.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
from typing import Callable, Iterable

from . import bundle as bnd
from .pdf_import import PLACEHOLDER_CATALOG, _infer_tables, _logical

AUTH_TYPES = ("secEnterprise", "secLDAP", "secWinAD", "secSAPR3")
CMS_UNIVERSE_QUERY = ("SELECT SI_ID, SI_CUID, SI_NAME, SI_KIND, SI_PARENTID FROM CI_APPOBJECTS "
                      "WHERE SI_KIND IN ('Universe', 'DSL.MetaDataFile')")
BLOCK_TYPES = ("vtable", "htable", "xtable", "crosstab", "table", "visualization", "chart", "form")
PAGE = 50


class BOError(RuntimeError):
    pass


# --------------------------------------------------------------------------- #
# tolerant JSON helpers (BO REST quirks)
# --------------------------------------------------------------------------- #
def _list(x) -> list:
    if x is None:
        return []
    return x if isinstance(x, list) else [x]


def _txt(x):
    if isinstance(x, dict):
        return x.get("$", x.get("value"))
    return x


def _g(d: dict, *keys, default=None):
    """First present key, also as a BO XML-style attribute (``@key``)."""
    if not isinstance(d, dict):
        return default
    for k in keys:
        for kk in (k, f"@{k}"):
            if kk in d and d[kk] not in (None, ""):
                return _txt(d[kk])
    return default


def _inner(d, *names):
    """{"documents": {"document": [...]}} -> [...]; tolerates either level missing."""
    cur = d
    for n in names:
        if isinstance(cur, dict) and n in cur:
            cur = cur[n]
    return _list(cur)


def _walk(x, path=()):
    """Yield (key path, dict) for every dict in a JSON tree."""
    if isinstance(x, dict):
        yield path, x
        for k, v in x.items():
            yield from _walk(v, path + (str(k),))
    elif isinstance(x, list):
        for v in x:
            yield from _walk(v, path)


def _strings(x) -> Iterable[str]:
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from _strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from _strings(v)


def _bool(v) -> bool:
    return str(v).lower() in ("true", "1", "yes")


def base_url(url: str) -> str:
    """https://bo:6405, https://bo:6405/biprws/ or .../biprws/logon/long -> https://bo:6405/biprws"""
    u = (url or "").strip().rstrip("/")
    if not u:
        raise BOError("Enter the BO RESTful web services URL, e.g. https://bo.example.com:6405/biprws")
    if not re.match(r"https?://", u):
        u = "https://" + u
    m = re.search(r"/biprws\b", u)
    return u[:m.end()] if m else u + "/biprws"


def xml_tree(text: str):
    """XML -> the same JSON shape BO returns: child tags as keys (namespace dropped, repeated tags as lists),
    attributes as ``@name``, text as ``$`` (or the plain string for a leaf without attributes)."""
    import xml.etree.ElementTree as ET

    def conv(el):
        d = {f"@{k.split('}')[-1]}": v for k, v in el.attrib.items()}
        for ch in el:
            k, v = ch.tag.split("}")[-1], conv(ch)
            if k in d:
                d[k] = d[k] if isinstance(d[k], list) else [d[k]]
                d[k].append(v)
            else:
                d[k] = v
        t = (el.text or "").strip()
        if t:
            if not d:
                return t
            d["$"] = t
        return d
    if isinstance(text, bytes):
        text = text.decode("utf-8", errors="replace")
    # some BI 4.x releases answer CMS queries with raw '&' in href links, which isn't valid XML
    text = re.sub(r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)", "&amp;", text)
    root = ET.fromstring(text.encode("utf-8"))
    return {root.tag.split("}")[-1]: conv(root)}


def as_tree(res):
    """A response that came back as text (``{"$": "<xml>"}``) -> parsed XML tree; anything else unchanged."""
    if isinstance(res, dict) and set(res) == {"$"} and isinstance(res["$"], str) and res["$"].lstrip().startswith("<"):
        try:
            return xml_tree(res["$"])
        except Exception:  # noqa: BLE001
            return res
    return res


def cms_entries(res) -> list[dict]:
    """CMS query answer -> [{SI_ID: ..., ...}]: JSON ``entries`` or the Atom feed's ``<attr name=...>`` rows."""
    res = as_tree(res)
    if isinstance(res, dict) and "entries" in res:
        return _inner(res, "entries")
    rows = []
    for _path, d in _walk(res):
        if "attr" in d and not d.get("@name"):
            row = {}
            for a in _list(d["attr"]):
                if isinstance(a, dict) and a.get("@name"):
                    row[a["@name"]] = a.get("$")
            if row and "query" not in row:
                rows.append(row)
    return rows


# --------------------------------------------------------------------------- #
# REST client
# --------------------------------------------------------------------------- #
class Client:
    """Minimal BO RESTful web services client. ``http`` is a ``requests.Session``-like object (``request()``)."""

    def __init__(self, url: str, http=None, timeout: int = 60, verify: bool = True, token: str | None = None):
        self.base = base_url(url)
        if http is None:
            import requests
            http = requests.Session()
        self.http, self.timeout, self.verify, self.token = http, timeout, verify, token
        self.calls: list[str] = []            # paths called, for the manifest / troubleshooting

    # -- plumbing
    def _headers(self, extra: dict | None = None) -> dict:
        h = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.token:
            h["X-SAP-LogonToken"] = self.token
        return h | (extra or {})

    def call(self, method: str, path: str, params: dict | None = None, body=None, accept: str | None = None,
             ok_missing: bool = False, xml: str | None = None):
        """JSON in and out; with ``xml`` the body is sent as application/xml. A response that isn't JSON comes back
        as ``{"$": text}`` (see ``xml_tree`` for XML)."""
        url = self.base + (path if path.startswith("/") else "/" + path)
        self.calls.append(f"{method} {path}")
        extra = {"Accept": accept} if accept else {}
        kw = {"json": body}
        if xml is not None:
            extra["Content-Type"] = "application/xml"
            kw = {"data": xml.encode("utf-8")}
        r = self.http.request(method, url, headers=self._headers(extra), params=params, timeout=self.timeout,
                              verify=self.verify, **kw)
        code = getattr(r, "status_code", 200)
        if code == 404 and ok_missing:
            return None
        if code >= 400:
            msg = ""
            try:
                j = r.json()
                msg = _g(j, "message") or _g(j.get("error", {}) if isinstance(j, dict) else {}, "message") or ""
            except Exception:  # noqa: BLE001
                msg = (getattr(r, "text", "") or "")[:300]
            raise BOError(f"{method} {path} failed with HTTP {code}{': ' + str(msg) if msg else ''}")
        try:
            return r.json()
        except Exception:  # noqa: BLE001
            return {"$": getattr(r, "text", "")}

    def get(self, path, params=None, **kw):
        return self.call("GET", path, params=params, **kw)

    def paged(self, path: str, *names: str, limit: int = PAGE, cap: int = 5000) -> list:
        out, offset = [], 0
        while offset < cap:
            page = _inner(self.get(path, {"offset": offset, "limit": limit}) or {}, *names)
            out += page
            if len(page) < limit:
                break
            offset += limit
        return out

    # -- session
    def logon(self, user: str, password: str, auth: str = "secEnterprise") -> str:
        if not user or not password:
            raise BOError("Enter a BO user name and password (or set BO_USER / BO_PASSWORD).")
        url = self.base + "/logon/long"
        self.calls.append("POST /logon/long")
        r = self.http.request("POST", url, headers={"Accept": "application/json",
                                                    "Content-Type": "application/json"},
                              json={"userName": user, "password": password, "auth": auth},
                              timeout=self.timeout, verify=self.verify)
        if getattr(r, "status_code", 200) >= 400:
            raise BOError(f"BO logon failed (HTTP {r.status_code}). Check the user, password and authentication "
                          "type, and that the app can reach the server.")
        tok = (getattr(r, "headers", {}) or {}).get("X-SAP-LogonToken")
        if not tok:
            try:
                tok = _g(r.json(), "logonToken")
            except Exception:  # noqa: BLE001
                tok = None
        if not tok:
            raise BOError("BO logon answered without a logon token.")
        self.token = tok if tok.startswith('"') else f'"{tok}"'
        return self.token

    def logoff(self) -> None:
        if self.token:
            try:
                self.call("POST", "/logoff")
            except Exception:  # noqa: BLE001
                pass
            self.token = None

    # -- universes
    def universes(self) -> list[dict]:
        """Universes in the CMS: Semantic Layer REST first, else a CMS query (the Starschema extractor's
        getAllUniverses: CI_APPOBJECTS of kind DSL.MetaDataFile)."""
        rows = []
        try:
            for u in self.paged("/sl/v1/universes", "universes", "universe"):
                rows.append({"id": str(_g(u, "id")), "cuid": _g(u, "cuid"), "name": _g(u, "name"),
                             "type": _g(u, "type", default="unx"), "folder_id": _g(u, "folderId"),
                             "path": _g(u, "path")})
        except BOError:
            rows = []
        if rows:
            return rows
        for e in self.cms_query(CMS_UNIVERSE_QUERY):
            kind = _g(e, "SI_KIND") or ""
            rows.append({"id": str(_g(e, "SI_ID")), "cuid": _g(e, "SI_CUID"), "name": _g(e, "SI_NAME"),
                         "type": "unv" if kind == "Universe" else "unx", "folder_id": _g(e, "SI_PARENTID"),
                         "path": None})
        return rows

    def cms_query(self, query: str) -> list[dict]:
        """``POST /v1/cmsquery``. SAP documents an XML body (``<attrs><attr name="query">``) answered with an Atom
        feed; JSON is tried first because 4.2 SP5+ also accepts it."""
        mode = getattr(self, "_cms_mode", None)       # None until known, then "json" or "xml"
        if mode != "xml":
            try:
                res = self.call("POST", "/v1/cmsquery", body={"query": query})
                if isinstance(res, dict) and "entries" in res and "$" not in res:
                    self._cms_mode = "json"           # an empty answer is a valid answer
                    return [r for r in _inner(res, "entries") if isinstance(r, dict)]
                if mode == "json":
                    return cms_entries(res)
            except BOError:
                if mode == "json":
                    raise
            self._cms_mode = "xml"                    # JSON refused: XML from now on, one call per batch
        q = query.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        res = self.call("POST", "/v1/cmsquery", accept="application/xml",
                        xml=f'<attrs xmlns="http://www.sap.com/rws/bip"><attr name="query" type="string">{q}</attr>'
                            "</attrs>")
        return cms_entries(res)

    def universe(self, uid: str) -> dict:
        """Universe details with ``aggregated=true``: the outline of every object granted to the user across
        business views, not only the default view (falls back to the plain call on servers without it)."""
        try:
            res = self.get(f"/sl/v1/universes/{uid}", {"aggregated": "true"})
        except BOError:
            res = self.get(f"/sl/v1/universes/{uid}")
        return (res or {}).get("universe", res or {})

    # -- Web Intelligence
    def documents(self, cap: int = 5000) -> list[dict]:
        return [{"id": str(_g(d, "id")), "cuid": _g(d, "cuid"), "name": _g(d, "name"),
                 "folder_id": _g(d, "folderId")} for d in self.paged("/raylight/v1/documents", "documents",
                                                                       "document", cap=cap)]


# --------------------------------------------------------------------------- #
# Business Layer outline -> bundle items
# --------------------------------------------------------------------------- #
KIND = {"dimension": "Dimension", "measure": "Measure", "attribute": "Attribute", "detail": "Attribute",
        "filter": "Filter", "predefinedfilter": "Filter", "condition": "Filter"}


def _display_name(name: str | None) -> str:
    return re.sub(r"\.(unx|unv)$", "", name or "", flags=re.I) or "Universe"


def _item(it: dict, kind: str, path: str) -> dict:
    binding = it.get("binding") if isinstance(it.get("binding"), dict) else {}
    out = {"id": str(_g(it, "id", "identifier", default=_g(it, "name"))), "type": kind, "path": path,
           "name": _g(it, "name"), "description": _g(it, "description") or "",
           "state": _g(it, "state", default="Active"), "hidden": _bool(_g(it, "hidden", default=False)),
           "dataType": _g(it, "dataType", "type_of_data")}
    sel = _g(it, "select", "selectSql", "sql") or _g(binding, "select", "sql")
    where = _g(it, "where", "whereSql") or _g(binding, "where")
    if kind == "Filter":
        out["where"] = where or sel
    else:
        if sel:
            out["select"] = sel
        if where:
            out["where"] = where
    proj = _g(it, "projectionFunction", "projection", "aggregationFunction")
    if kind == "Measure":
        out["projection"] = proj or "Sum"
        if not proj:
            out["projection_assumed"] = True
    elif kind != "Filter":
        out["projection"] = "None"
    if _bool(_g(it, "hasLov", default=False)):
        out["lov"] = {"name": f"LOV {out['name']}"}
    return out


def outline_items(universe: dict) -> list[dict]:
    """Walk the SL REST outline (folders -> items -> attributes), like the Starschema extractor's
    getBlModelRecurcively, building paths with backslashes from the universe root."""
    root = _display_name(_g(universe, "name"))
    items: list[dict] = []

    def visit_items(lst, path):
        for it in _list(lst):
            if not isinstance(it, dict):
                continue
            t = (_g(it, "type") or "").replace(" ", "").lower()
            if t == "folder":
                visit_folder(it, path)
                continue
            kind = KIND.get(t)
            if kind:
                items.append(_item(it, kind, path))
            for key in ("item", "items", "attribute", "attributes", "children"):
                if key in it:
                    visit_items(it[key], path)

    def visit_folder(f, path):
        name = _g(f, "name")
        p = f"{path}\\{name}" if name else path
        visit_items(f.get("item", f.get("items")), p)
        for key in ("folder", "folders", "children"):
            if key in f:
                for sub in _list(f[key]):
                    if isinstance(sub, dict) and (_g(sub, "type") in (None, "Folder", "folder")):
                        visit_folder(sub, p)
                    else:
                        visit_items([sub], p)

    outline = universe.get("outline") or universe.get("businessLayer") or {}
    for f in _list(outline.get("folder", outline.get("folders"))):
        visit_folder(f, root)
    visit_items(outline.get("item", outline.get("items")), root)
    seen, out = set(), []
    for it in items:                                  # attributes can appear twice (nested + flat)
        if it["id"] in seen:
            continue
        seen.add(it["id"])
        out.append(it)
    return out


def outline_parameters(universe: dict) -> list[dict]:
    out = []
    for p in _inner(universe.get("parameters") or {}, "parameter"):
        out.append({"id": str(_g(p, "id", default=_g(p, "name"))), "name": _g(p, "name"),
                    "dataType": _g(p, "dataType", default="String"), "multi": _bool(_g(p, "multiValue", "multi")),
                    "optional": _bool(_g(p, "optional")), "default": []})
    return out


# --------------------------------------------------------------------------- #
# Web Intelligence documents -> bundle reports
# --------------------------------------------------------------------------- #
def _statements(plan) -> list[str]:
    """Generated SQL from a query plan: every ``statement`` value, in any nesting (unions, combined queries)."""
    out = []
    for _path, d in _walk(plan):
        for st in _list(d.get("statement")):
            s = _txt(st)
            if isinstance(s, str) and s.strip():
                out.append(s.strip())
    return list(dict.fromkeys(out))


_IDENT_KEYS = ("identifier", "itemIdentifier", "dataSourceObjectId", "objectId")


def _spec_refs(spec, items_by_id: dict, items_by_name: dict, params: list[dict] | None = None
               ) -> tuple[list[str], list[dict]]:
    """Result objects and conditions from a query specification (JSON, or XML parsed by ``xml_tree``, any shape):
    every identifier that names a universe object, classified by where it sits in the tree. A condition's
    operator, values and prompt may sit beside the object reference (XML ``conditionItem``: ``itemObject`` +
    ``conditionBase``), so they are read from the enclosing node."""
    res, conds, done = [], [], set()

    def oid_of(d):
        ident = _g(d, *_IDENT_KEYS)
        if not ident:
            return None
        ident = str(ident)
        return ident if ident in items_by_id else items_by_name.get(str(_g(d, "name") or "").lower())

    def find(d, *keys):
        for _p, x in _walk(d):
            v = _g(x, *keys)
            if v:
                return v
        return None

    for path, d in _walk(spec):
        if id(d) in done:
            continue
        oid, ctx = oid_of(d), d
        joined = "/".join(path).lower()
        if not oid and ("condition" in joined or "filter" in joined):
            kids = [v for v in d.values() if isinstance(v, dict) and oid_of(v)]
            if len(kids) == 1:                      # conditionItem -> itemObject + conditionBase
                oid, ctx = oid_of(kids[0]), d
                done.add(id(kids[0]))
        if not oid:
            continue
        if "condition" in joined or "filter" in joined:
            if items_by_id[oid]["type"] == "Filter":
                conds.append({"predefinedFilter": oid})
                continue
            c = {"object": oid, "operator": _g(ctx, "operator", "conditionOperator")
                 or find(ctx, "operator", "conditionOperator") or "Equal"}
            vals = []
            for _p, x in _walk(ctx):
                vals += [v for v in _strings({k: v for k, v in x.items() if "value" in k.lower()})]
            if vals:
                c["values"] = list(dict.fromkeys(vals))
            pr = None
            for _p, x in _walk(ctx):
                pr = x.get("prompt") or x.get("@prompt")
                if pr:
                    break
            if pr:
                pid, pname = (_g(pr, "id"), _g(pr, "name")) if isinstance(pr, dict) else (None, str(pr))
                hit = next((p["id"] for p in params or [] if p["id"] == pid or
                            (pname and str(p["name"]).lower() == str(pname).lower())), None)
                c["prompt"] = hit or pid or pname
            conds.append(c)
        elif "result" in joined or not path:
            res.append(oid)
    return list(dict.fromkeys(res)), conds


def _blocks(c: Client, doc_id: str, quals: dict) -> list[dict]:
    reps = []
    for rep in _inner(c.get(f"/raylight/v1/documents/{doc_id}/reports", ok_missing=True) or {}, "reports", "report"):
        rid = _g(rep, "id")
        blocks = []
        for el in _inner(c.get(f"/raylight/v1/documents/{doc_id}/reports/{rid}/elements", ok_missing=True) or {},
                         "elements", "element"):
            etype = str(_g(el, "type") or "")
            if not any(t in etype.lower() for t in BLOCK_TYPES):
                continue
            eid = _g(el, "id")
            detail = c.get(f"/raylight/v1/documents/{doc_id}/reports/{rid}/elements/{eid}", ok_missing=True) or el
            names = []
            for s in _strings(detail):
                names += re.findall(r"\[([^\[\]]+)\]", s)
            names = list(dict.fromkeys(n.strip() for n in names))
            blocks.append({"id": str(eid), "type": etype,
                           "axes": [n for n in names if quals.get(n.lower()) != "Measure"],
                           "measures": [n for n in names if quals.get(n.lower()) == "Measure"]})
        reps.append({"id": str(rid), "name": _g(rep, "name"), "blocks": blocks})
    return reps


def document(c: Client, doc: dict, universe_ids: set[str], items: list[dict], params: list[dict] | None = None
             ) -> dict | None:
    """One Webi document -> bundle report, or None when none of its data providers uses the universe."""
    did = doc["id"]
    by_id = {i["id"]: i for i in items}
    by_name = {i["name"].lower(): i["id"] for i in items if i.get("name")}
    dps_raw = _inner(c.get(f"/raylight/v1/documents/{did}/dataproviders") or {}, "dataproviders", "dataprovider")
    dps, quals = [], {}
    for dp in dps_raw:
        src = str(_g(dp, "dataSourceId") or "")
        if src not in universe_ids:
            continue
        dpid = _g(dp, "id")
        detail = (c.get(f"/raylight/v1/documents/{did}/dataproviders/{dpid}") or {})
        detail = detail.get("dataprovider", detail)
        res = []
        for e in _inner(detail.get("dictionary") or {}, "expression"):
            nm = _g(e, "name")
            q = _g(e, "qualification")
            if nm:
                quals[nm.lower()] = q
            oid = _g(e, "dataSourceObjectId")
            oid = oid if oid in by_id else by_name.get(str(nm or "").lower())
            if oid:
                res.append(oid)
        spec = as_tree(c.get(f"/raylight/v1/documents/{did}/dataproviders/{dpid}/specification",
                             ok_missing=True))       # documented as text/xml; JSON on newer servers
        s_res, conds = _spec_refs(spec, by_id, by_name, params) if spec else ([], [])
        plan = as_tree(c.get(f"/raylight/v1/documents/{did}/dataproviders/{dpid}/queryplan", ok_missing=True))
        stmts = _statements(plan) if plan else []
        custom = _bool(_g((plan or {}).get("queryplan", plan or {}), "custom"))
        dps.append({"id": str(dpid), "name": _g(dp, "name"), "dataSourceId": src,
                    "dataSourceType": _g(dp, "dataSourceType", default="unx"),
                    "querySpecification": {"resultObjects": list(dict.fromkeys(res + s_res)),
                                           "filters": {"conditions": conds} if conds else None},
                    "customSql": custom, "promptValues": {}, "queryPlan": {"statements": stmts}})
    if not dps:
        return None
    variables = []
    for v in _inner(c.get(f"/raylight/v1/documents/{did}/variables", ok_missing=True) or {}, "variables", "variable"):
        vid = _g(v, "id")
        det = c.get(f"/raylight/v1/documents/{did}/variables/{vid}", ok_missing=True) or {}
        det = det.get("variable", det)
        name = _g(det, "name") or _g(v, "name")
        qual = _g(det, "qualification") or _g(v, "qualification") or "Measure"
        quals[str(name).lower()] = qual
        variables.append({"id": str(vid), "name": name, "qualification": qual,
                          "formula": _g(det, "definition", "formula") or ""})
    return {"id": f"D{did}", "cuid": doc.get("cuid"), "name": doc.get("name"), "folder": doc.get("folder_id"),
            "usage": {}, "dataProviders": dps, "variables": variables, "reports": _blocks(c, did, quals)}


# --------------------------------------------------------------------------- #
# Semantic Layer SDK output (tools/sapbo-sl-extractor or the original Starschema JSON)
# --------------------------------------------------------------------------- #
def read_sdk(doc: dict | str | bytes) -> dict:
    """SDK extractor output -> {"universe": partial universe.json, "format": ...}.

    * ``tools/sapbo-sl-extractor`` writes our ``universe.json`` (``dataFoundation`` + ``businessLayer`` with SQL).
    * The original Starschema extractor writes ``{"folders": {"folders": [{name, path, attributes, measures,
      filters}]}}`` (names and ids only, no SQL); it is turned into Business Layer items.
    """
    if isinstance(doc, (str, bytes)):
        doc = json.loads(doc)
    if "dataFoundation" in doc or "businessLayer" in doc:
        return {"format": "sl-extractor", "universe": doc}
    folders = (doc.get("folders") or {}).get("folders") if isinstance(doc.get("folders"), dict) else doc.get("folders")
    if folders is None:
        raise BOError("Not a Semantic Layer extract: expected universe.json (dataFoundation/businessLayer) or the "
                      "Starschema extractor's folders JSON.")
    items = []
    for f in folders or []:
        path = "\\".join(x for x in [f.get("path") or "", f.get("name") or ""] if x)
        for key, kind in (("attributes", "Dimension"), ("measures", "Measure"), ("filters", "Filter")):
            for o in f.get(key) or []:
                name = o.get("Name") or o.get("name")
                it = {"id": str(o.get("Id") or o.get("id") or name), "type": kind, "path": path, "name": name,
                      "description": "", "state": "Active", "hidden": False}
                if kind == "Measure":
                    it["projection"], it["projection_assumed"] = "Sum", True
                items.append(it)
    return {"format": "starschema", "universe": {"businessLayer": {"items": items}}}


def merge_sdk(b: dict, sdk: dict) -> dict:
    """Fill a REST bundle with what only the SDK sees: Data Foundation, connection, object SQL/projection."""
    su = sdk["universe"]
    u = b["universe"]
    if su.get("connection"):
        u["connection"] = {**(u.get("connection") or {}), **{k: v for k, v in su["connection"].items() if v}}
    df = su.get("dataFoundation") or {}
    if df.get("tables") or df.get("joins"):
        u["dataFoundation"] = df
    sitems = (su.get("businessLayer") or {}).get("items") or []
    by_id = {i["id"]: i for i in sitems}
    by_key = {(i.get("path", "").lower(), (i.get("name") or "").lower()): i for i in sitems}
    by_name = {}
    for i in sitems:
        by_name.setdefault((i.get("name") or "").lower(), []).append(i)
    items = u["businessLayer"].setdefault("items", [])
    matched = set()
    for it in items:
        s = by_id.get(it["id"]) or by_key.get((it.get("path", "").lower(), (it.get("name") or "").lower()))
        if not s:
            cands = by_name.get((it.get("name") or "").lower(), [])
            s = cands[0] if len(cands) == 1 else None
        if not s:
            continue
        matched.add(id(s))
        for k in ("select", "where", "projection", "dataType", "description", "format", "lov"):
            if s.get(k) and (not it.get(k) or (k == "projection" and it.get("projection_assumed"))):
                it[k] = s[k]
        if s.get("projection") and not s.get("projection_assumed"):
            it.pop("projection_assumed", None)
    if not items:
        items += sitems
    else:
        items += [s for s in sitems if id(s) not in matched and s["id"] not in {i["id"] for i in items}]
    for k in ("parameters", "hierarchies", "securityProfiles"):
        if (su.get("businessLayer") or {}).get(k) and not u["businessLayer"].get(k):
            u["businessLayer"][k] = su["businessLayer"][k]
    return b


# --------------------------------------------------------------------------- #
# mapping + completeness
# --------------------------------------------------------------------------- #
def auto_mapping(u: dict, target_schema: str | None = None, overrides: dict | None = None) -> dict:
    """BO table -> Unity Catalog table: explicit overrides, else ``<target_schema>.<table>`` (lower case), else
    the ``sap_bo.<owner>.<table>`` placeholder used by the document import."""
    overrides = {k.upper(): v for k, v in (overrides or {}).items()}
    df = u.get("dataFoundation") or {}
    tables = list(df.get("tables") or [])
    if not tables:                                    # REST only: tables referenced by object SQL
        tables = list(_infer_tables(u["businessLayer"].get("items", [])).values())
    rows = []
    for t in tables:
        if t.get("type") == "derived":
            continue
        base = (t.get("aliasOf") or t["name"]).upper()
        uc = overrides.get(t["name"].upper()) or overrides.get(base)
        if not uc and target_schema:
            uc = f"{target_schema.strip().rstrip('.')}.{base.lower()}"
        if not uc:
            uc = f"{PLACEHOLDER_CATALOG}.{(t.get('qualifier') or 'bo')}.{base}".lower()
        rows.append({"bo_table": t["name"], "uc_table": uc,
                     "uc_columns": {c["name"].lower(): _logical(c.get("dataType")) for c in t.get("columns", [])
                                    if c.get("dataType")},
                     "uc_primary_key": [c.lower() for c in t.get("primary_key", [])]})
    return {"tables": rows}


def _status(u: dict, n_reports: int, want_reports: bool, sdk_fmt: str | None, base: str) -> dict:
    df = u.get("dataFoundation") or {}
    items = u["businessLayer"].get("items", [])
    has_df = bool(df.get("tables") or df.get("joins"))
    warnings = []

    def warn(sev, code, msg):
        warnings.append({"severity": sev, "code": code, "message": msg})

    if not has_df:
        warn("error", "missing_data_foundation", "The BO REST API doesn't expose the Data Foundation (tables, "
             "joins, contexts), so there are no relationships. Run tools/sapbo-sl-extractor where the BO client "
             "tools are installed and point the app at its output to add them.")
    no_sql = [i["name"] for i in items if i["type"] != "Filter" and not i.get("select")] + \
             [i["name"] for i in items if i["type"] == "Filter" and not i.get("where")]
    if no_sql:
        warn("warning", "objects_without_sql", f"{len(no_sql)} of {len(items)} objects have no SQL "
             f"definition from this server ({', '.join(no_sql[:6])}{'…' if len(no_sql) > 6 else ''}). The SDK "
             "extractor captures it.")
    if sdk_fmt == "starschema":
        warn("info", "starschema_names_only", "The Starschema extractor's JSON holds object names and ids only; "
             "use tools/sapbo-sl-extractor for the Data Foundation and SQL.")
    if want_reports and not n_reports:
        warn("info", "no_reports", "No Web Intelligence document on this server uses the universe (or the user "
             "can't see them).")
    layers = ["Business Layer"] + (["Data Foundation"] if has_df else [])
    return {"tool": "BO server (live)", "source": "live", "server": re.sub(r"//[^/@]*@", "//", base),
            "layers_found": layers, "layers_missing": [] if has_df else ["Data Foundation"], "complete": has_df,
            "files": [], "warnings": warnings}


# --------------------------------------------------------------------------- #
# entry point
# --------------------------------------------------------------------------- #
def pick_universe(rows: list[dict], wanted: str) -> dict:
    w = (wanted or "").strip().lower()
    for key in ("id", "cuid", "name"):
        for r in rows:
            v = str(r.get(key) or "").lower()
            if v == w or (key == "name" and _display_name(v).lower() == _display_name(w).lower()):
                return r
    raise BOError(f"No universe '{wanted}' on this server. Available: "
                  f"{', '.join(sorted(str(r['name']) for r in rows)[:30]) or 'none'}")


def extract(c: Client, universe: dict, include_reports: bool = True, max_reports: int = 25,
            report_filter: str = "", sdk: dict | None = None, dialect: str = "", qualifier: str = "",
            target_schema: str | None = None, mapping_overrides: dict | None = None,
            progress: Callable[[str], None] | None = None, documents: list[dict] | None = None) -> dict:
    """Pull one universe (and the Webi documents on it) from a logged-on client -> extract bundle.
    ``documents``: the Webi documents to read (e.g. those the CMS says use this universe, from the repository
    scan) instead of listing and probing every document on the server."""
    say = progress or (lambda _m: None)
    say(f"Reading the Business Layer of {universe.get('name')}")
    raw = c.universe(universe["id"])
    items = outline_items(raw)
    name = _display_name(_g(raw, "name") or universe.get("name"))
    u = {"id": str(universe["id"]), "cuid": _g(raw, "cuid") or universe.get("cuid"), "name": name,
         "type": _g(raw, "type") or universe.get("type") or "unx", "description": _g(raw, "description") or "",
         "connection": {"name": _g(raw, "connectionName", "connection"), "dialect": dialect or "",
                        "qualifier": qualifier or None},
         "dataFoundation": {"tables": [], "joins": [], "contexts": []},
         "businessLayer": {"items": items, "parameters": outline_parameters(raw), "hierarchies": [],
                           "securityProfiles": []}}
    b = {"manifest": {}, "universe": u, "mapping": {"tables": []}, "reports": []}
    if sdk:
        say("Adding the Semantic Layer SDK extract")
        merge_sdk(b, sdk)
        if dialect:
            u["connection"]["dialect"] = dialect
        if qualifier:
            u["connection"]["qualifier"] = qualifier
    reports, scanned = [], 0
    if include_reports:
        if documents is None:
            say("Listing Web Intelligence documents")
        docs = c.documents() if documents is None else documents
        rf = (report_filter or "").lower()
        ids = {str(universe["id"]), str(universe.get("cuid") or "")} - {""}
        for d in docs:
            if rf and rf not in str(d.get("name") or "").lower():
                continue
            if len(reports) >= max_reports:
                break
            scanned += 1
            say(f"Reading document {d.get('name')}")
            try:
                r = document(c, d, ids, u["businessLayer"]["items"], u["businessLayer"].get("parameters"))
            except BOError:
                continue
            if r:
                reports.append(r)
    b["reports"] = reports
    b["mapping"] = auto_mapping(u, target_schema, mapping_overrides)
    status = _status(u, len(reports), include_reports, (sdk or {}).get("format"), c.base)
    now = _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    df = u["dataFoundation"]
    b["manifest"] = {
        "bundle_version": "0.1", "source_system": {"type": "sap_bo", "version": "live (BO RESTful web services)"},
        "extracted_at": now, "extractor": "Ontology Studio live extraction (modules/sapbo/live.py)",
        "universe": u["id"], "reports": [r["id"] for r in reports],
        "extraction_methods": {
            "universe.businessLayer": "rest:/biprws/sl/v1/universes/{id}" + (" + sdk" if sdk else ""),
            "universe.dataFoundation": (f"sdk:{sdk['format']}" if sdk and (df.get("tables") or df.get("joins"))
                                        else "not exposed by REST"),
            "reports": "rest:/biprws/raylight/v1" if include_reports else "not requested"},
        "counts": {"tables": len(df.get("tables", [])), "joins": len(df.get("joins", [])),
                   "contexts": len(df.get("contexts", [])), "items": len(u["businessLayer"]["items"]),
                   "reports": len(reports), "documents_scanned": scanned},
        "document_import": status,
    }
    return bnd._check(b)
