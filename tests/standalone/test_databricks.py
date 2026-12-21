"""Unity Catalog in, metric views out: scan -> compile -> plan -> apply -> plan, against a fake warehouse."""
from __future__ import annotations

import pytest
from fake_warehouse import FakeFiles, FakeWarehouse

from ontostudio import compilers
from ontostudio.compilers import CREATE, DROP, REPLACE, SET, UNCHANGED, StalePlan
from ontostudio.connectors import Cancelled, ScanContext, UnityCatalogConnector
from ontostudio.connectors.databricks_sql import AuthError, DatabricksRunner, WarehouseRef, resolve_secret
from ontostudio.core import ScanOptions, build_model, to_ossie

TARGET = {"catalog": "shop", "schema": "sales"}


def scan(wh):
    opts = ScanOptions(profile=False)
    res = UnityCatalogConnector(wh).scan({"schemas": ["shop.sales"]}, opts, ScanContext())
    onto = build_model(res.schema, opts, lineage=res.lineage, joins=res.joins)
    doc, _, _ = to_ossie(onto)
    return onto, doc


@pytest.fixture
def setup():
    wh = FakeWarehouse()
    onto, doc = scan(wh)
    return wh, FakeFiles(), onto, doc, compilers.get("databricks_metric_views")


def test_connector_reads_keys_and_classifies(setup):
    _, _, onto, _, _ = setup
    roles = {c: v["role"] for c, v in onto["classes"].items()}
    assert roles == {"Order": "fact", "Customer": "dimension", "Product": "dimension"}
    assert onto["classes"]["Order"]["source_fqn"] == "shop.sales.fact_orders"
    assert len(onto["object_properties"]) >= 2          # the two declared foreign keys


def test_connector_caps_the_selection_and_reports_capabilities():
    c = UnityCatalogConnector(FakeWarehouse())
    assert c.has("lineage") and c.has("query_history") and c.has("profile")
    assert len(c.expand(["shop.sales"], 2)) == 2
    with pytest.raises(ValueError):
        c.expand(["just_a_name"], 10)


def test_scan_can_be_cancelled():
    ctx = ScanContext()
    ctx.cancel_event.set()
    with pytest.raises(Cancelled):
        UnityCatalogConnector(FakeWarehouse()).scan({"schemas": ["shop.sales"]}, ScanOptions(profile=False), ctx)


def test_compile_makes_a_metric_view_and_files(setup):
    _, _, onto, doc, comp = setup
    res = comp.compile(doc, onto, TARGET, "v1")
    kinds = [a.kind for a in res.artifacts]
    assert res.deployable and kinds[0] == "volume"
    mv = next(a for a in res.artifacts if a.kind == "metric_view")
    assert mv.target == "shop.sales.order_metrics"
    assert "WITH METRICS" in mv.sql and "version: '1.1'" in mv.body
    assert {a.target.rsplit("/", 1)[-1] for a in res.artifacts if a.kind == "file"} == {"v1.ossie.yaml", "latest.ossie.yaml"}
    assert {t["key"] for t in res.loss["targets"]} == {"ossie_ext", "metric_views"}


def test_preflight_blocks_bad_names(setup):
    _, _, onto, doc, comp = setup
    res = comp.compile(doc, onto, {"catalog": "shop; DROP", "schema": "sales"}, "v1")
    assert not res.deployable and "not a valid Unity Catalog name" in res.preflight[0]


def test_plan_apply_replan_is_idempotent(setup):
    wh, files, onto, doc, comp = setup
    res = comp.compile(doc, onto, TARGET, "v1")
    plan = comp.plan(res, comp.read_live(wh, res, files))
    assert plan.counts().get(CREATE) and not plan.counts().get(UNCHANGED)
    assert "CREATE OR REPLACE VIEW" in plan.script()
    fresh, out = comp.apply(plan.fingerprint, res, wh, files)
    assert out.ok, out.steps
    assert "shop.sales.order_metrics" in wh.views and "semantic_models" in wh.volumes
    assert files.read("/Volumes/shop/sales/semantic_models/sales/latest.ossie.yaml")
    assert "deployments.json" in " ".join(files.files)
    prev = {"fingerprints": out.fingerprints, "metric_views": list(out.fingerprints)}
    again = comp.plan(res, comp.read_live(wh, res, files), prev)
    assert set(again.counts()) == {UNCHANGED}, again.counts()


