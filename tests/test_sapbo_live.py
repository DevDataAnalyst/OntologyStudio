"""Live SAP BO extraction (modules/sapbo/live.py) against a fake BO RESTful web services server built from the
synthetic CNR Finance bundle, plus the Semantic Layer SDK merge (tools/sapbo-sl-extractor / Starschema JSON)."""
import copy
import json
import re

import pytest

from modules.sapbo import bundle, live, pipeline

UNI_ID = "5524"
TOKEN = "COMMANDCOM-LCM:6400@{3&2=5560,U3&p=40675.9}"


class Resp:
    def __init__(self, code=200, body=None, headers=None, text=None):
        self.status_code, self._body, self.headers = code, body, headers or {}
        self.text = text if text is not None else json.dumps(body) if body is not None else ""

    def json(self):
        if self._body is None:
            raise ValueError("no body")
        return self._body


def _folders_from_items(items):
    """Nest the bundle's flat items as the SL REST outline (folder -> item -> attribute), stripping the SQL that
    REST doesn't expose."""
    root = {"folder": []}
    index = {}
    for it in items:
        parts = it["path"].split("\\")[1:]
        node, key = root, ()
        for p in parts:
            key += (p,)
            if key not in index:
                f = {"name": p, "path": "|".join(key) + "|folder", "item": []}
                node.setdefault("folder", []).append(f)
                index[key] = f
            node = index[key]
        rest = {"id": it["id"], "name": it["name"], "type": it["type"], "description": it.get("description"),
                "state": it.get("state", "Active"), "dataType": it.get("dataType"),
                "hasLov": "true" if it.get("lov") else "false"}
        node["item"].append(rest)
    # BO renders a one-element array as an object: do that for the first single-item folder
    for f in index.values():
        if len(f["item"]) == 1:
            f["item"] = f["item"][0]
            break
    return root


