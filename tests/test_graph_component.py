"""Network diagram switch (modules/graph_component.py): Svelvet by default, D3 as the rollback."""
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


def test_default_is_svelvet():
    assert gc.diagram_engine() == "svelvet"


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
    assert gc.diagram_engine() == "svelvet"
    assert gc.diagram_engine("nonsense") == "svelvet"


def test_missing_bundle_falls_back_to_d3(monkeypatch):
    monkeypatch.setattr(gc, "_svelvet_component", None)
    assert gc.diagram_engine() == "d3"
    assert gc.diagram_engine("svelvet") == "d3"
