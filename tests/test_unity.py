"""Unity Ontology features: OntoRank, document snippets, Ontology Manager, agent tools,
RDF / OWL / OKF / glossary interchange, ontology-as-code, drift and Databricks page sync.
Run: python -m pytest tests"""
import json
import pathlib
import sys

import pandas as pd
import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from modules import governance as gv  # noqa: E402
from modules.ossie import from_ontology, to_ontology  # noqa: E402
from modules.unity import authoring as au, benchmarks as bm, databricks as dbx, documents as docs  # noqa: E402
from modules.unity import interchange as ix, knowledge as kn, manager as mg  # noqa: E402
from modules.unity.service import OntologyService, apply_to  # noqa: E402

from tests.test_governance import learned, northwind  # noqa: E402

SAMPLES = ROOT / "samples" / "unity"


def model():
    onto = learned(northwind())
    gv.suggest_domains(onto)
    gv.inherit_metric_domains(onto)
    return onto


def with_page(onto, status="certified"):
    gv.upsert_page(onto, "Net revenue", "# Net revenue\n\nUnit price x quantity x (1 - discount). Freight excluded.",
                   domains=["Sales"], owner="ana", status=status, links=["class:OrderDetail"],
                   synonyms=["revenue", "net sales"], by="ana")
    return onto


# --------------------------------------------------------------------------- OntoRank
def test_index_covers_governed_and_learned_knowledge():
    onto = with_page(model())
    items = kn.index(onto)
    kinds = {i["kind"] for i in items}
    assert {"page", "class", "snippet"} <= kinds
    assert all(i["provenance"] is not None for i in items)
    assert all(0 <= i["authority"] <= 1 for i in items)


def test_certified_page_outranks_learned_snippets():
    onto = with_page(model())
    res = kn.search(onto, "net revenue by category")
    assert res, "search found nothing"
    assert res[0]["ref"].startswith("page:")
    learned_scores = [r["authority"] for r in res if r["tier"] == kn.TIER_LEARNED]
    assert all(a < 1.0 for a in learned_scores)


def test_deprecated_knowledge_is_never_returned():
    onto = with_page(model(), status="deprecated")
    assert not any(r["ref"].startswith("page:") for r in kn.search(onto, "net revenue"))


def test_permissions_filter_knowledge_built_on_unreadable_tables():
    onto = with_page(model())
    for c in onto["classes"].values():
        c["source_fqn"] = f"main.nw.{c['source_table'].replace(' ', '_').lower()}"
    blocked = onto["classes"]["OrderDetail"]["source_fqn"]
    res = kn.search(onto, "revenue discount quantity", can_read=lambda fq: fq != blocked, limit=30)
    assert all(blocked not in (r.get("tables") or []) for r in res)


def test_drafts_only_visible_to_owner():
    onto = with_page(model(), status="draft")
    assert any(r["kind"] == "page" for r in kn.search(onto, "net revenue", user="ana"))
    assert not any(r["kind"] == "page" for r in kn.search(onto, "net revenue", user="bob"))


def test_domain_scope_and_cite():
    onto = with_page(model())
    res = kn.search(onto, "net revenue", domain="Sales")
    assert res and all(set(r["domains"]) & gv.subdomains(onto, "Sales") for r in res)
    cited = kn.cite(onto, "net revenue", "SELECT SUM(UnitPrice*Quantity*(1-Discount)) FROM \"Order Details\"")
    assert any(c.startswith("page:") for c in cited)


# --------------------------------------------------------------------------- documents
def test_documents_become_snippets_and_promote_to_pages():
    onto = model()
    r = docs.learn(onto, [("glossary.md", (SAMPLES / "northwind_business_glossary.md").read_bytes())], author="ana")
    terms = {s["term"].lower() for s in onto["doc_snippets"]}
    assert r["added"] >= 6
    assert {"net revenue", "late order", "key account", "average order value"} <= terms
    s = next(x for x in onto["doc_snippets"] if x["term"].lower() == "discontinued product")
    assert "Product" in s["classes"]
    assert any(r["kind"] == "doc_snippet" for r in kn.search(onto, "key account"))
    pid = docs.promote_to_page(onto, s["id"], by="ana")
    assert gv.find_asset(onto, "page", pid)["provenance"].startswith("document:")
    assert s["status"] == "promoted"
    again = docs.learn(onto, [("glossary.md", (SAMPLES / "northwind_business_glossary.md").read_bytes())])
    assert again["added"] == 0 and s["status"] == "promoted"