class FakeBO:
    def __init__(self, b, other_doc=True, xml=False, no_sl=False):
        self.b, self.xml, self.no_sl = b, xml, no_sl
        self.calls = []
        self.items = b["universe"]["businessLayer"]["items"]
        self.by_id = {i["id"]: i for i in self.items}
        self.docs = {str(100 + n): r for n, r in enumerate(b["reports"])}
        self.other = other_doc

    def request(self, method, url, headers=None, params=None, json=None, timeout=None, verify=None, data=None):
        path = url.split("/biprws", 1)[1]
        self.calls.append((method, path))
        self.params = getattr(self, "params", []) + [(path, dict(params or {}))]
        if path == "/logon/long":
            if json.get("password") != "secret":
                return Resp(401, {"error_code": "FWM 00006", "message": "Invalid password"})
            return Resp(200, {"logonToken": TOKEN}, {"X-SAP-LogonToken": f'"{TOKEN}"'})
        if (headers or {}).get("X-SAP-LogonToken") != f'"{TOKEN}"':
            return Resp(401, {"message": "not logged on"})
        if path == "/logoff":
            return Resp(200, {})
        if path == "/v1/cmsquery":
            if json is not None or b"CI_APPOBJECTS" not in (data or b""):
                return Resp(415, {"message": "Unsupported media type"})
            rows = "".join(
                f'<entry><content><attrs><attr name="SI_ID" type="int32">{i}</attr>'
                f'<attr name="SI_NAME" type="string">{n}</attr><attr name="SI_KIND" type="string">DSL.MetaDataFile'
                f'</attr><attr name="SI_CUID" type="string">{c}</attr></attrs></content></entry>'
                for i, n, c in ((UNI_ID, "CNR Finance.unx", self.b["universe"]["cuid"]), ("9", "eFashion.unx", "X")))
            return Resp(200, None, text=f'<feed xmlns="http://www.w3.org/2005/Atom">{rows}</feed>')
        if path == "/sl/v1/universes" and self.no_sl:
            return Resp(404, {"message": "not found"})
        if path == "/sl/v1/universes":
            off = (params or {}).get("offset", 0)
            rows = [{"id": UNI_ID, "cuid": self.b["universe"]["cuid"], "name": "CNR Finance.unx", "type": "unx",
                     "folderId": 12}, {"id": "9", "cuid": "X", "name": "eFashion.unx", "type": "unx"}]
            return Resp(200, {"universes": {"universe": rows if off == 0 else []}})
        if path == f"/sl/v1/universes/{UNI_ID}":
            u = self.b["universe"]
            return Resp(200, {"universe": {"id": UNI_ID, "cuid": u["cuid"], "name": "CNR Finance.unx",
                                           "type": "unx", "description": u["description"],
                                           "outline": _folders_from_items(self.items),
                                           "parameters": {"parameter": [
                                               {"id": p["id"], "name": p["name"], "dataType": p["dataType"]}
                                               for p in u["businessLayer"]["parameters"]]}}})
        if path == "/raylight/v1/documents":
            off = (params or {}).get("offset", 0)
            docs = [{"id": k, "cuid": r["cuid"], "name": r["name"], "folderId": 7} for k, r in self.docs.items()]
            if self.other:
                docs.append({"id": "999", "cuid": "Z", "name": "eFashion sales", "folderId": 7})
            return Resp(200, {"documents": {"document": docs[off:off + params["limit"]]}})
        m = re.match(r"/raylight/v1/documents/(\d+)/(.*)", path)
        if not m:
            return Resp(404, {"message": "not found"})
        did, rest = m.groups()
        if did == "999":
            if rest == "dataproviders":
                return Resp(200, {"dataproviders": {"dataprovider": {"id": "DP0", "name": "Sales",
                                                                     "dataSourceId": "9", "dataSourceType": "unx"}}})
            return Resp(404, {})
        r = self.docs[did]
        dps = {dp["id"]: dp for dp in r["dataProviders"]}
        if rest == "dataproviders":
            return Resp(200, {"dataproviders": {"dataprovider": [
                {"id": dp["id"], "name": dp["name"], "dataSourceId": UNI_ID, "dataSourceType": "unx"}
                for dp in r["dataProviders"]]}})
        m2 = re.match(r"dataproviders/(\w+)(?:/(\w+))?$", rest)
        if m2:
            dp = dps[m2.group(1)]
            qs = dp.get("querySpecification") or {}
            if m2.group(2) is None:
                expr = [{"@dataType": self.by_id[o].get("dataType") or "String",
                         "@qualification": "Measure" if self.by_id[o]["type"] == "Measure" else "Dimension",
                         "id": f"{dp['id']}.DO{n}", "name": self.by_id[o]["name"], "dataSourceObjectId": o}
                        for n, o in enumerate(qs.get("resultObjects", []))]
                return Resp(200, {"dataprovider": {"id": dp["id"], "name": dp["name"], "dataSourceId": UNI_ID,
                                                   "dictionary": {"expression": expr}}})
            if m2.group(2) == "queryplan":
                st = [{"@index": str(i + 1), "$": s} for i, s in enumerate(dp["queryPlan"]["statements"])]
                plan = {"@custom": str(dp.get("customSql", False)).lower(), "@editable": "true",
                        "statement": st[0] if len(st) == 1 else None}
                if len(st) > 1:
                    plan = {"@custom": "false", "union": {"statement": st}}
                return Resp(200, {"queryplan": plan})
            if m2.group(2) == "specification" and self.xml:
                ro = "".join(f'<resultObjects identifier="{o}"/>' for o in qs.get("resultObjects", []))
                ci = ""
                for c in ((qs.get("filters") or {}).get("conditions") or []):
                    if "predefinedFilter" in c:
                        ci += f'<conditionItem><itemObject identifier="{c["predefinedFilter"]}"/></conditionItem>'
                    elif "object" in c:
                        pr = ""
                        if c.get("prompt"):
                            p = next(x for x in self.b["universe"]["businessLayer"]["parameters"]
                                     if x["id"] == c["prompt"])
                            pr = f'<prompt id="{p["id"]}" name="{p["name"]}"/>'
                        ci += (f'<conditionItem><itemObject identifier="{c["object"]}"/><conditionBase '
                               f'operator="{c.get("operator", "Equal")}">{pr}</conditionBase></conditionItem>')
                return Resp(200, None, text=(
                    '<queryspec:QuerySpec xmlns:queryspec="http://com.sap.sl.queryspec" '
                    'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><queryBase xsi:type="queryspec:Query">'
                    f'{ro}<queryCondition operator="And">{ci}</queryCondition></queryBase></queryspec:QuerySpec>'))
            if m2.group(2) == "specification":
                conds = []
                for c in ((qs.get("filters") or {}).get("conditions") or []):
                    if "predefinedFilter" in c:
                        conds.append({"conditionBase": {"@itemIdentifier": c["predefinedFilter"]}})
                    elif "object" in c:
                        cc = {"@itemIdentifier": c["object"], "@operator": c.get("operator", "Equal"),
                              "values": [str(v) for v in c.get("values", [])]}
                        if c.get("prompt"):
                            p = next(x for x in self.b["universe"]["businessLayer"]["parameters"]
                                     if x["id"] == c["prompt"])
                            cc["prompt"] = {"@id": p["id"], "name": p["name"]}
                        conds.append({"comparisonCondition": cc})
                return Resp(200, {"queryspec": {"queryBase": {
                    "resultObjects": [{"@identifier": o} for o in qs.get("resultObjects", [])],
                    "queryCondition": {"conditionItem": conds}}}})
        if rest == "variables":
            return Resp(200, {"variables": {"variable": [{"id": v["id"], "name": v["name"],
                                                          "@qualification": v["qualification"]}
                                                         for v in r.get("variables", [])]}})
        m3 = re.match(r"variables/(.+)$", rest)
        if m3:
            v = next(x for x in r["variables"] if x["id"] == m3.group(1))
            return Resp(200, {"variable": {"id": v["id"], "name": v["name"], "@qualification": v["qualification"],
                                           "definition": v["formula"]}})
        if rest == "reports":
            return Resp(200, {"reports": {"report": [{"id": n + 1, "name": rp["name"]}
                                                     for n, rp in enumerate(r.get("reports", []))]}})
        m4 = re.match(r"reports/(\d+)/elements(?:/(\w+))?$", rest)
        if m4:
            rp = r["reports"][int(m4.group(1)) - 1]
            if m4.group(2) is None:
                return Resp(200, {"elements": {"element": [{"@type": "VTable" if blk["type"] != "Crosstab"
                                                            else "XTable", "id": blk["id"]}
                                                           for blk in rp["blocks"]] + [{"@type": "Cell", "id": "T"}]}})
            blk = next(x for x in rp["blocks"] if x["id"] == m4.group(2))
            return Resp(200, {"element": {"id": blk["id"], "content": {"axes": {"axis": [
                {"expressions": {"formula": [f"=[{n}]" for n in blk["axes"] + blk["measures"]]}}]}}}})
        return Resp(404, {"message": "not found"})


