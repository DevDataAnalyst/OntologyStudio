"""Universe documents (UDT / IDT PDF or text exports) -> extract bundle -> Ossie."""
import pathlib
import textwrap

import pytest

from modules.sapbo import bundle, pdf_import as pi, pipeline

DOCS = pathlib.Path(__file__).resolve().parents[1] / "samples" / "sapbo" / "universe_docs"


def _files(*names):
    return [(n.split("/")[-1], (DOCS / n).read_bytes()) for n in names]


def _txt(name, s):
    return (name, textwrap.dedent(s).encode())


@pytest.fixture(scope="module")
def reference():
    return bundle.sample()["universe"]


def _key(s):
    return "".join((s or "").split()).upper()


def _same_structure(u, ref):
    got_j = {_key(j["expression"]): j["cardinality"] for j in u["dataFoundation"]["joins"]}
    ref_j = {_key(j["expression"]): j["cardinality"] for j in ref["dataFoundation"]["joins"]}
    assert got_j == ref_j
    assert {t["name"]: [c["name"] for c in t["columns"]] for t in u["dataFoundation"]["tables"]} == \
        {t["name"]: [c["name"] for c in t["columns"]] for t in ref["dataFoundation"]["tables"]}
    got_i = {(i["name"], i["type"]): (_key(i.get("select")), _key(i.get("where")))
             for i in u["businessLayer"]["items"]}
    ref_i = {(i["name"], i["type"]): (_key(i.get("select")), _key(i.get("where")))
             for i in ref["businessLayer"]["items"]}
    assert got_i == ref_i
    assert [len(c["joins"]) for c in u["dataFoundation"]["contexts"]] == \
        [len(c["joins"]) for c in ref["dataFoundation"]["contexts"]]


def test_udt_single_pdf_is_detected_and_complete(reference):
    imp = pi.from_files(_files("udt/CNR_Finance_universe.pdf"))
    assert len(imp["universes"]) == 1
    u = imp["universes"][0]
    assert u["tool"] == pi.UDT and u["complete"]
    b = u["bundle"]
    assert b["universe"]["type"] == "unv"
    _same_structure(b["universe"], reference)
    assert not [w for w in u["warnings"] if w["severity"] == "error"]


def test_idt_pair_is_merged_into_one_universe(reference):
    imp = pi.from_files(_files("idt/CNR_Finance_Data_Foundation.pdf", "idt/CNR_Finance_Business_Layer.pdf"))
    assert len(imp["universes"]) == 1
    u = imp["universes"][0]
    assert u["tool"] == pi.IDT and u["complete"] and u["layers"] == [pi.BUSINESS, pi.FOUNDATION]
    assert {d["paired_by"] for d in imp["documents"]} >= {"data foundation named by the business layer"}
    _same_structure(u["bundle"]["universe"], reference)
    assert u["bundle"]["universe"]["connection"]["dialect"] == "oracle"


def test_business_layer_only_pdf_with_two_universes_warns():
    imp = pi.from_files(_files("business_layer_only/Two_universes_BL.pdf"))
    assert [u["name"] for u in imp["universes"]] == ["CNR Finance", "HR Headcount"]
    for u in imp["universes"]:
        assert u["missing"] == [pi.FOUNDATION]
        codes = {w["code"] for w in u["warnings"]}
        assert {"missing_data_foundation", "inferred_tables"} <= codes
        assert not u["bundle"]["universe"]["dataFoundation"]["joins"]


@pytest.mark.parametrize("names", [["udt/CNR_Finance_universe.pdf"],
                                   ["idt/CNR_Finance_Business_Layer.pdf", "idt/CNR_Finance_Data_Foundation.pdf"],
                                   ["business_layer_only/Two_universes_BL.pdf"],
                                   ["idt/CNR_Finance_Data_Foundation.pdf"]])
def test_every_import_gives_a_valid_ossie_model(names):
    imp = pi.from_files(_files(*names))
    for u in imp["universes"]:
        res = pipeline.run(u["bundle"], "main", "semantic")
        assert res["ossie_validation"]["ok"], res["ossie_validation"]
        ext = res["ossie"]["nonportable_extensions"][0]["data"]["extraction_completeness"]
        assert ext["complete"] == u["complete"]
        if not u["complete"]:
            assert "ai_context" in res["ossie"]
            assert res["gap_report"].startswith("# Universe document completeness")


def test_complete_import_keeps_relationships_and_metrics():
    imp = pi.from_files(_files("idt/CNR_Finance_Business_Layer.pdf", "idt/CNR_Finance_Data_Foundation.pdf"))
    res = pipeline.run(imp["universes"][0]["bundle"])
    assert len(res["ossie"]["relationships"]) >= 12
    assert len(res["ossie"]["metrics"]) >= 15
    bl = pi.from_files(_files("business_layer_only/Two_universes_BL.pdf"))
    res_bl = pipeline.run(bl["universes"][0]["bundle"])
    assert res_bl["ossie"]["relationships"] == []
    assert "Business Layer only" in res_bl["ossie"]["ai_context"]["instructions"]


def test_data_foundation_only_turns_columns_into_fields():
    imp = pi.from_files(_files("idt/CNR_Finance_Data_Foundation.pdf"))
    u = imp["universes"][0]
    assert u["missing"] == [pi.BUSINESS]
    res = pipeline.run(u["bundle"])
    fr = next(d for d in res["ossie"]["datasets"] if d["name"] == "freight_revenue")
    assert "carloads" in {f["name"] for f in fr["fields"]}
    assert res["ossie"]["metrics"] == []


