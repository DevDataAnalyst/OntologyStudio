"""Complete SAP BO metadata (modules/sapbo/repository.py): CMS inventory partitions with keyset paging, resume,
deep extraction of every universe, supplements (Audit usage, security rights, .unv / Crystal extracts), lineage
edges and the completeness matrix, against a fake BO server."""
import io
import json
import re
import zipfile

import pytest

from modules.sapbo import bundle, live, repository as repo
from tests.test_sapbo_live import TOKEN, UNI_ID, FakeBO, Resp


def _objects(b):
    """A small repository around the CNR Finance sample: folders, 3 universes, a connection, 10 + 2 documents,
    users, groups, schedules and instances."""
    o = [
        {"SI_ID": 23, "SI_NAME": "Root Folder", "SI_KIND": "Folder", "SI_PARENTID": 0, "_t": "CI_INFOOBJECTS"},
        {"SI_ID": 7, "SI_NAME": "Finance", "SI_KIND": "Folder", "SI_PARENTID": 23, "_t": "CI_INFOOBJECTS"},
        {"SI_ID": 8, "SI_NAME": "Board", "SI_KIND": "Folder", "SI_PARENTID": 7, "_t": "CI_INFOOBJECTS"},
        {"SI_ID": 95, "SI_NAME": "Universes", "SI_KIND": "Folder", "SI_PARENTID": 0, "_t": "CI_APPOBJECTS"},
        {"SI_ID": 96, "SI_NAME": "Finance", "SI_KIND": "Folder", "SI_PARENTID": 95, "_t": "CI_APPOBJECTS"},
        {"SI_ID": int(UNI_ID), "SI_CUID": b["universe"]["cuid"], "SI_NAME": "CNR Finance.unx",
         "SI_KIND": "DSL.MetaDataFile", "SI_PARENTID": 96, "SI_DATACONNECTION": {"SI_TOTAL": 1, "1": 6001},
         "_t": "CI_APPOBJECTS"},
        {"SI_ID": 9, "SI_CUID": "X", "SI_NAME": "eFashion.unx", "SI_KIND": "DSL.MetaDataFile", "SI_PARENTID": 7,
         "_t": "CI_APPOBJECTS"},
        {"SI_ID": 5600, "SI_CUID": "UNV1", "SI_NAME": "Legacy Sales", "SI_KIND": "Universe", "SI_PARENTID": 7,
         "_t": "CI_APPOBJECTS"},
        {"SI_ID": 6001, "SI_CUID": "CN1", "SI_NAME": "CNR Oracle", "SI_KIND": "CCIS.DataConnection",
         "SI_PARENTID": 7, "_t": "CI_APPOBJECTS"},
        {"SI_ID": 7001, "SI_CUID": "CR1", "SI_NAME": "Waybill print", "SI_KIND": "CrystalReport", "SI_PARENTID": 8,
         "SI_INSTANCE": 0, "SI_LAST_RUN_TIME": "2026-12-01", "_t": "CI_INFOOBJECTS"},
        {"SI_ID": 999, "SI_CUID": "Z", "SI_NAME": "eFashion sales", "SI_KIND": "Webi", "SI_PARENTID": 8,
         "SI_INSTANCE": 0, "SI_DSL_UNIVERSE": {"SI_TOTAL": 1, "1": 9}, "_t": "CI_INFOOBJECTS"},
        {"SI_ID": 3001, "SI_NAME": "ana", "SI_KIND": "User", "SI_USERGROUPS": {"SI_TOTAL": 2, "1": 4001, "2": 4002},
         "_t": "CI_SYSTEMOBJECTS"},
        {"SI_ID": 3002, "SI_NAME": "ben", "SI_KIND": "User", "SI_USERGROUPS": {"SI_TOTAL": 1, "1": 4001},
         "_t": "CI_SYSTEMOBJECTS"},
        {"SI_ID": 4001, "SI_NAME": "Everyone", "SI_KIND": "UserGroup", "_t": "CI_SYSTEMOBJECTS"},
        {"SI_ID": 4002, "SI_NAME": "Finance analysts", "SI_KIND": "UserGroup",
         "SI_PARENT_GROUPS": {"SI_TOTAL": 1, "1": 4001}, "_t": "CI_SYSTEMOBJECTS"},
    ]
    for n, r in enumerate(b["reports"]):
        o.append({"SI_ID": 100 + n, "SI_CUID": r["cuid"], "SI_NAME": r["name"], "SI_KIND": "Webi", "SI_PARENTID": 8,
                  "SI_INSTANCE": 0, "SI_DSL_UNIVERSE": {"SI_TOTAL": 1, "1": int(UNI_ID)},
                  "SI_CHILDREN": 2, "_t": "CI_INFOOBJECTS"})
    for n in range(2):
        o.append({"SI_ID": 8000 + n, "SI_NAME": f"Nightly {n}", "SI_KIND": "Webi", "SI_PARENTID": 100 + n,
                  "SI_INSTANCE": 1, "SI_RECURRING": 1, "_t": "CI_INFOOBJECTS"})
    for n in range(5):
        o.append({"SI_ID": 9000 + n, "SI_NAME": f"Run {n}", "SI_KIND": "Webi", "SI_PARENTID": 100,
                  "SI_INSTANCE": 1, "SI_RECURRING": 0, "_t": "CI_INFOOBJECTS"})
    return o