@pytest.fixture(scope="module")
def sample():
    return bundle.sample()


def _client(fake):
    c = live.Client("bo.example.com:6405/biprws/logon/long", http=fake)
    c.logon("svc_ossie", "secret")
    return c


def test_base_url_normalises():
    assert live.base_url("bo:6405") == "https://bo:6405/biprws"
    assert live.base_url("http://bo:8080/biprws/") == "http://bo:8080/biprws"
    assert live.base_url("https://bo/biprws/logon/long") == "https://bo/biprws"


def test_logon_lists_universes_and_rejects_a_wrong_password(sample):
    fake = FakeBO(sample)
    c = _client(fake)
    names = [u["name"] for u in c.universes()]
    assert names == ["CNR Finance.unx", "eFashion.unx"]
    assert live.pick_universe(c.universes(), "cnr finance")["id"] == UNI_ID
    with pytest.raises(live.BOError):
        live.Client("bo:6405", http=FakeBO(sample)).logon("svc", "wrong")


def test_rest_only_extract_has_business_layer_reports_and_flags_missing_data_foundation(sample):
    fake = FakeBO(sample)
    c = _client(fake)
    b = live.extract(c, live.pick_universe(c.universes(), UNI_ID), dialect="oracle")
    u = b["universe"]
    assert u["name"] == "CNR Finance"
    ref = {i["id"]: i for i in sample["universe"]["businessLayer"]["items"]}
    got = {i["id"]: i for i in u["businessLayer"]["items"]}
    assert set(got) == set(ref)
    assert all(got[k]["path"] == ref[k]["path"] and got[k]["type"] == ref[k]["type"] for k in ref)
    # every report on the universe, none from the other one
    assert len(b["reports"]) == len(sample["reports"])
    r01 = next(r for r in b["reports"] if r["name"].startswith("R01"))
    s01 = next(r for r in sample["reports"] if r["id"] == "R01")
    assert r01["dataProviders"][0]["queryPlan"]["statements"] == s01["dataProviders"][0]["queryPlan"]["statements"]
    assert r01["dataProviders"][0]["querySpecification"]["resultObjects"] == \
        s01["dataProviders"][0]["querySpecification"]["resultObjects"]
    assert r01["variables"][0]["formula"] == s01["variables"][0]["formula"]
    assert set(r01["reports"][0]["blocks"][0]["measures"]) == {"Freight Revenue", "Carloads"}
    ext = b["manifest"]["document_import"]
    assert ext["source"] == "live" and not ext["complete"]
    assert {w["code"] for w in ext["warnings"]} >= {"missing_data_foundation", "objects_without_sql"}
    res = pipeline.run(b, "cnfinance", "semantic")           # still converts, with gaps
    assert res["ossie"]["datasets"] is not None


