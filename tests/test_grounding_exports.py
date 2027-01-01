"""Evidence-checked enrichment, the AI answer cache, the export loss report, graph exports and the
plain-English schema reader (ideas from Ontology Anything)."""
import csv
import io
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import yaml

from modules import graph_export as ge
from modules import grounding, llm_cache, llm_enrich, loss_report as lr, ossie, plain_schema as ps, review

ROOT = Path(__file__).resolve().parents[1]
DOCS = {"glossary.md": "# Retail glossary\n\nA *customer* is any person or company that has bought from us at "
                       "least once.\n\n| Segment | Meaning |\n|---|---|\n| SMB | Small and medium business |\n\n"
                       "Net revenue is the sum of net amount over all sales lines.\n"}


def retail():
    return yaml.safe_load((ROOT / "samples/retail_star.ontology.yaml").read_text())


# --------------------------------------------------------------------------- #
# Evidence check
# --------------------------------------------------------------------------- #
def test_locate_exact_fuzzy_and_missing():
    text = DOCS["glossary.md"]
    hit = grounding.locate("A customer is any person or company that has bought from us at least once.", text)
    assert hit["match"] == "exact" and hit["line"] == 3                     # markdown emphasis ignored
    fuzzy = grounding.locate("customer is any person or company who has bought from us at least once", text)
    assert fuzzy and fuzzy["match"] == "fuzzy"
    assert grounding.locate("A customer is anyone who visits the website", text) is None
    assert grounding.locate("customer", text) is None                       # one word proves nothing
    assert grounding.locate("any person or company that has bought from", "anyperson or company") is None
    assert grounding.find("Net revenue is the sum of net amount over all sales lines", DOCS)["file"] == "glossary.md"


def reply_with_claims():
    return {
        "classes": {
            "Customer": {"description": "Any person or company that has bought from us at least once.",
                         "provenance": "docs/glossary.md",
                         "evidence": "A customer is any person or company that has bought from us at least once."},
            "Product": {"description": "Everything we sell, including services.", "provenance": "docs/glossary.md",
                        "evidence": "Products include all goods and services we sell."},
            "Region": {"description": "A sales region.", "synonyms": ["territory"]},
        },
        "metrics": [
            {"name": "net_revenue", "description": "Net revenue", "base_class": "Sale", "sql": "SUM(net_amount)",
             "provenance": "docs/glossary.md",
             "evidence": "Net revenue is the sum of net amount over all sales lines."},
            {"name": "avg_quantity", "description": "Average units", "base_class": "Sale", "sql": "AVG(quantity)",
             "provenance": "llm"},
            {"name": "not_a_metric", "description": "x", "base_class": "Sale", "sql": "net_amount * 2",
             "provenance": "docs/glossary.md", "evidence": "Net revenue is the sum of net amount over all sales lines."},
        ],
    }


