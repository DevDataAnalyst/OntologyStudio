"""
Complete SAP BusinessObjects metadata: a layered scan of the whole BO repository, not only one universe.

BusinessObjects keeps its metadata in several places, and no single export holds all of it:

* the **CMS repository** (folders, universes, connections, documents, users, groups, schedules, instances),
* the **semantic layers** (``.unx`` from IDT, ``.unv`` from Designer/UDT),
* the **document internals** (Web Intelligence queries, SQL, variables, blocks; Crystal Reports tables, formulas),
* the **Audit database** (who opened or refreshed what, and when),
* **security** (rights granted to users and groups on folders, universes, connections and documents).

This module captures each layer from the best source available and says, layer by layer, what is still missing and
how to get it (``completeness``), so nobody mistakes a partial extract for a complete one.

    c = live.Client(url); c.logon(user, pwd)
    inv = scan(c)                          # CMS inventory, batched by SI_ID and resumable (``state``)
    deep(c, inv)                           # every universe + the Webi documents on it -> extract bundles
    add_supplements(inv, files)            # Audit CSV, security CSV, .unv / .unx / Crystal JSON from the tools
    inv = finish(inv)                      # normalized staging tables, lineage edges, completeness matrix

Large repositories: each object type is its own *partition*, read in batches with keyset paging
(``SELECT TOP n ... WHERE SI_ID > last ORDER BY SI_ID``), with retries, an optional pause between calls and a
checkpoint per partition, so a failed or capped scan resumes where it stopped. Instances (run history) are off by
default because they can outnumber everything else by orders of magnitude. Rows are keyed by BO's own ids
(``SI_ID``, ``SI_CUID``) so the staging tables stitch together downstream.
"""
from __future__ import annotations

import csv
import datetime as _dt
import io
import json
import re
import time
import zipfile
from collections import Counter, defaultdict
from typing import Callable

from . import live

# --------------------------------------------------------------------------- #
# partitions: one CMS query family per object type
# --------------------------------------------------------------------------- #
BASE = ["SI_ID", "SI_CUID", "SI_NAME", "SI_KIND", "SI_PARENTID", "SI_OWNER", "SI_DESCRIPTION", "SI_CREATION_TIME",
        "SI_UPDATE_TS"]
DOC_KINDS = ("Webi", "CrystalReport", "FullClient", "Excel", "Pdf", "Word", "Powerpoint", "Txt", "Rtf", "Agnostic",
             "Hyperlink", "Publication", "Analysis", "XL.XcelsiusEnterprise", "Flash", "Shortcut")
CONNECTION_KINDS = ("CCIS.DataConnection", "MetaData.DataConnection", "DataConnection", "CommonConnection")


def _in(kinds) -> str:
    return "SI_KIND IN (" + ", ".join(f"'{k}'" for k in kinds) + ")"


PARTITIONS = {
    "folders": {"table": "CI_INFOOBJECTS", "where": _in(("Folder", "FavoritesFolder")),
                "fields": BASE + ["SI_PATH"], "default": True, "label": "Folders"},
    "app_folders": {"table": "CI_APPOBJECTS", "where": "SI_KIND = 'Folder'",
                    "fields": BASE, "default": True, "label": "Universe and connection folders"},
    "universes": {"table": "CI_APPOBJECTS", "where": _in(("Universe", "DSL.MetaDataFile")),
                  "fields": BASE + ["SI_SHORTNAME", "SI_DATACONNECTION", "SI_WEBI", "SI_REVISIONNUM"],
                  "default": True, "label": "Universes (.unv and .unx)"},
    "connections": {"table": "CI_APPOBJECTS", "where": _in(CONNECTION_KINDS),
                    "fields": BASE + ["SI_CONNECTION_DATABASE", "SI_CONNECTION_NETWORKLAYER", "SI_UNIVERSE"],
                    "default": True, "label": "Connections"},
    "documents": {"table": "CI_INFOOBJECTS", "where": "SI_INSTANCE = 0 AND " + _in(DOC_KINDS),
                  "fields": BASE + ["SI_UNIVERSE", "SI_DSL_UNIVERSE", "SI_LAST_RUN_TIME", "SI_SIZE", "SI_CHILDREN",
                                    "SI_HAS_CHILDREN", "SI_FILES"],
                  "default": True, "label": "Documents (Web Intelligence, Crystal, other)"},
    "users": {"table": "CI_SYSTEMOBJECTS", "where": "SI_KIND = 'User'",
              "fields": BASE + ["SI_USERFULLNAME", "SI_EMAIL_ADDRESS", "SI_USERGROUPS", "SI_LASTLOGONTIME",
                                "SI_DISABLED", "SI_NAMEDUSER"],
              "default": True, "label": "Users"},
    "groups": {"table": "CI_SYSTEMOBJECTS", "where": "SI_KIND = 'UserGroup'",
               "fields": BASE + ["SI_USERGROUPS", "SI_PARENT_GROUPS", "SI_GROUP_MEMBERS", "SI_SUBGROUPS"],
               "default": True, "label": "User groups"},
    "schedules": {"table": "CI_INFOOBJECTS", "where": "SI_INSTANCE = 1 AND SI_RECURRING = 1",
                  "fields": BASE + ["SI_SCHEDULE_STATUS", "SI_NEXTRUNTIME", "SI_STARTTIME", "SI_ENDTIME",
                                    "SI_RECURRING", "SI_SUBMITTERID"],
                  "default": True, "label": "Recurring schedules"},
    "instances": {"table": "CI_INFOOBJECTS", "where": "SI_INSTANCE = 1 AND SI_RECURRING = 0",
                  "fields": BASE + ["SI_SCHEDULE_STATUS", "SI_STARTTIME", "SI_ENDTIME", "SI_SIZE", "SI_SUBMITTERID"],
                  "default": False, "label": "Instances (run history)"},
}
DEFAULT_PARTITIONS = [k for k, v in PARTITIONS.items() if v["default"]]
BATCH = 500
CAP = 200_000                 # per partition, per run; a capped partition resumes from its checkpoint
INSTANCE_CAP = 20_000


def query(partition: str, last_id: int = 0, batch: int = BATCH) -> str:
    p = PARTITIONS[partition]
    return (f"SELECT TOP {int(batch)} {', '.join(p['fields'])} FROM {p['table']} "
            f"WHERE {p['where']} AND SI_ID > {int(last_id)} ORDER BY SI_ID")


# --------------------------------------------------------------------------- #
# tolerant row helpers (CMS JSON and Atom XML answers)
# --------------------------------------------------------------------------- #
def _bag(v) -> list:
    """CMS property bag -> list. ``{"SI_TOTAL": 2, "1": 5524, "2": 5530}``, a list, a comma list or a scalar."""
    if v is None or v == "":
        return []
    if isinstance(v, dict):
        if "$" in v and len(v) <= 2:
            return _bag(v["$"])
        return [live._txt(x) for k, x in v.items() if k not in ("SI_TOTAL", "@type", "@name")
                and not isinstance(live._txt(x), (dict, list))]
    if isinstance(v, list):
        out = []
        for x in v:
            out += _bag(x)
        return out
    if isinstance(v, str) and re.fullmatch(r"\s*\d+(\s*,\s*\d+)+\s*", v):
        return [x.strip() for x in v.split(",")]
    return [live._txt(v)]


