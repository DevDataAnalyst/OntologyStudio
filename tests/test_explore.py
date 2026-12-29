"""Business glossary + Quick Insights: plain names, splits, SQL on real data, result checks and the two pages."""
import datetime as dt
import pathlib
import sqlite3

import pytest
import yaml
from streamlit import util
from streamlit.testing.v1 import AppTest

from modules import explore as ex
from modules import review as rv
from modules.ontology_builder import refresh_index

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = str(ROOT / "app.py")
DB = ROOT / "samples" / "retail_star.db"


@pytest.fixture()
def onto():
    return refresh_index(yaml.safe_load((ROOT / "samples" / "retail_star.ontology.yaml").read_text()))


def run(sql):
    con = sqlite3.connect(DB)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


# --------------------------------------------------------------------------- names in plain words
def test_metric_labels_and_formulas(onto):
    m = {x["name"]: x for x in onto["metrics"]}
    assert ex.metric_label(m["sum_net_amount"], onto) == "Net amount"
    assert ex.metric_label(m["avg_discount_pct"], onto) == "Average discount pct"
    assert ex.metric_label(m["sale_count"], onto) == "Number of sales"
    assert ex.metric_formula(onto, m["sum_net_amount"]) == "Adds up net amount over every sale."
    assert ex.metric_formula(onto, m["sale_count"]) == "Counts sales."
    assert ex.agg_kind("COUNT(DISTINCT customer_key)") == ("count_distinct", "customer_key")
    assert ex.agg_kind("SUM(a) / SUM(b)") == ("other", None)


def test_money_metrics_come_first(onto):
    assert ex.measures(onto)[0]["name"] == "sum_net_amount"


def test_concepts_describe_themselves(onto):
    assert ex.describe(onto, "Sale") == ("Something that happens or is recorded: each record is one sale. Each sale "
                                         "has one customer. Each sale has one product. Each sale has one order date.")
    assert ex.describe(onto, "StoreVisit").endswith("Each store visit has one customer.")
    assert ex.a("order") == "an order" and ex.a("sale") == "a sale"
    assert ex.central(onto) == "Customer"


# --------------------------------------------------------------------------- splits never fan out
def test_splits_follow_to_one_links_only(onto):
    sp = {s["id"]: s for s in ex.splits(onto, "Sale")}
    assert list(sp)[:2] == ["Date.fullDate.month", "Date.fullDate.year"]
    assert sp["Date.fullDate.month"]["label"] == "Month of order date"
    assert sp["Region.regionName"]["label"] == "Region name"
    assert [e["to"] for e in sp["Region.regionName"]["hops"]] == ["Customer", "Region"]
    assert all(s["class"] != "StoreVisit" for s in sp.values())     # Sale -> StoreVisit is one-to-many
    assert not ex.splits(onto, "Region") or all(s["class"] == "Region" for s in ex.splits(onto, "Region"))


@pytest.mark.parametrize("sid", ["Date.fullDate.month", "Customer.segment", "Region.regionName"])
def test_split_adds_up_on_real_data(onto, sid):
    m = ex.find_metric(onto, "sum_net_amount")
    s = ex.find_split(onto, "Sale", sid)
    q = ex.build(onto, m, s, "sqlite")
    assert "LEFT JOIN" in q["sql"] or not s["hops"]
    rows, total = run(q["sql"]), run(q["total_sql"])[0][0]
    checks = ex.check(onto, m, s, rows, total)
    assert checks[0]["tag"] == "Match"
    assert all(c["level"] != "warn" for c in checks)


def test_filter_limits_the_split(onto):
    m = ex.find_metric(onto, "sale_count")
    s = ex.find_split(onto, "Sale", "Product.category")
    f = ex.find_split(onto, "Sale", "Customer.segment")
    values = [r[0] for r in run(ex.values_sql(onto, "Sale", f, "sqlite"))]
    assert values == ["Corporate", "Retail", "SMB"]
    q = ex.build(onto, m, s, "sqlite", {"split": f, "values": ["Retail"]})
    assert q["total_sql"] is None and "WHERE dim_customer.segment IN ('Retail')" in q["sql"]
    everyone = sum(v for _, v in run(ex.build(onto, m, s, "sqlite")["sql"]))
    assert 0 < sum(v for _, v in run(q["sql"])) < everyone


def test_databricks_sql_uses_date_format(onto):
    m = ex.find_metric(onto, "sum_net_amount")
    q = ex.build(onto, m, ex.find_split(onto, "Sale", "Date.fullDate.year"), "databricks")
    assert "date_format(dim_date.full_date, 'yyyy')" in q["sql"]