class FakeRepo(FakeBO):
    def __init__(self, b, xml=False, fail=None, top_ignored=False):
        super().__init__(b)
        self.objs, self.cms_xml, self.fail, self.top_ignored = _objects(b), xml, set(fail or ()), top_ignored
        self.queries = []

    def _match(self, q):
        table = re.search(r"FROM (\w+)", q).group(1)
        top = int(re.search(r"TOP (\d+)", q).group(1))
        last = int(re.search(r"SI_ID > (\d+)", q).group(1))
        m = re.search(r"SI_KIND IN \(([^)]*)\)", q)
        kinds = re.findall(r"'([^']+)'", m.group(1)) if m else re.findall(r"SI_KIND = '([^']+)'", q)
        inst = re.search(r"SI_INSTANCE = (\d)", q)
        rec = re.search(r"SI_RECURRING = (\d)", q)
        rows = [r for r in self.objs if r["_t"] == table and (not kinds or r["SI_KIND"] in kinds) and r["SI_ID"] > last
                and (not inst or r.get("SI_INSTANCE", 0) == int(inst.group(1)))
                and (not rec or r.get("SI_RECURRING", 0) == int(rec.group(1)))]
        rows.sort(key=lambda r: r["SI_ID"])
        return rows if self.top_ignored else rows[:top]

    def request(self, method, url, headers=None, params=None, json=None, timeout=None, verify=None, data=None):
        path = url.split("/biprws", 1)[1]
        if path != "/v1/cmsquery":
            return super().request(method, url, headers, params, json, timeout, verify, data)
        if (headers or {}).get("X-SAP-LogonToken") != f'"{TOKEN}"':
            return Resp(401, {"message": "not logged on"})
        self.cms_json = getattr(self, "cms_json", 0) + (json is not None)
        q = json["query"] if json is not None else re.search(r">([^<]*)</attr>", data.decode()).group(1)
        q = q.replace("&gt;", ">").replace("&lt;", "<").replace("&amp;", "&")
        self.queries.append(q)
        if any(f in q for f in self.fail):
            return Resp(503, {"message": "CMS busy"})
        rows = [{k: v for k, v in r.items() if not k.startswith("_")} for r in self._match(q)]
        if self.cms_xml:
            if json is not None:
                return Resp(415, {"message": "Unsupported media type"})
            ent = "".join("<entry><link href='x?a=1&b=2'/><content><attrs>" + "".join(
                f'<attr name="{k}" type="string">{v}</attr>' for k, v in r.items() if not isinstance(v, dict))
                + "</attrs></content></entry>" for r in rows)
            return Resp(200, None, text=f'<feed xmlns="http://www.w3.org/2005/Atom">{ent}</feed>')
        return Resp(200, {"entries": rows})