def _s(v) -> str:
    v = live._txt(v)
    if v is None:
        return ""
    if isinstance(v, (dict, list)):
        return json.dumps(v, default=str)
    return str(v)


def _int(v, default: int = 0) -> int:
    try:
        return int(str(live._txt(v)).strip())
    except (TypeError, ValueError):
        return default


def _now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# --------------------------------------------------------------------------- #
# scan
# --------------------------------------------------------------------------- #
def new_inventory(server: str = "") -> dict:
    return {"version": "0.1", "server": re.sub(r"//[^/@]*@", "//", server or ""), "started_at": _now(),
            "finished_at": None, "raw": {}, "state": {"partitions": {}}, "requested": [], "deep": {},
            "supplements": {"usage": [], "security": [], "universes": [], "crystal": [], "files": []},
            "errors": []}


def _retrying(fn, retries: int, sleep: Callable[[float], None], backoff: float):
    last = None
    for attempt in range(retries + 1):
        try:
            return fn()
        except live.BOError as e:
            msg = str(e)
            transient = re.search(r"HTTP (5\d\d|429|408)", msg) is not None
            if not transient or attempt == retries:
                raise
            last = e
        except Exception as e:  # noqa: BLE001  network errors from requests
            if attempt == retries:
                raise live.BOError(f"{type(e).__name__}: {e}") from e
            last = e
        sleep(backoff * (2 ** attempt))
    raise live.BOError(str(last))


def scan(c: "live.Client", partitions: list[str] | None = None, inv: dict | None = None, batch: int = BATCH,
         cap: int = CAP, instance_cap: int = INSTANCE_CAP, pause: float = 0.0, retries: int = 3,
         backoff: float = 2.0, sink: Callable[[str, list[dict], dict], None] | None = None,
         progress: Callable[[str], None] | None = None, sleep: Callable[[float], None] = time.sleep) -> dict:
    """CMS inventory, one partition at a time. Resumes from ``inv["state"]`` when given an earlier inventory.
    ``sink(partition, rows, state)`` is called after every batch (the CLI writes rows + checkpoint to disk)."""
    say = progress or (lambda _m: None)
    inv = inv or new_inventory(getattr(c, "base", ""))
    parts = [p for p in (partitions or DEFAULT_PARTITIONS) if p in PARTITIONS]
    inv["requested"] = list(dict.fromkeys(inv.get("requested", []) + parts))
    for p in parts:
        st = inv["state"]["partitions"].setdefault(p, {"last_id": 0, "rows": 0, "done": False, "error": None,
                                                       "capped": False})
        if st["done"]:
            continue
        st["error"], st["capped"] = None, False
        rows = inv["raw"].setdefault(p, [])
        limit = instance_cap if p == "instances" else cap
        got = 0
        say(f"Reading {PARTITIONS[p]['label'].lower()}")
        while True:
            if got >= limit:
                st["capped"] = True
                say(f"{PARTITIONS[p]['label']}: stopped at the cap of {limit:,} rows (resume to continue)")
                break
            want = min(batch, limit - got)
            q = query(p, st["last_id"], want)
            try:
                page = _retrying(lambda: c.cms_query(q), retries, sleep, backoff)
            except live.BOError as e:
                st["error"] = str(e)
                inv["errors"].append({"partition": p, "error": str(e)})
                say(f"{PARTITIONS[p]['label']}: {e}")
                break
            page = [r for r in page if isinstance(r, dict) and _int(live._g(r, "SI_ID"), -1) > st["last_id"]]
            if not page:
                st["done"] = True
                break
            page.sort(key=lambda r: _int(live._g(r, "SI_ID")))
            rows += page
            got += len(page)
            st["rows"] += len(page)
            st["last_id"] = _int(live._g(page[-1], "SI_ID"))
            if sink:
                sink(p, page, inv["state"])
            if len(page) < want:
                st["done"] = True
                break
            if pause:
                sleep(pause)
        if sink and st["done"]:
            sink(p, [], inv["state"])
    return inv


# --------------------------------------------------------------------------- #
# deep layer: every universe and the Webi documents built on it
# --------------------------------------------------------------------------- #
def deep(c: "live.Client", inv: dict, universes: list[str] | None = None, max_universes: int = 50,
         max_docs: int = 200, include_reports: bool = True, sdk_for: Callable[[dict], dict | None] | None = None,
         target_schema: str | None = None, progress: Callable[[str], None] | None = None) -> dict:
    """Run the one-universe live extraction (``live.extract``) for each universe in the inventory, reading only the
    Web Intelligence documents the CMS says use it. Results go to ``inv["deep"][universe SI_ID]``; failures are
    recorded, not raised, so one broken universe doesn't stop the rest."""
    say = progress or (lambda _m: None)
    tabs = tables(inv)
    unis = tabs["universes"]
    if universes:
        want = {str(u).lower() for u in universes}
        unis = [u for u in unis if {str(u["si_id"]).lower(), str(u["cuid"]).lower(), u["name"].lower(),
                                    live._display_name(u["name"]).lower()} & want]
    docs_by_uni = defaultdict(list)
    for d in tabs["documents"]:
        if d["kind"] == "Webi":
            for uid in d["universe_ids"]:
                docs_by_uni[str(uid)].append({"id": d["si_id"], "cuid": d["cuid"], "name": d["name"],
                                              "folder_id": d["folder_path"] or d["folder_id"]})
    inv.setdefault("deep_skipped", [])
    for n, u in enumerate(unis):
        if n >= max_universes:
            inv["deep_skipped"] += [x["name"] for x in unis[n:]]
            say(f"Stopped after {max_universes} universes")
            break
        docs = docs_by_uni.get(str(u["si_id"]), [])
        say(f"Universe {u['name']}: Business Layer + {min(len(docs), max_docs)} document(s)")
        row = {"id": u["si_id"], "cuid": u["cuid"], "name": u["name"], "type": u["type"],
               "folder_id": u["folder_id"]}
        try:
            sdk = sdk_for(u) if sdk_for else None
            b = live.extract(c, row, include_reports=include_reports and bool(docs), max_reports=max_docs,
                             sdk=sdk, target_schema=target_schema, documents=docs)
            inv["deep"][str(u["si_id"])] = {"name": u["name"], "type": u["type"], "bundle": b, "error": None,
                                            "documents_listed": len(docs)}
        except Exception as e:  # noqa: BLE001
            inv["deep"][str(u["si_id"])] = {"name": u["name"], "type": u["type"], "bundle": None, "error": str(e),
                                            "documents_listed": len(docs)}
            say(f"Universe {u['name']} failed: {e}")
    return inv