def test_csv_glossary_learned_as_snippets():
    onto = model()
    r = docs.learn(onto, [("g.csv", (SAMPLES / "northwind_glossary.csv").read_bytes())])
    assert r["added"] == 3


# --------------------------------------------------------------------------- manager
def traces():
    return [
        {"id": "t1", "ts": "2026-12-01 10:00:00", "user": "ana", "mode": "ontology", "domain": "Sales",
         "question": "net revenue by country", "status": "ok", "feedback": "up",
         "assets": {"retrieved": ["page:net-revenue", "class:Order"], "cited": ["page:net-revenue"],
                    "sql_classes": ["Order", "OrderDetail"]}},
        {"id": "t2", "ts": "2026-12-02 10:00:00", "user": "bob", "mode": "ontology", "domain": "All",
         "question": "churn rate of key accounts", "status": "refused", "feedback": None,
         "assets": {"retrieved": [], "cited": []}},
        {"id": "t3", "ts": "2026-12-03 10:00:00", "user": "cy", "mode": "ontology", "domain": "All",
         "question": "key accounts churn last quarter", "status": "ok", "feedback": "down",
         "assets": {"retrieved": ["class:Customer"], "cited": [], "sql_classes": ["Customer"]}},
        {"id": "t4", "ts": "2026-12-03 11:00:00", "user": "cy", "mode": "baseline", "question": "x", "assets": {}},
    ]


def test_health_metrics():
    onto = with_page(model())
    h = mg.health(onto, traces())
    assert h["conversations"] == 3
    assert h["needed_ontology"] == 2 and h["cited_ontology"] == 1
    assert h["most_cited"][0]["ref"] == "page:net-revenue"
    sales = next(d for d in h["per_domain"] if d["domain"] == "Sales")
    assert sales["cited"] == 1
    assert any(c["person"] == "ana" for c in h["contributors"])


def test_insights_domains_gaps_and_accept():
    onto = northwind()                                     # no domains yet
    ins = mg.insights(onto, traces())
    types = {i["type"] for i in ins}
    assert "domain to create" in types
    assert any(i["type"] == "knowledge gap" and "churn" in i["title"] for i in ins)
    first = next(i for i in ins if i["type"] == "domain to create")
    msg = mg.accept_insight(onto, first, by="ana")
    assert first["action"]["domain"] in gv.domain_names(onto) and msg
    assert first["id"] not in {i["id"] for i in mg.insights(onto, traces())}
    gap = next(i for i in mg.insights(onto, traces()) if i["type"] == "knowledge gap")
    mg.accept_insight(onto, gap, by="ana")
    assert any(p["provenance"] == "insight:knowledge-gap" for p in onto["pages"])


def test_stewardship_is_delegated_and_inherited():
    onto = model()
    gv.upsert_domain(onto, "Online", parent="Sales")
    mg.set_stewards(onto, "Sales", ["ana"])
    assert mg.stewards_of(onto, "Online") == ["ana"]
    assert mg.can_publish(onto, "bob", ["Online"])         # open until enforced
    onto["stewardship_enforced"] = True
    assert mg.can_publish(onto, "ana", ["Online"])
    assert not mg.can_publish(onto, "bob", ["Online"])
    onto["curators"] = ["bob"]
    assert mg.can_publish(onto, "bob", ["Online"])


def test_sources_and_runs():
    onto = model()
    mg.record_run(onto, "documents", "glossary.md", processed=8)
    mg.record_run(onto, "documents", "glossary.md", processed=3, failed=1)
    rows = mg.sources_table(onto)
    assert rows[0]["runs"] == 2 and "partial" in rows[0]["status"]