def test_enrich_keeps_only_what_the_documents_prove(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_CACHE_DIR", str(tmp_path))
    llm_cache.clear(memory_only=True)
    onto = retail()
    monkeypatch.setattr(llm_enrich, "chat", lambda system, user, **k: json.dumps(reply_with_claims()))
    llm_enrich.enrich(onto, DOCS)
    c = onto["classes"]
    assert c["Customer"]["description"].startswith("Any person") and c["Customer"]["evidence"]["line"] == 3
    assert "docs/glossary.md" in c["Customer"]["provenance"]
    assert not c["Product"].get("description")                              # quote not in the document: held
    assert c["Region"]["description"] == "A sales region." and "llm" in c["Region"]["provenance"]
    names = {m["name"]: m for m in onto["metrics"]}
    assert names["net_revenue"]["evidence"]["file"] == "glossary.md"
    assert "avg_quantity" not in names and "not_a_metric" not in names
    held = {(h["kind"], h["target"]): h for h in onto["held"]}
    assert held[("class", "Product")]["reason"] == "quote_not_found"
    assert held[("metric", "avg_quantity")]["reason"] == "no_evidence"
    assert held[("metric", "not_a_metric")]["reason"] == "not_aggregate"
    assert onto["ontology"]["last_enrichment"] == {"merged": 3, "proven": 2, "held": 3}

    # the review queue shows them; accepting merges as the reviewer's decision, dismissing drops them
    q = {i["id"]: i for i in review.build_queue(onto) if i["type"] == "held"}
    assert len(q) == 3 and all(i["title"].startswith("Unproven") for i in q.values())
    hid = held[("metric", "avg_quantity")]["id"]
    assert grounding.accept(onto, hid, "ana") == "metric avg_quantity"
    m = next(m for m in onto["metrics"] if m["name"] == "avg_quantity")
    assert m["provenance"] == "llm+approved:ana" and "evidence" not in m
    review.dismiss(onto, f"held:{held[('class', 'Product')]['id']}")
    assert [h["target"] for h in onto["held"]] == ["not_a_metric"]
    assert grounding.summary(onto)["proven"] == 2


def test_evidence_kept_when_only_synonyms_change_and_counts_add_up(monkeypatch):
    onto = retail()
    onto["classes"]["Customer"]["description"] = "Written by a person."
    quote = "A customer is any person or company that has bought from us at least once."
    replies = [{"classes": {"Customer": {"synonyms": ["buyer"], "provenance": "docs/glossary.md", "evidence": quote}}},
               {"metrics": [{"name": "m", "base_class": "Sale", "sql": "SUM(quantity)", "provenance": "llm"}]}]
    replies.insert(1, {**replies[0], **replies[1]})                         # the same metric proposed twice
    monkeypatch.setattr(llm_enrich, "chat", lambda system, user, **k: json.dumps(replies.pop(0)))
    llm_enrich.enrich(onto, DOCS, batch_size=2)                              # 6 classes -> 3 batches
    assert onto["classes"]["Customer"]["evidence"]["file"] == "glossary.md"
    assert onto["ontology"]["last_enrichment"] == {"merged": 1, "proven": 1, "held": 1}


def test_proposals_that_change_nothing_are_not_held():
    onto = retail()
    onto["classes"]["Customer"]["description"] = "Written by a person."
    llm_enrich._merge(onto, {"classes": {"Customer": {"description": "x", "provenance": "docs/nope.md",
                                                      "evidence": "not there at all"}}}, {})
    assert not onto.get("held")


def test_llm_cache_and_replay(monkeypatch, tmp_path):
    monkeypatch.setenv("LLM_CACHE_DIR", str(tmp_path))
    llm_cache.clear(memory_only=True)
    calls = []
    assert llm_cache.cached_call("ep", "sys", "user", 100, lambda: calls.append(1) or "answer") == "answer"
    assert llm_cache.cached_call("ep", "sys", "user", 100, lambda: calls.append(1) or "other") == "answer"
    assert len(calls) == 1 and llm_cache.size() == 1
    llm_cache.clear(memory_only=True)                                       # survives a restart: read from disk
    assert llm_cache.cached_call("ep", "sys", "user", 100, lambda: "fresh") == "answer"
    monkeypatch.setenv("LLM_REPLAY_ONLY", "1")
    with pytest.raises(llm_cache.CacheMiss):
        llm_cache.cached_call("ep", "sys", "a new prompt", 100, lambda: "never")
    monkeypatch.delenv("LLM_REPLAY_ONLY")
    monkeypatch.setenv("LLM_CACHE", "off")
    assert llm_cache.cached_call("ep", "sys", "user", 100, lambda: "live") == "live"


# --------------------------------------------------------------------------- #
# Exports and the loss report
# --------------------------------------------------------------------------- #
def test_graph_exports_read_back():
    onto = retail()
    mm = ge.to_mermaid(onto)
    assert mm.startswith("erDiagram") and "Sale }o--|| Customer" in mm
    assert "m_sale_count -.-> Sale" in ge.to_mermaid(onto, "flow")
    root = ET.fromstring(ge.to_graphml(onto))
    ns = "{http://graphml.graphdrawing.org/xmlns}"
    assert len(list(root.iter(f"{ns}node"))) == 6 + len(onto["metrics"])
    files = ge.to_neo4j_csv(onto)
    rels = list(csv.DictReader(io.StringIO(files["relationships.csv"])))
    assert {r[":TYPE"] for r in rels} >= {"HAS_CUSTOMER", "MEASURES"}
    assert sum(r[":TYPE"] != "MEASURES" for r in rels) == len(ge.edges(onto)) == 5


def test_loss_report_measures_each_format():
    onto = retail()
    onto["classes"]["Customer"]["description"] = "One row per customer."
    onto["classes"]["Customer"]["evidence"] = {"file": "g.md", "line": 1, "quote": "q"}
    onto["value_meanings"] = [{"class": "Customer", "property": "segment", "values": {"SMB": "Small business"}}]
    rep = lr.report(onto)
    by = {t["key"]: t for t in rep["targets"]}
    assert all(t["error"] is None for t in rep["targets"]), [t["error"] for t in rep["targets"]]
    assert rep["source"]["concepts"] == 6 and rep["source"]["code_meanings"] == 1
    assert by["ossie_ext"]["kept"]["concepts"] == 6 and by["ossie_ext"]["kept"]["metrics"] == 6
    assert by["rdf"]["kept"]["join_conditions"] == 0                   # RDF keeps the ends, not the join
    assert by["mermaid"]["kept"]["metrics"] == 0 and by["neo4j"]["kept"]["metrics"] == 6
    assert by["power_bi"]["kept"]["relationships"] == 5
    rows = {r["What"]: r for r in lr.table(rep)}
    assert rows["Relationships"]["Mermaid ER diagram"] == "✓ all"
    assert rows["Rules"]["GraphML"] == "—"
    assert "| Concepts (tables) | 6 |" in lr.markdown(rep)


# --------------------------------------------------------------------------- #
# Plain English
# --------------------------------------------------------------------------- #
def test_plain_english_becomes_a_valid_ossie_model():
    doc, notes = ps.parse(ps.EXAMPLE + "\nThis line means nothing to the reader", "main.sales", "Sales")
    ds = {d["name"]: d for d in doc["datasets"]}
    assert set(ds) == {"Customer", "Order", "Product", "WholesaleCustomer", "OrderProduct"}
    assert ds["Customer"]["primary_key"] == ["email"] and ds["Customer"]["source"] == "main.sales.customers"
    assert ds["Customer"]["ai_context"]["synonyms"] == ["buyers", "clients"]
    tier = next(f for f in ds["Customer"]["fields"] if f["name"] == "tier")
    assert "gold, silver, bronze" in tier["description"]
    assert next(f for f in ds["Order"]["fields"] if f["name"] == "placed_date")["dimension"] == {"is_time": True}
    assert ds["Product"]["primary_key"] == ["sku"]                          # links read after every field
    rels = {(r["from"], r["to"]): r for r in doc["relationships"]}
    assert rels[("Order", "Customer")]["from_columns"] == ["customer_email"]
    assert ("OrderProduct", "Product") in rels
    sql = {m["name"]: m["expression"]["sql"] for m in doc["metrics"]}
    assert sql["revenue"] == "SUM(Order.total)" and "NULLIF(COUNT(Order.order_id), 0)" in sql["average_order_value"]
    assert any("Could not read" in n for n in notes)
    rep = ossie.validate_document(doc)
    assert not [f for f in rep.findings if f.severity == "error"]
    onto = ossie.to_ontology(doc, "sales.ossie.yaml")
    assert onto["object_properties"] and len(onto["metrics"]) == 3


def test_plain_english_links_and_metric_errors():
    doc, notes = ps.parse("Each Employee belongs to one Department.\nA Department has a name.\n"
                          "An Employee has a hire date and a salary (in CAD).\n"
                          "Headcount is the number of distinct Employees.\nBonus is the sum of Employee bonus.")
    emp = {f["name"]: f for d in doc["datasets"] if d["name"] == "Employee" for f in d["fields"]}
    assert "department_id" in emp and emp["salary"]["datatype"] == "Decimal"
    assert doc["metrics"][0]["expression"]["sql"] == "COUNT(DISTINCT Employee.employee_id)"
    assert any("no field" in n for n in notes)