@pytest.fixture(scope="module")
def sample():
    return bundle.sample()


def _client(fake):
    c = live.Client("https://bo:6405", http=fake)
    c.logon("svc", "secret")
    return c


def test_scan_reads_every_partition_in_batches(sample):
    fake = FakeRepo(sample)
    c = _client(fake)
    inv = repo.scan(c, batch=4, sleep=lambda s: None)
    t = repo.tables(inv)
    assert len(t["folders"]) == 5 and len(t["universes"]) == 3 and len(t["connections"]) == 1
    assert len(t["documents"]) == len(sample["reports"]) + 2
    assert len(t["users"]) == 2 and len(t["groups"]) == 2 and len(t["schedules"]) == 2
    assert t["instances"] == []                              # off by default
    assert all("SI_ID > " in q and "ORDER BY SI_ID" in q for q in fake.queries)
    assert sum("CI_INFOOBJECTS" in q and "'Webi'" in q for q in fake.queries) >= 3   # 12 docs / batch 4
    doc = next(d for d in t["documents"] if d["si_id"] == "100")
    assert doc["folder_path"] == "Root Folder/Finance/Board" and doc["universe_ids"] == [UNI_ID]
    uni = next(u for u in t["universes"] if u["si_id"] == UNI_ID)
    assert uni["type"] == "unx" and uni["connection_ids"] == ["6001"] and uni["folder_path"] == "Universes/Finance"
    assert next(u for u in t["universes"] if u["si_id"] == "5600")["type"] == "unv"
    rels = {(e["rel"], e["src_id"], e["dst_id"]) for e in t["edges"]}
    assert ("USES_UNIVERSE", "100", UNI_ID) in rels and ("USES_CONNECTION", UNI_ID, "6001") in rels
    assert ("MEMBER_OF", "3001", "4002") in rels and ("MEMBER_OF", "4002", "4001") in rels
    assert ("OF_DOCUMENT", "8000", "100") in rels


def test_scan_over_xml_with_unescaped_ampersands_and_a_server_that_ignores_top(sample):
    fake = FakeRepo(sample, xml=True, top_ignored=True)
    c = _client(fake)
    inv = repo.scan(c, ["folders", "documents"], batch=5, sleep=lambda s: None)
    assert len(repo.tables(inv)["documents"]) == len(sample["reports"]) + 2
    assert c._cms_mode == "xml"
    assert fake.cms_json == 1                           # XML remembered: only the first batch tried JSON


def test_capped_scan_resumes_from_the_checkpoint(sample, tmp_path):
    fake = FakeRepo(sample)
    stg = repo.Staging(tmp_path)
    inv = repo.scan(_client(fake), ["documents"], batch=4, cap=5, sink=stg.sink, sleep=lambda s: None)
    st = inv["state"]["partitions"]["documents"]
    assert st["capped"] and not st["done"] and len(inv["raw"]["documents"]) == 5
    row = next(r for r in repo.completeness(inv) if r["layer"].startswith("Documents"))
    assert row["status"] == "partial" and "Resume" in row["how_to_complete"]
    again = stg.load()
    assert len(again["raw"]["documents"]) == 5
    inv2 = repo.scan(_client(FakeRepo(sample)), ["documents"], inv=again, batch=4, sink=stg.sink,
                     sleep=lambda s: None)
    ids = [r["SI_ID"] for r in inv2["raw"]["documents"]]
    assert len(ids) == len(set(ids)) == len(sample["reports"]) + 2 and inv2["state"]["partitions"]["documents"]["done"]


def test_transient_errors_are_retried_and_hard_failures_reported(sample):
    fake = FakeRepo(sample, fail=["CI_SYSTEMOBJECTS"])
    waits = []
    inv = repo.scan(_client(fake), ["users", "folders"], retries=2, backoff=1, sleep=waits.append)
    assert waits == [1, 2] and inv["state"]["partitions"]["users"]["error"]
    assert inv["state"]["partitions"]["folders"]["done"]
    row = next(r for r in repo.completeness(inv) if r["layer"] == "Users")
    assert row["status"] == "missing" and "CMS query failed" in row["how_to_complete"]