def test_actions_registry_and_search():
    onto = model()
    mg.upsert_action(onto, "Approve refund", "Approve a customer refund up to the policy limit", kind="job",
                     target="jobs/123", inputs=["order_id", "amount"], domains=["Sales"], classes=["Order"])
    assert onto["actions"][0]["name"] == "approve_refund"
    assert kn.search(onto, "refund")[0]["ref"] == "action:approve_refund"
    with pytest.raises(ValueError):
        mg.upsert_action(onto, "Bad", "x", kind="sql", target="DROP TABLE x")


# --------------------------------------------------------------------------- agent tools
def test_agent_tools_round_trip_into_review():
    onto = with_page(model())
    inbox = []
    svc = OntologyService(onto, sink=inbox.append)
    res = svc.search("net revenue", user="ana", agent="claude")
    assert res["results"][0]["ref"] == "page:net-revenue"
    info = svc.get_asset_info("class:Order", user="ana", agent="claude")
    assert info["columns"] and info["relationships"]
    assert svc.list_domains()["domains"]
    out = svc.create_page("Key account", "A customer above 50k net revenue last fiscal year.", domain="Sales",
                          user="ana", agent="claude")
    assert out["state"] == "DRAFT"
    assert svc.create_page("x", "y", domain="Nope")["error"]
    fb = svc.submit_feedback(["page:net-revenue", "page:nope"], True, question="net revenue", user="ana", agent="claude")
    assert fb["recorded"] == 1 and fb["ignored_unknown_refs"] == ["page:nope"]
    n = mg.merge_contributions(onto, inbox)
    assert n["pages"] == 1 and n["feedback"] == 1 and n["audit"] >= 5
    assert mg.merge_contributions(onto, inbox) == {}            # idempotent
    assert mg.agent_drafts(onto)[0]["title"] == "Key account"
    assert mg.agent_usage(onto)[0]["agent"] == "claude"
    assert kn.feedback_scores(onto)["page:net-revenue"] > 0


def test_agent_tools_respect_read_only_allowlist_and_permissions():
    onto = with_page(model())
    for c in onto["classes"].values():
        c["source_fqn"] = f"main.nw.{c['source_table'].replace(' ', '_').lower()}"
    inbox = []
    svc = OntologyService(onto, sink=inbox.append, read_only=True, allowed_agents=["claude"])
    assert "error" in svc.create_page("t", "b", user="u", agent="claude")
    with pytest.raises(PermissionError):
        svc.search("revenue", agent="rogue")
    blocked = onto["classes"]["OrderDetail"]["source_fqn"]
    res = svc.search("unit price quantity discount", user="u", agent="claude", can_read=lambda t: t != blocked)
    assert res.get("withheld")
    assert "error" in svc.get_asset_info("class:OrderDetail", user="u", agent="claude", can_read=lambda t: t != blocked)
    mg.merge_contributions(onto, inbox)
    assert any(i["type"] == "share more widely" for i in mg.insights(onto, []))


def test_apply_to_sink():
    onto = model()
    svc = OntologyService(onto, sink=apply_to(onto))
    svc.create_page("Late order", "Shipped after required date.", user="ana", agent="genie")
    assert mg.agent_drafts(onto)


# --------------------------------------------------------------------------- authoring
def test_propose_domains_with_and_without_model():
    onto = northwind()
    prop = au.propose_domains(onto)
    assert prop and all(d["classes"] for d in prop)
    fake = lambda system, user, max_tokens=0: json.dumps({"domains": [  # noqa: E731
        {"name": "Commerce", "parent": None, "description": "Orders", "classes": ["Order", "OrderDetail", "Ghost"]},
        {"name": "Partners", "parent": "Commerce", "description": "", "classes": ["Supplier", "Shipper"]}]})
    prop = au.propose_domains(onto, "wholesale food distributor", chat_fn=fake)
    assert prop[0]["classes"] == ["Order", "OrderDetail"]
    au.apply_domains(onto, prop)
    assert gv.domain_path(onto, "Partners") == "Commerce/Partners"
    assert "Commerce" in onto["classes"]["Order"]["domains"]
    body = au.draft_page_from_text(onto, "Late order", "An order shipped after the required date is late.")
    assert "Late order" in body and "required date" in body