@pytest.mark.parametrize("xml", [False, True], ids=["json-spec", "xml-spec"])
def test_predefined_filters_and_conditions_come_from_the_query_spec(sample, xml):
    b = live.extract(_client(FakeBO(sample, xml=xml)), {"id": UNI_ID, "name": "CNR Finance.unx"})
    want = {(r["id"], dp["id"]): dp for r in sample["reports"] for dp in r["dataProviders"]}
    by_name = {r["name"]: r for r in sample["reports"]}
    for r in b["reports"]:
        src = by_name[r["name"]]
        for dp in r["dataProviders"]:
            ref = want[(src["id"], dp["id"])]
            ref_c = ((ref["querySpecification"].get("filters") or {}).get("conditions")) or []
            got_c = ((dp["querySpecification"].get("filters") or {}).get("conditions")) or []
            assert {c.get("predefinedFilter") for c in got_c} == {c.get("predefinedFilter") for c in ref_c}
            assert {c.get("object") for c in got_c} == {c.get("object") for c in ref_c}
            assert {c.get("prompt") for c in got_c} == {c.get("prompt") for c in ref_c}


def test_sdk_extract_fills_data_foundation_and_sql_to_match_the_bundle(sample):
    sdk = live.read_sdk(json.dumps(sample["universe"]))
    assert sdk["format"] == "sl-extractor"
    b = live.extract(_client(FakeBO(sample)), {"id": UNI_ID, "name": "CNR Finance.unx"}, sdk=sdk)
    u = b["universe"]
    assert u["dataFoundation"]["joins"] == sample["universe"]["dataFoundation"]["joins"]
    ref = {i["id"]: i for i in sample["universe"]["businessLayer"]["items"]}
    for it in u["businessLayer"]["items"]:
        assert it.get("select") == ref[it["id"]].get("select")
        assert it.get("where") == ref[it["id"]].get("where")
    assert b["manifest"]["document_import"]["complete"]
    b["mapping"] = sample["mapping"]
    got, want = pipeline.run(b, "cnfinance", "semantic"), pipeline.run(sample, "cnfinance", "semantic")
    for key in ("datasets", "relationships", "metrics"):
        assert len(got["ossie"].get(key) or []) == len(want["ossie"].get(key) or []), key
    assert got["ossie_validation"]["headline"] == want["ossie_validation"]["headline"]


def test_sdk_merge_matches_by_name_when_ids_differ(sample):
    su = copy.deepcopy(sample["universe"])
    for it in su["businessLayer"]["items"]:
        it["id"] = "DS0." + it["id"]
    b = live.extract(_client(FakeBO(sample, other_doc=False)), {"id": UNI_ID, "name": "CNR Finance"},
                     include_reports=False, sdk=live.read_sdk(su))
    ref = {(i["path"], i["name"]): i for i in sample["universe"]["businessLayer"]["items"]}
    assert all(it.get("select") == ref[(it["path"], it["name"])].get("select")
               for it in b["universe"]["businessLayer"]["items"])
    assert len(b["universe"]["businessLayer"]["items"]) == len(ref)