# --------------------------------------------------------------------------- checks of a result
def test_checks_catch_common_problems(onto):
    m = ex.find_metric(onto, "sum_net_amount")
    month = ex.find_split(onto, "Sale", "Date.fullDate.month")
    seg = ex.find_split(onto, "Sale", "Customer.segment")
    rows = [("2024-01", 100.0), ("2024-02", 110.0), ("2024-04", 105.0), ("2024-05", 20.0), (None, 5.0)]
    tags = {c["tag"] for c in ex.check(onto, m, month, rows, total=340.0, today=dt.date(2024, 3, 1))}
    assert {"Match", "Gaps", "Part period", "Future dates"} <= tags
    part = next(c for c in ex.check(onto, m, month, rows, 340.0) if c["tag"] == "Part period")
    assert part["group"] == "2024-05"
    assert ex.check(onto, m, seg, [("Retail", 80.0), ("SMB", 80.0)], total=100.0)[0]["tag"] == "Double counted"
    assert ex.check(onto, m, seg, [("Retail", 40.0)], total=100.0)[0]["tag"] == "Mismatch"
    neg = ex.check(onto, m, seg, [("Retail", 90.0), ("SMB", -10.0), ("Corp", 5.0)], total=85.0)
    assert {"Negative", "Check"} <= {c["tag"] for c in neg}
    assert ex.check(onto, m, seg, [("Retail", 50.0)], total=50.0, expected=60)[1]["tag"] == "Differs"
    avg = ex.find_metric(onto, "avg_discount_pct")
    assert ex.check(onto, avg, seg, [("Retail", .1), ("SMB", .2)], total=.15)[0]["tag"] == "Not additive"
    assert ex.check(onto, m, seg, [], total=0)[0]["tag"] == "Empty"


# --------------------------------------------------------------------------- data health
def test_health_on_real_data(onto):
    con = sqlite3.connect(DB)
    results = []
    for q in ex.health_queries(onto, "Customer", "sqlite"):
        cur = con.execute(q["sql"])
        row = dict(zip([c[0] for c in cur.description], cur.fetchone()))
        exs = [r[0] for r in con.execute(q["examples_sql"]).fetchall()] if q.get("examples_sql") else None
        results.append((q, row, exs))
    con.close()
    checks = ex.health(onto, "Customer", results)
    assert {"Unique", "Linked", "Used"} <= {c["tag"] for c in checks}
    visits = next(c for c in checks if "store visits" in c["text"])
    assert visits["level"] == "warn" and visits["text"].startswith("16 customers have no store visits (")


def test_health_reads_problems():
    onto = {"classes": {"A": {"label": "account", "identifier": [], "data_properties": {}}}, "object_properties": {}}
    out = ex.health(onto, "A", [({"kind": "unique"}, {"n": 10, "d": 8, "nulls": 1}, None),
                                ({"kind": "link", "to": "A"}, {"broken": 2, "empty": 0}, None)])
    assert [c["tag"] for c in out] == ["Duplicates", "Broken links"]
    assert out[0]["text"] == "1 accounts share an id with another and 1 have none."
    assert {c["tag"] for c in ex.static_health(onto, "A")} == {"No key", "Island"}


def test_flags_reach_the_review_queue(onto):
    onto["flags"] = [{"id": "1", "subject": "Net amount by month", "note": "May is too low", "by": "dev",
                      "at": "2026-12-29T10:00:00+00:00"}]
    item = next(i for i in rv.build_queue(onto) if i["type"] == "flagged")
    assert item["title"] == "Check Net amount by month" and "May is too low" in item["why"]
    title, body, _ = rv.draft_page(onto, item)
    assert title == "Net amount by month" and "May is too low" in body


def test_flags_survive_an_ossie_round_trip(onto):
    from modules import ossie
    onto["flags"] = [{"id": "1", "subject": "x", "note": "y"}]
    back = ossie.to_ontology(ossie.from_ontology(onto)[0])
    assert back.get("flags") == onto["flags"]


# --------------------------------------------------------------------------- the pages
def _page(onto, page, runner=True):
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["onto"] = onto
    if runner:
        at.session_state["runner"] = {"kind": "sqlite", "path": str(DB), "dialect": "sqlite"}
    at.run()
    at._page_hash = (getattr(util, "calc_hash", None) or util.calc_md5)(page)
    return at.run()


def test_quick_insights_page_draws_a_checked_chart(onto):
    at = _page(onto, "insights")
    assert not at.exception, at.exception
    text = " ".join(m.value for m in at.markdown)
    assert "Net amount by month of order date" in text
    assert "The groups add up to the net amount total" in text


def test_glossary_page_opens_on_the_central_concept(onto):
    at = _page(onto, "glossary")
    assert not at.exception, at.exception
    text = " ".join(m.value for m in at.markdown)
    assert "#### Customer" in text and "16 customers have no store visits" in text


@pytest.mark.parametrize("page", ["insights", "glossary"])
def test_pages_work_without_live_data(onto, page):
    at = _page(onto, page, runner=False)
    assert not at.exception, at.exception


def test_metrics_that_name_other_tables_are_left_out(onto):
    onto["metrics"].append({"name": "cross", "base_class": "Sale", "sql": "SUM(dim_customer.customer_key)"})
    onto["metrics"].append({"name": "own", "base_class": "Sale", "sql": "SUM(fact_sales.net_amount)"})
    names = [m["name"] for m in ex.measures(onto)]
    assert "cross" not in names and "own" in names


def test_capped_results_are_not_compared_with_the_total(onto):
    m = ex.find_metric(onto, "sum_net_amount")
    s = ex.find_split(onto, "Sale", "Customer.customerName")
    out = ex.check(onto, m, s, [("C1", 10.0), ("C2", 5.0)], total=1000.0, truncated=True)
    assert out[0]["tag"] == "Capped" and all(c["tag"] not in ("Mismatch", "Match") for c in out)
