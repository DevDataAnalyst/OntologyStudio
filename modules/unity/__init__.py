"""
Unity Ontology features for Ontology Studio.

Databricks introduced Unity Ontology (Dec 2026): one open, governed context layer that every AI
agent can use. This package brings its ideas into the studio so they work on any model the
studio builds, on Databricks or locally:

  knowledge.py    one index over modeled knowledge (pages, metrics, tables, rules, actions) and
                  learned knowledge (query snippets, document snippets), ranked by OntoRank,
                  with provenance on every item and permission-aware filtering
  documents.py    learned knowledge from documents (Markdown, text, PDF, CSV glossaries)
  manager.py      the Ontology Manager control plane: domain view, health metrics, insights,
                  source management, delegated stewardship, agent contributions, actions
  authoring.py    agent-assisted authoring: propose a domain structure, draft pages from text
  benchmarks.py   golden question set and drift detection (accuracy over time)
  interchange.py  import / export: RDF, OWL, OKF 0.3, glossary CSV, ontology-as-code bundles
  service.py      the agent tools (ontology_search, ontology_get_asset_info, ontology_list_domains,
                  ontology_create_page, ontology_submit_feedback) used by the MCP server
  databricks.py   sync Pages with the Databricks Ontology Management API (/api/2.0/knowledge)

Everything is stored in the ontology dict, so it is versioned with the model and travels
through Apache Ossie (studio extension) like domains, pages and snippets already do.
"""
from __future__ import annotations

# keys this package adds to the ontology dict (saved with versions and in Ossie extensions)
MODEL_KEYS = ("doc_snippets", "stewards", "curators", "stewardship_enforced", "sources", "ingest_runs",
              "actions", "benchmarks", "agent_feedback", "agent_audit", "insights_dismissed",
              "databricks_domains")


def ensure(onto: dict) -> dict:
    """Add the keys an older ontology lacks (no-op when present)."""
    onto.setdefault("domains", [])
    onto.setdefault("pages", [])
    onto.setdefault("snippets", [])
    onto.setdefault("doc_snippets", [])
    onto.setdefault("stewards", {})
    onto.setdefault("curators", [])
    onto.setdefault("sources", [])
    onto.setdefault("ingest_runs", [])
    onto.setdefault("actions", [])
    onto.setdefault("benchmarks", {"questions": [], "runs": []})
    onto.setdefault("agent_feedback", [])
    onto.setdefault("agent_audit", [])
    onto.setdefault("insights_dismissed", [])
    onto.setdefault("databricks_domains", {})
    return onto
