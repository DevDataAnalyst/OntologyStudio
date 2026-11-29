"""Lineage explorer (modules/lineage.py) against a stand-in for Unity Catalog."""
from modules import lineage as lin
from tests.fake_uc_lineage import run

ROOT = "fin.semantic.ap_invoices_metrics"


def ids(res):
    return sorted(n["id"] for n in res["graph"]["nodes"])


def test_one_hop_both_ways():
    res = lin.explore_uc(run, ROOT, "Both", 1, 365)
    assert ids(res) == ["fin.semantic.ap_invoices_metrics", "fin.semantic.v_r06_b1", "fin.silver.ap_invoices",
                        "fin.silver.cost_centers", "fin.silver.gl_accounts"]
    assert len(res["graph"]["edges"]) == 4
    assert res["warnings"] == []


def test_metadata_kinds_columns_tags():
    res = lin.explore_uc(run, ROOT, "Both", 1, 365)
    nodes = {n["id"]: n for n in res["graph"]["nodes"]}
    assert nodes[ROOT]["kind"] == "Metric view" and nodes[ROOT]["root"]
    assert nodes["fin.semantic.v_r06_b1"]["kind"] == "View"
    assert [c["name"] for c in nodes["fin.silver.gl_accounts"]["columns"]][:2] == ["account_number", "account_name"]
    assert nodes["fin.silver.ap_invoices"]["tags"][0] == {"k": "ontology_certification", "v": "draft"}
    assert nodes["fin.silver.ap_invoices"]["owner"] == "Finance Data Team"


def test_upstream_depth_two_and_column_lineage():
    res = lin.explore_uc(run, ROOT, "Upstream", 2, 365)
    assert "fin.bronze.ap_invoices_raw" in ids(res)
    assert "fin.semantic.v_r06_b1" not in ids(res)
    cols = {(c["source"], c["scol"], c["target"], c["tcol"]) for c in res["graph"]["col_edges"]}
    assert ("fin.bronze.ap_invoices_raw", "vendor", "fin.silver.ap_invoices", "vendor_name") in cols


def test_expand_adds_one_hop_from_that_card():
    state = {"expanded": {}}
    assert lin.handle_event(state, {"type": "expand", "table": "fin.silver.ap_invoices", "dir": "down"})
    assert not lin.handle_event(state, {"type": "expand", "table": "fin.silver.ap_invoices", "dir": "down"})
    res = lin.explore_uc(run, ROOT, "Both", 1, 365, state["expanded"])
    assert "fin.gold.ap_aging" in ids(res)
    node = next(n for n in res["graph"]["nodes"] if n["id"] == "fin.silver.ap_invoices")
    assert node["expanded"] == {"up": False, "down": True}


def test_root_event_restarts():
    state = {"root": ROOT, "expanded": {"x": ["up"]}}
    assert lin.handle_event(state, {"type": "root", "table": "FIN.SILVER.AP_INVOICES"})
    assert state == {"root": "fin.silver.ap_invoices", "expanded": {}}


def test_errors_become_warnings():
    def broken(q, p=None):
        raise RuntimeError("PERMISSION_DENIED")
    res = lin.explore_uc(broken, ROOT, "Both", 1, 365)
    assert ids(res) == [ROOT]
    assert any("system.access.table_lineage" in w for w in res["warnings"])


def test_saved_model_lineage():
    onto = {
        "classes": {"Invoice": {"source_fqn": "fin.silver.ap_invoices", "role": "fact",
                                "data_properties": {"vendorName": {"source_column": "vendor_name",
                                                                   "sql_type": "STRING"}}}},
        "lineage": {"tables": [{"source": "fin.bronze.ap_invoices_raw", "target": "Invoice", "events": 4},
                               {"source": "Invoice", "target": "fin.gold.ap_aging", "events": 2}],
                    "columns": [{"source": "fin.bronze.ap_invoices_raw.vendor", "target": "Invoice.vendor_name",
                                 "events": 1}]},
    }
    res = lin.from_model(onto, "fin.silver.ap_invoices", "Both", 1)
    assert ids(res) == ["fin.bronze.ap_invoices_raw", "fin.gold.ap_aging", "fin.silver.ap_invoices"]
    root = next(n for n in res["graph"]["nodes"] if n["root"])
    assert root["cls"] == "Invoice" and root["columns"] == [{"name": "vendor_name", "type": "STRING"}]
    assert res["graph"]["col_edges"][0]["target"] == "fin.silver.ap_invoices"
    up = lin.from_model(onto, "fin.silver.ap_invoices", "Upstream", 1)
    assert "fin.gold.ap_aging" not in ids(up)