def test_starschema_json_becomes_business_layer_items():
    doc = {"folders": {"folders": [
        {"name": "Customer", "attributes": [{"Name": "Customer Name", "Id": "DS0.DO1"}],
         "measures": [{"Name": "Revenue", "Id": "DS0.DO2"}], "filters": [{"Name": "Active", "Id": "DS0.DO3"}]},
        {"name": "Region", "parentName": "Customer", "path": "Customer",
         "attributes": [{"Name": "Country", "Id": "DS0.DO4"}]}], "UniverseId": 0}}
    sdk = live.read_sdk(doc)
    assert sdk["format"] == "starschema"
    items = sdk["universe"]["businessLayer"]["items"]
    assert [(i["type"], i["path"], i["name"]) for i in items] == [
        ("Dimension", "Customer", "Customer Name"), ("Measure", "Customer", "Revenue"),
        ("Filter", "Customer", "Active"), ("Dimension", "Customer\\Region", "Country")]


def test_auto_mapping_points_tables_at_a_schema(sample):
    m = live.auto_mapping(sample["universe"], "cnfinance.silver")
    rows = {r["bo_table"]: r["uc_table"] for r in m["tables"]}
    assert rows["FREIGHT_REVENUE"] == "cnfinance.silver.freight_revenue"
    assert rows["BUDGET_ACCOUNT"] == "cnfinance.silver.gl_accounts"          # alias -> its base table
    assert "DT_PERIOD_CALENDAR" not in rows                                  # derived table: no source
    m2 = live.auto_mapping(sample["universe"], None, {"FREIGHT_REVENUE": "x.y.z"})
    assert {r["bo_table"]: r["uc_table"] for r in m2["tables"]}["FREIGHT_REVENUE"] == "x.y.z"


def test_report_filter_and_cap(sample):
    c = _client(FakeBO(sample))
    b = live.extract(c, {"id": UNI_ID, "name": "CNR Finance"}, max_reports=2)
    assert len(b["reports"]) == 2
    b = live.extract(c, {"id": UNI_ID, "name": "CNR Finance"}, report_filter="R03")
    assert [r["name"][:3] for r in b["reports"]] == ["R03"]


def test_cli_lists_and_extracts(sample, tmp_path, monkeypatch, capsys):
    from modules.sapbo import __main__ as cli
    fake = FakeBO(sample)
    real = live.Client.__init__

    def init(self, url, http=None, **kw):
        real(self, url, http=fake, **kw)
    monkeypatch.setattr(live.Client, "__init__", init)
    monkeypatch.setenv("BO_PASSWORD", "secret")
    assert cli.main(["live", "--url", "bo:6405", "--user", "svc", "--list"]) == 0
    assert "CNR Finance.unx" in capsys.readouterr().out
    sdk = tmp_path / "universe.json"
    sdk.write_text(json.dumps(sample["universe"]))
    out = tmp_path / "live"
    assert cli.main(["live", "--url", "bo:6405", "--user", "svc", "--universe", "CNR Finance", "--sdk", str(sdk),
                     "--target-schema", "cnfinance.silver", "-o", str(out), "--run"]) == 0
    b = bundle.load(out)
    assert len(b["reports"]) == len(sample["reports"]) and b["universe"]["dataFoundation"]["tables"]
    assert (out / "run").exists()
    assert ("POST", "/logoff") in fake.calls


def test_cms_query_fallback_sends_xml_and_reads_the_atom_feed(sample):
    fake = FakeBO(sample, no_sl=True)
    rows = _client(fake).universes()
    assert [(r["id"], r["name"], r["type"]) for r in rows] == [(UNI_ID, "CNR Finance.unx", "unx"),
                                                                ("9", "eFashion.unx", "unx")]
    assert [c for c in fake.calls if c[1] == "/v1/cmsquery"] == [("POST", "/v1/cmsquery")] * 2   # JSON, then XML


def test_universe_outline_is_requested_aggregated(sample):
    fake = FakeBO(sample)
    live.extract(_client(fake), {"id": UNI_ID, "name": "CNR Finance"}, include_reports=False)
    assert (f"/sl/v1/universes/{UNI_ID}", {"aggregated": "true"}) in fake.params
