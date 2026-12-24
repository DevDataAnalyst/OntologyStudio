"""Apache Ossie checks and round trip. Run: python -m pytest tests  (or: python tests/test_ossie.py)"""
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from modules.ossie import from_ontology, to_ontology, upgrade, validate_document, validate_text  # noqa: E402

SAMPLES = ROOT / "samples"


def check(name):
    p = SAMPLES / "ossie" / name
    return validate_text(p.read_text(encoding="utf-8"), p.name)


def test_official_example_is_valid():
    rep = check("tpcds_semantic_model.ossie.yaml")
    assert rep.ok and not rep.warnings, rep.findings


def test_broken_files_fail_with_the_expected_checks():
    rep = check("broken_example.ossie.yaml")
    assert {f.check for f in rep.errors} == {"Schema"} and len(rep.errors) == 4
    rep = check("semantic_errors.ossie.yaml")
    assert {f.check for f in rep.errors} == {"Scope", "SQL", "Arity"}


def test_legacy_file_passes_and_upgrades():
    rep = check("sales_analytics_0.2.0.dev0.yaml")
    assert rep.ok and rep.legacy and [f.check for f in rep.warnings] == ["Version"]
    docs, _ = upgrade(rep.document)
    assert validate_document(docs[0]).ok and "nonportable_extensions" in docs[0]
    assert check("sales_analytics_0.2.0.dev0.yaml").ok
    strict = validate_text((SAMPLES / "ossie" / "sales_analytics_0.2.0.dev0.yaml").read_text(encoding="utf-8"),
                           strict=True)
    assert not strict.ok


def test_studio_ontology_round_trip():
    onto = yaml.safe_load((SAMPLES / "retail_star.ontology.yaml").read_text(encoding="utf-8"))
    doc, _ = from_ontology(onto)
    assert validate_document(doc).ok
    back = to_ontology(doc)
    assert set(back["classes"]) == set(onto["classes"])
    assert {c: x.get("role") for c, x in back["classes"].items()} == \
        {c: x.get("role") for c, x in onto["classes"].items()}
    assert validate_document(from_ontology(back)[0]).ok


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)


# --------------------------------------------------------------------------- what agents read
def _retail():
    return yaml.safe_load((SAMPLES / "retail_star.ontology.yaml").read_text(encoding="utf-8"))


def _metric(doc, name):
    return next(m for d in doc["datasets"] for m in d.get("metrics", []) if m["name"] == name)


def test_metrics_carry_databricks_sql_on_the_real_columns():
    doc, _ = from_ontology(_retail())
    m = _metric(doc, "sum_net_amount")
    assert m["expression"]["sql"] == "SUM(netAmount)"                       # portable form names the field
    assert m["expression"]["dialects"] == [{"dialect": "DATABRICKS", "expression": "SUM(net_amount)"}]
    assert "Databricks SQL: SUM(net_amount) (columns of fact_sales)" in m["ai_context"]["instructions"]
    assert "dialects" not in _metric(doc, "sum_quantity")["expression"]     # same name: nothing to add
    rep = validate_document(doc)
    assert rep.ok and not rep.warnings, rep.findings
    again, _ = from_ontology(to_ontology(doc))                              # re-export never stacks notes
    ins = _metric(again, "sum_net_amount")["ai_context"]["instructions"]
    assert ins.count("Databricks SQL:") == 1 and ins.count("Status:") == 1


def test_a_wrong_warehouse_dialect_is_still_caught():
    doc, _ = from_ontology(_retail())
    _metric(doc, "sum_net_amount")["expression"]["dialects"][0]["expression"] = "SUM(list_price)"
    msgs = " ".join(f.message for f in validate_document(doc).findings)
    assert "undeclared field(s) 'list_price'" in msgs and "differ across dialects" in msgs


def test_metric_status_is_visible_and_deprecated_metrics_are_left_out():
    onto = _retail()
    by = {m["name"]: m for m in onto["metrics"]}
    by["sale_count"]["status"] = "deprecated"
    by["sum_quantity"].update(status="certified", certified_by="ana", certified_at="2026-12-01T10:00:00Z")
    doc, notes = from_ontology(onto)
    names = {m["name"] for d in doc["datasets"] for m in d.get("metrics", [])}
    assert "sale_count" not in names and any("deprecated" in n for n in notes)
    assert "Status: certified by ana on 2026-12-01" in _metric(doc, "sum_quantity")["ai_context"]["instructions"]
    assert "Status: draft" in _metric(doc, "sum_net_amount")["ai_context"]["instructions"]
    back = {m["name"]: m for m in to_ontology(doc)["metrics"]}               # kept for the round trip
    assert back["sale_count"]["status"] == "deprecated"
    plain, _ = from_ontology(onto, include_studio=False)
    assert "sale_count" not in {m["name"] for d in plain["datasets"] for m in d.get("metrics", [])}
