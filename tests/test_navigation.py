"""The grouped sidebar navigation: every page opens without an error, with and without an open model."""
import pathlib

import pytest
from streamlit import util
from streamlit.testing.v1 import AppTest

APP = str(pathlib.Path(__file__).resolve().parents[1] / "app.py")
SAMPLE = pathlib.Path(__file__).resolve().parents[1] / "samples" / "retail_star.ontology.yaml"
PAGES = ["new", "open", "describe", "form", "rules", "glossary", "insights", "network", "lineage", "tables", "domains", "ask", "manager",
         "dictionary", "metric_views", "semantic", "knowledge", "ontology_yaml", "review", "versions", "monitor",
         "ossie", "export", "deploy"]


def _app() -> AppTest:
    return AppTest.from_file(APP, default_timeout=60)


def _open(at: AppTest, page: str) -> AppTest:
    """Open a page by its url path. AppTest.switch_page only takes page files, and these pages are
    callables, so set the page hash Streamlit derives from the url path."""
    calc = getattr(util, "calc_hash", None) or util.calc_md5     # renamed in newer Streamlit versions
    at._page_hash = calc(page)
    return at.run()


def test_app_opens_on_new_model():
    at = _app().run()
    assert not at.exception
    assert [h.value for h in at.header][:1] == ["New model"]


@pytest.mark.parametrize("page", PAGES)
def test_each_page_opens_without_a_model(page):
    at = _app()
    at.run()
    _open(at, page)
    assert not at.exception, at.exception
    assert page in ("describe", "form", "rules", "deploy") or at.header[0].value


TITLES = {"glossary": "Business glossary", "insights": "Quick Insights", "network": "Network", "tables": "Tables", "dictionary": "Data dictionary", "ossie": "Apache Ossie",
          "versions": "Versions", "export": "Export", "semantic": "Semantic layer"}


@pytest.mark.parametrize("page", list(TITLES))
def test_each_page_opens_with_a_model(page):
    import yaml
    from modules.ontology_builder import refresh_index
    at = _app()
    at.session_state["onto"] = refresh_index(yaml.safe_load(SAMPLE.read_text()))
    at.run()
    _open(at, page)
    assert not at.exception, at.exception
    assert at.header[0].value == TITLES[page]


def test_opening_a_described_model_lands_on_network():
    at = _app().run()
    _open(at, "describe")
    next(b for b in at.button if b.label == "Open in the studio").click().run()
    assert not at.exception
    assert at.header[0].value == "Network"
    assert "sales.ossie.yaml" in [c.value for c in at.sidebar.caption]      # the card names the new source


def test_diagram_choice_survives_a_page_change():
    at = _app()
    at.query_params["diagram"] = "d3"
    at.run()
    at.query_params.clear()
    _open(at, "tables")
    assert at.session_state["diagram"] == "d3"


def test_new_model_form_survives_a_page_change():
    at = _app().run()
    at.text_input(key="cx_name").set_value("Retail")
    at.checkbox(key="cx_strip").uncheck()
    at.slider(key="cx_enum_max").set_value(20).run()
    _open(at, "tables")
    _open(at, "new")
    assert at.text_input(key="cx_name").value == "Retail"
    assert at.checkbox(key="cx_strip").value is False
    assert at.slider(key="cx_enum_max").value == 20