# --------------------------------------------------------------------------- #
# supplements: what REST and the CMS can't give
# --------------------------------------------------------------------------- #
AUDIT_SQL = """-- SAP BO BI 4.x Audit database (ADS_* tables): activity per object since {since}.
-- Run it on the Audit DB (or a Lakehouse Federation catalog over it), save the result as CSV and add it to the
-- repository scan. Table prefix: {prefix!r}. Written for SQL Server; on Oracle use TO_DATE('{since}', 'YYYY-MM-DD').
-- Column names follow the BI 4.x audit schema; check them on your release (older XI 3.x uses AUDIT_EVENT).
SELECT e.Object_ID                 AS object_cuid,
       MAX(e.Object_Name)          AS object_name,
       MAX(ot.Object_Type_Name)    AS object_type,
       MAX(e.Object_Folder_Path)   AS folder_path,
       et.Event_Type_Name          AS event_type,
       COUNT(*)                    AS events,
       COUNT(DISTINCT e.User_Name) AS users,
       MAX(e.Start_Time)           AS last_event
FROM {prefix}ADS_EVENT e
LEFT JOIN {prefix}ADS_EVENT_TYPE_STR et ON et.Event_Type_ID = e.Event_Type_ID AND et.Language = 'EN'
LEFT JOIN {prefix}ADS_OBJECT_TYPE_STR ot ON ot.Object_Type_ID = e.Object_Type_ID AND ot.Language = 'EN'
WHERE e.Start_Time >= CAST('{since}' AS DATE)
GROUP BY e.Object_ID, et.Event_Type_Name
"""


def audit_sql(days: int = 90, prefix: str = "", today: _dt.date | None = None) -> str:
    since = ((today or _dt.date.today()) - _dt.timedelta(days=int(days))).isoformat()
    prefix = prefix.strip()
    if prefix and not prefix.endswith("."):
        prefix += "."
    return AUDIT_SQL.format(since=since, prefix=prefix)


