"""Rule engine: YAML rules turn input metadata into Apache Ossie, adapting to what the input holds."""
import pathlib

import pytest
import yaml

from modules import ossie
from modules.rules import adapt, engine
from modules.rules import metadata as md
from modules.sapbo import bundle

ROOT = pathlib.Path(__file__).resolve().parents[1]
CSV = """table_catalog,table_schema,table_name,column_name,data_type,comment
main,sales,dim_customer,customer_id,BIGINT,Customer key
main,sales,dim_customer,customer_name,STRING,
main,sales,dim_customer,is_active,TINYINT,
main,sales,dim_customer,etl_load_ts,TIMESTAMP,
main,sales,dim_store,store_id,BIGINT,
main,sales,dim_store,opened_date,STRING,
main,sales,dim_store,etl_load_ts,TIMESTAMP,
main,sales,dim_product,product_id,BIGINT,
main,sales,dim_product,payload,SUPERJSON,
main,sales,dim_product,etl_load_ts,TIMESTAMP,
"""


@pytest.fixture(scope="module")
def bo_meta():
    return md.from_bundle(bundle.sample())


@pytest.fixture(scope="module")
def retail_meta():
    return md.from_ontology(yaml.safe_load((ROOT / "samples" / "retail_star.ontology.yaml").read_text()))


def _rules():
    return engine.load_rules(engine.default_text())[0]


def test_default_rules_load_cleanly():
    doc, warns = engine.load_rules(engine.default_text())
    assert not warns and len(doc["rules"]) >= 15
    assert {r["for"] for r in doc["rules"]} == set(engine.ELEMENTS)


def test_bad_rule_set_lists_every_problem():
    bad = {"rules": [{"id": "a", "for": "table", "then": {"field": {}}},
                     {"id": "a", "for": "nope", "then": {"skip": True}},
                     {"id": "b", "for": "column", "when": {"name": {"matches": "("}}, "then": {"skip": True}}],
           "type_map": [{"match": "^X", "datatype": "Text"}]}
    with pytest.raises(engine.RuleSetError) as e:
        engine.load_rules(bad)
    msg = " ".join(e.value.problems)
    assert "not an action for table" in msg and "used twice" in msg and "`for` must be" in msg
    assert "regex does not compile" in msg and "not an Ossie DataType" in msg


def test_sap_bo_bundle_to_valid_ossie(bo_meta):
    res = engine.run(engine.default_text(), bo_meta)
    rep = ossie.validate_document(res.ossie)
    assert rep.ok, rep.headline()
    o = res.ossie
    assert len(o["datasets"]) == 14 and len(o["relationships"]) == 14
    metrics = {m["name"]: m["expression"]["sql"] for m in o["metrics"]}
    assert metrics["freight_revenue"] == "SUM(freight_revenue.total_revenue)"       # @Aggregate_Aware resolved
    # a measure's WHERE is folded into the aggregate
    assert metrics["labour_expense"].startswith("SUM(CASE WHEN gl_entries.account_number BETWEEN 5000 AND 5099")
    ext = o["nonportable_extensions"][0]["data"]
    assert any(f["name"] == "Closed Periods" for f in ext["predefined_filters"])
    cal = next(d for d in o["datasets"] if d["name"] == "fiscal_calendar")
    fy = next(f for f in cal["fields"] if f["name"] == "fiscal_year")
    assert fy["description"].startswith("Fiscal year") and fy["dimension"] == {"is_time": True}
    assert any(f["name"] == "fiscal_quarter" for f in cal["fields"])                 # dimension with an expression


def test_rules_adapt_to_input_kind(bo_meta, retail_meta):
    doc = _rules()
    bo = {r["id"]: r for r in adapt.rule_status(doc, bo_meta, engine.run(doc, bo_meta).stats)}
    rt = {r["id"]: r for r in adapt.rule_status(doc, retail_meta, engine.run(doc, retail_meta).stats)}
    assert bo["measure-to-metric"]["status"] == "active"
    assert bo["row-count-on-facts"]["status"] == "not applicable"
    assert rt["measure-to-metric"]["status"] == "not applicable"          # no business objects in a catalog
    assert rt["row-count-on-facts"]["status"] == "active"
    assert rt["skip-hidden-objects"]["status"] == "disabled"


def test_catalog_model_gets_metrics_and_valid_ossie(retail_meta):
    res = engine.run(engine.default_text(), retail_meta)
    assert ossie.validate_document(res.ossie).ok
    sale = next(d for d in res.ossie["datasets"] if d["name"] == "fact_sales")
    assert {m["name"] for m in sale["metrics"]} >= {"fact_sales_count"}
    assert res.vars["table_prefixes"] == ["DIM_"]
    assert {d["name"] for d in res.ossie["datasets"]} >= {"customer", "product", "region"}   # DIM_ stripped


