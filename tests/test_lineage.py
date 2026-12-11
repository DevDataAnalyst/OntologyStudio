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
    assert root["cls"] == "Invoice"
    assert [(c["name"], c["type"]) for c in root["columns"]] == [("vendor_name", "STRING")]
    # built from another table, so its field is explained from the column lineage
    assert root["columns"][0]["logic"]["summary"] == "Built from vendor (ap_invoices_raw)."
    assert res["graph"]["col_edges"][0]["target"] == "fin.silver.ap_invoices"
    up = lin.from_model(onto, "fin.silver.ap_invoices", "Upstream", 1)
    assert "fin.gold.ap_aging" not in ids(up)


def test_gold_fields_explained_from_the_sql_that_built_them():
    state = {"expanded": {"fin.silver.ap_invoices": ["down"]}}
    res = lin.explore_uc(run, "fin.silver.ap_invoices", "Downstream", 1, 365, state["expanded"])
    gold = next(n for n in res["graph"]["nodes"] if n["id"] == "fin.gold.ap_aging")
    logic = {c["name"]: c["logic"] for c in gold["columns"]}
    assert logic["amount"]["summary"] == ("Total open amount where status is 'OPEN', or 0 when there is none, "
                                          "from ap_invoices.")
    assert "Only rows where open amount is more than 0." in logic["amount"]["steps"]
    assert logic["amount"]["sources"] == ["fin.silver.ap_invoices.open_amount", "fin.silver.ap_invoices.status"]
    assert logic["bucket"]["summary"].startswith("If days past due is at most 0 then 'Current'")
    assert logic["vendor_name"]["summary"] == "Taken as is from vendor name in ap_invoices."
    assert logic["amount"]["origin"] == "The statement that last wrote this table"
    # silver is not explained unless it is built from another table in view
    silver = next(n for n in res["graph"]["nodes"] if n["id"] == "fin.silver.ap_invoices")
    assert all("logic" not in c for c in silver["columns"])


def test_view_fields_and_fallbacks():
    res = lin.explore_uc(run, ROOT, "Both", 1, 365)
    view = next(n for n in res["graph"]["nodes"] if n["id"] == "fin.semantic.v_r06_b1")
    vn = next(c for c in view["columns"] if c["name"] == "Vendor Name")["logic"]
    assert vn["summary"] == "Taken as is from vendor name in ap_invoices_metrics."
    assert vn["origin"] == "View definition"
    metric = next(n for n in res["graph"]["nodes"] if n["id"] == ROOT)
    cc = next(c for c in metric["columns"] if c["name"] == "cost_center_region")["logic"]
    assert cc["summary"] == "Built from region (cost_centers)." and cc["origin"] == "Column lineage"
    # outside gold, a field with nothing known gets no ⓘ at all
    vc = next(c for c in metric["columns"] if c["name"] == "vendor_category")
    assert "logic" not in vc


def test_gold_table_without_upstream_still_gets_buttons():
    res = lin.explore_uc(run, "fin.gold.ap_aging_summary", "Downstream", 1, 365)
    node = res["graph"]["nodes"][0]
    assert node["columns"][0]["logic"]["note"]


def test_real_cnfinance_gold_sql_reads_as_plain_english():
    import pathlib
    from modules import field_logic
    sql = (pathlib.Path(__file__).parent / "data" / "gold_ar_aging.sql").read_text()
    out = field_logic.explain_sql(sql)
    assert out["ar_current_balance"]["summary"] == (
        "Total open amount where aging bucket is 'Current', or 0 when there is none, from ar_invoices.")
    assert out["customer_name"]["summary"] == "Taken as is from customer name in customers."
    assert out["max_days_past_due"]["summary"] == "Largest days past due, from ar_invoices."
    for name in ("gold_revenue_by_region", "gold_kpi_summary"):
        sql = (pathlib.Path(__file__).parent / "data" / f"{name}.sql").read_text()
        assert all(v["summary"] for v in field_logic.explain_sql(sql).values())


def test_simple_case_and_outer_joins_are_explained():
    import pathlib
    from modules import field_logic
    out = field_logic.explain_sql(
        "CREATE TABLE g.t AS SELECT id, CASE status WHEN 'OPEN' THEN 1 ELSE 0 END AS is_open FROM s.x")
    assert out["is_open"]["summary"] == "If status is 'OPEN' then 1; otherwise 0, from x."
    sql = (pathlib.Path(__file__).parent / "data" / "gold_kpi_summary.sql").read_text()
    steps = field_logic.explain_sql(sql)["operating_income"]["steps"]
    assert any(st.startswith("Kept only where") and "ap_invoices" in st for st in steps)


def _catalog_without_information_schema(dropped: bool):
    """A run() where catalog fin has no information_schema; system.information_schema answers instead."""
    def wrapped(query, params=None):
        if "`fin`.information_schema.tables" in query or "`fin`.information_schema.columns" in query:
            raise RuntimeError("[TABLE_OR_VIEW_NOT_FOUND] The table or view fin.information_schema.tables "
                               "cannot be found.")
        if "system.information_schema." in query:
            if dropped:
                import pandas as pd
                return pd.DataFrame(columns=["s", "n", "table_type", "table_owner", "comment", "column_name",
                                             "data_type"])
            p = {k: v for k, v in (params or {}).items() if k != "cat"}
            return run(query.replace("system.information_schema.", "`fin`.information_schema.")
                       .replace("lower(table_catalog) = :cat AND ", ""), p)
        return run(query, params)
    return wrapped


def test_metadata_falls_back_to_system_information_schema():
    res = lin.explore_uc(_catalog_without_information_schema(False), ROOT, "Both", 1, 365)
    nodes = {n["id"]: n for n in res["graph"]["nodes"]}
    assert [c["name"] for c in nodes["fin.silver.gl_accounts"]["columns"]][:2] == ["account_number", "account_name"]
    assert res["warnings"] == []


def test_dropped_catalog_gives_one_plain_warning():
    res = lin.explore_uc(_catalog_without_information_schema(True), ROOT, "Both", 1, 365)
    assert len(res["warnings"]) == 1
    assert "no longer exist or that you can't see" in res["warnings"][0]
