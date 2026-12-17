"""Network diagram switch (modules/graph_component.py): Unity look by default, Svelvet and D3 as rollbacks."""
from pathlib import Path

import pytest

from modules import graph_component as gc

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def no_env(monkeypatch):
    monkeypatch.delenv("NETWORK_DIAGRAM", raising=False)


def test_svelvet_bundle_is_committed():
    assert (ROOT / "components" / "ontology_graph_svelvet" / "index.html").is_file()
    assert (ROOT / "components" / "ontology_graph_svelvet" / "assets" / "graph.js").is_file()
    assert gc._svelvet_component is not None


def test_d3_diagram_is_kept_for_rollback():
    assert (ROOT / "components" / "ontology_graph" / "index.html").is_file()
    assert (ROOT / "components" / "ontology_graph" / "d3.v7.min.js").is_file()


def test_default_is_unity():
    assert gc.diagram_engine() == "unity"


def test_env_var_rolls_back_to_d3(monkeypatch):
    monkeypatch.setenv("NETWORK_DIAGRAM", "d3")
    assert gc.diagram_engine() == "d3"
    monkeypatch.setenv("NETWORK_DIAGRAM", " D3 ")
    assert gc.diagram_engine() == "d3"


def test_url_override_wins_over_env(monkeypatch):
    monkeypatch.setenv("NETWORK_DIAGRAM", "d3")
    assert gc.diagram_engine("svelvet") == "svelvet"
    monkeypatch.setenv("NETWORK_DIAGRAM", "svelvet")
    assert gc.diagram_engine("d3") == "d3"


def test_unknown_value_uses_default(monkeypatch):
    monkeypatch.setenv("NETWORK_DIAGRAM", "cytoscape")
    assert gc.diagram_engine() == "unity"
    assert gc.diagram_engine("nonsense") == "unity"


def test_missing_bundle_falls_back_to_d3(monkeypatch):
    monkeypatch.setattr(gc, "_svelvet_component", None)
    assert gc.diagram_engine("svelvet") == "d3"
    monkeypatch.setattr(gc, "_unity_component", None)
    assert gc.diagram_engine() == "d3"


def test_unity_component_is_bundled():
    d = ROOT / "components" / "ontology_graph_unity"
    assert (d / "index.html").is_file() and (d / "d3.v7.min.js").is_file()
    assert gc._unity_component is not None
    assert gc.diagram_engine("unity") == "unity"


def _onto():
    return {
        "ontology": {"name": "Retail"},
        "classes": {
            "Sale": {"source_table": "fact_sales", "role": "fact", "data_properties": {},
                     "certification": {"status": "certified"}},
            "Customer": {"source_fqn": "main.retail.dim_customer", "role": "dimension", "data_properties": {}},
        },
        "object_properties": {
            "hasCustomer": {"label": "has customer", "domain": "Sale", "range": "Customer",
                            "cardinality": "many-to-one", "inverse": "hasSales",
                            "join": {"from": ["fact_sales.customer_key"], "to": ["dim_customer.customer_key"]}},
            "hasSales": {"domain": "Customer", "range": "Sale", "cardinality": "one-to-many", "inverse": "hasCustomer",
                         "join": {"from": ["dim_customer.customer_key"], "to": ["fact_sales.customer_key"]}},
        },
        "metrics": [{"name": "revenue", "base_class": "Sale", "sql": "SUM(amount)"},
                    {"name": "orphan", "base_class": "Nope"}],
        "lineage": {"tables": [{"source": "main.raw.sales", "target": "Sale", "events": 3},
                               {"source": "main.retail.dim_customer", "target": "Customer", "events": 1}]},
    }


def test_build_graph_without_assets_is_unchanged():
    g = gc.build_graph(_onto())
    kinds = {l["kind"] for l in g["links"]}
    assert kinds == {"rel", "lin"}
    assert {n["role"] for n in g["nodes"]} == {"fact", "dimension", "external"}


def test_build_graph_with_assets_adds_tables_and_metrics():
    g = gc.build_graph(_onto(), assets=True)
    nodes = {n["id"]: n for n in g["nodes"]}
    assert nodes["fact_sales"]["role"] == "table"
    assert nodes["main.retail.dim_customer"]["role"] == "table"
    assert nodes["main.retail.dim_customer"]["label"] == "dim_customer"
    assert nodes["metric:revenue"]["role"] == "metric" and nodes["metric:revenue"]["base"] == "Sale"
    assert "metric:orphan" not in nodes                      # base class missing -> left out
    assert nodes["main.raw.sales"]["role"] == "external"     # lineage-only table
    assert nodes["Sale"]["status"] == "certified"
    src = [l for l in g["links"] if l["kind"] == "src"]
    assert {(l["source"], l["target"]) for l in src} == {("Sale", "fact_sales"),
                                                       ("Customer", "main.retail.dim_customer")}
    assert all(l["label"] == "is recorded in" for l in src)
    met = [l for l in g["links"] if l["kind"] == "met"]
    assert [(l["source"], l["target"]) for l in met] == [("metric:revenue", "Sale")]
    rel = [l for l in g["links"] if l["kind"] == "rel"]
    assert rel[0]["verb"] == "has customer"
    # a lineage table that is also a source table stays one node
    assert sum(1 for n in g["nodes"] if n["id"] == "main.retail.dim_customer") == 1
    assert len({l["id"] for l in g["links"]}) == len(g["links"])


def test_asset_nodes_cannot_be_connected():
    onto = _onto()
    msg, sel = gc.handle_event(onto, {"type": "connect", "source": "Sale", "target": "fact_sales"})
    assert sel is None and "classes" in msg