def test_auto_vars_and_suggestions_from_columns_csv():
    meta = md.from_columns_csv(CSV)
    doc = _rules()
    res = engine.run(doc, meta)
    assert res.vars["audit_columns"] == ["ETL_LOAD_TS"] and res.vars["catalog"] == "main"
    for d in res.ossie["datasets"]:
        assert "etl_load_ts" not in {f["name"] for f in d["fields"]}               # audit columns skipped
        assert d.get("primary_key")                                                 # <TABLE>_ID by naming
    sug = {s["id"]: s for s in adapt.suggestions(doc, meta, res)}
    assert sug["type-superjson"]["type_map"]["datatype"] == "String"
    assert "flag-columns-boolean" in sug and "text-dates-are-time" in sug
    # taking the suggestions fixes what they point at
    doc2 = _rules()
    doc2["type_map"].insert(0, sug["type-superjson"]["type_map"])
    doc2["rules"] += [sug["flag-columns-boolean"]["rule"], sug["text-dates-are-time"]["rule"]]
    res2 = engine.run(doc2, meta)
    fields = {f["name"]: f for d in res2.ossie["datasets"] for f in d["fields"]}
    assert fields["is_active"]["datatype"] == "Boolean"
    assert fields["opened_date"]["dimension"] == {"is_time": True}
    assert fields["payload"]["datatype"] == "String"
    left = {s["id"] for s in adapt.suggestions(engine.load_rules(doc2)[0], meta, res2)}
    assert not left & {"type-superjson", "flag-columns-boolean", "text-dates-are-time"}


def test_pinning_vars_overrides_detection(retail_meta):
    doc = _rules()
    doc["vars"]["table_prefixes"] = ["FACT_", "DIM_"]
    res = engine.run(doc, retail_meta)
    assert "sales" in {d["name"] for d in res.ossie["datasets"]}
    pinned = adapt.pin_vars(_rules(), retail_meta)
    assert pinned["vars"]["table_prefixes"] == ["DIM_"]


def test_disable_skip_stop_and_order(retail_meta):
    doc = _rules()
    next(r for r in doc["rules"] if r["id"] == "relationship-per-join")["enabled"] = False
    assert "relationships" not in engine.run(doc, retail_meta).ossie
    doc = _rules()
    doc["rules"].insert(0, {"id": "drop-region", "for": "table", "when": {"name": "dim_region"},
                            "then": {"skip": True}})
    out = engine.run(doc, retail_meta).ossie
    assert "region" not in {d["name"] for d in out["datasets"]}
    assert ossie.validate_document(out).ok                                         # its join went with it
    doc = _rules()
    doc["rules"].append({"id": "rename", "for": "table", "when": {"role": "fact"},
                         "then": {"dataset": {"name": "{{ table.name | strip_prefix('fact_') | upper }}"}}})
    assert "SALES" in {d["name"] for d in engine.run(doc, retail_meta).ossie["datasets"]}   # later rule wins


def test_templates_and_conditions():
    e = engine.Engine(_rules(), md.finish(md._blank("json", "m")))
    ctx = {"t": {"name": "DIM_CUSTOMERS", "cols": ["A", "B"], "n": 3}, "vars": {"p": ["DIM_"]}}
    r = e.r
    assert r.render("{{ t.name | strip_prefix(vars.p) | singular | snake }}", ctx) == "customer"
    assert r.render("{{ t.cols }}", ctx) == ["A", "B"]                              # whole template keeps the type
    assert r.render("x {{ t.cols | join('+') }} {{ t.missing | default('none') }}", ctx) == "x A+B none"
    assert engine.holds(r, {"name": {"matches": "^dim_"}, "n": {"gt": 2}}, ctx, "t")
    assert engine.holds(r, {"any": [{"n": 1}, {"cols": {"contains": "b"}}]}, ctx, "t")
    assert not engine.holds(r, {"not": {"name": {"ends_with": ["S", "X"]}}}, ctx, "t")
    with pytest.raises(ValueError):
        r.render("{{ t.name | nosuch }}", ctx)


def test_metadata_json_and_upload_routing(tmp_path):
    meta = md.from_json({"name": "shop", "tables": [
        {"name": "orders", "source": "c.s.orders", "columns": [{"name": "id", "type": "INT", "pk": True},
                                                               {"name": "cust_id", "type": "INT"},
                                                               {"name": "total", "type": "DECIMAL(10,2)"}]},
        {"name": "customers", "source": "c.s.customers", "columns": [{"name": "id", "type": "INT", "pk": True}]}],
        "joins": [{"from_table": "orders", "from_columns": ["cust_id"], "to_table": "customers", "to_columns": ["id"]}]})
    res = engine.run(engine.default_text(), meta)
    assert ossie.validate_document(res.ossie).ok
    orders = next(d for d in res.ossie["datasets"] if d["name"] == "orders")
    assert {m["name"] for m in orders["metrics"]} == {"orders_count", "total_total"}
    assert md.load_upload("cols.csv", CSV.encode())[0]["kind"] == "columns_csv"
    zipped = bundle.to_zip(bundle.sample())
    assert md.load_upload("b.zip", zipped)[0]["kind"] == "sap_bo"


def test_universe_documents_pdf():
    pdf = ROOT / "samples" / "sapbo" / "universe_docs" / "udt" / "CNR_Finance_universe.pdf"
    metas = md.load_upload(pdf.name, pdf.read_bytes())
    assert metas and metas[0]["kind"] == "sap_bo"
    assert ossie.validate_document(engine.run(engine.default_text(), metas[0]).ossie).ok


def test_cli_writes_valid_model(tmp_path, capsys):
    from modules.rules.__main__ import main
    p = tmp_path / "cols.csv"
    p.write_text(CSV)
    assert main([str(p), "-o", str(tmp_path / "out")]) == 0
    assert (tmp_path / "out" / "main.ossie.yaml").exists()