# --------------------------------------------------------------------------- interchange
def test_rdf_owl_round_trip():
    onto = with_page(model())
    ttl = ix.export_rdf(onto, "turtle")
    assert "owl:Class" in ttl and "skos:Concept" in ttl
    xml = ix.export_rdf(onto, "xml")
    assert "rdf:RDF" in xml
    fresh = model()
    for c in fresh["classes"].values():
        c["description"] = None
    onto["classes"]["Order"]["description"] = "A customer order"
    n = ix.import_rdf(fresh, ix.export_rdf(onto, "turtle"))
    assert n["classes_updated"] >= 5 and n["pages"] >= 1
    assert fresh["classes"]["Order"]["description"] == "A customer order"
    assert any(p["title"] == "Net revenue" and p["status"] == "certified" for p in fresh["pages"])
    n2 = ix.import_rdf(model(), xml)                            # RDF/XML read back too
    assert n2["classes_updated"] >= 5


def test_okf_round_trip_and_validation():
    onto = with_page(model())
    mg.upsert_action(onto, "Approve refund", "Approve a refund", domains=["Sales"])
    files = ix.export_okf(onto, "Northwind")
    assert files["index.md"].startswith("---\nokf_version: '0.3'")
    assert not ix.validate_okf(files)
    page = files["pages/net-revenue.md"]
    assert "type: Page" in page and "human:ana" in page
    fresh = model()
    n = ix.import_okf(fresh, files)
    assert n["classes_updated"] >= 5 and n["pages"] >= 2 and n["domains"] >= 1
    assert ix.validate_okf({"a.md": "---\ntype: X\n---\n[[wiki]]"})


def test_glossary_import():
    onto = model()
    r = ix.import_glossary(onto, (SAMPLES / "northwind_glossary.csv").read_text())
    assert r["pages"] == 3
    p = next(p for p in onto["pages"] if p["title"] == "Net revenue")
    assert p["status"] == "certified" and "net sales" in p["synonyms"] and p["domains"] == ["Sales"]
    with pytest.raises(ValueError):
        ix.import_glossary(onto, "a,b\n1,2\n")


def test_bundle_as_code_round_trip_and_ci_checks():
    onto = with_page(model())
    mg.set_stewards(onto, "Sales", ["ana"])
    mg.upsert_action(onto, "Approve refund", "x", domains=["Sales"])
    bm.add_question(onto, "net revenue by year", "SELECT 1")
    files = ix.export_bundle(onto)
    assert {"domains.yaml", "stewards.yaml", "actions.yaml", "pages/net-revenue.md"} <= set(files)
    assert not ix.validate_bundle(onto, files)
    fresh = northwind()
    n = ix.import_bundle(fresh, files)
    assert n["pages"] == 1 and fresh["stewards"]["Sales"] == ["ana"] and fresh["pages"][0]["id"] == "net-revenue"
    assert fresh["classes"]["Order"]["domains"]
    ix.import_bundle(fresh, files)                               # idempotent by page id
    assert len(fresh["pages"]) == 1
    bad = dict(files, **{"stewards.yaml": "stewards:\n  Nope: [x]\n"})
    assert any("unknown domain" in e for e in ix.validate_bundle(onto, bad))
    z = ix.zip_files(files, "bundle")
    assert ix.unzip_files(z).keys() == files.keys()


