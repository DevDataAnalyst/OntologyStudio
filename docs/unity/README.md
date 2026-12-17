# Unity Ontology features in Ontology Studio

Databricks introduced **Unity Ontology** in December 2026: an open, governed context layer in Unity Catalog that every AI
agent can use ([announcement](https://www.databricks.com/blog/introducing-unity-ontology-open-governed-context-layer-enterprise-ai),
[Ontology Manager](https://www.databricks.com/blog/introducing-ontology-manager-control-plane-your-enterprise-ontology)).
This page maps each of its features to Ontology Studio. The new code lives in `modules/unity/`, the
**🧭 Ontology Manager** tab (`modules/unity_ui.py`) and the MCP server app (`mcp_server/`). How to deploy it is in
[deploy-plan.md](deploy-plan.md).

## Feature map

| Unity Ontology feature | In Ontology Studio | Where |
|---|---|---|
| **Modeled knowledge**: Domains, Pages, Metric Views, certified assets | Already there: domains and subdomains, governed pages, metric views, certification (draft / certified / deprecated), UC tags | 🏠 Domains, 📚 Knowledge, 📐 Metric views |
| **Learned knowledge**: Ontology Snippets from queries | Already there: snippets mined from `system.query.history` and query logs, with authority scores | 📚 Knowledge |
| Snippets from **documents** and artifacts | **New**: definitions in Markdown, text, PDF and CSV glossaries become document snippets with file and line provenance; promote one to a Page in one click | 🧭 › 🔌 Sources · `unity/documents.py` |
| **OntoRank**: rank learned and governed knowledge, governed first, most relevant per question | **New**: one index over pages, metrics, tables, rules, actions, query and document snippets; score = relevance × (0.5 + authority); certified pages > certified metrics > tables > drafts > learned; feedback nudges ranking | 🧭 › 🔎 Search · `unity/knowledge.py` |
| **Ontology Manager · Domain view**: learned and governed side by side, traceable, plus unassigned knowledge | **New** | 🧭 › 🗺️ Explore |
| **Health metrics**: conversations, conversations that needed / cited the ontology, per domain, most cited, top contributors | **New**: Ask now records what OntoRank retrieved and what the final SQL cited; agent feedback counts too | 🧭 › 💓 Health |
| **Insights**: domains to create, assets to add, assets to share more widely, knowledge gaps, with estimated monthly conversations; accept / dismiss | **New** | 🧭 › 💡 Insights |
| **Source management**: status of every source and pipeline, skipped and failed items | **New**: every ingestion (query history, logs, documents, glossaries, imports, MCP inbox, Databricks pages) logs a run | 🧭 › 🔌 Sources |
| **Delegated stewardship** by domain; curators | **New**: stewards per domain (inherited by subdomains), curators, optional enforcement on publishing | 🧭 › 🛡️ Stewardship |
| **Agent-assisted authoring** (Genie Code proposes domains, drafts pages) | **New**: the Foundation Model proposes a domain structure from a brief and drafts pages from text or a document; you edit and apply | 🧭 › ✍️ Authoring |
| **Draft review** of pages agents wrote | **New**: agent drafts arrive in the inbox; certify, keep or reject (stewards only when enforced) | 🧭 › 🤖 Agents |
| **MCP tools**: `ontology_search`, `ontology_get_asset_info`, `ontology_list_domains`, `ontology_create_page`, `ontology_submit_feedback` | **New**: same five tools plus `ontology_list_actions`, served by the `mcp-ontology-studio` app | `mcp_server/`, `unity/service.py` |
| Every request **evaluated against the caller's access**; snippets **inherit source permissions**; drafts visible to their owner | **New**: results filtered by what the caller's forwarded token can read in Unity Catalog; withheld items are audited | `unity/knowledge.py`, `mcp_server/server.py` |
| **Provenance** on every returned item | **New**: source, author / certifier, time, query uses, file and line | all results |
| **Unity Gateway**: which agents connect, audit, read-only policy | **Partly**: allow-list of agent names, read-only switch, an audit record per call, per-agent usage view. Model routing, rate limits and cost guardrails stay with Databricks (AI Gateway) | `ALLOWED_AGENTS`, `READ_ONLY`, 🤖 Agents |
| **Ontology Management API / ontology as code**: manage domains and pages, bulk-import glossaries, PR review, deployment pipelines | **New**: bundle of `domains.yaml`, `stewards.yaml`, `actions.yaml`, `benchmarks.yaml`, `assignments.yaml`, `pages/*.md`; CLI `python -m modules.unity export / validate / apply`; glossary CSV import | 🧭 › 🔁 Interchange · `unity/interchange.py` |
| Sync with **Databricks Pages API** (`/api/2.0/knowledge/pages`) | **New**: push certified pages as PUBLISHED and drafts as DRAFT, pull pages back; domains mapped to Databricks domain ids | 🧭 › ☁️ Unity sync · `unity/databricks.py` |
| Import / export **RDF, OWL, OKF, Ossie** | **New**: RDF Turtle, OWL RDF/XML, JSON-LD, OKF 0.3 bundles (export, import, structural validation); Apache Ossie was already there | 🧭 › 🔁 Interchange, 🧩 Apache Ossie |
| **Actions** (upcoming in Databricks): register business operations | **New**: actions with kind (job, endpoint, SQL, URL, manual), inputs, approval flag; agents list them but never run them | 🧭 › ⚡ Actions |
| **Drift detection** (upcoming): benchmark against your own questions | **New**: golden questions with expected SQL, runs compare result sets, accuracy over time, regressions named | 🧭 › 📏 Drift |
| **Unity Search** over Google Drive, SharePoint, Confluence, Jira, Workday | **Not built**: these connectors belong to the Databricks platform. Upload documents instead, or let agents bring them in through `ontology_create_page` | — |
| Ontology Manager **graph view** (upcoming) | Already covered by 🕸️ Network and 🧬 Lineage | — |

## Data model

Everything is stored in the ontology dict and saved with each version, and it travels through the Apache Ossie studio
extension: `doc_snippets`, `stewards`, `curators`, `stewardship_enforced`, `sources`, `ingest_runs`, `actions`,
`benchmarks`, `agent_feedback`, `agent_audit`, `insights_dismissed`, `databricks_domains`.

Agents never write to the model. The MCP server writes one JSON file per contribution to
`<ONTOLOGY_STORE>/<model>/agent_inbox/`, and **🤖 Agents › Merge agent inbox** brings drafts, feedback and audit
records in. Merging twice is safe.

## Try it locally

```bash
pip install -r requirements.txt
streamlit run app.py                      # build a model, then open 🧭 Ontology Manager
python -m pytest tests/test_unity.py      # 25 tests
python -m modules.unity export model.ossie.yaml ontology/    # ontology as code
ONTOLOGY_STORE=./store ONTOLOGY_MODEL=northwind python mcp_server/app.py   # MCP at http://localhost:8000/mcp
```

Samples: `samples/unity/northwind_business_glossary.md` (documents) and `samples/unity/northwind_glossary.csv`
(glossary import).