TEXT_BL = """
    Business Layer: Sales.blx
    Data Foundation: Sales_DF.dfx
    Folder: Customer
    Dimension: Customer Name
    Data Type: String
    SELECT: CUST.NAME
    Attribute: Customer City
    Associated Dimension: Customer Name
    SELECT: CUST.CITY
    Folder: Measures
    Measure: Revenue
    SELECT: SUM(ORD.AMOUNT)
    Projection Function: Sum
    Filter: Big orders
    WHERE: ORD.AMOUNT > 1000
"""
TEXT_DF = """
    Data Foundation: Sales_DF.dfx
    Database: Microsoft SQL Server 2019
    Tables
    Table: dbo.CUST
    Columns:
    CUST_ID int PK
    NAME varchar(80)
    CITY varchar(80)
    Table: dbo.ORD
    Columns:
    ORD_ID int PK
    CUST_ID int
    AMOUNT decimal(18,2)
    Joins
    CUST.CUST_ID = ORD.CUST_ID
    Cardinality: 1-N (one to many)
"""


def test_text_exports_pair_by_data_foundation_name_and_keep_direction():
    imp = pi.from_files([_txt("a.txt", TEXT_BL), _txt("b.txt", TEXT_DF)])
    assert len(imp["universes"]) == 1
    u = imp["universes"][0]
    assert u["complete"]
    uni = u["bundle"]["universe"]
    assert uni["connection"]["dialect"] == "tsql"
    city = next(i for i in uni["businessLayer"]["items"] if i["name"] == "Customer City")
    assert city["type"] == "Attribute" and city["parent"] == "O_CUSTOMER_NAME"
    big = next(i for i in uni["businessLayer"]["items"] if i["name"] == "Big orders")
    assert big["type"] == "Filter" and big["where"] == "ORD.AMOUNT > 1000"
    res = pipeline.run(u["bundle"])
    rel = res["ossie"]["relationships"][0]
    assert (rel["from"], rel["to"]) == ("ord", "cust")          # 1-N written left to right becomes ORD -> CUST
    cust = next(d for d in res["ossie"]["datasets"] if d["name"] == "cust")
    assert cust["source"] == "sap_bo.dbo.cust" and cust.get("primary_key")


def test_unmatched_names_pair_by_elimination_and_overrides_win():
    bl = TEXT_BL.replace("Data Foundation: Sales_DF.dfx\n", "")
    df = TEXT_DF.replace("Sales_DF.dfx", "Orders_Foundation.dfx")
    imp = pi.from_files([_txt("x.txt", bl), _txt("y.txt", df)])
    assert len(imp["universes"]) == 1
    assert "check this" in imp["documents"][1]["paired_by"]
    imp2 = pi.from_files([_txt("x.txt", bl), _txt("y.txt", df)], overrides={"y.txt#1": "Something else"})
    assert sorted(u["name"] for u in imp2["universes"]) == ["Sales", "Something else"]


def test_udt_print_without_tables_asks_for_a_reprint():
    udt = """
        Universe Designer
        Universe Name: Finance
        File name: Finance.unv
        Class: Accounts
        Object: Account
        Qualification: Dimension
        Type: Character
        Select: GL.ACCOUNT
    """
    u = pi.from_files([_txt("f.txt", udt)])["universes"][0]
    assert u["tool"] == pi.UDT
    assert "udt_no_tables" in {w["code"] for w in u["warnings"]}


def test_mapping_csv_points_sources_at_unity_catalog():
    m = pi.read_mapping_csv("bo_table,uc_table\nCUST,main.sales.customers\nORD,main.sales.orders\n")
    imp = pi.from_files([_txt("a.txt", TEXT_BL), _txt("b.txt", TEXT_DF)], mapping=m)
    res = pipeline.run(imp["universes"][0]["bundle"])
    assert {d["source"] for d in res["ossie"]["datasets"]} == {"main.sales.customers", "main.sales.orders"}
    assert "sources_are_bo_tables" not in {w["code"] for w in imp["universes"][0]["warnings"]}


def test_wrapped_sql_is_closed_up_only_when_it_parses():
    assert pi._sql("SUM(T.CAR\nLOADS)", True) == "SUM(T.CARLOADS)"
    assert pi._sql("CASE WHEN T.A = 1\nTHEN T.B END", True) == "CASE WHEN T.A = 1 THEN T.B END"


def test_scanned_pdf_is_reported():
    imp = pi.from_files([("scan.pdf", b"%PDF-1.4 not really a pdf")])
    assert imp["errors"] and not imp["universes"]


def test_report_md_lists_documents_and_warnings():
    imp = pi.from_files(_files("business_layer_only/Two_universes_BL.pdf"))
    md = pi.report_md(imp)
    assert "Two_universes_BL.pdf" in md and "missing_data_foundation" in md


def test_zip_upload_is_unpacked_with_its_mapping():
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("docs/a.txt", textwrap.dedent(TEXT_BL))
        z.writestr("docs/b.txt", textwrap.dedent(TEXT_DF))
        z.writestr("my_mapping.csv", "bo_table,uc_table\nCUST,main.sales.customers\n")
        z.writestr("README.md", "not a universe")
    imp = pi.from_files([("sample.zip", buf.getvalue())])
    assert len(imp["universes"]) == 1 and imp["universes"][0]["complete"]
    rows = {r["bo_table"]: r["uc_table"] for r in imp["universes"][0]["bundle"]["mapping"]["tables"]}
    assert rows["CUST"] == "main.sales.customers" and rows["ORD"] == "sap_bo.dbo.ord"