# --------------------------------------------------------------------------- drift
def test_benchmark_runs_and_drift():
    onto = model()
    bm.add_question(onto, "how many orders", "SELECT 3")
    bm.add_question(onto, "how many products", "SELECT 5")
    frames = {"SELECT 3": pd.DataFrame({"n": [3]}), "SELECT 5": pd.DataFrame({"n": [5]}),
              "SELECT 4": pd.DataFrame({"c": [4]})}
    execute = frames.__getitem__
    good = {"how many orders": "SELECT 3", "how many products": "SELECT 5"}
    r1 = bm.run(onto, lambda q, d: {"sql": good[q], "status": "ok"}, execute)
    assert r1["accuracy"] == 1.0
    r2 = bm.run(onto, lambda q, d: {"sql": "SELECT 4" if "orders" in q else good[q], "status": "ok"}, execute)
    assert r2["accuracy"] == 0.5
    d = bm.drift(onto)
    assert d["delta"] == -0.5 and d["regressed"] == ["how many orders"]
    assert bm.same_result(pd.DataFrame({"a": [1, 2]}), pd.DataFrame({"b": [2.0, 1.0]}))


# --------------------------------------------------------------------------- Databricks page sync
class FakeApi:
    def __init__(self):
        self.calls = []

    def do(self, method, path, query=None, body=None):
        self.calls.append((method, path, query, body))
        if method == "POST":
            return {"name": "pages/p1", **body}
        if method == "GET":
            return {"pages": [{"name": "pages/p9", "domain": "domains/d1", "display_name": "Freight ratio",
                               "body": "Freight / net revenue", "state": "PUBLISHED", "synonyms": ["freight %"]}]}
        return body


class FakeClient:
    def __init__(self):
        self.api_client = FakeApi()


def test_databricks_page_push_and_pull():
    onto = with_page(model())
    gv.upsert_page(onto, "Unmapped", "x", domains=["Customer"])
    rows = dbx.push_pages(onto, dry_run=True)
    assert {r["action"] for r in rows} == {"skipped"}
    onto["databricks_domains"] = {"Sales": "d1"}
    cl = FakeClient()
    rows = dbx.push_pages(onto, client=cl)
    created = next(r for r in rows if r["page"] == "net-revenue")
    assert created["action"] == "created" and onto["pages"][0]["databricks_name"] == "pages/p1"
    assert cl.api_client.calls[0][3]["state"] == "PUBLISHED" and cl.api_client.calls[0][3]["domain"] == "domains/d1"
    rows = dbx.push_pages(onto, ["net-revenue"], client=cl)
    assert rows[0]["action"] == "updated" and cl.api_client.calls[-1][0] == "PATCH"
    n = dbx.pull_pages(onto, dbx.list_remote(cl))
    assert n["created"] == 1
    p = next(p for p in onto["pages"] if p["title"] == "Freight ratio")
    assert p["status"] == "certified" and p["domains"] == ["Sales"]


# --------------------------------------------------------------------------- persistence
def test_unity_state_survives_the_ossie_round_trip():
    onto = with_page(model())
    mg.set_stewards(onto, "Sales", ["ana"])
    mg.upsert_action(onto, "Approve refund", "x", domains=["Sales"])
    docs.learn(onto, [("g.md", (SAMPLES / "northwind_business_glossary.md").read_bytes())])
    bm.add_question(onto, "q", "SELECT 1")
    doc, _ = from_ontology(onto)
    back = to_ontology(doc)
    if isinstance(back, tuple):
        back = back[0]
    assert back["stewards"] == {"Sales": ["ana"]}
    assert back["actions"][0]["name"] == "approve_refund"
    assert len(back["doc_snippets"]) == len(onto["doc_snippets"])
    assert back["benchmarks"]["questions"][0]["question"] == "q"