def _full(sample):
    fake = FakeRepo(sample)
    c = _client(fake)
    inv = repo.scan(c, sleep=lambda s: None)
    sdk = live.read_sdk(json.dumps({"dataFoundation": sample["universe"]["dataFoundation"],
                                    "businessLayer": sample["universe"]["businessLayer"],
                                    "connection": sample["universe"]["connection"]}))
    repo.deep(c, inv, sdk_for=lambda u: sdk if u["si_id"] == UNI_ID else None)
    return inv, fake


def test_deep_reads_only_the_documents_the_cms_links_to_each_universe(sample):
    inv, fake = _full(sample)
    d = inv["deep"][UNI_ID]
    assert d["error"] is None and len(d["bundle"]["reports"]) == len(sample["reports"])
    assert ("GET", "/raylight/v1/documents") not in fake.calls          # no listing of every document
    assert inv["deep"]["9"]["error"] and inv["deep"]["5600"]["error"]   # fake has no outline for these
    rows = {r["layer"]: r for r in repo.completeness(inv)}
    assert rows[".unx universes (IDT): Data Foundation (tables, joins, cardinality, contexts)"]["count"] == "1/2"
    wi = rows["Web Intelligence internals (data providers, SQL, variables, blocks)"]
    assert wi["status"] == "partial" and wi["count"] == f"{len(sample['reports'])}/{len(sample['reports']) + 1}"
    assert rows["Rights on folders, universes, connections and documents (ACLs)"]["status"] == "missing"
    assert rows["Usage from the Audit database (views, refreshes, users)"]["status"] == "partial"   # CMS proxy
    assert rows["Crystal Reports internals (tables, links, formulas, parameters, SQL commands)"]["status"] == \
        "missing"
    assert not repo.summary(inv)["complete"]
    rels = {(e["rel"], e["src_id"]) for e in repo.tables(inv)["edges"]}
    assert ("READS_TABLE", UNI_ID) in rels


def test_supplements_fill_usage_security_unv_and_crystal(sample):
    inv, _ = _full(sample)
    r0 = sample["reports"][0]
    usage = ("object_cuid,object_name,object_type,folder_path,event_type,events,users,last_event\n"
             f"{r0['cuid']},{r0['name']},Webi,/Finance,View,40,7,2026-12-20\n"
             f"{r0['cuid']},{r0['name']},Webi,/Finance,Refresh,12,3,2026-12-19\n")
    security = ("object_id,object_cuid,object_name,object_kind,principal_id,principal_name,principal_kind,role,"
                "right,granted,inherited\n7,,Finance,Folder,4002,Finance analysts,UserGroup,View,,true,false\n")
    unv = {"name": "Legacy Sales", "type": "unv", "connection": {"name": "Legacy", "dialect": "oracle"},
           "dataFoundation": {"tables": [{"name": "SALES", "columns": [{"name": "AMOUNT", "dataType": "Numeric"}]}],
                              "joins": [], "contexts": []},
           "businessLayer": {"items": [{"id": "O1", "type": "Measure", "path": "Legacy Sales\\Sales",
                                        "name": "Revenue", "select": "SUM(SALES.AMOUNT)", "projection": "Sum"}]}}
    crystal = {"reports": [{"id": "7001", "cuid": "CR1", "name": "Waybill print",
                            "tables": [{"name": "WAYBILL", "qualifier": "CNR", "fields": [{"name": "ID"}]}],
                            "formulas": [{"name": "Total", "text": "Sum({WAYBILL.AMT})"}],
                            "parameters": [{"name": "From", "type": "Date"}]}]}
    files = [("audit.csv", usage.encode()), ("security.csv", security.encode()),
             ("Legacy Sales/universe.json", json.dumps(unv).encode())]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("crystal.json", json.dumps(crystal))
    files.append(("crystal.zip", buf.getvalue()))
    notes = repo.add_supplements(inv, files)
    assert {n["kind"] for n in notes} == {"usage", "security", "universe", "crystal"}
    assert all(n["error"] is None for n in notes)
    t = repo.tables(inv)
    u = t["usage"][0]
    assert (u["events"], u["views"], u["refreshes"], u["users"]) == (52, 40, 12, 7)
    doc = next(d for d in t["documents"] if d["cuid"] == r0["cuid"])
    assert doc["usage_events"] == 52
    rows = {r["layer"]: r for r in repo.completeness(inv)}
    assert rows["Usage from the Audit database (views, refreshes, users)"]["status"] == "captured"
    assert rows["Rights on folders, universes, connections and documents (ACLs)"]["status"] == "captured"
    assert rows[".unv universes (Designer / UDT): Data Foundation (tables, joins, cardinality, contexts)"][
        "status"] == "captured"
    assert rows["Crystal Reports internals (tables, links, formulas, parameters, SQL commands)"]["status"] == \
        "captured"
    names = {b["name"] for b in repo.bundles(inv)}
    assert {"CNR Finance", "Legacy Sales"} <= names
    rels = {(e["rel"], e["src_id"], e["dst_id"]) for e in t["edges"]}
    assert ("READS_TABLE", "7001", "CNR.WAYBILL") in rels
    repo.attach_usage_to_bundles(inv)
    b = inv["deep"][UNI_ID]["bundle"]
    assert next(r for r in b["reports"] if r["cuid"] == r0["cuid"])["usage"]["users_90d"] == 7