def _key(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


ALIASES = {
    "object_cuid": ("objectcuid", "objectid", "cuid", "sicuid"), "object_name": ("objectname", "name", "siname"),
    "object_type": ("objecttype", "objecttypename", "type", "kind"), "folder_path": ("folderpath", "objectfolderpath"),
    "event_type": ("eventtype", "eventtypename", "event"), "events": ("events", "eventcount", "count", "n"),
    "users": ("users", "distinctusers", "usercount"), "last_event": ("lastevent", "laststarttime", "lastused"),
    "object_id": ("objectsiid", "siid", "objectid"), "object_kind": ("objectkind", "kind"),
    "principal_id": ("principalid", "principalsiid"), "principal_name": ("principalname", "principal", "user",
                                                                          "group"),
    "principal_kind": ("principalkind", "principaltype"), "right": ("right", "rightname", "rightdescription"),
    "right_id": ("rightid",), "granted": ("granted", "isgranted", "allowed"), "role": ("role", "accesslevel",
                                                                                     "roles"),
    "inherited": ("inherited", "isinherited", "inheritfolders"), "scope": ("scope", "applyto", "rightscope"),
}


def _rows_csv(text: str) -> list[dict]:
    text = text.lstrip("\ufeff")
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    return [dict(r) for r in csv.DictReader(io.StringIO(text), dialect=dialect)]


def _pick(row: dict, name: str):
    keys = {_key(k): v for k, v in row.items() if k is not None}
    for a in (_key(name),) + ALIASES.get(name, ()):
        if a in keys and keys[a] not in (None, ""):
            return keys[a]
    return None


def read_usage(rows_or_text) -> list[dict]:
    """Audit query result (CSV text or rows) -> one usage row per object: events, views, refreshes, users."""
    rows = _rows_csv(rows_or_text) if isinstance(rows_or_text, str) else list(rows_or_text)
    agg: dict[str, dict] = {}
    for r in rows:
        cuid, name = _pick(r, "object_cuid"), _pick(r, "object_name")
        key = str(cuid or name or "").strip()
        if not key:
            continue
        a = agg.setdefault(key, {"cuid": str(cuid or ""), "name": str(name or ""), "type": "", "folder_path": "",
                                 "events": 0, "views": 0, "refreshes": 0, "users": 0, "last_event": "",
                                 "by_event": {}})
        a["type"] = a["type"] or str(_pick(r, "object_type") or "")
        a["folder_path"] = a["folder_path"] or str(_pick(r, "folder_path") or "")
        a["name"] = a["name"] or str(name or "")
        n = _int(_pick(r, "events"), 1)
        ev = str(_pick(r, "event_type") or "event")
        a["events"] += n
        a["by_event"][ev] = a["by_event"].get(ev, 0) + n
        if "view" in ev.lower() or "read" in ev.lower():
            a["views"] += n
        if any(w in ev.lower() for w in ("refresh", "run", "schedule")):
            a["refreshes"] += n
        a["users"] = max(a["users"], _int(_pick(r, "users")))
        le = str(_pick(r, "last_event") or "")
        a["last_event"] = max(a["last_event"], le)
    return sorted(agg.values(), key=lambda x: -x["events"])


def read_security(rows_or_text) -> list[dict]:
    """Security rights (CSV from tools/sapbo-sl-extractor ``--security``, or any export with the same columns)."""
    rows = _rows_csv(rows_or_text) if isinstance(rows_or_text, str) else list(rows_or_text)
    out = []
    for r in rows:
        oid, pname = _pick(r, "object_id"), _pick(r, "principal_name")
        if not (oid or _pick(r, "object_cuid")) or not (pname or _pick(r, "principal_id")):
            continue
        g = str(_pick(r, "granted") or "").strip().lower()
        out.append({"object_id": str(oid or ""), "object_cuid": str(_pick(r, "object_cuid") or ""),
                    "object_name": str(_pick(r, "object_name") or ""),
                    "object_kind": str(_pick(r, "object_kind") or ""),
                    "principal_id": str(_pick(r, "principal_id") or ""), "principal_name": str(pname or ""),
                    "principal_kind": str(_pick(r, "principal_kind") or ""),
                    "role": str(_pick(r, "role") or ""), "right": str(_pick(r, "right") or ""),
                    "right_id": str(_pick(r, "right_id") or ""),
                    "granted": {"true": True, "1": True, "yes": True, "granted": True, "false": False, "0": False,
                                "no": False, "denied": False}.get(g),
                    "inherited": str(_pick(r, "inherited") or ""), "scope": str(_pick(r, "scope") or "")})
    return out


def read_crystal(doc) -> list[dict]:
    """Crystal Reports definitions (``crystal.json`` from tools/sapbo-sl-extractor ``--crystal``)."""
    if isinstance(doc, (str, bytes)):
        doc = json.loads(doc)
    reps = doc.get("reports") if isinstance(doc, dict) else doc
    out = []
    for r in reps or []:
        if not isinstance(r, dict):
            continue
        out.append({"id": str(r.get("id") or r.get("si_id") or ""), "cuid": str(r.get("cuid") or ""),
                    "name": str(r.get("name") or ""), "path": str(r.get("path") or ""),
                    "tables": [t for t in r.get("tables") or [] if isinstance(t, dict)],
                    "links": r.get("links") or [], "formulas": r.get("formulas") or [],
                    "parameters": r.get("parameters") or [], "commands": r.get("commands") or [],
                    "selection": r.get("selection") or r.get("recordSelection") or "",
                    "groups": r.get("groups") or [], "subreports": r.get("subreports") or [],
                    "notes": r.get("notes") or []})
    return out


def detect(name: str, data: bytes) -> str:
    """What a supplement file holds: usage | security | universe | crystal | zip | unknown."""
    low = name.lower()
    if low.endswith(".zip"):
        return "zip"
    text = data.decode("utf-8-sig", errors="replace")
    if low.endswith(".json") or text.lstrip().startswith(("{", "[")):
        try:
            j = json.loads(text)
        except ValueError:
            return "unknown"
        if isinstance(j, dict) and ("dataFoundation" in j or "businessLayer" in j or "folders" in j):
            return "universe"
        if isinstance(j, dict) and isinstance(j.get("reports"), list) and any(
                isinstance(r, dict) and ("formulas" in r or "tables" in r) for r in j["reports"]):
            return "crystal"
        return "unknown"
    head = _key(text.splitlines()[0] if text else "")
    if "principal" in head:
        return "security"
    if "event" in head or "objectname" in head:
        return "usage"
    return "unknown"


def add_supplements(inv: dict, files: list[tuple[str, bytes]]) -> list[dict]:
    """Add files from the tools / Audit DB. Returns one note per file: {file, kind, rows, error}."""
    notes = []
    sup = inv["supplements"]
    for name, data in files:
        kind = detect(name, data)
        note = {"file": name, "kind": kind, "rows": 0, "error": None}
        try:
            if kind == "zip":
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    inner = [(n, z.read(n)) for n in z.namelist() if not n.endswith("/")]
                notes += add_supplements(inv, inner)
                continue
            text = data.decode("utf-8-sig", errors="replace")
            if kind == "usage":
                rows = read_usage(text)
                sup["usage"] = _merge_usage(sup["usage"], rows)
            elif kind == "security":
                rows = read_security(text)
                sup["security"] += rows
            elif kind == "universe":
                sdk = live.read_sdk(text)
                rows = [1]
                sup["universes"].append({"file": name, "sdk": sdk,
                                         "name": _sdk_name(name, sdk)})
            elif kind == "crystal":
                rows = read_crystal(text)
                sup["crystal"] += rows
            else:
                rows = []
                note["error"] = "not recognised (expected an Audit CSV, security CSV, universe.json or crystal.json)"
            note["rows"] = len(rows)
        except Exception as e:  # noqa: BLE001
            note["error"] = str(e)
        sup["files"].append({k: v for k, v in note.items()})
        notes.append(note)
    return notes


def _merge_usage(old: list[dict], new: list[dict]) -> list[dict]:
    by = {(u["cuid"] or u["name"]): u for u in old}
    for u in new:
        by[u["cuid"] or u["name"]] = u
    return sorted(by.values(), key=lambda x: -x["events"])


def _sdk_name(file: str, sdk: dict) -> str:
    u = sdk.get("universe") or {}
    nm = u.get("name") or ""
    if not nm:
        parts = re.split(r"[\\/]", file)
        nm = parts[-2] if len(parts) > 1 else re.sub(r"\.json$", "", parts[-1], flags=re.I)
    return live._display_name(nm)


def usage_from_sql(run_sql: Callable[[str], object], days: int = 90, prefix: str = "") -> list[dict]:
    """Run the audit query through ``run_sql`` (e.g. a SQL warehouse over a Lakehouse Federation catalog of the
    Audit DB) and read the result. ``run_sql`` returns a DataFrame or a list of dicts."""
    res = run_sql(audit_sql(days, prefix))
    rows = res.to_dict("records") if hasattr(res, "to_dict") else list(res)
    return read_usage(rows)


# --------------------------------------------------------------------------- #
# normalized staging tables
# --------------------------------------------------------------------------- #
def _folder_paths(raw_folders: list[dict]) -> dict[str, str]:
    node = {str(live._g(f, "SI_ID")): (str(live._g(f, "SI_NAME") or ""), str(live._g(f, "SI_PARENTID") or ""))
            for f in raw_folders}
    memo: dict[str, str] = {}

    def path(fid: str, depth=0) -> str:
        if fid in memo:
            return memo[fid]
        if fid not in node or depth > 64:
            return ""
        name, parent = node[fid]
        up = path(parent, depth + 1) if parent != fid else ""
        p = f"{up}/{name}" if up else name
        memo[fid] = p
        return p
    return {fid: path(fid) for fid in node}


def _base(r: dict, paths: dict) -> dict:
    pid = _s(live._g(r, "SI_PARENTID"))
    return {"si_id": _s(live._g(r, "SI_ID")), "cuid": _s(live._g(r, "SI_CUID")), "name": _s(live._g(r, "SI_NAME")),
            "kind": _s(live._g(r, "SI_KIND")), "folder_id": pid, "folder_path": paths.get(pid, ""),
            "owner": _s(live._g(r, "SI_OWNER")), "description": _s(live._g(r, "SI_DESCRIPTION")),
            "created": _s(live._g(r, "SI_CREATION_TIME")), "updated": _s(live._g(r, "SI_UPDATE_TS"))}


def tables(inv: dict) -> dict[str, list[dict]]:
    """Normalized rows per object type, keyed by SI_ID / CUID (cached on the inventory until it changes)."""
    raw = inv.get("raw", {})
    sup = inv.get("supplements", {})
    sig = (tuple((k, len(v)) for k, v in sorted(raw.items())),
           tuple((k, len(v)) for k, v in sorted(sup.items())),
           tuple((k, bool(d.get("bundle"))) for k, d in sorted((inv.get("deep") or {}).items())))
    cache = inv.get("_tables")
    if cache and cache[0] == sig:
        return cache[1]
    paths = _folder_paths(raw.get("folders", []) + raw.get("app_folders", []))
    t: dict[str, list[dict]] = {}
    t["folders"] = [{**_base(r, paths), "path": paths.get(_s(live._g(r, "SI_ID")), ""),
                     "area": "documents" if n < len(raw.get("folders", [])) else "universes & connections"}
                    for n, r in enumerate(raw.get("folders", []) + raw.get("app_folders", []))]
    t["universes"] = [{**_base(r, paths), "type": "unv" if _s(live._g(r, "SI_KIND")) == "Universe" else "unx",
                       "connection_ids": [str(x) for x in _bag(r.get("SI_DATACONNECTION"))],
                       "revision": _s(live._g(r, "SI_REVISIONNUM"))} for r in raw.get("universes", [])]
    t["connections"] = [{**_base(r, paths), "database": _s(live._g(r, "SI_CONNECTION_DATABASE")),
                         "network_layer": _s(live._g(r, "SI_CONNECTION_NETWORKLAYER"))}
                        for r in raw.get("connections", [])]
    t["documents"] = [{**_base(r, paths),
                       "universe_ids": list(dict.fromkeys(str(x) for x in _bag(r.get("SI_UNIVERSE"))
                                                          + _bag(r.get("SI_DSL_UNIVERSE")))),
                       "last_run": _s(live._g(r, "SI_LAST_RUN_TIME")), "size": _s(live._g(r, "SI_SIZE")),
                       "instances": _int(live._g(r, "SI_CHILDREN"))} for r in raw.get("documents", [])]
    t["users"] = [{**_base(r, paths), "full_name": _s(live._g(r, "SI_USERFULLNAME")),
                   "email": _s(live._g(r, "SI_EMAIL_ADDRESS")), "last_logon": _s(live._g(r, "SI_LASTLOGONTIME")),
                   "disabled": _s(live._g(r, "SI_DISABLED")),
                   "group_ids": [str(x) for x in _bag(r.get("SI_USERGROUPS"))]} for r in raw.get("users", [])]
    t["groups"] = [{**_base(r, paths),
                    "parent_group_ids": [str(x) for x in _bag(r.get("SI_PARENT_GROUPS")) + _bag(r.get(
                        "SI_USERGROUPS"))],
                    "member_ids": [str(x) for x in _bag(r.get("SI_GROUP_MEMBERS"))],
                    "subgroup_ids": [str(x) for x in _bag(r.get("SI_SUBGROUPS"))]} for r in raw.get("groups", [])]
    for p in ("schedules", "instances"):
        t[p] = [{**_base(r, paths), "document_id": _s(live._g(r, "SI_PARENTID")),
                 "status": _s(live._g(r, "SI_SCHEDULE_STATUS")), "next_run": _s(live._g(r, "SI_NEXTRUNTIME")),
                 "start": _s(live._g(r, "SI_STARTTIME")), "end": _s(live._g(r, "SI_ENDTIME")),
                 "submitter_id": _s(live._g(r, "SI_SUBMITTERID"))} for r in raw.get(p, [])]
    t["usage"] = list(sup.get("usage", []))
    t["security"] = list(sup.get("security", []))
    t["crystal_tables"], t["crystal_formulas"], t["crystal_parameters"] = [], [], []
    for r in sup.get("crystal", []):
        for tb in r["tables"]:
            t["crystal_tables"].append({"report_id": r["id"], "report_cuid": r["cuid"], "report": r["name"],
                                        "table": tb.get("name") or "", "alias": tb.get("alias") or "",
                                        "qualifier": tb.get("qualifier") or "",
                                        "connection": tb.get("connection") or "",
                                        "fields": len(tb.get("fields") or [])})
        for f in r["formulas"]:
            f = f if isinstance(f, dict) else {"name": str(f)}
            t["crystal_formulas"].append({"report_id": r["id"], "report": r["name"], "name": f.get("name") or "",
                                          "kind": f.get("kind") or "formula", "text": f.get("text") or ""})
        for p in r["parameters"]:
            p = p if isinstance(p, dict) else {"name": str(p)}
            t["crystal_parameters"].append({"report_id": r["id"], "report": r["name"], "name": p.get("name") or "",
                                            "type": p.get("type") or "", "prompt": p.get("prompt") or ""})
    _attach_usage(t)
    t["edges"] = _edges(inv, t)
    inv["_tables"] = (sig, t)
    return t


def _attach_usage(t: dict) -> None:
    by = {}
    for u in t["usage"]:
        if u["cuid"]:
            by[u["cuid"]] = u
        if u["name"]:
            by.setdefault(("name", u["name"].lower()), u)
    for kind in ("documents", "universes"):
        for r in t[kind]:
            u = by.get(r["cuid"]) or by.get(("name", r["name"].lower()))
            r["usage_events"] = u["events"] if u else None
            r["usage_users"] = u["users"] if u else None
            r["usage_last"] = u["last_event"] if u else ""


def _edges(inv: dict, t: dict) -> list[dict]:
    E = []

    def e(st, sid, rel, dt, did, name=""):
        if sid and did:
            E.append({"src_type": st, "src_id": str(sid), "rel": rel, "dst_type": dt, "dst_id": str(did),
                      "dst_name": name})
    folders = {f["si_id"] for f in t["folders"]}
    for kind in ("folders", "universes", "connections", "documents"):
        for r in t[kind]:
            if r["folder_id"] in folders and r["folder_id"] != r["si_id"]:
                e(kind[:-1], r["si_id"], "IN_FOLDER", "folder", r["folder_id"], r["folder_path"])
    for d in t["documents"]:
        for u in d["universe_ids"]:
            e("document", d["si_id"], "USES_UNIVERSE", "universe", u)
    for u in t["universes"]:
        for cn in u["connection_ids"]:
            e("universe", u["si_id"], "USES_CONNECTION", "connection", cn)
    for us in t["users"]:
        for g in us["group_ids"]:
            e("user", us["si_id"], "MEMBER_OF", "group", g)
    for g in t["groups"]:
        for p in g["parent_group_ids"]:
            if p != g["si_id"]:
                e("group", g["si_id"], "MEMBER_OF", "group", p)
        for m in g["member_ids"]:
            e("user", m, "MEMBER_OF", "group", g["si_id"])
    for p in ("schedules", "instances"):
        for s in t[p]:
            e(p[:-1], s["si_id"], "OF_DOCUMENT", "document", s["document_id"])
    for uid, d in (inv.get("deep") or {}).items():
        b = d.get("bundle")
        if not b:
            continue
        for tb in (b["universe"].get("dataFoundation") or {}).get("tables", []):
            e("universe", uid, "READS_TABLE", "table", tb.get("aliasOf") or tb.get("name"), tb.get("name"))
    for tb in t["crystal_tables"]:
        e("document", tb["report_id"] or tb["report_cuid"], "READS_TABLE", "table",
          ".".join(x for x in (tb["qualifier"], tb["table"]) if x), tb["alias"])
    seen, out = set(), []
    for x in E:
        k = (x["src_type"], x["src_id"], x["rel"], x["dst_type"], x["dst_id"])
        if k not in seen:
            seen.add(k)
            out.append(x)
    return out


# --------------------------------------------------------------------------- #
# completeness: layer by layer, what was captured and what is missing
# --------------------------------------------------------------------------- #
STATUS_ICON = {"captured": "✅", "partial": "🟡", "missing": "⛔", "skipped": "⏭️", "not_applicable": "➖"}


def bundles(inv: dict) -> list[dict]:
    """Every universe extract the scan holds: deep REST extracts (with any SDK merge) and .unv/.unx files added as
    supplements that no deep extract covered. Each: {name, type, bundle, source}."""
    out, names = [], set()
    for d in (inv.get("deep") or {}).values():
        if d.get("bundle"):
            out.append({"name": d["bundle"]["universe"]["name"], "type": d["type"], "bundle": d["bundle"],
                        "source": "live REST" + (" + SDK" if "sdk" in d["bundle"]["manifest"][
                            "extraction_methods"]["universe.dataFoundation"] else "")})
            names.add(live._display_name(d["name"]).lower())
    for s in (inv.get("supplements") or {}).get("universes", []):
        if s["name"].lower() in names:
            continue
        b = _bundle_from_sdk(s["sdk"], s["name"])
        out.append({"name": s["name"], "type": b["universe"].get("type") or "unx", "bundle": b,
                    "source": f"file {s['file']}"})
        names.add(s["name"].lower())
    return out


def _bundle_from_sdk(sdk: dict, name: str) -> dict:
    from . import bundle as bnd
    su = sdk["universe"]
    u = {"id": str(su.get("id") or name), "cuid": su.get("cuid"), "name": name, "type": su.get("type") or "unx",
         "description": su.get("description") or "", "connection": su.get("connection") or {},
         "dataFoundation": su.get("dataFoundation") or {"tables": [], "joins": [], "contexts": []},
         "businessLayer": {"items": [], "parameters": [], "hierarchies": [], "securityProfiles": []}}
    b = {"manifest": {}, "universe": u, "mapping": {"tables": []}, "reports": []}
    live.merge_sdk(b, sdk)
    b["mapping"] = live.auto_mapping(u)
    df = u["dataFoundation"]
    has_df = bool(df.get("tables") or df.get("joins"))
    b["manifest"] = {"bundle_version": "0.1", "source_system": {"type": "sap_bo", "version": "SDK extract file"},
                     "extracted_at": _now(), "extractor": "Ontology Studio repository scan (supplement file)",
                     "universe": u["id"], "reports": [],
                     "extraction_methods": {"universe.businessLayer": f"sdk:{sdk['format']}",
                                            "universe.dataFoundation": f"sdk:{sdk['format']}" if has_df
                                            else "not in file", "reports": "not requested"},
                     "counts": {"tables": len(df.get("tables", [])), "joins": len(df.get("joins", [])),
                                "contexts": len(df.get("contexts", [])),
                                "items": len(u["businessLayer"]["items"]), "reports": 0, "documents_scanned": 0},
                     "document_import": {"tool": "SDK extract", "source": "file", "server": "",
                                         "layers_found": ["Business Layer"] + (["Data Foundation"] if has_df else []),
                                         "layers_missing": [] if has_df else ["Data Foundation"],
                                         "complete": has_df, "files": [], "warnings": []}}
    return bnd._check(b)


def completeness(inv: dict) -> list[dict]:
    t = tables(inv)
    st = (inv.get("state") or {}).get("partitions", {})
    requested = set(inv.get("requested") or [])
    rows: list[dict] = []

    def add(area, layer, status, count, source, how=""):
        rows.append({"area": area, "layer": layer, "status": status, "icon": STATUS_ICON[status],
                     "count": count, "source": source, "how_to_complete": how if status != "captured" else ""})

    def part(p, area, how_missing=""):
        s = st.get(p)
        n = len((inv.get("raw") or {}).get(p, []))
        if p not in requested or not s:
            add(area, PARTITIONS[p]["label"], "skipped", n, "CMS query",
                how_missing or f"Include the '{p}' partition in the scan.")
        elif s.get("error"):
            add(area, PARTITIONS[p]["label"], "partial" if n else "missing", n, "CMS query",
                f"The CMS query failed ({s['error'][:160]}). Check the user's rights on {PARTITIONS[p]['table']} "
                "and resume the scan.")
        elif s.get("capped") or not s.get("done"):
            add(area, PARTITIONS[p]["label"], "partial", n, "CMS query",
                f"Stopped at the row cap after SI_ID {s.get('last_id')}. Resume the scan to read the rest.")
        else:
            add(area, PARTITIONS[p]["label"], "captured", n, f"CMS query on {PARTITIONS[p]['table']}")

    part("folders", "Repository (CMS)")
    part("app_folders", "Repository (CMS)")
    part("universes", "Repository (CMS)")
    part("connections", "Repository (CMS)")
    part("documents", "Repository (CMS)")
    part("users", "Security")
    part("groups", "Security")
    sec = t["security"]
    add("Security", "Rights on folders, universes, connections and documents (ACLs)",
        "captured" if sec else "missing", len(sec), "tools/sapbo-sl-extractor --security" if sec else "",
        "The REST API and CMS queries don't return access rights. Run `extract.bat --security` (BI Platform Java "
        "SDK) and add security.csv to the scan.")
    part("schedules", "Scheduling")
    part("instances", "Scheduling", "Off by default because instances can run to millions of rows: include "
                                    "'instances' (with a cap) only when you need run history.")
    use = t["usage"]
    docs = t["documents"]
    if use:
        matched = sum(1 for d in docs if d.get("usage_events") is not None)
        add("Usage", "Usage from the Audit database (views, refreshes, users)", "captured", len(use),
            "Audit DB query", "")
        if docs and matched < len(docs):
            rows[-1]["note"] = f"{matched} of {len(docs)} documents had activity in the audit window."
    else:
        proxy = sum(1 for d in docs if d["last_run"] or d["instances"])
        add("Usage", "Usage from the Audit database (views, refreshes, users)", "partial" if proxy else "missing",
            proxy, "CMS last-run time and instance counts only" if proxy else "",
            "Run the audit query (`python -m modules.sapbo repo --audit-sql`) on the Audit DB, or through a "
            "Lakehouse Federation catalog, and add the CSV.")

    unis = t["universes"]
    bl = bundles(inv)
    by_name = {live._display_name(b["name"]).lower(): b for b in bl}

    def has_df(b):
        df = b["bundle"]["universe"].get("dataFoundation") or {}
        return bool(df.get("tables") or df.get("joins"))
    for typ, label in (("unx", ".unx universes (IDT)"), ("unv", ".unv universes (Designer / UDT)")):
        us = [u for u in unis if u["type"] == typ]
        if not us:
            extra = [b for b in bl if b["type"] == typ]
            if not extra:
                add("Semantic layer", f"{label}: Business Layer", "not_applicable", 0, "", "")
                continue
            us = [{"name": b["name"]} for b in extra]
        got = [by_name.get(live._display_name(u["name"]).lower()) for u in us]
        n_bl = sum(1 for b in got if b and b["bundle"]["universe"]["businessLayer"]["items"])
        n_df = sum(1 for b in got if b and has_df(b))
        status = "captured" if n_bl == len(us) else "partial" if n_bl else "missing"
        add("Semantic layer", f"{label}: Business Layer (classes/folders, objects, filters, prompts)", status,
            f"{n_bl}/{len(us)}", "SL REST outline" + (" + SDK" if any(b and "SDK" in b["source"] for b in got) else ""),
            "Run the deep extraction for every universe" + (
                "; for .unv also run tools/sapbo-sl-extractor/unv_extract.ps1 (Designer SDK) where the REST "
                "service can't read them" if typ == "unv" else "") + ".")
        how = ("Run tools/sapbo-sl-extractor (Semantic Layer Java SDK) and add each universe.json."
               if typ == "unx" else
               "Run tools/sapbo-sl-extractor/unv_extract.ps1 (Designer COM SDK, Windows) and add each "
               "universe.json, or print the universe from Designer and use the Universe documents import.")
        add("Semantic layer", f"{label}: Data Foundation (tables, joins, cardinality, contexts)",
            "captured" if n_df == len(us) else "partial" if n_df else "missing", f"{n_df}/{len(us)}",
            "SDK extract" if n_df else "", how)
    items = [i for b in bl for i in b["bundle"]["universe"]["businessLayer"]["items"]]
    with_sql = [i for i in items if (i.get("where") if i["type"] == "Filter" else i.get("select"))]
    if items:
        add("Semantic layer", "Object SQL (select / where)",
            "captured" if len(with_sql) == len(items) else "partial" if with_sql else "missing",
            f"{len(with_sql)}/{len(items)}", "REST or SDK",
            "REST often leaves object SQL out: add the SDK extract (universe.json) for those universes.")
    else:
        add("Semantic layer", "Object SQL (select / where)", "missing", 0, "", "Run the deep extraction.")

    webi = [d for d in docs if d["kind"] == "Webi"]
    read_ids = {str(r["id"]).lstrip("D") for b in bl for r in b["bundle"]["reports"]}
    n_read = sum(1 for d in webi if d["si_id"] in read_ids)
    if webi:
        add("Documents", "Web Intelligence internals (data providers, SQL, variables, blocks)",
            "captured" if n_read == len(webi) else "partial" if n_read else "missing", f"{n_read}/{len(webi)}",
            "Raylight REST", "Run the deep extraction (raise the per-universe document cap). Documents on "
                             "universes outside the deep run, or on other sources (BEx, Excel, free-hand SQL), "
                             "are read only when their universe is.")
    else:
        add("Documents", "Web Intelligence internals (data providers, SQL, variables, blocks)",
            "not_applicable" if st.get("documents", {}).get("done") else "missing", 0, "",
            "Scan the documents partition first.")
    crys = [d for d in docs if d["kind"] == "CrystalReport"]
    sup_c = inv.get("supplements", {}).get("crystal", [])
    got_c = {r["cuid"] for r in sup_c} | {r["id"] for r in sup_c} | {r["name"].lower() for r in sup_c}
    n_c = sum(1 for d in crys if {d["cuid"], d["si_id"], d["name"].lower()} & got_c)
    if crys or sup_c:
        tot = len(crys) or len(sup_c)
        n_c = n_c if crys else len(sup_c)
        add("Documents", "Crystal Reports internals (tables, links, formulas, parameters, SQL commands)",
            "captured" if n_c == tot else "partial" if n_c else "missing", f"{n_c}/{tot}",
            "tools/sapbo-sl-extractor --crystal" if n_c else "",
            "REST doesn't expose Crystal report definitions: run `extract.bat --crystal` (Crystal Reports Java "
            "SDK) and add crystal.json.")
    else:
        add("Documents", "Crystal Reports internals", "not_applicable", 0, "", "")
    other = Counter(d["kind"] for d in docs if d["kind"] not in ("Webi", "CrystalReport"))
    if other:
        add("Documents", "Other documents (" + ", ".join(f"{k} {v}" for k, v in other.most_common(6)) + ")",
            "partial", sum(other.values()), "CMS inventory only",
            "Only inventory metadata (name, folder, owner, dates) is captured for these kinds.")

    edges = t["edges"]
    du = sum(1 for x in edges if x["rel"] == "USES_UNIVERSE")
    uc = sum(1 for x in edges if x["rel"] == "USES_CONNECTION")
    ut = len({x["src_id"] for x in edges if x["rel"] == "READS_TABLE" and x["src_type"] == "universe"})
    add("Lineage", "Document → universe", "captured" if du else ("missing" if webi else "not_applicable"), du,
        "CMS relations (SI_UNIVERSE / SI_DSL_UNIVERSE)", "Scan documents and universes.")
    add("Lineage", "Universe → connection", "captured" if uc else ("missing" if unis else "not_applicable"), uc,
        "CMS relations (SI_DATACONNECTION)", "Scan universes and connections; some releases only expose this "
                                             "through the SDK extract's connection block.")
    add("Lineage", "Universe → database tables", "captured" if unis and ut >= len(unis) else
        "partial" if ut else ("missing" if unis else "not_applicable"), f"{ut}/{len(unis)}" if unis else ut,
        "Data Foundation from the SDK extract", "Add the SDK extract (or universe PDFs) for each universe.")
    return rows


def summary(inv: dict) -> dict:
    rows = completeness(inv)
    c = Counter(r["status"] for r in rows)
    relevant = [r for r in rows if r["status"] != "not_applicable"]
    score = round(100 * sum(1 if r["status"] == "captured" else 0.5 if r["status"] == "partial" else 0
                            for r in relevant) / len(relevant)) if relevant else 0
    t = tables(inv)
    return {"score": score, "complete": all(r["status"] in ("captured", "not_applicable") for r in rows),
            "counts": {k: len(v) for k, v in t.items() if k != "edges"} | {"edges": len(t["edges"])},
            "status": dict(c), "missing": [r["layer"] for r in rows if r["status"] in ("missing", "partial",
                                                                                         "skipped")]}


def finish(inv: dict) -> dict:
    inv["finished_at"] = _now()
    inv["summary"] = summary(inv)
    return inv


def attach_usage_to_bundles(inv: dict) -> None:
    """Put the Audit usage on each deep bundle's reports (``usage.refreshes_90d`` / ``users_90d``) so 🔎 Analyze
    Metadata and the pipeline's top-report pick use real activity."""
    t = tables(inv)
    by = {u["cuid"]: u for u in t["usage"] if u["cuid"]}
    by_name = {u["name"].lower(): u for u in t["usage"] if u["name"]}
    for b in bundles(inv):
        for r in b["bundle"]["reports"]:
            u = by.get(r.get("cuid") or "") or by_name.get(str(r.get("name") or "").lower())
            if u:
                r["usage"] = {"refreshes_90d": u["refreshes"] or u["events"], "users_90d": u["users"],
                              "views": u["views"], "last_event": u["last_event"]}


# --------------------------------------------------------------------------- #
# exports: staging tables (CSV / JSON lines / Parquet), Unity Catalog DDL, report
# --------------------------------------------------------------------------- #
def _flat(r: dict) -> dict:
    return {k: (json.dumps(v, default=str) if isinstance(v, (list, dict)) else v) for k, v in r.items()}


def to_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    cols = list(dict.fromkeys(k for r in rows for k in r))
    w = csv.DictWriter(buf, fieldnames=cols or ["empty"])
    w.writeheader()
    for r in rows:
        w.writerow(_flat(r))
    return buf.getvalue()


def staging_zip(inv: dict, parquet: bool = True) -> bytes:
    """Every staging table as CSV (and Parquet when pyarrow is installed), plus completeness, the inventory JSON,
    the Unity Catalog load script and the report."""
    t = tables(inv)
    buf = io.BytesIO()
    pq = None
    if parquet:
        try:
            import pyarrow as pa
            import pyarrow.parquet as pq_
            pq = (pa, pq_)
        except Exception:  # noqa: BLE001
            pq = None
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, rows in t.items():
            z.writestr(f"staging/bo_{name}.csv", to_csv(rows))
            if pq and rows:
                pa, pq_ = pq
                tb = pa.Table.from_pylist([{k: (None if v is None else str(v)) for k, v in _flat(r).items()}
                                           for r in rows])
                out = io.BytesIO()
                pq_.write_table(tb, out)
                z.writestr(f"staging/bo_{name}.parquet", out.getvalue())
        z.writestr("completeness.csv", to_csv(completeness(inv)))
        z.writestr("inventory.json", to_json(inv))
        z.writestr("load_to_unity_catalog.sql", uc_sql(inv))
        z.writestr("REPORT.md", to_markdown(inv))
        z.writestr("audit_usage.sql", audit_sql())
        for b in bundles(inv):
            from . import bundle as bnd
            z.writestr(f"bundles/{re.sub(r'[^A-Za-z0-9_.-]+', '_', b['name'])}_bundle.zip", bnd.to_zip(b["bundle"]))
    return buf.getvalue()


def uc_sql(inv: dict, target: str = "main.sapbo_staging", volume: str = "/Volumes/main/sapbo/staging") -> str:
    """Load the staging CSVs (copied to a Volume) into Unity Catalog tables, one per object type."""
    t = tables(inv)
    lines = [f"-- Load the SAP BO repository scan into Unity Catalog. Copy the zip's staging/ folder to {volume}",
             "-- first (databricks fs cp -r staging dbfs:" + volume + "), then run this on a SQL warehouse.",
             f"CREATE SCHEMA IF NOT EXISTS {target};"]
    for name in t:
        lines.append(f"CREATE OR REPLACE TABLE {target}.bo_{name} AS SELECT * FROM read_files("
                     f"'{volume}/bo_{name}.csv', format => 'csv', header => true, inferSchema => true);")
    return "\n".join(lines) + "\n"


def to_json(inv: dict) -> str:
    keep = {k: v for k, v in inv.items() if not k.startswith("_") and k not in ("deep",)}
    keep["deep"] = {k: {kk: vv for kk, vv in d.items() if kk != "bundle"} | {
        "counts": (d.get("bundle") or {}).get("manifest", {}).get("counts")} for k, d in (inv.get("deep") or {}).items()}
    keep["supplements"] = {k: v for k, v in inv.get("supplements", {}).items() if k != "universes"} | {
        "universes": [{"file": s["file"], "name": s["name"], "format": s["sdk"]["format"]}
                      for s in inv.get("supplements", {}).get("universes", [])]}
    return json.dumps(keep, indent=2, default=str)


def load_json(text: str | bytes) -> dict:
    """An inventory saved by ``to_json`` (or the CLI) -> inventory (deep bundles are re-read from bundles/)."""
    inv = json.loads(text)
    base = new_inventory(inv.get("server", ""))
    base.update({k: v for k, v in inv.items() if k in base})
    base["deep"] = {}
    sup = new_inventory()["supplements"]
    sup.update({k: v for k, v in (inv.get("supplements") or {}).items() if k != "universes"})
    base["supplements"] = sup
    return base


def to_markdown(inv: dict) -> str:
    s = summary(inv)
    rows = completeness(inv)
    out = [f"# SAP BO repository scan{' — ' + inv['server'] if inv.get('server') else ''}", "",
           f"Started {inv.get('started_at')}, finished {inv.get('finished_at') or 'not yet'}. "
           f"Completeness score **{s['score']}%**"
           + (" (every layer captured)." if s["complete"] else " — some layers are missing, see below."), "",
           "| Area | Layer | Status | Count | Source | How to complete |", "|---|---|---|---|---|---|"]
    for r in rows:
        out.append(f"| {r['area']} | {r['layer']} | {r['icon']} {r['status']} | {r['count']} | {r['source']} | "
                   f"{r['how_to_complete']} |")
    out += ["", "## Counts", ""] + [f"- {k}: {v:,}" for k, v in s["counts"].items()]
    if inv.get("errors"):
        out += ["", "## Errors", ""] + [f"- {e['partition']}: {e['error']}" for e in inv["errors"]]
    fails = [d for d in (inv.get("deep") or {}).values() if d.get("error")]
    if fails:
        out += ["", "## Universes that failed in the deep extraction", ""] + [f"- {d['name']}: {d['error']}"
                                                                            for d in fails]
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- #
# on-disk staging + checkpoint (CLI): resumable scans of large repositories
# --------------------------------------------------------------------------- #
class Staging:
    """``<dir>/raw/<partition>.jsonl`` (appended per batch) + ``<dir>/checkpoint.json``."""

    def __init__(self, path):
        import pathlib
        self.dir = pathlib.Path(path)
        (self.dir / "raw").mkdir(parents=True, exist_ok=True)

    def sink(self, partition: str, rows: list[dict], state: dict) -> None:
        if rows:
            with open(self.dir / "raw" / f"{partition}.jsonl", "a", encoding="utf-8") as f:
                for r in rows:
                    f.write(json.dumps(r, default=str) + "\n")
        (self.dir / "checkpoint.json").write_text(json.dumps(state, indent=2), encoding="utf-8")

    def load(self, server: str = "") -> dict:
        inv = new_inventory(server)
        cp = self.dir / "checkpoint.json"
        if cp.exists():
            inv["state"] = json.loads(cp.read_text(encoding="utf-8"))
        for p in PARTITIONS:
            f = self.dir / "raw" / f"{p}.jsonl"
            if f.exists():
                rows = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
                last = inv["state"]["partitions"].get(p, {}).get("last_id", 0)
                inv["raw"][p] = [r for r in rows if _int(live._g(r, "SI_ID")) <= last] if last else rows
                inv["requested"].append(p)
        for f in sorted((self.dir / "deep").glob("*.json")) if (self.dir / "deep").exists() else []:
            inv["deep"][f.stem] = json.loads(f.read_text(encoding="utf-8"))
        self.reload_supplements(inv)
        return inv

    def reload_supplements(self, inv: dict) -> list[dict]:
        """Re-read every file saved under <dir>/supplements (so a rerun neither loses nor double-counts them)."""
        inv["supplements"] = new_inventory()["supplements"]
        sup = self.dir / "supplements"
        if not sup.exists():
            return []
        return add_supplements(inv, [(str(f.relative_to(sup)), f.read_bytes()) for f in sorted(sup.rglob("*"))
                                     if f.is_file()])

    def save_deep(self, inv: dict) -> None:
        d = self.dir / "deep"
        d.mkdir(exist_ok=True)
        for k, v in (inv.get("deep") or {}).items():
            (d / f"{re.sub(r'[^A-Za-z0-9_.-]+', '_', k)}.json").write_text(json.dumps(v, default=str),
                                                                            encoding="utf-8")

    def save_supplements(self, files: list[tuple[str, bytes]]) -> None:
        import pathlib
        for name, data in files:
            parts = [x for x in pathlib.PurePath(name.replace("\\", "/")).parts if x not in ("..", "/", "")]
            f = self.dir / "supplements" / pathlib.PurePath(*parts or ["file"])
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(data)

    def reset(self) -> None:
        for f in (self.dir / "raw").glob("*.jsonl"):
            f.unlink()
        (self.dir / "checkpoint.json").unlink(missing_ok=True)
        import shutil
        shutil.rmtree(self.dir / "deep", ignore_errors=True)


def from_zip(data: bytes) -> dict:
    """A saved scan (repository_scan.zip from the CLI or the app) -> inventory, with its universe bundles."""
    from . import bundle as bnd
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        inv_name = next((n for n in names if n.endswith("inventory.json")), None)
        if not inv_name:
            raise live.BOError("Not a repository scan: inventory.json is missing.")
        inv = load_json(z.read(inv_name))
        raw = json.loads(z.read(inv_name))
        for n in names:
            if n.startswith("bundles/") and n.endswith(".zip"):
                b = bnd.load(z.read(n))
                uid = str(b["universe"].get("id") or n)
                inv["deep"][uid] = {"name": b["universe"]["name"], "type": b["universe"].get("type") or "unx",
                                    "bundle": b, "error": None,
                                    "documents_listed": (raw.get("deep", {}).get(uid) or {}).get("documents_listed")}
        for uid, d in (raw.get("deep") or {}).items():
            if uid not in inv["deep"] and d.get("error"):
                inv["deep"][uid] = {k: v for k, v in d.items() if k != "counts"} | {"bundle": None}
    return inv