def test_apply_refuses_a_stale_plan(setup):
    wh, files, onto, doc, comp = setup
    res = comp.compile(doc, onto, TARGET, "v1")
    plan = comp.plan(res, comp.read_live(wh, res, files))
    wh.table_comments["shop.sales.fact_orders"] = "changed by someone else"      # the target moves
    wh.volumes.add("semantic_models")
    with pytest.raises(StalePlan):
        comp.apply(plan.fingerprint, res, wh, files)
    assert not wh.statements


def test_changed_definition_is_replaced_and_removed_view_dropped(setup):
    wh, files, onto, doc, comp = setup
    res = comp.compile(doc, onto, TARGET, "v1")
    _, out = comp.apply(comp.plan(res, comp.read_live(wh, res, files)).fingerprint, res, wh, files)
    prev = {"fingerprints": out.fingerprints, "metric_views": list(out.fingerprints)}
    # a new version without the fact's measures: the view definition changes
    onto["metrics"] = [m for m in onto.get("metrics") or [] if "count" in m["name"]]
    doc2, _, _ = to_ossie(onto)
    res2 = comp.compile(doc2, onto, TARGET, "v2")
    p2 = comp.plan(res2, comp.read_live(wh, res2, files), prev)
    ops = {(a.kind, a.op) for a in p2.actions}
    assert ("metric_view", REPLACE) in ops or ("metric_view", UNCHANGED) in ops
    assert ("tag", SET) in ops                                       # new version tag
    # pretend an older deploy of this model made a view the model no longer has
    wh.objects["shop.sales.old_metrics"] = "METRIC_VIEW"
    prev["metric_views"].append("shop.sales.old_metrics")
    p3 = comp.plan(res2, comp.read_live(wh, res2, files), prev)
    drops = [a for a in p3.actions if a.op == DROP]
    assert [a.target for a in drops] == ["shop.sales.old_metrics"]
    assert "DROP VIEW IF EXISTS `shop`.`sales`.`old_metrics`" == drops[0].sql


def test_existing_object_not_deployed_by_model_is_flagged(setup):
    wh, files, onto, doc, comp = setup
    wh.objects["shop.sales.order_metrics"] = "METRIC_VIEW"
    res = comp.compile(doc, onto, TARGET, "v1")
    plan = comp.plan(res, comp.read_live(wh, res, files))
    mv = next(a for a in plan.actions if a.kind == "metric_view")
    assert mv.op == REPLACE and "did not deploy before" in mv.reason


def test_failed_statement_uses_fallback_then_reports(setup):
    wh, files, onto, doc, comp = setup
    res = comp.compile(doc, onto, TARGET, "v1")
    plan = comp.plan(res, comp.read_live(wh, res, files))
    wh.fail_on = ["WITH METRICS"]
    _, out = comp.apply(plan.fingerprint, res, wh, files)
    assert not out.ok
    failed = [s for s in out.steps if s.status == "failed"]
    assert [s.kind for s in failed] == ["metric_view"] and "PERMISSION_DENIED" in failed[0].message


def test_runner_modes_and_secret_refs(monkeypatch, tmp_path):
    ref = WarehouseRef.from_config({"host": "https://adb-1.azuredatabricks.net/", "warehouse_id": "abc"})
    assert ref.host == "adb-1.azuredatabricks.net" and ref.http_path == "/sql/1.0/warehouses/abc"
    with pytest.raises(AuthError):
        DatabricksRunner(ref, "user", token=None)
    seen = {}
    DatabricksRunner(ref, "user", token="u-tok", connect=lambda r, t: seen.setdefault("t", t))._conn()
    assert seen["t"] == "u-tok"
    monkeypatch.setenv("DEPLOY_TOKEN", "s-tok")
    r = DatabricksRunner(ref, "service", secret_ref="env:DEPLOY_TOKEN", connect=lambda r, t: t)
    assert r._conn() == "s-tok" and r.identity == "secret"
    f = tmp_path / "tok"
    f.write_text("file-tok\n")
    assert resolve_secret(f"file:{f}") == "file-tok"
    with pytest.raises(AuthError):
        resolve_secret("vault:x")