# --------------------------------------------------------------------------- MCP server
def test_mcp_server_exposes_the_tools():
    pytest.importorskip("mcp")
    import asyncio
    sys.path.insert(0, str(ROOT / "mcp_server"))
    from server import build
    onto = with_page(model())
    inbox = []
    srv = build(lambda: onto, inbox.append, check_access=False)

    async def go():
        names = {t.name for t in await srv.list_tools()}
        res = await srv.call_tool("ontology_search", {"query": "net revenue", "limit": 3})
        return names, res
    names, res = asyncio.run(go())
    assert {"ontology_search", "ontology_get_asset_info", "ontology_list_domains", "ontology_list_actions",
            "ontology_create_page", "ontology_submit_feedback"} <= names
    payload = res[1] if isinstance(res, tuple) else json.loads(res[0].text)
    payload = payload.get("result", payload)
    assert payload["results"][0]["ref"] == "page:net-revenue"
    assert inbox and inbox[0]["type"] == "audit"


# --------------------------------------------------------------------------- review fixes
def test_stewardship_enforced_on_every_certification_path():
    onto = with_page(model(), status="draft")
    mg.set_stewards(onto, "Sales", ["ana"])
    onto["curators"] = ["cur"]
    onto["stewardship_enforced"] = True
    with pytest.raises(PermissionError):
        gv.certify(onto, "class", "Order", "certified", by="bob")
    with pytest.raises(PermissionError):
        gv.upsert_page(onto, "Net revenue", "x", ["Sales"], status="certified", page_id="net-revenue", by="bob")
    gv.upsert_page(onto, "Net revenue", "x", ["Sales"], status="certified", page_id="net-revenue", by="ana")
    with pytest.raises(PermissionError):                       # editing certified knowledge needs a steward too
        gv.upsert_page(onto, "Net revenue", "y", ["Sales"], status="certified", page_id="net-revenue", by="bob")
    gv.certify(onto, "class", "Order", "draft", by="bob")      # unchanged status: not a publish
    gv.upsert_page(onto, "Scratch", "x", ["Sales"], by="bob")  # drafts stay open to everyone
    # imports fall back to draft instead of certifying, and a file cannot claim its certifier
    r = ix.import_glossary(onto, (SAMPLES / "northwind_glossary.csv").read_text(), by="bob")
    assert r["skipped"] == 1                                   # the certified "Net revenue" page is left alone
    files = ix.export_bundle(onto)
    files["domains.yaml"] = "domains: []\ncurators: [bob]\nstewardship_enforced: false\n"
    ix.import_bundle(onto, files, by="bob")
    assert onto["curators"] == ["cur"] and onto["stewardship_enforced"] is True
    assert mg.can_manage_stewardship(onto, "cur") and not mg.can_manage_stewardship(onto, "bob")


def test_benchmark_keeps_values_tied_to_columns():
    a = pd.DataFrame({"customer_id": [1], "revenue": [100]})
    assert not bm.same_result(a, pd.DataFrame({"customer_id": [100], "revenue": [1]}))
    assert bm.same_result(a, pd.DataFrame({"revenue": [100], "customer_id": [1]}))
    assert not bm.same_result(a, pd.DataFrame({"x": [100], "y": [1]}))


def test_mcp_fails_closed_without_a_token_and_reports_unsaved_writes():
    pytest.importorskip("mcp")
    sys.path.insert(0, str(ROOT / "mcp_server"))
    import server
    onto = with_page(model())
    for c in onto["classes"].values():
        c["source_fqn"] = f"main.nw.{c['source_table'].replace(' ', '_').lower()}"
    import asyncio
    srv = server.build(lambda: onto, lambda r: None, check_access=True)   # no forwarded token in this call
    res = asyncio.run(srv.call_tool("ontology_search", {"query": "orders customer net revenue", "limit": 20}))
    payload = res[1] if isinstance(res, tuple) else json.loads(res[0].text)
    payload = payload.get("result", payload)
    assert payload.get("withheld")
    assert all(not r.get("tables") for r in payload["results"])

    def broken(rec):
        if rec["type"] != "audit":
            raise OSError("volume not writable")
    svc = OntologyService(onto, sink=broken)
    assert "NOT saved" in svc.create_page("t", "b")["error"]
    assert "NOT recorded" in svc.submit_feedback(["page:net-revenue"], True)["error"]
    assert svc.search("net revenue")["results"]                 # audit trouble never breaks reads
