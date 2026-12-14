"""🔎 Analyze Metadata: inventory, design checks, lineage and downloads for SAP BO bundles and universe documents."""
import io
import json
import pathlib
import zipfile

import pytest

from modules.sapbo import analyze as an, bundle, pdf_import as pi

DOCS = pathlib.Path(__file__).resolve().parents[1] / "samples" / "sapbo" / "universe_docs"


@pytest.fixture(scope="module")
def full():
    return an.analyze(bundle.sample())


def test_inventory_counts_everything_in_the_bundle(full):
    c = full["counts"]
    assert (c["tables"], c["aliases"], c["derived tables"]) == (12, 1, 1)
    assert (c["joins"], c["contexts"], c["reports"], c["data providers"]) == (15, 5, 10, 16)
    assert c["measures"] == 22 and c["filters"] == 4 and c["dimensions"] == 24
    assert c["LOVs"] > 0 and c["prompts"] == 2 and c["hierarchies"] == 2 and c["security profiles"] == 1
    assert c["report variables"] == 19 and c["report blocks"] == 11
    assert full["universe"]["dialect"] == "oracle" and full["universe"]["connection"] == "CNR_FIN_ORACLE"


def test_usage_and_lineage_connect_reports_to_unity_catalog(full):
    fy = next(o for o in full["objects"] if o["object"] == "Fiscal Year")
    assert fy["used by reports"] == 7
    assert any(r["report"] == "R04" and r["object"] == "Revenue" and r["BO table"] == "GL_ENTRIES"
               and r["Unity Catalog"] == "cnfinance.silver.gl_entries.amount" for r in full["lineage"])
    # @Aggregate_Aware: every candidate table counts as read
    frev = next(o for o in full["objects"] if o["object"] == "Freight Revenue")
    assert {"AGG_MONTHLY_PERFORMANCE", "FREIGHT_REVENUE"} <= set(frev["tables"].split(", "))
    # complex (theta) join still names its tables
    j21 = next(j for j in full["joins"] if j["join"] == "J21")
    assert (j21["left"], j21["right"]) == ("AR_INVOICES", "BALANCE_BANDS")


def test_design_checks(full):
    msgs = {(f["area"], f["item"]): f for f in full["findings"]}
    assert ("Data Foundation", "J12") in msgs                     # join without cardinality
    assert msgs[("Reports", "R06")]["severity"] == "warning"     # custom SQL
    loops = next(f for f in full["findings"] if "loop" in f["item"])
    assert loops["severity"] == "info" and "contexts resolve" in loops["message"]
    chasm = [f for f in full["findings"] if f["message"].startswith("Chasm")]
    assert chasm and all("Contexts separate them" in f["message"] for f in chasm)   # aggregate tables aren't traps
    assert full["health"]["checks"] and 0 < full["health"]["score"] <= 100


def test_lineage_graph_focus(full):
    g = an.lineage_graph(full, "rpt:R04")["graph"]
    ids = {n["id"] for n in g["nodes"]}
    assert "rpt:R04" in ids and "df:GL_ENTRIES" in ids and "uc:cnfinance.silver.gl_entries" in ids
    assert "rpt:R01" not in ids
    assert all(e["source"] in ids and e["target"] in ids for e in g["col_edges"])
    root = next(n for n in g["nodes"] if n["root"])
    assert root["id"] == "rpt:R04" and any(c.get("logic") for c in root["columns"])     # variables explain formulas
    assert [i for i, _ in an.focus_options(full)][0].startswith("rpt:")


def test_downloads(full):
    z = zipfile.ZipFile(io.BytesIO(an.to_csv_zip(full)))
    assert {"tables.csv", "objects.csv", "reports.csv", "lineage.csv", "findings.csv", "summary.md"} <= set(z.namelist())
    assert "_graph" not in json.loads(an.to_json(full))
    assert an.to_markdown(full).startswith("# Metadata analysis: CNR Finance")


def test_business_layer_only_documents_flag_missing_foundation():
    imp = pi.from_files([("Two_universes_BL.pdf", (DOCS / "business_layer_only" / "Two_universes_BL.pdf").read_bytes())])
    analyses = [an.analyze(u["bundle"]) for u in imp["universes"] if u["layers"]]
    assert len(analyses) == 2
    for a in analyses:
        assert a["source"]["layers_missing"] == ["Data Foundation"]
        assert a["counts"]["joins"] == 0 and a["counts"]["reports"] == 0
        assert any(f["severity"] == "error" and f["area"] == "Extraction" for f in a["findings"])
        assert any(c["check"] == "Universe layers supplied" and c["pct"] == 50 for c in a["health"]["checks"])


def test_ui_renders_every_view():
    from streamlit.testing.v1 import AppTest

    def app():
        import streamlit as st
        from modules import sapbo_analyze_ui
        from modules.sapbo import bundle as b
        view = st.session_state.get("_view")
        if view:
            st.session_state["sapbo_an_view"] = view
        sapbo_analyze_ui.analyze_tab([{"name": "CNR Finance", "bundle": b.sample(), "sig": "t"}])

    at = AppTest.from_function(app, default_timeout=60)
    at.run()
    assert not at.exception
    for view in ["Data Foundation", "Business Layer", "Reports", "Calculations", "Lineage", "Findings"]:
        at.session_state["_view"] = view
        at.run()
        assert not at.exception, view