def test_exports(sample):
    inv, _ = _full(sample)
    repo.finish(inv)
    z = zipfile.ZipFile(io.BytesIO(repo.staging_zip(inv)))
    names = set(z.namelist())
    assert {"staging/bo_documents.csv", "staging/bo_edges.csv", "completeness.csv", "inventory.json",
            "load_to_unity_catalog.sql", "REPORT.md", "audit_usage.sql"} <= names
    assert any(n.startswith("bundles/CNR") for n in names)
    assert "read_files('/Volumes/main/sapbo/staging/bo_documents.csv'" in z.read("load_to_unity_catalog.sql").decode()
    md = z.read("REPORT.md").decode()
    assert "Completeness score" in md and "⛔ missing" in md
    back = repo.load_json(z.read("inventory.json"))
    assert len(repo.tables(back)["documents"]) == len(sample["reports"]) + 2
    sql = repo.audit_sql(30, "bo_audit.dbo")
    assert "bo_audit.dbo.ADS_EVENT e" in sql and "ADS_EVENT_TYPE_STR" in sql


def test_usage_from_sql_runs_the_audit_query():
    seen = []

    def run_sql(q):
        seen.append(q)
        return [{"OBJECT_CUID": "A", "OBJECT_NAME": "Sales", "EVENT_TYPE": "Refresh", "EVENTS": 3, "USERS": 2}]
    rows = repo.usage_from_sql(run_sql, 30, "audit")
    assert rows[0]["refreshes"] == 3 and "audit.ADS_EVENT" in seen[0]


def test_saved_scan_reopens_with_its_bundles_and_staging_keeps_supplements(sample, tmp_path):
    inv, _ = _full(sample)
    repo.finish(inv)
    back = repo.from_zip(repo.staging_zip(inv))
    assert back["deep"][UNI_ID]["bundle"]["universe"]["name"] == "CNR Finance"
    assert back["deep"]["9"]["error"] and repo.summary(back)["score"] == repo.summary(inv)["score"]
    stg = repo.Staging(tmp_path)
    stg.save_deep(inv)
    stg.save_supplements([("../audit.csv", b"object_cuid,object_name,event_type,events\nA,Sales,View,3\n")])
    again = stg.load()
    assert (tmp_path / "supplements" / "audit.csv").exists()
    assert len(again["supplements"]["usage"]) == 1 and again["deep"][UNI_ID]["bundle"]
    stg.reload_supplements(again)
    assert len(again["supplements"]["usage"]) == 1                      # re-read, not doubled
