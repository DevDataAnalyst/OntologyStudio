# Ontology Studio — complete rebuild prompt (target: `main` at PR #31)

> **How to use this document.** Give this whole file to an AI coding tool (Claude Code, Cursor, Copilot, Codex, Windsurf, Gemini CLI, …) as its task. It describes, in enough detail to rebuild from an empty folder, the Ontology Studio app exactly as it is on `main` after PR #31 (commit `05da3d3`, 2026-12-14). It covers architecture, every module, data model, every tab and control, the Apache Ossie spec support, the SAP BusinessObjects pipeline, the three bundled frontend components (D3, Svelvet, React Flow), theming, Databricks Apps deployment, configuration, CLI, tests and samples.
>
> **Ground rules for the AI tool**
> 1. Build in the order of [§27 Build plan](#27-build-plan-milestones-in-order). After each milestone run the tests of that milestone and keep them green.
> 2. Write plain Python 3.10+ modules with no Streamlit imports in the engine (`modules/*.py` that are not `*_ui.py`), so they stay unit-testable. UI modules end in `_ui.py` (plus `app.py`, `ossie_form.py`'s `editor_tab`, `sapbo_ui.py`, `sapbo_analyze_ui.py`, `guide_ui.py`, `workbench_ui.py`, `governance_ui.py`, `lifecycle_ui.py`, `mv_builder_ui.py`, `modeling_ui.py`, `dictionary_ui.py`, `lineage_ui.py`, `ossie_ui.py`).
> 3. No secrets, hostnames, workspace IDs or tokens in code or config. Identity comes from the Databricks Apps runtime and the user's forwarded token; the SQL warehouse comes from an app resource.
> 4. Every SQL statement against Unity Catalog runs **as the signed-in user** (on-behalf-of-user). Only LLM calls and the last-resort volume file I/O use the app's service principal.
> 5. All values go into SQL as named parameters (`:p0`, `:p1`, …). Identifiers are validated against `^[A-Za-z0-9_\-]+$` and back-quoted.
> 6. Nothing loads from a CDN at runtime: D3, the Svelvet bundle, the React Flow bundle and the fonts are committed files.
> 7. When this document gives an exact string (prompt text, label, constant, SQL), reproduce it exactly. When it gives a rule, implement the rule; exact wording of secondary captions can differ.
> 8. Wording style for every user-facing text: plain, short, active sentences; name controls with their emoji and bold label (e.g. **💾 Save as new version**).

---

## Contents

1. [What the app is](#1-what-the-app-is)
2. [Tech stack and dependencies](#2-tech-stack-and-dependencies)
3. [Repository layout](#3-repository-layout)
4. [Runtime model: Databricks Apps, identity, runners](#4-runtime-model-databricks-apps-identity-runners)
5. [Core data models](#5-core-data-models)
6. [Engine pipeline: extract → profile → discover → build → classify → enrich](#6-engine-pipeline)
7. [The Streamlit shell (`app.py`)](#7-the-streamlit-shell-apppy)
8. [Tabs of an open model](#8-tabs-of-an-open-model)
9. [Apache Ossie: validator, converter, upgrade, report UI](#9-apache-ossie)
10. [✏️ YAML form editor](#10-yaml-form-editor)
11. [Databricks metric views and the guided builder](#11-databricks-metric-views)
12. [Model lifecycle: versioned store, Versions tab, Deploy page](#12-model-lifecycle)
13. [Govern and learn: domains, certification, pages, snippets, review queue](#13-govern-and-learn)
14. [Ask, the SQL checker and the answering workbench](#14-ask-the-sql-checker-and-the-answering-workbench)
15. [Monitor: traces, feedback, cost, budgets](#15-monitor)
16. [Modeling assistant](#16-modeling-assistant)
17. [📘 Power BI data dictionary](#17-power-bi-data-dictionary)
18. [🧬 Lineage tab and gold-field explanations](#18-lineage-tab-and-gold-field-explanations)
19. [SAP BusinessObjects migration workspace](#19-sap-businessobjects-migration-workspace)
20. [Frontend components (D3, Svelvet, React Flow, theme watcher)](#20-frontend-components)
21. [Themes, fonts and branding](#21-themes-fonts-and-branding)
22. [❓ Help & FAQ (bilingual)](#22-help--faq)
23. [Configuration and Databricks App deployment](#23-configuration-and-databricks-app-deployment)
24. [Command-line interfaces](#24-command-line-interfaces)
25. [Tests](#25-tests)
26. [Samples](#26-samples)
27. [Build plan (milestones in order)](#27-build-plan-milestones-in-order)
28. [PR history #1–#31 (what each added)](#28-pr-history-131)
29. [Security and governance rules](#29-security-and-governance-rules)
30. [Acceptance checklist](#30-acceptance-checklist)
31. [Known limits and not-built items](#31-known-limits-and-not-built-items)

---

## 1. What the app is

**Ontology Studio** (internal name `sql2ontology`) is a Streamlit app that runs on **Databricks Apps** (including Databricks Free Edition) and locally. It turns a set of tables into a governed, portable semantic layer:

1. **An ontology YAML** (classes, properties, relationships, code meanings, business rules, metrics, synonyms, lineage, provenance on every element).
2. **An Apache Ossie semantic model** (spec `0.3.0.dev0`, the vendor-neutral exchange format, formerly Open Semantic Interchange / OSI), validated against the official JSON Schema plus the reference validator's semantic checks before download, save or deploy.
3. **Databricks metric views** (YAML spec 1.1), one per fact table, plus custom ones from a guided builder.
4. **Versions** of every model in a Unity Catalog Volume (`ONTOLOGY_STORE`): who saved what, when and why; diff and restore.
5. **A deployment inside Unity Catalog**: the Ossie YAML in a volume in the same schema as the tables, plus table/column comments, tags, metric views and informational PK/FK constraints.

On top: governance (domains, certification, governed wiki pages), learning (snippets mined from query history with an authority score, a review queue), an **Ask** text-to-SQL bench that compares SQL written with and without the ontology, a **coverage check** and **SQL checker**, a **monitor** (traces, feedback, cost, budgets), a **Power BI data dictionary**, a **lineage explorer** with plain-English explanations of gold columns, and an **SAP BusinessObjects → Ossie → metric views → Power BI** migration workspace (extract bundles and UDT/IDT universe PDFs, with an Analyze Metadata tab).

Sources: Unity Catalog tables/views (≤ 100), a SQLite file, a `.sql` DDL/dump script in 11 dialects, an Apache Ossie YAML/JSON, a saved version, pasted YAML, or SAP BO bundles/PDFs. Snowflake, PostgreSQL and Informatica CDGC appear as *coming soon* placeholders.

---

## 2. Tech stack and dependencies

**Python** 3.10+ (tested on 3.13). `requirements.txt` (exact content):

```
streamlit>=1.56.0
databricks-sdk>=0.30.0
databricks-sql-connector>=3.4.0
pandas>=2.2.0
pyyaml>=6.0
sqlglot>=27.0
jsonschema>=4.18
pypdf>=4.0
```

Tested with Streamlit 1.68 and sqlglot 30.x. Dev only: `pytest`; `reportlab` only to regenerate the synthetic universe PDFs (`samples/sapbo/universe_docs/make_samples.py`).

**Frontend sources** (built once, output committed; no Node at runtime):

| Component | Source | Stack | Output |
|---|---|---|---|
| Network diagram (default) | `frontend/svelvet_graph` | Svelte `^4.2.19`, `svelvet` `10.0.2`, `@dagrejs/dagre` `^1.1.4`, Vite `^5.4.11`, `@sveltejs/vite-plugin-svelte` `^3.1.2` | `components/ontology_graph_svelvet/{index.html, assets/graph.js}` (~300 KB) |
| Network diagram (rollback) | hand-written | D3 v7 (`d3.v7.min.js` committed, ISC licence in `D3_LICENSE`) | `components/ontology_graph/index.html` (~1,100 lines) |
| Lineage diagram | `frontend/lineage_graph` | React `^18.3.1`, `@xyflow/react` `^12.12.1`, `@dagrejs/dagre` `^1.1.4`, Vite, `@vitejs/plugin-react` `^4.3.4` | `components/lineage_graph/{index.html, assets/lineage.js, assets/lineage.css}` |
| Theme watcher | hand-written | plain JS | `components/theme_watcher/index.html` |

All four are Streamlit **v1 custom components** declared with `streamlit.components.v1.declare_component(name, path=dir)` and talk to Streamlit with the raw postMessage protocol (no `streamlit-component-lib` dependency). See §20.

**Licences:** app MIT (`LICENSE`, `Copyright (c) 2026 DevDataAnalyst`). `NOTICE` credits Apache-2.0 code adapted from `gogoymh/auto-ontology-mcp` and `NVIDIA/auto-ontology` (text in §29). Bundled Ossie schemas keep their Apache-2.0 `LICENSE`/`NOTICE` in `modules/ossie/schemas/`. Fonts are SIL OFL with licence files. Each built JS bundle ships a `THIRD_PARTY_LICENSES.txt`.

---

## 3. Repository layout

```
.gitignore                       .databricks/ .databrickscfg .env .streamlit/secrets.toml __pycache__/ *.py[cod] .venv/ venv/ out/ .DS_Store Thumbs.db .idea/ .vscode/ node_modules/
.streamlit/config.toml           light + dark themes, fonts, enableStaticServing (§21)
LICENSE  NOTICE  README.md
app.py                           Streamlit shell (~1,120 lines, §7–§8)
app.yaml                         Databricks Apps command + env (§23)
cli.py                           ontology CLI (§24)
requirements.txt
components/
  ontology_graph/                index.html (D3 diagram), d3.v7.min.js, D3_LICENSE
  ontology_graph_svelvet/        index.html, assets/graph.js, THIRD_PARTY_LICENSES.txt   (built)
  lineage_graph/                 index.html, assets/lineage.js, assets/lineage.css, THIRD_PARTY_LICENSES.txt (built)
  theme_watcher/                 index.html
docs/
  images/                        screenshots (README), network.svg, themes/before-*/after-*
  sapbo/analyze-metadata.md  extract-bundle.md  universe-documents.md
frontend/
  svelvet_graph/   package.json package-lock.json vite.config.js index.html README.md public/THIRD_PARTY_LICENSES.txt
                   src/{main.js, App.svelte, LinkEdge.svelte, layout.js, stores.js, streamlit.js, theme.js}
  lineage_graph/   package.json package-lock.json vite.config.js index.html README.md public/THIRD_PARTY_LICENSES.txt
                   src/{main.jsx, App.jsx, LineageNode.jsx, layout.js, lineage.css, streamlit.js, theme.js, types.js}
modules/
  __init__.py
  schema_model.py  sources.py  db_connection.py  theme.py
  extractors.py  uc.py  profiling.py  discovery.py
  ontology_builder.py  semantics.py  ontology_edit.py  graph_component.py
  llm_enrich.py  metric_views.py  mv_builder_ui.py
  store.py  deploy.py  lifecycle_ui.py
  governance.py  governance_ui.py  snippets.py  review.py  telemetry.py
  ask.py  answering.py  sqlcheck.py  workbench_ui.py
  modeling.py  modeling_ui.py
  powerbi.py  dictionary_ui.py
  lineage.py  lineage_ui.py  field_logic.py
  ossie_form.py  ossie_ui.py  guide_ui.py
  sapbo_ui.py  sapbo_analyze_ui.py
  ossie/   __init__.py  convert.py  validator.py
           schemas/{ossie-schema-0.3.0.dev0.json, ossie-schema-0.2.0.dev0.json, osi-schema-0.1.1.json, LICENSE, NOTICE, README.md}
  sapbo/   __init__.py __main__.py bundle.py parse.py normalize.py provenance.py enrich.py to_ossie.py to_mv.py
           consume.py recon.py gaps.py bo_sql.py webi_formula.py pipeline.py fixture.py pdf_import.py analyze.py
samples/                         (§26)
static/fonts/                    raleway-latin-wght-{normal,italic}.woff2, roboto-latin-wght-{normal,italic}.woff2,
                                 roboto-mono-latin-wght-normal.woff2, OFL-Raleway.txt, OFL-Roboto.txt, OFL-RobotoMono.txt
tests/                           __init__.py, fake_uc_lineage.py, data/gold_*.sql, test_*.py (§25)
```

`modules/ossie/__init__.py` re-exports: `from_ontology, to_ontology` (convert) and `CHECK_TITLES, CHECKS, CURRENT_VERSION, PROFILES, STUDIO_VENDOR, SUPPORTED_VERSIONS, Finding, Report, dump_yaml, load_text, upgrade, validate_document, validate_text` (validator).

---

## 4. Runtime model: Databricks Apps, identity, runners

### 4.1 Where am I running?

```python
ON_DATABRICKS = bool(os.getenv("DATABRICKS_APP_NAME") or os.getenv("DATABRICKS_HOST"))
```

Off Databricks, the Unity Catalog source, lineage (live), query history, LLM enrichment and the Ask (LLM) mode are disabled with a caption saying why; everything else works on files. README note: unset `DATABRICKS_HOST` locally or the app thinks it is on Databricks.

### 4.2 On-behalf-of-user SQL (`modules/db_connection.py`)

- `WAREHOUSE_ID = os.getenv("SQL_WAREHOUSE_ID")`.
- `get_user_token()` → `st.context.headers.get("X-Forwarded-Access-Token")` (None on error).
- `_connect(token)`: `databricks.sql.connect(server_hostname=databricks.sdk.core.Config().host, http_path=f"/sql/1.0/warehouses/{WAREHOUSE_ID}", access_token=token)`.
- Connections are cached **per thread and per token** in a `threading.local()` dict, so profiling can run in 8 worker threads.
- `_execute(token, query, params)` → `pd.DataFrame` (empty frame for statements without a result set).
- `make_runner()` must be called on the Streamlit script thread (reads headers). If no token: `st.error("No forwarded user token found. Run inside Databricks Apps and add the SQL Warehouse as an app resource with **on-behalf-of-user** authorization.")` + `st.stop()`. If `WAREHOUSE_ID` is empty or starts with `REPLACE`: `st.error("SQL_WAREHOUSE_ID is not set in app.yaml.")` + stop. Returns `run(query, params=None) -> DataFrame` (thread-safe).
- `run_query(query, params)` convenience wrapper.

### 4.3 The runner abstraction (session key `runner`)

Every feature that touches data receives a `runner` dict stored in `st.session_state.runner`:

| `kind` | Set when | Other keys | How to run SQL |
|---|---|---|---|
| `"uc"` | built from Unity Catalog, or an Ossie/opened model whose every dataset source is three-part `catalog.schema.table` **and** `ON_DATABRICKS` | `dialect: "databricks"` | `uc_runner()` → `db_connection.make_runner()` |
| `"sqlite"` | built from a SQLite file or a `.sql` script that executed in SQLite | `path` (temp file `onto_<hash>.db`), `dialect: "sqlite"` | read-only connection `sqlite3.connect(f"file:{path}?mode=ro", uri=True)` + `pd.read_sql_query` |
| `None` | DDL-only script, or model with no runnable source | `dialect` of the source | no live data |

`workbench_ui.make_run(runner, uc_runner)` returns `run(sql) -> DataFrame` or `None`; `workbench_ui.dialect_of(runner)` returns the dialect (`databricks` default).

### 4.4 Session state keys used by `app.py`

`onto` (the open ontology dict or None), `selection` (`{"kind": None|"node"|"edge", "id", "edge_kind": "rel"|"sug"|"lin", "pid", "sid"}`), `last_nonce` (last processed diagram event nonce), `graph_msg` (status line shown inside the diagram), `graph_key` (int; bump to remount the diagram), `uc_cache` (dict cache for catalog/schema/table lists, store model lists `store_models`, `hist:<model>`), `uc_pick` (multiselect of tables), `runner`, `ossie_key`/`ossie_report` (current uploaded/pasted Ossie validation), `ossie_loaded` (`{key, file, notes}`), `ossie_export_key`/`ossie_export`, `ossie_paste_report`, `model_ref` (`{model, version, path, text}` the version the open model came from, for diffs and saves), `mv_view_pick`, `section`, `src_family`, `open_from`, `sv_model`, `sv_force`, `paste_force`, `sb_paste`, plus per-module keys (`sapbo*`, `mv_*`, `form_*`, `lineage_*`, traces).

### 4.5 LLM access

`llm_enrich.chat(system, user, max_tokens=4000, endpoint=None) -> str` uses `databricks.sdk.WorkspaceClient()` (the app's service principal) and `w.serving_endpoints.query(name=endpoint or FM_ENDPOINT, messages=[ChatMessage(role=SYSTEM, content=system), ChatMessage(role=USER, content=user)], max_tokens=max_tokens, temperature=0)` and returns `resp.choices[0].message.content.strip()`. (`ChatMessage`/`ChatMessageRole` from `databricks.sdk.service.serving`.) `FM_ENDPOINT = os.getenv("FM_ENDPOINT_NAME", "databricks-meta-llama-3-3-70b-instruct")`. Every other LLM user (Ask, coverage check, page drafts, modeling worklist drafts, SAP BO enrichment) calls this `chat` function or takes an injectable `chat_fn` (tests pass stubs).

---

## 5. Core data models

### 5.1 Source-neutral relational schema (`modules/schema_model.py`)

Dataclasses:

```python
@dataclass
class Column:
    name: str; sql_type: str = ""; nullable: bool = True; primary_key: bool = False; unique: bool = False
    default: str | None = None; comment: str | None = None
    distinct_values: list | None = None      # enumeration (low-cardinality text)
    distinct_count: int | None = None; samples: list | None = None; non_null_count: int | None = None
    min_value: object | None = None; max_value: object | None = None; date_format: str | None = None

@dataclass
class ForeignKey:
    columns: list[str]; ref_table: str; ref_columns: list[str]; name: str | None = None
    # name: None | "declared" | "inferred" | "discovered:<confidence>"

@dataclass
class Table:
    name: str; columns: list[Column] = []; primary_key: list[str] = []; foreign_keys: list[ForeignKey] = []
    unique_sets: list[list[str]] = []; comment: str | None = None; row_count: int | None = None
    is_view: bool = False; full_name: str | None = None      # catalog.schema.table on UC
    table_type: str | None = None; owner: str | None = None; created: str | None = None
    last_altered: str | None = None; storage_format: str | None = None; size_bytes: int | None = None
    def column(self, name) -> Column | None      # case-insensitive

@dataclass
class DatabaseSchema:
    name: str; source_type: str              # "sqlite" | "sql_script" | "unity_catalog"
    dialect: str | None = None; tables: list[Table] = []; warnings: list[str] = []
    def table(self, name) -> Table | None     # strips ` " [ ]; exact match on full_name or name (case-insensitive), then by last dotted part
    def finalize(self) -> "DatabaseSchema"    # PK list from column flags if empty; PK columns -> primary_key, not null, unique if single;
                                              # single-column unique sets -> Column.unique; FK without ref_columns -> target PK;
                                              # FK to unknown table -> warning "<t>: foreign key references unknown table '<x>'"
```

`discovery.infer_primary_keys` also sets a dynamic attribute `Table.pk_inferred = True`.

### 5.2 The studio ontology dict (the in-memory model; serialised as "Ontology YAML")

Top-level keys (all optional except `ontology`, `classes`, `object_properties`):

```yaml
ontology:            # metadata
  name: Hr                     iri: http://example.org/ontology/hr#     prefix: ex    version: 1.0.0
  generated_at: '2026-11-08T05:41:49Z'   generated_by: sql2ontology
  source: {type: sqlite|sql_script|unity_catalog|ossie, name: ..., dialect: ...}
  stats: {classes, data_properties, object_properties, junction_tables_collapsed}
  discovery_notes: [...]       # optional
  description: ...             # optional
prefixes: {ex: <iri>, xsd: http://www.w3.org/2001/XMLSchema#, rdfs: ...rdf-schema#, owl: ...owl#, rdf: ...rdf-syntax-ns#}
classes:
  <ClassId>:
    label, description, synonyms: [], source_table, source_fqn (catalog.schema.table), source_kind: view,
    source_query (Ossie query source), source_columns: [all physical columns],
    identifier: [propIds], identifier_inferred: true, unique_keys: [[...]], instance_count: <rows>,
    provenance, role: fact|dimension|entity|bridge,
    domains: [...], domains_inherited?, certification: {status, owner, by, at}, review_note, new_columns: [...],
    table_meta: {table_type, owner, created, last_altered, storage_format, size_bytes},
    column_profile: {<physical col>: {sql_type, nullable, primary_key, foreign_key: "table.col", distinct, non_null, min, max, comment}},
    data_properties:
      <propId>: {label, range: xsd:*, description, synonyms, required, unique, identifier, cardinality: {min, max},
                 default, allowed_values: [...], samples: [...], date_format, references: "table.col", pii: <category>|false,
                 provenance, source_column, sql_type, semantic_role: key|time|measure|dimension,
                 aggregation: SUM|AVG|MIN|MAX|COUNT_DISTINCT, expression (computed field from Ossie), ossie: {...stash}}
    ossie: {...}       # Ossie-only details kept for round trips (dialect variants, ai_context, labels, foreign extensions)
object_properties:
  <propId>: {label, domain, range, cardinality: many-to-one|one-to-one|one-to-many|many-to-many, functional, required,
             inverse: <propId>, join: {from: [table.col], to: [table.col], via: <junction table>}, provenance,
             confidence, inferred, role, description, default: true, ossie: {...}}
value_meanings: [{class, property, column: table.col, values: {code: meaning ("" = unknown)}, provenance}]
rules:   [{name, description, applies_to: [Class], sql_hint, synonyms, provenance, domains, status, owner, ...}]
metrics: [{name, description, base_class, sql, synonyms, provenance, domains, domains_inherited, status, owner, certified_by, certified_at, learned_from}]
suggested_relationships: [{id: s<i>, status: proposed|accepted|rejected, from_table, from_cols, to_table, to_cols, confidence, evidence: [...], domain, range}]
lineage: {tables: [{source, target, src_type, tgt_type, events, last_seen}], columns: [{src, src_col, tgt, tgt_col, events}]}
synonyms_index: {term: "Class" | "Class.prop" | "metric:name" | "rule:name" | "page:id" | "Class.prop=code" | [several]}
layout: {<ClassId>: {x, y}}      # card centres from the diagram
warnings: [...]
# governance and learning (modules/governance.py, snippets.py, answering.py, modeling.py, metric views):
domains: [{name, parent, description, owner}]
pages: [{id, title, body (markdown), domains, owner, status, links, synonyms, provenance, created_at, updated_at, certified_by, certified_at}]
snippets: [{id, kind: join|filter|expression, text, classes, name?, uses, users, sources, names, assets, comments, first_seen, last_seen, evidence: {ingest_key: {...}}, authority, authority_parts, status: promoted|dismissed?}]
trusted_authors: [...]
review_dismissed: [item ids]
metric_views: {<name>: {view: <metric view dict>, target: catalog.schema.view, base: <ClassId>, created_by, created_at}}
glossary: [{name, definition}]
examples: [{question, sql, note, by, at}]          # verified examples
changes: [{at, by, what}]                         # change log, last 500 kept
ossie: {name, description, ai_context, nonportable_extensions, ...}   # model-level Ossie stash
```

**Provenance vocabulary:** `schema`, `schema+comment`, `schema+profile`, `profile`, `inferred`, `discovered`, `heuristic`, `manual`, `docs/<file>`, `llm`, `learned` (promoted from a snippet), `review` (drafted from the review queue), `ossie`.

`ontology_builder.to_yaml(onto)` = `yaml.dump(_clean(onto), Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=100, default_flow_style=False)`, where `_Dumper(yaml.SafeDumper)` writes strings containing a newline as literal blocks (`|`) and `_clean()` drops dict entries whose value is `None` and turns anything that is not int/float/str/bool (Decimal, datetime, bytes from profiling) into `str`.

### 5.3 Apache Ossie document (what the app reads and writes)

Ossie (incubating; formerly OSI) is a vendor-neutral YAML/JSON document for **one** semantic model. Current development version `0.3.0.dev0` (flat document):

```yaml
version: "0.3.0.dev0"        # required, quoted
name: retail_star            # required
description: ...             # optional
ai_context: {instructions: ..., synonyms: [...], examples: [...]}   # or a plain string
datasets:                    # required, non-empty
  - name: Sale
    source: main.retail.fact_sales            # db.schema.table or a query
    primary_key: [sale_id]                    # field names
    unique_keys: [[a, b]]
    description: ...
    ai_context: ...
    fields:
      - name: net_amount
        expression: {sql: net_amount}      # 0.3: `sql` (portable OSSIE_SQL_2026, authoritative) and/or dialects: [{dialect, expression}]; field requires name + expression
        datatype: Decimal          # String Integer Decimal Float Boolean Date Time DateTime DateTimeTz Opaque
        dimension: {is_time: false}
        label / description / ai_context / nonportable_extensions
    metrics: [...]                 # dataset-scoped metrics (use own fields unqualified)
relationships:
  - name: hasCustomer
    from: Sale                     # many side
    to: Customer                   # one side
    from_columns: [customer_key]   # positionally aligned with to_columns
    to_columns: [customer_key]
metrics:                           # model-scoped metrics, may span datasets, use dataset.field
  - name: total_net_amount
    expression: {sql: SUM(Sale.net_amount)}    # or dialects: [{dialect: DATABRICKS, expression: ...}]
    datatype: Decimal
    description / ai_context
nonportable_extensions:            # on every element; 0.3: data is an OBJECT
  - vendor_name: ONTOLOGY_STUDIO
    data: {...}
```

Dialects known: `ANSI_SQL`, `OSSIE_SQL_2026` (portable), `SNOWFLAKE`, `DATABRICKS`, `BIGQUERY`, `TRINO`, `CLICKHOUSE`, `POSTGRES`, `REDSHIFT` (parsed with sqlglot) and non-SQL `MDX`, `TABLEAU`, `MAQL`, `SIGMA`, `THOUGHTSPOT`, `DAX`, `HOLISTICS_AQL`, `SPARQL`, `PYICEBERG`. Known vendors: `SNOWFLAKE, SALESFORCE, DBT, DATABRICKS, GOODDATA, SEMANTIDO, HONEYDEW, WISDOM, POWER_BI, SIGMA, THOUGHTSPOT, HEX, ATACCAMA, OMNI, PRECISELY, ONTOLOGY_STUDIO` (plus `SAP_BO` written by the SAP BO pipeline).

Older versions accepted: `0.2.0.dev0` (former dev label; `custom_extensions` with JSON-**string** `data`) and `0.1.1` (first release 2025-12-11; models wrapped in a `semantic_model:` list). Both validate against their own bundled schema with a warning and can be upgraded (§9.3).

---

## 6. Engine pipeline

The engine is a pipeline over the source-neutral `DatabaseSchema`; a new source only needs a new extractor.

```
sources.py              source types offered in the sidebar
uc.py / extractors.py → DatabaseSchema
  → discovery.py          primary keys, join candidates, confidence scores, suggestions
  → ontology_builder.py   classes, properties, relationships, YAML, validation, synonyms index (+ profiling.protect)
  → semantics.py          fact/dimension/entity, key/time/measure/dimension, base metrics
  → governance.ensure + UC tags (domains / certification)
  → llm_enrich.py         optional semantic layer from uploaded documents
  → graph_component.py + ontology_edit.py   diagram and edits
  → metric_views.py       Databricks metric views
ossie/validator.py + ossie/convert.py       Ossie checks, import, export
store.py / deploy.py                         versions and deployment
```

### 6.1 Source registry (`modules/sources.py`)

```python
DATABRICKS, NON_DATABRICKS = "Databricks", "Non-Databricks"; FAMILIES = [DATABRICKS, NON_DATABRICKS]
@dataclass(frozen=True)
class Source: key: str; label: str; family: str; available: bool = True; note: str = ""
SOURCES = [
  Source("Unity Catalog", "Unity Catalog tables & views", DATABRICKS, note="Pick up to 100 tables or views in any catalog; runs with your permissions."),
  Source("Upload file", "SQLite database or .sql script", NON_DATABRICKS, note="Upload a SQLite file or a SQL DDL script ..."),
  Source("SAP BusinessObjects", "SAP BusinessObjects (Universe + reports)", NON_DATABRICKS, note=...),
  Source("Snowflake", "Snowflake", NON_DATABRICKS, available=False, note="planned: INFORMATION_SCHEMA through a connection stored as an app secret"),
  Source("PostgreSQL", "PostgreSQL", NON_DATABRICKS, available=False, note="planned: the catalog of a Postgres database (or Lakebase) through a secret"),
  Source("Informatica CDGC", "Informatica CDGC (glossary overlay)", NON_DATABRICKS, available=False, note="planned: glossary terms, owners and certification ... layered on top of the tables"),
]
def for_family(family) -> list[Source]; def get(key) -> Source | None; def label(key) -> str   # label shows "(coming soon)" for unavailable ones
```

`app.py` branches on `Source.key`. Picking an unavailable source shows `st.info(f"**{label}** is coming soon. {note}")` and keeps the build button disabled. The Unity Catalog entry is hidden when not `ON_DATABRICKS`.

### 6.2 Extractors (`modules/extractors.py`)

- `is_sqlite_bytes(data)`: starts with `b"SQLite format 3\x00"`.
- `from_sqlite_file(data, name, profile=True, enum_max=12)`: writes bytes to a temp file, opens it, `_introspect_sqlite(conn, name, "sqlite", ...)`.
- `_introspect_sqlite`: objects from `sqlite_master` (tables + views, not `sqlite_%`); columns from `PRAGMA table_info` (type upper-cased, `nullable = not notnull`, `primary_key = pk > 0`, default); PK ordered by pk index; FKs from `PRAGMA foreign_key_list` grouped by id; unique sets from `PRAGMA index_list` (unique and origin ≠ `pk`) + `PRAGMA index_info`. Profiling (not views): `COUNT(*)`; per column `COUNT(DISTINCT c)`, `COUNT(c)`; **skip values for personal-data columns** (`profiling.pii_category(table, col)`); MIN/MAX for numeric/date types or names containing date/time (not BLOB/BINARY); samples from `SELECT c ... WHERE c IS NOT NULL LIMIT 200` → `profiling.keep_samples`; text values → `profiling.infer_date_format`; enumerations when `0 < distinct <= enum_max` (`SELECT DISTINCT ... ORDER BY 1`). `sqlite3.Error` → warning `"<t>: profiling skipped (<e>)"`. Returns `schema.finalize()`.
- `from_sql_script(text, name, dialect=None, profile=True, enum_max=12)`: if dialect is None/""/"auto"/"sqlite", run the script with `executescript` in an in-memory SQLite and introspect (source_type `sql_script`, dialect `sqlite`); dumps with INSERTs get profiled. Otherwise, or on failure, `_parse_with_sqlglot(text, name, dialect)`: parse every `CREATE TABLE`/`CREATE VIEW` and `ALTER TABLE ... ADD CONSTRAINT` with sqlglot in the given dialect; column types, NOT NULL, PRIMARY KEY/UNIQUE inline or as table constraints, `REFERENCES`, MySQL `ENUM(...)`/`SET(...)` kept as the type string, comments. Dialect choices in the UI: `auto, sqlite, mysql, postgres, tsql, oracle, snowflake, databricks, bigquery, redshift, duckdb, teradata`.
- `from_unity_catalog(run_query, catalog, schema_name, ...)`: legacy single-schema extractor (kept; the app uses `uc.extract_objects`).

### 6.3 Unity Catalog (`modules/uc.py`)

All functions take `run(sql, params) -> DataFrame`. `MAX_TABLES = 100`. `_check(*names)` raises on names not matching `^[A-Za-z0-9_\-]+$`; `bq(*parts)` back-quotes and joins; `_in(values, prefix="p")` → (`":p0, :p1"`, `{"p0": ..}`).

- `list_catalogs(run)`: `SELECT catalog_name FROM system.information_schema.catalogs ORDER BY 1`.
- `list_schemas(run, catalog)`: `SELECT schema_name FROM <cat>.information_schema.schemata WHERE schema_name <> 'information_schema' ORDER BY 1`.
- `list_tables(run, catalog, schema)`: `SELECT table_name, table_type, comment FROM <cat>.information_schema.tables WHERE table_schema = :s ORDER BY 1`.
- `extract_objects(run, full_names, profile=True, enum_max=12, workers=8, progress=None)`: de-duplicate, cap 100, group by (catalog, schema). Per group read `information_schema.tables` (with `table_owner, created, last_altered, data_source_format`; fallback query without them for older catalogs), `columns` (`full_data_type` upper-cased, ordered by `ordinal_position`), `table_constraints ⨝ key_column_usage` (PRIMARY KEY / UNIQUE / FOREIGN KEY) and `referential_constraints`. FK targets are resolved through the referenced catalog's `key_column_usage` (cross-schema and cross-catalog), cached; failures and targets outside the selection become warnings. Short table names that clash across schemas become `<schema>_<table>`. Missing tables → warning `"Not found or no permission: ..."`.
  Profiling runs in a `ThreadPoolExecutor(8)` (SQL only in threads; progress is reported from the script thread via `as_completed`) with a **circuit breaker**: after `profiling.MAX_TRANSIENT = 3` consecutive transient errors the remaining tables are skipped and a warning says how many.
- `_profile_table`: skip complex types (`ARRAY|MAP|STRUCT|VARIANT|BINARY|GEOMETRY|GEOGRAPHY`), max 120 columns. One statement: `SELECT /* ontology-studio */ COUNT(*) AS __n, approx_count_distinct(c) AS d<i>, COUNT(c) AS nn<i>, CAST(MIN(c) AS STRING) AS mn<i>, CAST(MAX(c) AS STRING) AS mx<i>` (min/max only for INT/DECIMAL/DOUBLE/FLOAT/DATE/TIMESTAMP/NUMERIC/REAL and never for personal-data columns). `DESCRIBE DETAIL` → `size_bytes`. Samples: `SELECT /* ontology-studio */ <non-private cols> FROM t LIMIT 200` → `keep_samples`, `infer_date_format` for all-string columns. Enumerations for STRING/CHAR columns with `distinct_count <= enum_max`: `array_sort(collect_set(c))`. The `/* ontology-studio */` marker lets snippet mining ignore the app's own SQL.
- `read_lineage(run, full_names, days=180)`: table edges from `system.access.table_lineage` (grouped src/tgt, `first(source_type)`, `first(target_type)`, `COUNT(*) AS events`, `MAX(event_time) AS last_seen`, `event_date >= date_sub(current_date(), :d)`, either side in the selection, src ≠ tgt) and column edges from `system.access.column_lineage`. Errors become warnings (`"... Needs SELECT on system.access.table_lineage."`).
- `read_query_joins(run, full_names, days=90, limit=3000)`: `SELECT statement_text FROM system.query.history WHERE start_time >= current_timestamp() - make_dt_interval(:d) AND execution_status = 'FINISHED' AND statement_type = 'SELECT' AND lower(statement_text) LIKE '%join%' AND lower(statement_text) RLIKE :pat LIMIT n` where `:pat` is `(t1|t2|...)` of short table names. If the first 20 texts are all `<redacted>` → warning ("Only account admins and members of the databricks_pii_access group can read it, so join mining was skipped."). Returns `{"joins": Counter{(fqA, colA, fqB, colB): n}, "warnings", "queries"}` via `mine_joins(texts, full_names)` which parses with sqlglot (databricks) and counts equality join conditions between selected tables (aliases resolved).

### 6.4 Profiling rules (`modules/profiling.py`, ported from NVIDIA Auto Ontology)

- **`pii_category(table, column)`**: normalise the column name to words (split camelCase/underscores, lower). `NOT_PII` / `NOT_PII_COMPACT` exceptions (`product name, account type, account status, employee count, bank name, firm id, buying group name, city name, customer category name, last password change, created at, updated at`). **DIRECT** rules match anywhere: `government_id` (social security, ssn, passport, driver license, taxpayer/tax/national id), `email_address` (e mail, email address, email), `phone_number` (phone/mobile/cell/fax/telephone), `date_of_birth` (date of birth, birth date, dob), `payment_card`, `banking` (bank account, iban, swift code), `credential` (password, passcode, pin code), `biometric`, `online_identifier` (ip/mac address). **CONDITIONAL** rules only when the table (after stripping `dim_/fact_/fct_/tbl_/stg_/vw_/lkp_/ref_/raw_/src_/bronze_/silver_/gold_/d_/f_/t_/v_` prefixes and `_dim/_fact/...` suffixes) is a people table (`persons, people, customers, clients, contacts, users, employees, patients, applicants, members, students, advisors, representatives, households, account holders`, singular or plural): `person_name` (first/last/full/middle/maiden/preferred name, bare `name`), `postal_address` (address, street, postal/zip code), `personal_attribute` (age, gender, sex, marital status), `financial` (salary, income, credit score), `identifier` (`id`/account number with a person prefix like customer/employee/...). Each rule must describe the **whole** name, optionally preceded by prefixes (`preferred|personal|primary|secondary|alternate|business|billing|shipping|mailing|customer|employee|contact|patient|member|person|client|user|household|home|work|postal`), as words or run together — so `no_email` or `email_hash` do not match.
- **`protect(onto)`** (called from every `refresh_index`): tags data properties `pii: <category>` (unless a `pii` is already set; `pii: false` stops tagging), drops `samples` and `allowed_values`, drops `min`/`max` from `column_profile`, and removes `value_meanings` of private properties.
- **`infer_date_format(values)`**: tries formats (`%Y-%m-%d %H:%M:%S.%f` → `YYYY-MM-DD HH:MM:SS.f`, `...T...`, `YYYY-MM-DD HH:MM:SS`, `YYYY-MM-DD HH:MM`, `YYYY-MM-DD`, `YYYY/MM/DD`, `YYYYMMDD`, `YYYY-MM`, `MM/DD/YYYY`, `DD/MM/YYYY`, `MM-DD-YYYY`, `DD-MM-YYYY`, `DD.MM.YYYY`, two-digit-year variants, `M/D/YY` …). A notation must parse **every** value; four-digit years must be 1900–2099. Day-first vs month-first "twins": if both parse every value, return None (ambiguous) unless a value settles it (`13/07/2011`). `_narrow` returns the date-only notation at the stored width (`4/4/20` → `M/D/YY`).
- **`keep_samples(values, n=5)`**: the 5 most common values (first seen wins ties), keeping numbers, dates, booleans and text ≤ `MAX_SAMPLE_LEN = 30` characters.
- **`transient(error)`**: regex for `timed out|timeout exceeded|connection (refused|reset|aborted)|broken pipe|could not connect|failed to connect|max retries exceeded|error during request to server|temporarily unavailable|service unavailable|bad gateway|gateway time-out|...` (plus Databricks SQL connector markers). `MAX_TRANSIENT = 3`.

### 6.5 Relationship discovery (`modules/discovery.py`)

`discover(ds, *, run_sql=None, table_ref=None, quote=None, joins=None, verify=True, threshold=0.75) -> (suggestions, notes)`:

1. **`infer_primary_keys`** for tables with no PK, not views, with a row count: a column is unique if `non_null == rows and distinct >= 0.98 * rows` (approx tolerance). Score: 1 + 2 if the name has a key suffix `(_?(id|key|sk|fk|code|no|num|nbr))$` + 2 if the name is `id`/`key` or starts with one of the table's entity words + 1 if it is the first column. Best with score ≥ 3 becomes the PK (`pk_inferred`, note `"<t>: primary key inferred as <col> (unique, non-null)"`).
2. **`name_candidates`**: for each column (not a single-column PK, not already a declared FK) and each single-PK target table: same name as the target key (not `id/key/code`) → 0.60; column stem (key suffix removed) is one of the target's entity words (`dim_customer → {customer, customers, cust}` — singular, plural, first 4 letters …) and the column has a key suffix → 0.55; column ends with `_<pk>` and the pk is longer than 3 chars → 0.40. Self-joins only for the entity-word rule. Type families (numeric/text/other) differ → −0.30 and "(type mismatch)". Each candidate: `{from_table, from_cols, to_table, to_cols, name_score, evidence: [why]}`.
3. **Same key (vertical split)**: tables whose single PK column has the same specific name (not in `{id, pk, key, code, uuid, guid, rowid}`, not views) join one-to-one to the largest of them (most rows, then name) at 0.60, unless already linked or copies of one table (`_COPY` regex strips `dim_/fact_/stg_/old_/new_/tmp_/bak_/archive_/hist_/...` prefixes and `_old/_new/_tmp/_bak/_archive/_hist/_snapshot/_copy/_staging/_deleted/_v<n>/_<year>` suffixes). `ambiguous(column)` (label-like name in `{name, title, label, description, desc, comment, note, notes}`, or all sampled values shorter than 3 chars, or personal data with < 100 distinct) marks the candidate so high overlap gives no credit.
4. **`add_query_evidence`**: for each mined join (either direction) set `query_count` and add evidence `"joined N× in query history"`; joins with no name candidate are added as new candidates.
5. **`verify_overlap`** (when `verify` and a runner exist): top 80 candidates by `name_score + 0.1*query_count`, skipping views:
   ```sql
   SELECT /* ontology-studio */ COUNT(*) AS n, SUM(CASE WHEN b.v IS NOT NULL THEN 1 ELSE 0 END) AS m FROM
   (SELECT DISTINCT <a.col> AS v FROM <A> WHERE <a.col> IS NOT NULL LIMIT 5000) a
   LEFT JOIN (SELECT DISTINCT <b.key> AS v FROM <B>) b ON a.v = b.v
   ```
   `coverage = m/n`, evidence `"98% of N distinct values found in B.key"` (+ "(short or label-like values: not counted as proof)"). Circuit breaker after 3 transient failures.
6. **`score(c)`**: `s = name_score`; if `query_count`: `s = max(s, 0.45) + min(0.3, 0.1*log2(1+query_count))`; if coverage known and not (ambiguous and coverage ≥ 0.7): +0.35 (≥ 0.98), +0.25 (≥ 0.90), +0.10 (≥ 0.70), else −0.50. Clamp to [0, 0.99], round 2.
7. **`apply(ds, cands, threshold)`**: best target per child column; a pair of key columns joined both ways counts once; confidence < 0.30 dropped; ≥ threshold → `ForeignKey(..., name=f"discovered:{conf}")` appended to the child table; else a suggestion `{"id": f"s{i}", "status": "proposed", from_table, from_cols, to_table, to_cols, confidence, evidence}`.

Notes that contain "failed" are appended to the ontology warnings.

### 6.6 Ontology builder (`modules/ontology_builder.py`)

`BuildOptions` dataclass: `ontology_name="MyOntology", base_iri="http://example.org/ontology/", prefix="ex", version="1.0.0", naming="semantic"|"raw", singularize=True, collapse_junction_tables=True, include_fk_columns=False, include_views=False, infer_relationships=False, enum_detection=True, enum_max=12, include_sql_metadata=True, include_samples=True, include_provenance=True, strip_prefixes=True`.

Naming helpers: `_words` (split camelCase, digits, non-word), `singular`/`plural` (English rules: -ies/-y, -ses/-xes/-ches/-shes, -s; irregulars like person/people), `pascal`, `camel`, `label` (lower words joined by spaces). `xsd_type(sql_type)` rules in order: BOOL/BIT/TINYINT(1) → `xsd:boolean`; BIGINT/INT8/LONG → `xsd:long`; INT/SERIAL → `xsd:integer`; DEC/NUMERIC/NUMBER/MONEY → `xsd:decimal`; FLOAT/DOUBLE/REAL → `xsd:double`; TIMESTAMP/DATETIME → `xsd:dateTime`; DATE → `xsd:date`; TIME → `xsd:time`; BLOB/BINARY/BYTEA → `xsd:base64Binary`; else `xsd:string`.

`build_ontology(schema, opts)`:

- Optional `_infer_fks` (`--infer`): `<entity>_id` / `<entity>Id` → the table of that entity (abbreviations count: `dept → Department`, via `_abbreviates`, an in-order subsequence test). Warning "N relationship(s) inferred from column names — review them."
- Tables: views only with `include_views`. Class name (semantic): strip `^(dim|fact|fct|tbl|stg|vw|lkp|ref|d|f|t|v)_` and `_(dim|fact|fct|tbl|lkp|lookup)$`, singularize, PascalCase; collisions fall back to the raw PascalCase name, then append `_`.
- **Junction tables** (`_is_junction`: exactly two FKs, every column belongs to an FK or the PK, and the PK = the FK columns) collapse into a many-to-many pair when `collapse_junction_tables`.
- Data properties (camelCase ids in semantic mode): skip FK columns that become relationships (unless `include_fk_columns` or PK). Keys: `label, range, description (column comment), required, unique, identifier, cardinality {min, max}, default (quotes stripped), allowed_values (ENUM/SET literal list, or profiled distinct values when enum_detection, string range, not PK/unique, ≤ enum_max and rows ≥ 2×values → provenance "schema+profile"), samples (not for enums or PKs), date_format, references (FK to a table outside the model: "table.col"), provenance ("schema", "schema+comment", "schema+profile"), source_column, sql_type`.
- Class entry: `label, description (table comment), source_table, source_fqn, source_kind: view, source_columns, identifier, unique_keys (multi-column unique sets), instance_count, provenance, identifier_inferred, table_meta, column_profile (every column, FK columns included), data_properties`.
- Object properties from FKs to modeled tables: forward name `has<Stem>` where stem = FK column without `_id/_key/_fk/_code/_no` (abbreviations of the target → the target class name); stems ending in by/to/from/of/for/with stay camel (`referredBy`). Inverse `has<Plural(domain)>` (one-to-one: `has<Domain>`); self-references: `manager_id → managerOf`, `referred_by → referredCustomers`. Unique ids (`unique_id` prefixes the domain on clashes, then numbers). Forward: `{label, domain, range, cardinality: one-to-one if the FK column is unique or equals the PK else many-to-one, functional: true, required (all FK columns NOT NULL), inverse, join: {from: [table.col], to: [table.col]}, inferred?, confidence (from "discovered:<c>"), provenance: inferred|discovered|schema}`. Inverse: `{label, domain: range, range: domain, cardinality: one-to-one|one-to-many, functional, inverse}` (no `join`).
- Many-to-many from a junction: forward `has<Plural(B)>` on A, inverse on B, both `cardinality: many-to-many, functional: false, join: {via: <junction>, from: [junction.colA...], to: [junction.colB...]}` (inverse has from/to swapped).
- **value_meanings** stubs for properties whose allowed values are all ≤ 3 characters: `{class, property, column: "table.col", values: {code: ""}, provenance: "profile"}`.
- Metadata block (`ontology:`) with `iri = base_iri.rstrip("/#") + "/" + slug(name) + "#"`, `generated_by: sql2ontology`, `source`, `stats`; `prefixes`; empty `value_meanings/rules/metrics/suggested_relationships`, `lineage {tables: [], columns: []}`, `layout {}`, `warnings`.
- Ends with `refresh_index`.

Other functions:

- **`refresh_index(onto)`**: `profiling.protect(onto)`, then rebuild `synonyms_index`: class labels and synonyms → `Class`; property labels/synonyms → `Class.prop`; metric and rule names (underscores → spaces) and synonyms → `metric:<name>` / `rule:<name>`; non-deprecated page titles/synonyms → `page:<id>`; filled value meanings → `Class.prop=code`. Terms lower-cased; one target → string, several → sorted list. Must be called after **every** mutation (the app's `commit()` does).
- **`validate(onto)`** → list of strings: object property domain/range not a class; inverse that does not point back; empty value meanings (`"value meanings for C.p still empty: A, B — upload docs or fill them in"`); class without identifier (`"class 'X' has no identifier (table has no primary key)"`); identifier not a data property.
- **`attach_suggestions(onto, suggestions)`**: maps from/to tables to class ids (`_class_lookup` by short or full table name, lower) and stores `onto["suggested_relationships"]` with `domain`/`range`.
- **`attach_lineage(onto, lineage)`**: class-level edges; tables outside the selection keep their full name and become external nodes. Columns kept as `{src, src_col, tgt, tgt_col, events}` mapped to class ids where possible.

### 6.7 Semantics (`modules/semantics.py`)

`classify(onto, overwrite=False, add_metrics=True)`:

- Counts outgoing/incoming many-to-one/one-to-one joins per class; FK columns per class from join `from`.
- Property role (unless already set and not overwrite): `key` if identifier, FK column or has `references`; `time` if range is date/dateTime/time or the column ends with `date|dt|ts|time|timestamp`; `measure` if numeric range (`integer, long, decimal, double`) **and** not `NOT_MEASURE` (`(^|_)(id|key|sk|code|no|num|nbr|year|yr|month|mon|day|week|qtr|quarter|zip|postal|phone|flag|flg|ind|is|has|seq|line|version|ver|level|rank|order)($|_)`) **and** no allowed values **and** (`AMOUNT` regex `amount|amt|revenue|sales|cost|price|qty|quantity|units|total|value|spend|profit|margin|tax|discount|freight|fee|balance|budget|salary|count|cnt|volume|weight|duration|hours|minutes|points|score` or fact table name or ≥ 2 outgoing joins); else `dimension`. Measures get `aggregation` `AVG` if `price|rate|pct|percent|ratio|avg|average|score|rating|unit_|_per_|age$` else `SUM`.
- Class role (unless set): `fact` if the table name matches `^(fact|f|fct)_` / `_(fact|facts|fct)$`, or (≥ 2 outgoing and ≥ 1 measure), or (≥ 1 outgoing, ≥ 1 measure, 0 incoming); `dimension` if `^(dim|d|lkp|ref)_` / `_(dim|lookup|lkp|master)$` or ≥ 1 incoming; else `entity`. (`bridge` is only set by hand.)
- `add_base_metrics`: for each fact: `<label>_count` = `COUNT(1)` ("Number of X records") and per measure `<agg>_<col>` = `SUM(col)` / `AVG(col)` / `COUNT(DISTINCT col)` (name `distinct_<col>`), provenance `heuristic`, synonyms `[label]`. Never duplicates names.

### 6.8 LLM enrichment (`modules/llm_enrich.py`)

`enrich(onto, docs=None, batch_size=25, endpoint=None, progress=None, classes=None)` mutates and returns `onto`:

- Documents: `{file name: text}`, concatenated into a block with `=== <file> ===` headers, capped at `MAX_DOC_CHARS = 60000`.
- Classes go in batches of 25 (`_compact`: per class its table, description, synonyms, role, properties with column, type, role, description, samples, allowed values, date_format; the relationships among the batch; `coded_columns` = value-meaning stubs). The user message is JSON of the compact ontology + docs.
- System prompt (exact):

```text
You are a senior data modeller turning a database ontology into a business semantic layer for Text-to-SQL. You get (1) a compact ontology of classes, properties and relationships mapped to SQL tables/columns and (2) optional company documents.

Rules:
- Use only the class, property and column names you were given. Never invent tables or columns.
- Prefer facts from the documents. Set "provenance" to "docs/<file name>" when a document supports an item, otherwise "llm".
- Synonyms are business words people would type in a question (3-8 per item, lower case).
- Class descriptions: one or two sentences of business meaning that say what one row is (the grain, e.g. "One row per order line") and which population it covers. Use the sample values as evidence; do not speculate.
- Property descriptions: one factual sentence for columns whose meaning is not obvious from the name; mention the units, codes and formats you can see in the samples.
- When a table name marks it as a variant of another table (archive, history, hist, staging, deleted, temp), say so at the start of its description.
- Rules and metrics need valid SQL fragments using the given source table/column names.
- Only add value meanings for the coded columns listed under "coded_columns".
- Respond with ONLY JSON, no prose and no markdown fences, in exactly this shape:
{"classes": {"<Class>": {"description": "...", "synonyms": ["..."], "provenance": "..."}},
 "data_properties": {"<Class>.<property>": {"description": "...", "synonyms": ["..."], "provenance": "..."}},
 "object_properties": {"<property>": {"description": "..."}},
 "value_meanings": [{"class": "<Class>", "property": "<property>", "values": {"<code>": "<meaning>"}, "provenance": "..."}],
 "rules": [{"name": "snake_case", "description": "...", "applies_to": ["<Class>"], "sql_hint": "...", "synonyms": ["..."], "provenance": "..."}],
 "metrics": [{"name": "snake_case", "description": "...", "base_class": "<Class>", "sql": "...", "synonyms": ["..."], "provenance": "..."}]}
```

- **`parse_json(text, sections=())`**: tolerant — strips fences/prose around the outermost `{...}`, removes a stray quote after a closing brace and trailing commas; if it still fails, parses each expected top-level section on its own.
- **`_merge`** rules: fill only empty descriptions (or descriptions that `lacks_description` = only repeat the name, e.g. `customer_id` → "Customer ID", and came from a DB comment); never overwrite what a person wrote; synonyms are merged (lower case, de-duplicated); value meanings only fill empty codes; rules and metrics that name unknown classes are dropped; every added item gets `provenance` `docs/<file>` or `llm`. Personal-data properties are never sent with values (protect ran before).
- `classes=[...]` limits enrichment to some classes (the modeling worklist drafts one table at a time).
- `lacks_description(item, *names)`: no description, or one whose normalised words equal a name's words.

---

## 7. The Streamlit shell (`app.py`)

### 7.1 Page setup

```python
st.set_page_config(page_title="Ontology Studio", page_icon="🕸️", layout="wide")
MAX_TABLES = 100
DIALECTS = ["auto","sqlite","mysql","postgres","tsql","oracle","snowflake","databricks","bigquery","redshift","duckdb","teradata"]
ROLES = ["fact","dimension","entity","bridge"]; PROP_ROLES = ["dimension","measure","time","key"]
AGGS = ["SUM","AVG","MIN","MAX","COUNT_DISTINCT"]; CARDS = ["many-to-one","one-to-one","many-to-many"]
DEFAULT_CATALOG = os.getenv("TARGET_CATALOG",""); DEFAULT_SCHEMA = os.getenv("TARGET_SCHEMA","")
```

Then `st.markdown(tab_css(theme.colors()), unsafe_allow_html=True)` and `theme.watch()` (§21).

**`tab_css(c)`** — the Chromium-style tab strip applied to every `st.tabs` (works with both the react-aria DOM of Streamlit ≥ 1.5x and the older baseweb DOM: selectors `.stTabs [role="tablist"]`, `.stTabs [role="tab"]`):

- tab list: `gap:0; background:<secondaryBackgroundColor>; padding:7px 14px 0 14px; border-radius:12px 12px 0 0; border:1px solid color-mix(in srgb, <borderColor> 70%, <bg>); border-bottom:none; overflow-x:auto`.
- hide `[data-baseweb="tab-border"]`, `[data-baseweb="tab-highlight"]`, `.react-aria-SelectionIndicator`.
- tab: `height:38px; padding:0 15px; border-radius:10px 10px 0 0; color: color-mix(<text> 72%, <bg>)`; label `font-size:.9rem; white-space:nowrap`; a 1px separator (`::before`, top/bottom 11px, `color-mix(<text> 28%, <strip>)`) between tabs, hidden next to the active/hovered tab; hover background `color-mix(<text> 7%, <strip>)`.
- active tab: background = page background, `z-index:1`, `box-shadow:0 -1px 3px rgba(0,0,0,.10)`, label weight 650, and `::after` "flares": two `radial-gradient(circle at 0 0 / 100% 0, transparent 9.5px, <active> 10px)` 10×10 patches at the bottom corners (left:-10px; right:-10px).
- tab panel: background = page background, same border without top, `border-radius:0 0 12px 12px; padding:18px 18px 14px 18px`.
- also: `.st-key-theme_watcher {display:none}`, `h1..h6 {font-variant-numeric: lining-nums}` (Raleway defaults to old-style figures), `.st-key-section p, span, button {font-size:16px}`.

### 7.2 Top section switcher

```python
SECTIONS = {"create": "✨ Create New Model", "update": "📂 Review & Update Existing Model", "deploy": "🚀 Deploy to Databricks"}
section = st.segmented_control("Section", list(SECTIONS), format_func=SECTIONS.get, default="create", required=True,
    key="section", label_visibility="collapsed",
    help="① build a new model from your tables · ② review and update a saved, uploaded or pasted Apache Ossie model · ③ put a model into Unity Catalog next to its tables") or "create"
```

Order is Create, Update, Deploy. The open model stays loaded when switching sections.

Helpers: `user_token()` (None off Databricks), `commit(msg=None, rerun=True)` → `refresh_index(ss.onto)`; if msg: `ss.graph_msg = msg` and `modeling.log_change(ss.onto, msg, lifecycle_ui.current_user())`; `st.rerun()`. `uc_runner()` → `make_runner()`. `cached(key, fn)` memoises in `ss.uc_cache`.

### 7.3 Sidebar

Top: `guide_ui.sidebar_button()` (❓ Help & FAQ / Aide et FAQ), `st.title("🕸️ Ontology Studio")`, header **0 · Source type**: radio over `FAMILIES` (horizontal, default Databricks on Databricks else Non-Databricks, key `src_family`, help "Databricks: tables and views in Unity Catalog. Non-Databricks: files today; Snowflake, PostgreSQL and Informatica CDGC connectors are planned."). Off Databricks with Databricks picked: caption "Unity Catalog is available when the app runs in Databricks Apps."

**Section `update`** — header **1 · Open model**, radio `["Saved version", "Ossie YAML", "Paste YAML"]` shown as **Volume store / Upload / Paste** (key `open_from`).
**Section `create`** — header **1 · Connect**, radio of the family's sources (`format_func=src.label`, key `src_<family>`).
**Section `deploy`** — caption "Pick the model to deploy in the main panel. Deploying writes to Unity Catalog, so it needs the app to run in Databricks Apps."

Per source:

- **Unity Catalog**: Catalog selectbox (cached; default `TARGET_CATALOG`), Schemas multiselect (default `TARGET_SCHEMA`), table options `catalog.schema.table` from all chosen schemas; **Select all** (first 100) and **Clear** buttons; multiselect `"Tables & views (max 100)"` (key `uc_pick`, shows `schema.table`, `max_selections=100`); caption "N selected · runs with your Unity Catalog permissions". List errors → `st.error("Cannot list catalogs: …")`.
- **Upload file**: uploader `"SQLite database or .sql script"` types `db, sqlite, sqlite3, sql, ddl, txt`; selectbox **SQL dialect (scripts)**.
- **Ossie YAML**: uploader (`yaml, yml, json`) with help text; checkbox **Require the current spec version (0.3.0.dev0)**. On upload: validate once per (name, sha1, strict) into `ss.ossie_report`; `ossie_ui.sidebar_badge(rep)`; if several models (0.1.1) a **Model to load** selectbox; if errors but convertible, checkbox **Load it even though it has errors**; caption pointing at the report.
- **Saved version** (needs `store.enabled()`): **Model** selectbox (`store.list_models`), **Version** selectbox (labels `Version.label()`, newest first; key includes model and count), caption if empty "No models in `<root>` yet. Save one from section ① (🕘 Versions or 🧩 Apache Ossie tab).", checkbox **Open even if it has validation errors**, **Refresh list** button (clears cached store keys, reruns). Without a store: caption "Set ONTOLOGY_STORE in app.yaml to a /Volumes/... path to keep versions. You can also paste a YAML here or in the Ontology YAML tab."
- **Paste YAML**: text area "Apache Ossie model or studio ontology YAML" (height 240, placeholder `version: 0.3.0.dev0\nname: sales\ndatasets:\n  - name: orders\n    source: main.sales.orders`) + **Open even if it has validation errors**.
- **SAP BusinessObjects**: `sapbo_ui.sidebar(ON_DATABRICKS)` (§19).
- Planned sources: info box. `create` with no source available: info "Switch the source type to **Non-Databricks** to upload a file, or open the app in Databricks Apps to read Unity Catalog."

**2 · Analyze** (create, not SAP BO):
- expander **Discovery & lineage**: **Profile data (row counts, samples, enumerations)** ✓; **Verify joins by value overlap** ✓ (help "Runs a sampled DISTINCT/LEFT JOIN check per candidate join."); **Mine joins from query history** (default/enabled on Databricks; help about `system.query.history` and redaction); slider **Query history window (days)** 7–365, 90; **Include lineage** (Databricks); slider **Lineage window (days)** 7–365, 180; slider **Auto-accept joins with confidence ≥** 0.5–0.99 step 0.01, 0.75 (help "Lower-confidence joins become suggestions in the diagram."); slider **Max distinct values for an enumeration** 2–50, 12.
- expander **Ontology naming**: **Ontology name** (MyOntology), **Base IRI**, **Prefix** (ex), radio **Naming** semantic/raw, **Strip dim_/fact_ prefixes from class names** ✓, **Collapse bridge tables into many-to-many** ✓, **Include views** ✓.

**3 · Semantic layer (optional)** (numbered 2 in update; not in deploy or SAP BO): checkbox **LLM: descriptions, synonyms, code meanings, rules, metrics** (Databricks only) and multi-uploader **Business docs to ground it** (`md, txt, csv, json, yaml, yml`).

**Primary button** (not deploy / SAP BO): label `Open version` / `Load Ossie model` / `Open pasted YAML` / `Analyze & build`; enabled when no planned source and there is a selection, upload, version, ready Ossie report or pasted text.

### 7.4 Build and open functions

- `status_area = st.empty()` fixed slot so the page structure is identical on every run.
- **`build()`**: status box "Building ontology…" + progress bar. UC: `uc.extract_objects` (progress 0–0.6), optional `read_lineage`, optional `read_query_joins` ("Parsed N queries, M distinct join pairs."), runner `{"kind": "uc", "dialect": "databricks"}`, `table_ref = bq(*full_name.split("."))`, quote with backticks. File: SQLite bytes saved to `tempfile/onto_<abs(hash(data))>.db`; scripts that run in SQLite are executed into that file; runner `sqlite` (quotes with `"` doubling) else `{"kind": None, "dialect": ds.dialect}`. Then `discovery.discover(...)` (0.65), `build_ontology(ds, BuildOptions(...))`, `attach_suggestions`, `attach_lineage`, `semantics.classify`, `onto["ontology"]["discovery_notes"] = notes or None`, `governance.ensure`; on UC read `ontology_*` tags and apply ("N table(s) carry domain / certification tags."); optional LLM enrichment (0.8–1.0; failures become a warning "LLM enrichment skipped: …"); `refresh_index`; clear the status area.
- **`load_ossie(rep, model_index)`**: unwrap/upgrade 0.1.1 files (`ossie.upgrade`), `ossie.to_ontology(doc, file_name, base_iri, prefix)`, optional enrichment, runner `uc` when on Databricks and every class has a three-part `source_fqn`, `ss.ossie_loaded = {key, file, notes}`, `refresh_index`.
- **`submit_form_model(doc, file_name)`**: the form editor's submit; same conversion and runner rules; notes `["Loaded from the YAML form editor."]`; resets selection, bumps `graph_key`.
- **`remember_model(path, model)`**: `ss.model_ref = {model: store.slug(...), version: <stamp from path>, path, text: lifecycle_ui.ossie_text(onto)[0]}`.
- **`open_text(text, file_name, path=None, force=False)`**: if `store.kind_of_text(text) == "ontology"` (has `classes` + `object_properties`) load the YAML as is (`layout` default `{}`); else validate as Ossie (`ss.ossie_report`), refuse if not convertible ("… cannot be read as an Apache Ossie model: <headline>") or if errors and not `force` ("… has N validation error(s). Tick **Open even if it has validation errors** …"), else `load_ossie`. Then `governance.ensure`, `remember_model`, reset selection, message `Opened <file>`, bump `graph_key`. Returns an error string or None. The model folder comes from the path (`…/<model>/versions/<file>` or legacy `…/<model>/<file>`).
- On the button: Saved version → `open_text(store.load(path, token), …, force=force_open)`; Paste → `open_text(paste, "pasted.yaml")`; Ossie YAML → `load_ossie` + `remember_model(None, model name)`; else `build()` and drop `ossie_loaded`/`model_ref`.

### 7.5 Landing pages and routing

1. `section == "deploy"` → `lifecycle_ui.deploy_page(onto, user_token(), uc_runner if ON_DATABRICKS else None, ON_DATABRICKS)`; `st.stop()`.
2. `section == "create"` and source SAP BO and `ss.get("sapbo_view", True)` → `sapbo_ui.workspace(open_text, uc_runner() if ON_DATABRICKS else None, ON_DATABRICKS)`; stop.
3. No model and section update: title **② Review & Update Existing Model**; if a pending Ossie report exists, show it (`ossie_ui.report_view(rep, key="landing")`); else an intro paragraph and, with a store, caption `Store: <root>` and a dataframe of up to 200 versions across models (`model, version, kind, saved by, note, errors`), or `lifecycle_ui._store_missing()`.
4. No model, Ossie upload pending in create: title **Apache Ossie validation** + report.
5. No model: title **① Create New Model** with two tabs **🏠 Get started** (intro text: source types, Ossie upload in ②, form editor, save then deploy) and **✏️ YAML form editor** (`ossie_form.editor_tab(None, submit_form_model)`).

### 7.6 Header metrics (open model)

Seven `st.metric`s: **Classes**, **Facts / Dims** (`f / d`), **Relationships** (joins excluding one-to-many inverses, many-to-many counted once), **Suggestions** (proposed), **Lineage edges**, **Metrics**, **Domains**. Then `workbench_ui.readiness_line(onto, runner)` and up to 8 `st.warning(w)` from `onto["warnings"]`.

### 7.7 Tab order (exact)

```python
st.tabs(["🕸️ Network", "🧬 Lineage", "🏠 Domains", "📘 Data dictionary", "✏️ YAML form editor", "🧾 Ontology YAML",
         "🧩 Apache Ossie", "🕘 Versions", "📐 Metric views", "🧠 Semantic layer", "📚 Knowledge", "✅ Review queue",
         "🗂️ Tables", "💬 Ask (Text-to-SQL)", "📈 Monitor"])
```

---

## 8. Tabs of an open model

### 8.1 🕸️ Network + inspector

Columns `[2.6, 1.2]`. Left: `graph_component.network(onto, height=660, dark=theme.is_dark(), message=ss.graph_msg, selected=ss.selection, key=f"graph_{ss.graph_key}", engine=st.query_params.get("diagram"))` and a caption describing the controls (Svelvet: "Drag to arrange · scroll to zoom · **＋ Connect**: click the class holding the key, then the class it points to · select a relationship to **Repoint** or **Delete** · crow's feet mark the many side · dashed orange = suggestion (Accept/Reject) · dotted green = lineage · hover for details · **Re-layout** runs the automatic layout again."; D3: drag-based connect and double-click to focus).

Event handling: when `evt["nonce"] != ss.last_nonce`, apply `handle_event(onto, evt)` (errors → "Edit failed: …"); set selection; for every type except `positions` set `graph_msg`, log the change and `st.rerun()`.

**`graph_component`**: `diagram_engine(override)` = override (URL `?diagram=`) else env `NETWORK_DIAGRAM` else `svelvet`; unknown → default; `svelvet` falls back to `d3` when `components/ontology_graph_svelvet/index.html` and `assets/graph.js` are missing. `network()` passes `graph=build_graph(onto), positions=onto["layout"], height, dark, message, selected={kind,id}` with `key=f"{key}_{engine}"`, `default=None`.

`build_graph(onto)` → `{"nodes", "links"}`:
- class node: `{id, label, role, rows, table (source_fqn or source_table), desc (≤280), cols, keys, measures, times, metrics (count by base_class), columns: [{n, r}] (≤ 14, ordered key, time, measure, dimension)}`.
- external lineage node: `{id: full name, label: last part, full, role: "external"}`.
- `rel` link (forward side of each pair, skip one-to-many and missing ends): `{id: "rel:<pid>", source, target, kind: "rel", pid, card: N:1|1:1|N:M|1:N, cardText, conf, prov, join: "a.x, … → b.y (via j)", label: "<pid> · N:1 · 85%"}` (confidence shown only when < 1).
- `sug` link: `{id: "sug:<sid>", source: domain, target: range, kind: "sug", sid, conf, join, evidence (≤3), label: "col → key · 62%"}` for proposed suggestions.
- `lin` link: `{id: "lin:<i>", source, target, kind: "lin", idx, events, last, label: "feeds · N"}`.

`handle_event(onto, evt)` → `(message, selection|None)`:

| type | payload | effect |
|---|---|---|
| `positions` | `{positions: {id: {x, y}}}` (card centres, ints) | `onto["layout"] = positions`; no message, no rerun |
| `select` | `{kind: node|edge|null, id, edge_kind, pid, sid}` | selection only |
| `connect` | `{source, target}` | `ontology_edit.add_relationship(onto, src, tgt)` (guessed columns); message "Added X: a → b. Check the join columns in the inspector."; refuses external nodes |
| `repoint` | `{edge: pid, end: source|target, node}` | `ontology_edit.repoint`; "Repointed → pid. Check the join columns." |
| `delete` | `{edge: pid}` | `delete_relationship` |
| `accept` / `reject` | `{sid}` | `accept_suggestion` → new relationship selected / `reject_suggestion` |

**`ontology_edit`** (all edits keep forward/inverse pairs consistent and set `provenance: manual`): `class_columns`, `class_key`, `guess_join_columns(onto, domain, rng)` (domain column named like range key / `<range>_id`, else first key-like column; range = its identifier), `forward_pid`, `add_relationship(onto, domain, rng, from_cols=None, to_cols=None, cardinality="many-to-one", name=None, provenance="manual", **extra)` (creates `has<Range>` + inverse `has<Plural(domain)>`), `delete_relationship` (both sides), `update_relationship(onto, pid, from_cols, to_cols, cardinality, new_name)` (renames both, rewrites `join`, updates inverse cardinality), `repoint(onto, pid, end, new_class)`, `accept_suggestion(onto, sid)` (creates the relationship with `provenance: discovered`, confidence, marks the suggestion `accepted`), `reject_suggestion` (status `rejected`), `rename_class(onto, old, new)` (unique, valid identifier; updates domains/ranges, metrics base_class, rules applies_to, value meanings, layout, suggestions; raises `ValueError`), `update_class(onto, cid, role, description, synonyms)`, `update_property(...)`, `upsert_metric(onto, name, base_class, sql, description, synonyms)` (provenance manual; editing a certified metric resets status to draft), `delete_metric`.

**Inspector** (right column):

- **Class** (`selection.kind == "node"`): subheader id, caption `source · N rows`. Form: **Class name**, **Role** (ROLES), **Description**, **Synonyms (comma separated)**, **Domains (comma separated)**, **Status** (`draft/certified/deprecated`) + **Owner**, **Reviewer note**; **Apply** → if certified and name/description changed, status goes back to draft (message suffix ": its certified definition changed, so it is back to draft"); `update_class`, review note, `governance.certify(onto, "class", cid, status, owner, by=current_user, domains)`, rename (error stops). Then **Columns — role & aggregation** `st.data_editor` (property, column, type disabled; role SelectboxColumn PROP_ROLES; aggregation SelectboxColumn AGGS; description) + **Apply column changes**. **Metrics** list with ✕ delete, and a form **Add / replace a metric** (Name, SQL, Description): with live data the expression is first run read-only via `modeling.test_expression(run, onto, cid, sql, "measure", dialect)`; an error → "Not saved, the database rejected it: …"; else `upsert_metric` ("(not tested: no live data)" suffix when no runner).
- **Relationship** (`edge_kind == "rel"`): `pid = forward_pid`; caption `domain → range · provenance: … · confidence 85%`; form: **Name**, **Cardinality**, **<domain> columns (key side)** and **<range> columns (referenced)** multiselects, **Role** (placeholder "e.g. billing, delivery"), **Description**, **Default join between these two classes** (enabled when ≥ 2 sibling joins between the same classes; help "Used by Ask, join paths and the SQL checker when a question does not say which role it means."), **Apply** / **Delete**. Validation "Pick the same number of columns on both sides." Default via `modeling.set_default`. Caption "Repoint either end from the diagram toolbar."
- **Suggestion**: `domain.col → range.col`, `st.progress(confidence)`, evidence bullets, **✓ Accept** / **✕ Reject**.
- **Lineage edge**: "**A** feeds **B**", events and last seen, column mapping table.
- **Nothing selected**: "Inspector" + form **Add a relationship** (From (holds the key), To (referenced), Cardinality, **Add**); if suggestions pending: "**N suggestions** waiting", **Accept all ≥ 60%**, **Reject all**; button **Re-classify facts / dimensions / measures** (`semantics.classify(overwrite=True)`).

### 8.2 🧾 Ontology YAML

Validation notes in an expander "⚠️ N validation note(s)"; checkbox **Include diagram layout in the export** ✓; a text area with the YAML (key = hash of text, height 480; label says you can also paste an Apache Ossie model); buttons **⬇️ Download ontology YAML** (`<name>.ontology.yaml`), **Apply YAML edits** (enabled when changed: an Ossie doc (`datasets` and no `classes`) goes through `open_text`; a studio ontology must have `classes` + `object_properties`, keeps the old layout if none, bumps `graph_key`; errors "Not a valid ontology: …"), **💾 Save version to Volume** (store enabled: `store.save(yaml, default_model_name, token, kind="ontology", author, note="studio ontology (Ontology YAML tab)")` → "Saved <path> (as <who>)").

### 8.3 🧩 Apache Ossie tab

Intro line linking apache/ossie and naming the current version. If an uploaded/pasted report exists: subheader `📄 <file>` (+ " (uploaded, not loaded)" when it is not the loaded one), upgrade notes, `ossie_ui.report_view(rep, key="tab")`. **⬇️ Export this ontology as Apache Ossie 0.3.0.dev0**: checkboxes **Keep studio details as ONTOLOGY_STUDIO extensions** ✓ (help: roles, aggregations, value meanings, rules and provenance travel in nonportable_extensions, so a round trip loses nothing) and **Include the diagram layout**; cache the export by sha1 of the ontology JSON + options; `ossie.from_ontology` → `dump_yaml` → validate; headline, notes, **⬇️ Ossie YAML** / **⬇️ Ossie JSON**, preview expander, "Export check details" expander. **💾 Publish to the Volume store** (`lifecycle_ui.save_box(onto, token, key="ox")`). **🔎 Validate another document**: paste area + **Require the current version** + **Validate** ("Nothing is loaded or changed; this only checks the text.").

### 8.4 🕘 Versions

`lifecycle_ui.versions_tab(onto, token, on_load)` then `modeling_ui.changes_view(onto)` (change log). See §12.

### 8.5 📐 Metric views

Segmented control **📄 Views | ➕ New metric view** (key `mv_mode`). Builder: `mv_builder_ui.builder(onto, commit, deploy_fn)` where deploy_fn runs SQL when runner kind is uc. Views mode: no facts and no custom views → info "No fact classes found. Mark a class as **fact** in the inspector (or give it measure columns) to generate a metric view, or build one in **➕ New metric view**." Else a selectbox of facts (`Fact (source_table)`) and custom views (`★ <name>`; remembered in `ss.mv_view_pick` because a rerun wipes widget state); `st.code(yaml)`; text input **Metric view name (catalog.schema.view)** (default `<fact catalog>.<fact schema>.<view_name>`); expander **Deploy SQL** with `mv.ddl(yaml, target)`; buttons **⬇️ This metric view (.yaml)**, **⬇️ All metric views + ontology (.zip)** (`<name>.yaml` + `<name>.sql` per view + `ontology.yaml`), **🚀 Deploy to Unity Catalog** (enabled for uc runner and a three-part target; runs the DDL as the user; help "Runs CREATE OR REPLACE VIEW … WITH METRICS with your permissions (needs CREATE TABLE on the schema)."); for ★ views **🗑️ Remove this view from the model**.

### 8.6 🧠 Semantic layer

`modeling_ui.search_box(onto)` (search + Term card, §16); **Value meanings** data editor (class, property, code, meaning, provenance; only meaning editable) + **Apply value meanings** (provenance → manual); two columns **Metrics** and **Business rules** dataframes (rules empty: "None yet — enable LLM enrichment and upload docs that describe them."); `workbench_ui.glossary_box(onto, commit)`; **Synonyms index** dataframe (term, maps to), height 260.

### 8.7 🗂️ Tables

`modeling_ui.rescan_box(onto, runner, uc_runner, commit)` (§16); **Classes** dataframe (class, role, table, rows, identifier, pk inferred, measures, unmapped columns = source columns without a property, new columns); **Relationships** (property, domain, range, cardinality, provenance, confidence, join); **Suggestions** (all fields, lists joined).

### 8.8 Other tabs

`🧬 Lineage` → `lineage_ui.lineage_tab(onto, uc_runner, ON_DATABRICKS)` (§18); `🏠 Domains` → `governance_ui.home_tab(onto, runner, uc_runner, ON_DATABRICKS)`; `📘 Data dictionary` → `dictionary_ui.dictionary_tab(...)` (§17); `📚 Knowledge` → `governance_ui.knowledge_tab(...)`; `✅ Review queue` → `governance_ui.review_tab(onto, ON_DATABRICKS, runner, uc_runner)`; `💬 Ask (Text-to-SQL)` → `governance_ui.ask_tab(...)` (§14); `📈 Monitor` → `governance_ui.monitor_tab(uc_runner, ON_DATABRICKS)` (§15); `✏️ YAML form editor` → `ossie_form.editor_tab(onto, submit_form_model)` (§10).

---

## 9. Apache Ossie

### 9.1 Validator (`modules/ossie/validator.py`)

Constants:

```python
CURRENT_VERSION = "0.3.0.dev0"; PORTABLE_DIALECT = "OSSIE_SQL_2026"; STUDIO_VENDOR = "ONTOLOGY_STUDIO"
@dataclass(frozen=True)
class Profile: version; schema_file; title; source; ext_key; ext_data ("object" | "string"); wrapped=False; current=False; note=""
PROFILES = {
  "0.3.0.dev0": Profile(..., "ossie-schema-0.3.0.dev0.json", "Apache Ossie 0.3.0.dev0 (current development version)",
                        "apache/ossie core-spec/ossie-schema.json @ e6ad94e (2026-11-11)", "nonportable_extensions", "object", current=True),
  "0.2.0.dev0": Profile(..., "ossie-schema-0.2.0.dev0.json", ..., "custom_extensions", "string",
                        note="0.2.0.dev0 was renamed to 0.3.0.dev0 on 2026-11-09 (apache/ossie#691) and there will be no 0.2.0 release, so the current schema rejects this version."),
  "0.1.1":      Profile(..., "osi-schema-0.1.1.json", "OSI 0.1.1 (first release, 2025-12-11)", ..., "custom_extensions", "string", wrapped=True,
                        note="0.1.1 keeps models in a semantic_model array; since apache/ossie#383 each document holds one model at the root."),
}
SQLGLOT_DIALECTS = {"ANSI_SQL": None, "OSSIE_SQL_2026": None, "SNOWFLAKE": "snowflake", "DATABRICKS": "databricks", "BIGQUERY": "bigquery",
                    "TRINO": "trino", "CLICKHOUSE": "clickhouse", "POSTGRES": "postgres", "REDSHIFT": "redshift"}
NON_SQL_DIALECTS = {"MDX","TABLEAU","MAQL","SIGMA","THOUGHTSPOT","DAX","HOLISTICS_AQL","SPARQL","PYICEBERG"}
KNOWN_VENDORS = ("SNOWFLAKE","SALESFORCE","DBT","DATABRICKS","GOODDATA","SEMANTIDO","HONEYDEW","WISDOM","POWER_BI","SIGMA",
                 "THOUGHTSPOT","HEX","ATACCAMA","OMNI","PRECISELY","ONTOLOGY_STUDIO")
DATA_TYPES = ("String","Integer","Decimal","Float","Boolean","Date","Time","DateTime","DateTimeTz","Opaque")
CHECKS = ("Parse","Version","Schema","Extensions","Unique","Reference","Arity","Scope","SQL","Drift","Purity","Lint")
CHECK_TITLES = {"Parse": "YAML / JSON parses as one document", "Version": "Declared spec version",
  "Schema": "JSON Schema (structure, types, enums)", "Extensions": "Extension data is valid JSON", "Unique": "Unique names",
  "Reference": "References resolve (datasets, fields, keys)", "Arity": "Relationship column counts match",
  "Scope": "Dataset-scoped metric scoping", "SQL": "SQL expressions parse", "Drift": "Dialect variants agree",
  "Purity": "Metrics are reproducible reads", "Lint": "Modelling and AI-readiness lints"}
```

The three official JSON Schemas are bundled in `modules/ossie/schemas/` (copies of the apache/ossie files at the commits above; the folder README names them). Validation uses `jsonschema` Draft 2020-12.

Data classes: `Finding(severity: error|warning|info, check, message, path: tuple, line: int|None, hint)` with `as_dict()`; `Report(file_name, version, profile, data, findings, stats, strict, models)` with `errors`, `warnings`, `infos`, `ok` (no errors), `legacy` (not current version), `convertible` (it parsed into a mapping with datasets), `model_names`, `headline()` (e.g. "✅ Valid Apache Ossie 0.3.0.dev0 · 0 errors · 1 warning"), `to_markdown()` (a report with a checks table, every finding with line, path and fix).

Behaviour by check:

- **Parse**: `load_text(text, file_name)` reads YAML or JSON with a SafeLoader subclass that **rejects duplicate keys** (merge keys excepted) and reports constants like `yes/no/on/off` that YAML 1.1 turns into booleans; more than one document is an error; a scan records the line number of every path so findings show lines.
- **Version**: missing → error with hint "Add `version: 0.3.0.dev0` at the top of the document."; unknown → error; older supported version → warning (`legacy`) plus the profile note and the **Upgrade** offer; with `strict=True` anything but the current version is an error.
- **Schema**: JSON Schema of the declared version; messages are rewritten in plain words with hints (`_REQUIRED_HINTS` for `version, name, datasets, source, expression, from_columns, to_columns, vendor_name, data, dialect, semantic_model`), extra-property messages suggest the closest allowed key, and say when a key belongs to another version.
- **Extensions**: in 0.3.0.dev0 `nonportable_extensions[].data` must be an object (older: a JSON string that must parse). Plain YAML scalars inside extension data that YAML retyped are reported.
- **Unique**: dataset, field (per dataset), metric, relationship names; names that differ only by case/underscores give a Lint warning.
- **Reference**: `primary_key`, `unique_keys`, relationship `from/to` datasets and `from_columns/to_columns` resolve to **declared fields** (0.3.0.dev0 resolves those names as declared fields; 0.1.1/0.2 checked source columns); info when a dataset declares no fields; info when the `to` dataset has no primary or unique key matching `to_columns`.
- **Arity**: `from_columns` and `to_columns` have the same length.
- **Scope**: dataset-scoped metrics may only use bare names of that dataset's fields (no qualified `x.y`, no undeclared fields, no `source.column` when a field has that name); model-level metrics use `dataset.field`.
- **SQL**: every expression of a sqlglot-readable dialect parses (`parse_sql`, exactly one statement); OSSIE_SQL_2026 entries that are not portable give a warning; unknown dialects give a warning "not one this validator can parse". Column references ignore `*` and date-part units (`DATEADD(day, …)`).
- **Drift**: a metric with several dialect variants is compared by a signature (aggregates, columns, predicates with flipped comparisons normalised, numeric constants): differences → warning "Metric 'x': <axis> differ across dialects (…)".
- **Purity**: `NOW()`, `CURRENT_TIMESTAMP`, `RANDOM()`, `RAND()`, `UUID()` … in a metric → warning ("not a reproducible read").
- **Lint**: duplicate dialect in one expression; aggregate in a field; metric without `ai_context` description/synonyms; repeated relationship (same datasets and columns); dataset in no relationship (info); one synonym pointing to several elements (info); and other AI-readiness lints.

Public API: `validate_text(text, file_name="", strict=False) -> Report`, `validate_document(data, ...)`, `load_text`, `upgrade(data, declare_missing_fields=True) -> (documents, notes)`, `dump_yaml(doc)` (version first, block style, quoted version, no sorting, unicode). `upgrade` moves 0.1.1 `semantic_model[]` models to the root (one document per model, notes cite apache/ossie#383), drops root `dialects`/`vendors` (#397), renames `custom_extensions` → `nonportable_extensions` and parses JSON-string payloads into objects (non-objects wrapped as `{value: …}`) (#522), declares missing fields named by keys/relationships as `{name, expression: {sql: name}}`, sets `version: 0.3.0.dev0`.

### 9.2 Converter (`modules/ossie/convert.py`)

- `DT_TO_XSD` / `XSD_TO_DT` (String↔xsd:string, Integer↔xsd:integer/long/int, Decimal↔xsd:decimal, Float↔xsd:double, Boolean, Date, Time, DateTime↔xsd:dateTime …). `PREFERRED_DIALECTS = ["OSSIE_SQL_2026","ANSI_SQL","DATABRICKS","SNOWFLAKE","BIGQUERY","POSTGRES","TRINO", ...]`; `pick_expression(expr) -> (sql, dialect)` takes `expression.sql` or the first preferred dialect.
- `GOVERNANCE_KEYS = ("domains","status","owner","certified_by","certified_at","learned_from")`; `MODEL_GOVERNANCE_KEYS` = model-level studio keys (`domains, pages, snippets, trusted_authors, review_dismissed, examples, glossary, changes, metric_views, ...`) that travel in the model's `ONTOLOGY_STUDIO` extension.
- **`to_ontology(doc, file_name, base_iri, prefix)`**: dataset → class (id = PascalCase of the name unless the studio extension stores the original id), `source` → `source_fqn`/`source_table`, `primary_key` → identifier, fields → data properties (bare-column expressions become `source_column`; computed ones keep `expression`), datatype → xsd range, `dimension.is_time` → role time, `ai_context` → description/synonyms/instructions; relationships → forward + inverse object properties with `join`; dataset metrics and model metrics → `metrics[]` with SQL rewritten to `table.column`; studio extension data restores roles, aggregations, value meanings, rules, provenance, layout, governance, pages, snippets, examples, glossary, changes, metric views. Then `semantics.classify` fills roles that were not stored, warnings for anything unconvertible.
- **`from_ontology(onto, include_studio=True, include_layout=False) -> (doc, notes)`**: one dataset per class (`source` = `source_fqn` or table), fields from data properties (`expression: {sql: column}` or `dialects` when the source dialect is not ANSI; `datatype` from range; `dimension: {is_time: true}` for time; `ai_context: {synonyms, instructions}`; per-field `nonportable_extensions` with `ONTOLOGY_STUDIO` data holding role, aggregation, value meanings, pii, provenance, column profile …), relationships from forward many-to-one/one-to-one joins (many-to-many through a junction become two relationships plus a junction dataset), metrics translated to Ossie scope (single-dataset metric → dataset metric with bare field names; multi-dataset → model metric `dataset.field`, base chosen by relationships), `_portable()` writes an `OSSIE_SQL_2026` variant when sqlglot can transpile it. Everything Ossie can't say rides in the model-level `ONTOLOGY_STUDIO` extension so **a round trip loses nothing**.
- `quote_ident(name)` quotes names that are not simple identifiers.

### 9.3 Report UI (`modules/ossie_ui.py`)

`sidebar_badge(rep)` (✅/⚠️/❌ + counts), `headline(rep)`, `report_view(rep, key, show_stats=True, upgrade=True)`: per-check status table (✅ passed / ⚠️ warnings / ❌ errors / skipped) with `CHECK_TITLES`, metrics (datasets, fields, relationships, metrics, dialects), a findings dataframe (severity, check, line, path, message, fix) filterable by severity, **⬇️ Markdown report**, and `upgrade_view` for legacy versions: **⬆️ Upgrade to 0.3.0.dev0** shows the notes, the upgraded YAML, a download, and re-validates it.

---

## 10. YAML form editor

Module: `modules/ossie_form.py` (tab ✏️ YAML form editor).

A step-by-step Ossie editor for people who don't write YAML. Six steps (shown as a progress row; Back / Next buttons; state in `ss.form_doc`):

```python
STEPS = [("Model info","📘","Name the model and say what it is for."),
         ("Datasets","🗂️","The business entities (tables or views) the model is built on."),
         ("Fields","🔤","The attributes of each dataset: what they are called and where the data comes from."),
         ("Relationships","🔗","How datasets connect, e.g. each order belongs to one customer."),
         ("Metrics","📊","The numbers the business reports on, e.g. total revenue."),
         ("Review & submit","✅","Check the whole model, see what changed, then download or load it.")]
DATATYPES = ["", "String","Integer","Decimal","Float","Boolean","Date","Time","DateTime","DateTimeTz","Opaque"]
MODEL_SCOPE = "🌐 Whole model (can combine datasets)"
```

- Start from: the open model (`from_ontology`), a blank model (`new_model()` = `{version: 0.3.0.dev0, name: "", datasets: []}`), or an uploaded/pasted Ossie YAML.
- Pure helpers (unit tested): `ctx_get/ctx_set` (ai_context as string or `{instructions, synonyms, examples}`), `expr_get/expr_set` (`{sql}` or dialect list), `rename_field` (also renames keys/relationship columns), `apply_model_info`, `dataset_table/apply_datasets` (name, source, primary key, description; renames cascade to relationships), `field_table/apply_fields` (name, expression, datatype, is_time, description, synonyms), `relationship_table/apply_relationships` (name, from, from_columns, to, to_columns), `metric_table/apply_metrics(scope)` (dataset or whole-model metrics), `tidy` (drop empty keys), `relationship_sentence(r)` ("Each **orders** belongs to one **customers** (orders.customer_id → customers.customer_id)").
- Each step uses `st.data_editor` with `num_rows="dynamic"`; apply returns problems that are shown inline.
- Review step: live validation (`validate_document`) with the report, a unified diff against the starting document, **⬇️ Download YAML** and **✅ Load into the studio** (calls `on_submit(doc, file_name)` → `submit_form_model`).

---

## 11. Databricks metric views

Modules: `modules/metric_views.py`, `modules/mv_builder_ui.py`.

Generated YAML follows the Databricks metric view reference, **version "1.1"**. Keys: `version`, optional `comment`, `source`, optional `filter`, `joins[]` (`name`, `source`, `on`, optional `rely: {at_most_one_match: true}`, nested `joins`), `fields[]` (`name`, `expr`, `display_name`, `comment`, `synonyms`), `measures[]` (same keys). DDL: `CREATE OR REPLACE VIEW <target>\nWITH METRICS\nLANGUAGE YAML\nAS $$\n<yaml>$$`. `MAX_TEXT, MAX_SYNONYMS = 255, 10`. `to_yaml` uses a SafeDumper, `sort_keys=False`, width 120 (PyYAML quotes the key `on`). `view_name(onto, fact) = <snake(fact)>_metrics`.

**`build_metric_view(onto, fact)`** rules:

- `source` = the fact's `source_fqn` (or table). Joins follow many-to-one/one-to-one relationships from the fact, recursively up to `MAX_DEPTH = 3`, never back to the fact or a class already on the path. Alias = snake(class), suffixed `_dim` if in `RESERVED` (`date, time, timestamp, order, user, group, year, month, day, select, table, from, where, join, on, by, source, case, end, interval, values, current, all, any, as, key, location, range, row, rows, window`), numbered on clashes. `on` = `parent.col = alias.col AND …`. `rely.at_most_one_match` only when the join columns are exactly the joined table's identifier or a unique key **and** the identifier was not inferred (a wrong rely gives wrong sums).
- Fields: fact's own dimension/time properties first, then joined classes' dimension/time properties (and unclassified non-identifier ones) as `<path>.<column>`; names prefixed with the join alias unless the column already starts with it; computed expressions get each bare column qualified with sqlglot.
- Measures: model metrics whose `base_class` is the fact and whose SQL **aggregates** (`is_aggregate`: sqlglot AggFunc or `any_value|approx_count_distinct|percentile*|median|mode|count_if|bool_and|bool_or|collect_*|stddev*|variance|var_*|measure(`), with `table.column` rewritten to the join alias; then one per measure property (`SUM(col)`, `AVG(col)`, `COUNT(DISTINCT col)`), skipping duplicates; fallback `row_count = COUNT(1)`. Non-aggregating metrics are listed in `comment` ("not aggregations, left out: …").
- `fact_classes(onto)`: role fact, else any class with measure properties. `build_all(onto)`.

**Guided builder (➕ New metric view)** — `suggest(onto, fact)` returns `{base, joins, fields, measures, filters, values, columns}` with a "why" per candidate: ticked = what the generator would produce; offered unticked = month/year grains `DATE_TRUNC('MONTH'|'YEAR', expr)` for date fields, `row_count`, `<join>_count` = `COUNT(DISTINCT key)` per single-key join, aggregates and filters learned from snippets (by authority, "learned: used N× by K people · authority 0.62"); measures that use a window (`OVER(`) or a table with no join are left unticked with the reason; `values` = profiled allowed values of the fact's own fields.

Builder UI steps (caption: "Build a metric view step by step. Every step is pre-filled from your model, its data profile and …"):

1. **① Start from: the table whose rows the measures add up** (facts first).
2. **② Joins** · the tables you can slice by — multiselect of top-level joins with captions of why.
3. **③ Fields** · what people group and filter by — data editor (✓ pick, name, why, display_name, expr) filtered to the ticked joins.
4. **④ Measures** — same editor + **Quick add: aggregate** (SUM/AVG/MIN/MAX/COUNT DISTINCT) **of column** (📏 = measure columns) **➕ Add measure**, and **Quick add: ratio of** A **divided by** B **➕ Add ratio** → `MEASURE(a) / NULLIF(MEASURE(b), 0)` named `a_per_b`.
5. **⑤ Filter** — **Your team often filters on** (learned) + **Use**; **Keep rows where** col **is one of (profiled values)** + **Use**; text input **Filter (SQL condition on the source table's columns)** (placeholder `order_status <> 'Cancelled'`).
6. **⑥ Name, check and save** — **Metric view (catalog.schema.view)** default `<cat>.<schema>.<fact>_custom_metrics`, **Description (optional)**, metrics Joins/Fields/Measures/Filter, `check()` errors (no measure; duplicate names ignoring case; measure must aggregate; window in measure; field aggregates; `MEASURE(x)` must reference an earlier ticked measure; filter can't aggregate; expression uses an unticked join; expression reads a table the view doesn't join) or "Ready: this view passes the metric view checks …", YAML preview, **💾 Add to the model / Update in the model** (stored in `onto["metric_views"][name] = {fact, target, view}`), **⬇️ YAML**, **🚀 Deploy to Unity Catalog**, expander **Deploy SQL**.

---

## 12. Model lifecycle

### 12.1 Versioned store (`modules/store.py`)

`ONTOLOGY_STORE` env (a `/Volumes/<cat>/<schema>/<volume>/<folder>` path, or a local folder for development; empty = versioning off). Layout:

```
<ONTOLOGY_STORE>/<model>/versions/<UTC stamp>.ossie.yaml      Apache Ossie model
<ONTOLOGY_STORE>/<model>/versions/<UTC stamp>.ontology.yaml   studio ontology (Ontology YAML tab)
<ONTOLOGY_STORE>/<model>/latest.ossie.yaml                    newest Ossie version
<ONTOLOGY_STORE>/<model>/history.jsonl                        one JSON line per save:
   {"version","path","kind","saved_at","saved_by","note","sha256","bytes","spec_version","errors","warnings","restored_from"?}
```

Older saves (`<model>/<stamp>.yaml`) still list, marked "legacy". `OSSIE, ONTOLOGY = "ossie", "ontology"`.

- `slug(name)`: `[^A-Za-z0-9_\-]+` → `-`, strip, lower, default `model`. `stamp()`: `%Y%m%dT%H%M%S%fZ` UTC, strictly increasing within the process. `pretty_stamp` → `YYYY-MM-DD HH:MM:SS UTC`.
- **Backends, in order** (`backends(token, path)`): not under `/Volumes/` → `_Local()`; else (1) `_Volume("you", WorkspaceClient(host=Config().host, token=user_token, auth_type="pat"))` — Files API (`w.files.upload/download/list_directory_contents`), needs the `files` user scope (`files.files` is the deprecated name); (2) `_SqlVolume(token)` — the SQL warehouse as the user: `PUT '<tmp>' INTO '<path>' OVERWRITE`, `GET '<path>' TO '<tmp>'`, `LIST '<dir>'`, using `databricks-sql-connector` with `staging_allowed_local_path` = a temp dir (needs only the `sql` scope); (3) `_Volume("app service principal", WorkspaceClient())`. `_try` returns the first that works; on failure it raises with every backend's error plus a fix hint when a scope is missing (the code's hint text still says `files.files`; prefer telling users to add `files` under the app's User authorization, and that the app's service principal needs READ VOLUME / WRITE VOLUME on the volume to act as the last fallback).
- `save(text, model, token, kind, note, author, report=None, restored_from="") -> Version` writes the version file, `latest.ossie.yaml` (Ossie only) and appends to `history.jsonl`; `Version` dataclass (`model, version, path, kind, saved_at, saved_by, note, sha256, spec_version, errors, warnings, legacy, restored_from, written_as`) with `label()` ("2026-11-19 05:26:23 UTC · Ossie · alice · “note”") and `as_row()`.
- `list_models`, `history(model)` (history.jsonl + unlisted files, newest first), `all_versions`, `load`, `diff` (unified, n=3), `restore(v)` (copies an old version forward as the newest: "Restored version …"; nothing is overwritten), `kind_of_text`.

### 12.2 Save box and 🕘 Versions tab (`modules/lifecycle_ui.py`)

- `current_user()`: the `X-Forwarded-Email` header, else `X-Forwarded-Preferred-Username`, else "".
- `ossie_text(onto)` → (`dump_yaml(from_ontology(onto))`, doc, report). `default_model_name(onto)` = the opened model's folder or the ontology name.
- `save_box(onto, token, key)`: **Model name** (default name), **Note (optional)**, the validation headline, **💾 Save as new version** → `store.save(..., kind=OSSIE, report=…)` → "Saved version … as <who>".
- `versions_tab`: text "Every save is a new file; nothing is overwritten. The store keeps who saved each version, …", caption `Store: <root>`, **💾 Save the open model** (save box; "No changes since version …" when the text equals the opened version), **🗂️ History**: **Model** select, dataframe of versions (version, kind, saved by, note, spec, errors, warnings, sha256), **Version** / **Compare with** selects, buttons **Compare** (diff shown as `diff` code), **Open in the studio**, **Restore as newest**, **⬇️ Download**. Then the change log (§16).

### 12.3 🚀 Deploy to Databricks (`modules/deploy.py`, `lifecycle_ui.deploy_page`)

Intro: "Puts the Apache Ossie YAML in a Unity Catalog **volume inside the same schema as its tables**, so the model travels with the data and inherits its permissions. Optionally writes the model's descriptions as table and column comments, tags the tables, creates metric views and informational keys. You see everything before it runs, and it runs with your permissions."

- **What to deploy** radio: "Model open in the studio" (if any) · "A saved version" (store) · "Paste or upload Ossie YAML". The text is validated once per sha1; errors block deploy ("Fix the errors before deploying (section ② opens the model for editing).").
- **Target**: caption "N of M dataset(s) are Unity Catalog tables; most live in `cat.schema`." (`default_target` = the most common catalog.schema of three-part sources); inputs **Model name**, **Catalog**, **Schema**, **Volume** (`semantic_models`).
- **What to deploy** options: **Create the volume if missing** ✓, **Descriptions → table & column comments** ✓, **Tag tables with the model and version** ✓, **Create metric views (one per fact)** ☐, **Let the app write the files** (default on when `DATABRICKS_CLIENT_ID` is set; grants the app service principal USE CATALOG, USE SCHEMA, READ/WRITE VOLUME), **Informational PK / FK constraints** ☐.
- `plan(doc, onto, catalog, schema, volume, version, *, create_volume, comments, tags, metric_views, constraints, model_name, yaml_text, grant_app) -> Plan` (pure, no I/O). Files: `/Volumes/<c>/<s>/<v>/<model>/<stamp>.ossie.yaml` and `latest.ossie.yaml`. Steps (`Step(kind, sql, target, fallback, status, message)`):
  - volume: `CREATE VOLUME IF NOT EXISTS c.s.v COMMENT 'Semantic models (Apache Ossie YAML) deployed by Ontology Studio'`
  - grant: `GRANT USE CATALOG ON CATALOG c TO <sp>`, `GRANT USE SCHEMA ON SCHEMA c.s TO <sp>`, `GRANT READ VOLUME, WRITE VOLUME ON VOLUME c.s.v TO <sp>`
  - comment: `COMMENT ON TABLE t IS '…'` (fallback `ALTER VIEW t SET TBLPROPERTIES ('comment' = '…')`); `ALTER TABLE t ALTER COLUMN c COMMENT '…'` (fallback `COMMENT ON COLUMN t.c IS '…'`)
  - tag: `ALTER TABLE t SET TAGS ('semantic_model' = '<model>', 'semantic_model_version' = '<stamp>')` (fallback `ALTER VIEW …`)
  - constraint: `ALTER TABLE t ADD CONSTRAINT pk_<tbl> PRIMARY KEY (…) NOT ENFORCED`; `ALTER TABLE a ADD CONSTRAINT fk_<rel> FOREIGN KEY (…) REFERENCES b (…) NOT ENFORCED` (note about NOT NULL and existing constraints)
  - metric_view: one `CREATE OR REPLACE VIEW c.s.<fact>_metrics WITH METRICS …` per fact with a three-part source.
  Identifiers are back-quoted (`q`, `qn`), literals escaped (`lit`). Non-UC datasets → note "only the YAML file covers them".
- **Preview**: metrics Files / Comments / Tags / Metric views / Constraints, the files list (+ `deployments.json`), notes, expanders **SQL (N statement(s))** and **YAML to deploy**; off Databricks a warning and only downloads. Buttons **🚀 Deploy**, **⬇️ SQL script** (`deploy_<model>.sql`), **⬇️ YAML**.
- `execute(plan, run, token, author, progress)`: SQL steps first, each on its own (fallback on failure; a failed volume adds a note), then files via `store.write_text` (same backend chain), then appends to `deployments.json`: `{version, deployed_at, deployed_by, model, target, files, file_errors, steps: [{kind, target, status, message}]}`; returns the entry plus `written_as`, `ok`. Result: success/warning line, file errors, steps dataframe; expander **Previous deployments of this model here** (`read_log`).

---

## 13. Govern and learn

### 13.1 Domains and certification (`modules/governance.py`)

Data in the ontology (saved with versions, travels in Ossie): `domains: [{name, parent, description, owner}]`; `classes.<C>.domains`; `classes.<C>.certification: {status, owner, by, at}`; `metrics[]/rules[].domains/status/owner/certified_by/certified_at`; `pages: [{id, title, body, domains, owner, status, links, synonyms, provenance, updated_at, updated_by}]`. `STATUSES = ["draft","certified","deprecated"]`; UC tags `ontology_domain`, `ontology_certification`, `ontology_owner`.

Functions: `ensure(onto)` (adds missing keys), `domain_names`, `domain_path` ("Sales/Online"), `subdomains`, `upsert_domain/delete_domain/rename_domain` (renames cascade to every asset), `suggest_domains(onto, overwrite=False)` (keyword table, e.g. Sales: order/sale/invoice/customer/revenue…, Finance: gl/ledger/account/budget/payment/ap/ar…, HR: employee/salary/department…, Product, Supply chain, Marketing, Operations…, then neighbours by joins for the rest), `inherit_metric_domains`, `set_class_domains`, `scope(onto, domain)` (a copy narrowed to the domain and subdomains, plus classes one join away, metrics/rules/pages/snippets of those classes), `certify(onto, kind, id, status, owner, by, domains)`, `governance_stats`, `upsert_page/delete_page`, `pages_markdown` (front matter export), `page_template(title)`, `uc_tag_statements(onto)`, `read_uc_tags(run, fqns)` (from `<cat>.information_schema.table_tags`), `apply_uc_tags`.

**🏠 Domains tab** (`governance_ui.home_tab`): metrics Domains / Certified tables / Certified metrics `n / total` / Pages `n (k ✅)` / Learned snippets; caption about domains; **✨ Suggest domains**, **Re-suggest for every class (overwrite)**; **Domain map** cards (name, owner, subdomains, counts, description); **Browse a domain** select with tabs Tables / Metrics / Rules / Pages / Snippets; metric governance editor + **Apply metric governance**; domain editor (name, parent, owner, **Description**, **Apply**, **Delete domain “x”**); UC tags section: preview of `ALTER TABLE … SET TAGS (…)` and a button to apply them as the user.

### 13.2 Pages, snippets, experts (📚 Knowledge tab)

Radio **📄 Pages | 🧠 Learned snippets | 🧑‍🏫 Experts**.

- Pages: "A **page** is the qualitative counterpart of a metric …"; select **Page** (＋ New page), **Title**, **Body (Markdown)**, domains, status, owner, links; save/delete; **⬇️ All pages (.zip of Markdown)**.
- **Learned snippets** (`modules/snippets.py`): sources "Query history (Unity Catalog)" (Databricks + uc runner; **Window (days)** 7–365, 90; **🧠 Learn**), "Query log file (.sql / .csv)" (CSV columns `statement_text, executed_by, source, source_id, start_time`; .sql split on `;`), "Sample: Northwind query log" (`samples/query_logs/northwind_query_log.csv`, 60 queries by five people). `read_query_history` reads `system.query.history` (statement_text, executed_by, query_source, client_application, start_time) for statements touching the model's tables; `is_app_query` drops the studio's own SQL (`/* ontology-studio */` marker and old profiling signatures). `mine(records, onto)` parses with sqlglot into snippets `join` (`A.x = B.y`), `filter` (WHERE conjuncts), `expression` (aggregates with alias), each with `id, kind, text, name, classes, columns, uses, users {author: n}, sources {kind: n}, assets, comments, first_seen, last_seen`. `classify_source` maps query_source to `dashboard | genie | job | alert | notebook | sql_editor | file | ask`.
  **Authority** (`score`): `WEIGHTS = {popularity .30, reach .20, author .15, sharing .15, documented .10, recency .10}`; popularity/reach log-scaled; author = author authority (volume + shared work, `trusted_authors` +0.3); sharing = share of uses in `SHARED_SOURCES = {dashboard, genie, job, alert}`; documented = a SQL comment explains it; recency = `0.5 ** (age_days / 90)`. Stored as `authority` and `authority_parts`. `merge_into(onto, mined, ingest_key)` keeps evidence per ingestion key so re-learning doesn't double count. `top_for_context(onto)` = promoted snippets and those with authority ≥ **0.35**, sorted, capped. Thumbs-up Ask answers become records (`ask_record`). UI: **Trusted authors (comma separated, +0.3 author authority)** + **Save trusted authors and re-score**, a dataframe (kind icon 🔗/🔎/🧮, text, authority, uses, people, sources, last seen, status), **Inspect a snippet** with the authority breakdown, promote/dismiss buttons.
- Experts: people ranked by authority-weighted uses (`experts`).

### 13.3 ✅ Review queue (`modules/review.py`)

Segmented control **✅ Review queue | 🧭 Modeling worklist** (`REVIEW_MODES`). `build_queue(onto, traces)` items `{id, type, title, why, priority, target, actions}`:

| type | label | priority |
|---|---|---|
| popular-snippet | 🔥 Popular snippet | its authority |
| conflict | ⚖️ Conflicting definitions (one business name, several formulas) | 0.9 |
| uncertified | 📝 Needs certification (used by Ask n times) | min(0.85, 0.4 + 0.1·n) |
| negative-feedback | 👎 Feedback hotspot (👎/failed Ask by domain+asset) | min(0.95, 0.5 + 0.15·n) |
| knowledge-gap | 🕳️ Knowledge gap (question words matching nothing; `STOP` words removed) | min(0.8, 0.3 + 0.1·n) |
| unassigned | 🏷️ No domain | 0.35 |
| lint | modeling checks (§16) | per check |

Actions: **promote** (`promote(onto, sid, as_kind)` → metric / rule / relationship, provenance `learned`, `learned_from`), **certify**, **draft a page** (`draft_page` with `DRAFT_PROMPT` below, or `page_template` without an LLM), **dismiss** (`review_dismissed`).

```text
You write a short governed wiki page (Markdown) for a company's data ontology.
It must help both people and a Text-to-SQL agent use the data correctly. Sections:
## What it means, ## How to calculate it (SQL over the given classes/columns only),
## Watch out for, ## Related. Be concrete and brief (under 250 words). No preamble.
```

---

## 14. Ask, the SQL checker and the answering workbench

### 14.1 💬 Ask tab (`governance_ui.ask_tab`)

Segmented control `MODES = ["💬 Ask", "🧪 Check SQL", "🔗 Join path", "🔎 Look up values", "✅ Verified examples"]` (key `ask_mode`; remembered in `ask_mode_pick`; another view can switch with `ss.ask_mode_next`).

💬 Ask: text "Ask a business question; the Foundation Model writes SQL **from the ontology** (optionally side by side with a schema-only baseline). Every query is checked against the model and the data before you see it, and every request is traced in **Monitor**." Off Databricks: info "Needs the Foundation Model endpoint — available when running on Databricks." Controls: **Domain scope** (All domains + domain paths; help "Only this domain's tables (plus their direct joins), metrics, rules, pages and snippets go to the model."), **Use learned snippets** ✓, **Compare with schema-only** ✓, **Coverage check first** ✓. Caption `Context ≈ N tokens · T tables, M metrics, P pages, S snippets · X% smaller than the whole ontology`. **Question** (placeholder "e.g. Net revenue by category last year"). Daily token budget per user (`ASK_DAILY_TOKEN_BUDGET`, also the stored table when enabled) blocks with "You have used your daily budget of N tokens. An admin can raise it in Monitor."

Flow on **Ask**: coverage check (`answering.check_answerable`) → for each mode (ontology, optionally baseline) a trace; if the verdict is `not_answerable`, status `refused` with "No SQL written: <next step>"; else `ask.answer(...)`. Results per mode: status, SQL, reasoning, assumptions, the checker's errors/warnings/notes and grounding, attempts, result table (download CSV), timings and tokens; 👍 / 👎 + note feedback (👍 adds the query as a learned record and offers **Save as verified example**); **Open in Check SQL**.

### 14.2 Prompts (`modules/ask.py`) — exact text

`PROMPT` (legacy simple generator):

```text
You write one {dialect} SQL query that answers the user's question.
{context_intro}
Rules: return ONLY the SQL, no explanation and no markdown fences. Read-only (SELECT/WITH).
Use exactly the table and column names given. {qualify}Limit results to 200 rows unless aggregated.
```

`ANSWER_PROMPT` (the answering engine):

```text
You are a senior analytics engineer. You write ONE {dialect} query that answers a business question over the data model below.

Answer with ONLY a JSON object, no markdown fences:
{{"reasoning": "2-4 short sentences: the tables, joins, metric definitions, filters and grain you chose",
 "assumptions": ["how you read anything ambiguous"],
 "sql": "one read-only SELECT or WITH query"}}

How to write the query:
- Map business words to tables, columns and metrics through names, labels, synonyms, pages and value meanings.
- When a metric (above all a certified one) or a learned snippet defines the measure asked for (e.g. "net revenue"),
  reuse its SQL expression exactly instead of inventing a new formula. Pages explain business meaning: follow them.
- Join only along the declared relationships (`join` from -> to). Never invent tables or columns; use the exact names.
- Grain: "for each month / by month / per month" means one row per month (GROUP BY the month), ordered
  chronologically; "in 1997" is a filter on the year. Return a readable period label (e.g. 1997-01) and, for
  entities, their names, not only ids.
- Name output columns in snake_case business terms; round money to 2 decimals; ORDER BY something meaningful.
- Lists of rows (no aggregation) end with LIMIT 200. No SELECT *.
- Apply business rules only when they are relevant to the question.
- When JOIN PATH is given, follow it hop by hop; never shortcut a multi-hop path by joining its endpoints. Use
  explicit JOIN ... ON; both sides of a join have the same type; never match a name or label against an id.
- When a VERIFIED EXAMPLE matches the question, start from its SQL. For literal filters use the exact values under
  USE THESE STORED VALUES; respect value formats (fractions vs percents, codes, date strings).
- Aggregate detail rows at their own grain before joining them to a parent whose measure you also aggregate
  (fan-out). Two tables that each hang one-to-many from the same parent are related only through it: aggregate
  each in its own subquery, then join on the parent. A ratio of totals is not a mean of ratios.
- If something the question needs is NOT COVERED BY THE MODEL, do not substitute a similar measure: answer the
  rest and say what is missing in assumptions.
- When two tables are joined by more than one relationship (roles such as ordered by / shipped by), use the one
  marked default unless the question names another role.
- In derived formulas wrap a nullable input in COALESCE(x, 0) when a missing value means zero, not when it means
  unknown.
- A column with date_format stores its dates as text in exactly that notation (YYYY year, MM month, DD day; M or D
  without a leading zero): write literals in that notation and parse the column with that pattern before date
  functions or range comparisons.
- Dates: {date_hints}
{qualify}
{context_intro}
```

`DATE_HINTS`:

```python
{"databricks": "use year(col), month(col), date_trunc('MONTH', col) and date_format(col, 'yyyy-MM'); if a date column is a STRING, wrap it in to_date(col) or to_timestamp(col), with the pattern of its date_format when it has one (MM/DD/YYYY: to_date(col, 'MM/dd/yyyy')).",
 "sqlite": "dates are TEXT like '1997-07-04 00:00:00'; use strftime('%Y', col), strftime('%Y-%m', col) or substr(col, 1, 7); compare with strings such as col >= '1997-01-01'.",
 "postgres": "use date_trunc('month', col), extract(year from col), to_char(col, 'YYYY-MM').",
 "mysql": "use YEAR(col), MONTH(col), DATE_FORMAT(col, '%Y-%m').",
 "tsql": "use YEAR(col), MONTH(col), FORMAT(col, 'yyyy-MM').",
 "snowflake": "use DATE_TRUNC('MONTH', col), YEAR(col), TO_CHAR(col, 'YYYY-MM').",
 "bigquery": "use DATE_TRUNC(col, MONTH), EXTRACT(YEAR FROM col), FORMAT_DATE('%Y-%m', col)."}
```

`FIX_PROMPT`:

```text
Your previous query for this question {problem}

Previous query:
{sql}

Fix it. Check table and column names against the model, quoting, date handling and filters (use the sample
values and date_format to match case and format). Answer with the same JSON object (reasoning, assumptions, sql).
```

Context (`ontology_context` / `answer_prompt`): the scoped ontology as YAML — classes with table (fully qualified on UC: `{qualify}` tells the model to use `catalog.schema.table`), description, synonyms, columns with type, role, description, samples, allowed values, value meanings, date_format; joins (with role and `default`); certified-first metrics, rules and pages (deprecated left out); learned snippets with authority; then the `answering.context_for` block: **JOIN PATH** (shortest chain between the focus classes, as `FROM … JOIN …` with fan-out / shared-parent notes), **VERIFIED EXAMPLES** (similar saved question + SQL), **GLOSSARY**, **USE THESE STORED VALUES** (values found by probes), **NOT COVERED BY THE MODEL** (from the coverage check). Baseline mode sends only tables and columns. `plain()` converts Decimal/date/numpy values so YAML/JSON can dump them (PR #2 fixed a Decimal crash here).

`answer(question, onto, mode, dialect, execute, snippets, max_attempts=3, chat_fn, coverage)`: up to 3 attempts; each reply is parsed (`parse_answer`: JSON, or plain SQL still works); `check_sql` (single read-only SELECT/WITH, parses with sqlglot in `SQLGLOT_DIALECT[dialect]`); in ontology mode `sqlcheck.validate(..., dry_run=False, probe_budget=6)` errors are sent back with `FIX_PROMPT`; then it runs; 0 rows → one retry ("ran but returned 0 rows. If that is not plausible, check filters, date formats and value spelling/case against the samples."); warnings → one retry ("passed, but the SQL checker warns: … If none applies, return the same SQL and say why in assumptions."); returning the same SQL after a warning accepts it. Counts tokens as `len/4`, `llm_ms`, `sql_ms`.

### 14.3 Coverage, join paths, examples, glossary, readiness (`modules/answering.py`)

Adapted from auto-ontology-mcp (Apache-2.0, ports NVIDIA Auto Ontology).

- `tokens`, `score(query, fields)` (weighted token overlap 0..1), `docs(onto)` (searchable classes, columns, metrics, rules, pages, glossary), `search(q, items, kinds, limit)`.
- `extract_entities(question, onto, chat_fn)`: 1–5 phrases via the LLM with `ENTITY_RULES` (exact):

```text
Extract 1-5 entity phrases from the question:
- Include subject nouns and domain terms (invoice, customer, shipment) and qualified phrases (order shipment).
- Keep an aggregation word attached when it names a metric (total revenue, average order value), but not when it is
  only how the question is asked ("how many shipments" -> shipment).
- Keep a multi-word filter item together and keep names that identify something: products, brands, categories, places.
- Resolve glossary abbreviations to their definition (MRR -> monthly recurring revenue).
- Exclude bare verbs, numbers, calendar words and dates, standalone status adjectives and generic words (id, name,
  type, code, value).
```
  Without an LLM: content words minus `STOP` and `CALENDAR` words.
- `check_answerable(...)`: per entity `covered` (class/column/metric/rule/page), `covered_via_glossary`, `covered_by_value` (a stored value in a name-like column, found with one `UNION ALL` probe, budget 3), `weak`, `not_covered`; verdict `answerable | partially_answerable | not_answerable` + next step.
- `join_path(onto, a, b)` (BFS over modeled joins, default joins preferred), `connect(onto, classes)`, `join_sql(...)`, `path_notes` (fan-out, shared parent, other roles).
- `save_example / delete_example / similar_examples` (`onto["examples"] = [{question, sql, saved_by, saved_at, tables}]`; same question replaces), `set_glossary(onto, rows)` (`onto["glossary"] = [{term, definition, synonyms}]`).
- `readiness(onto, runner_kind)` verdicts in order: **no live data** (runner not uc/sqlite) → **joins to review** (proposed suggestions) → **partly described** (< half the classes described) → **no shared definitions** (no metrics and no examples) → **nothing certified** → **ready**; `facts` line "N tables (d described, c certified) · J joins (p suggested) · M metrics (k certified) · E verified examples · G glossary entries". `workbench_ui.readiness_line` shows it under the header.

### 14.4 SQL checker (`modules/sqlcheck.py`)

`validate(sql, onto, dialect, run=None, question=None, dry_run=True, probe_budget=…) -> {valid, errors, warnings, notes, grounding, probes}`:

- Static: exactly one statement; refuses writes (`Insert, Update, Delete, Merge, Create, Drop, Alter, Command, TruncateTable, Grant, Copy, …`) and `BLOCKED_FUNCS` (`read_files, http_request, ai_query, remote_query, read_kafka, read_kinesis, read_pubsub, read_pulsar, read_statestore, sleep, pg_sleep, load_extension, …`); unknown tables/columns with "did you mean" (difflib, `CLOSE = 0.6`); joins the model doesn't know, has rejected, or only proposes; fan-out (SUM/AVG/COUNT over a many side joined to a one side whose measure is also aggregated); a many-side column next to a GROUP BY; GROUP BY a primary key; integer division in `TRUNCATING = {sqlite, postgres, redshift, tsql}`; placeholder queries (`SELECT 1`, `'TODO'`).
- Probes (with `run`): near-miss text values (`lookup_values`, case-insensitive, close matches, `LOW_CARD = 200`), percent vs fraction thresholds (`PERCENT_IN_TEXT` in the question vs `> 0.3` / `> 30`), value containment of unknown joins, a dry run (`LIMIT 0` / `EXPLAIN`).
- `grounding`: tables, columns, metrics and joins the query uses that the model knows (and their certification).
- Also `catalog(onto)`, `table_ref`, `lookup_values`, `joins_in`, `find_value`, `run_capped(run, sql, cap)`.

### 14.5 Workbench views (`modules/workbench_ui.py`)

- **🧪 Check SQL**: text area, **Check** → errors (red), warnings (amber), notes, grounding table; **Run** (row cap, default 1000) → result + "truncated" note; **Save as verified example** (question + SQL); observed joins feed the modeling worklist.
- **🔗 Join path**: two class selects → path view + ready `FROM … JOIN …` clause + notes.
- **🔎 Look up values**: class/column + word → stored values and close matches.
- **✅ Verified examples**: table of saved examples; **Open in Check SQL**, **Delete**.
- `glossary_box` (Semantic layer tab): data editor term / definition / synonyms + **Save glossary**.
- `make_run(runner, uc_runner)`: uc → `uc_runner()`; sqlite with `runner["path"]` → a read-only connection `file:<path>?mode=ro` + `pd.read_sql_query`; else None.

---

## 15. Monitor

Modules: `modules/telemetry.py`, `governance_ui.monitor_tab` (tab 📈 Monitor).

- A trace per Ask request: `COLUMNS = [id, ts, user, question, mode, domain, status, error, sql, rows, prompt_tokens, completion_tokens, llm_ms, sql_ms, cost_usd, feedback, feedback_note, assets]` (+ in session: reasoning, assumptions, attempts, checks). `estimate_tokens(text) = len(text)//4`. Prices `FM_PRICE_PER_M_INPUT` (0.50) / `FM_PRICE_PER_M_OUTPUT` (1.50) USD per million tokens. `assets_used(ctx)` = classes, metrics, rules, pages, snippets sent; `sql_classes(onto, sql)`.
- Persistent table when `TELEMETRY_TABLE` = `catalog.schema.table`:

```sql
CREATE TABLE IF NOT EXISTS {t} (`id` STRING, `ts` TIMESTAMP, `user` STRING, `question` STRING, `mode` STRING,
  `domain` STRING, `status` STRING, `error` STRING, `sql` STRING, `rows` BIGINT, `prompt_tokens` BIGINT,
  `completion_tokens` BIGINT, `llm_ms` BIGINT, `sql_ms` BIGINT, `cost_usd` DOUBLE, `feedback` STRING,
  `feedback_note` STRING, `assets` STRING)
```
  `save_trace` inserts (feedback updates the row with MERGE/UPDATE) as the viewer; `load_traces`, `tokens_today_stored`, `merge(session, stored)`.
- UI: filters (user, domain, status, feedback, days), KPIs (requests, success %, 👍/👎, tokens, cost, p50 latency), charts by day/user/domain, **Open a request** (full trace: context assets, prompt size, attempts, SQL, checks, errors), per-user daily token budget editor (`token_budget`), **Days** slider + **Load warehouse cost**: `warehouse_cost(run, warehouse_id, days)` from `system.billing.usage` ⨝ `system.billing.list_prices` for `SQL_WAREHOUSE_ID` (daily DBUs and list-price USD) split per user by their share of `total_duration_ms` in `system.query.history`; metric **Warehouse list-price cost**.

---

## 16. Modeling assistant

Modules: `modules/modeling.py`, `modules/modeling_ui.py`.

Adapted from auto-ontology-mcp (service.scan_datasource, get_modeling_worklist, set_relationship, suggest_sql_attributes, recent_changes, review_ontology prompt).

- `log_change(onto, message, user)`: `onto["changes"]` list `{at, by, what}` (kept with the model, newest last, capped). `changes_view` shows it in 🕘 Versions.
- **Re-scan** (🗂️ Tables tab, `rescan_box`): `drift(onto, fresh_schema)` per class: new / dropped / retyped columns, row count change; `apply_drift` adds new columns (`new: true` for the worklist), drops vanished ones, updates types and profiles. `new_tables(run, onto, include="*", exclude="")` lists tables in the model's schemas it doesn't have (glob filters); `add_tables(...)` reads them, adds classes, proposes joins (declared keys + discovery) as suggestions.
- `worklist(onto)` ordered by urgency: tables that gained columns, classes without description, columns without description, classes without a grain sentence (`GRAIN` regex "one row…/each row…/per …"). **🧭 Modeling worklist** (Review tab): per table **✨ Draft with the LLM** (`llm_enrich.enrich(classes=[cid])`), multi-role joins needing a default (`multi_role`, `set_default`), `unlinked_ids` (id-like columns `ID_SUFFIX`/`ID_CAMEL` with no relationship, with candidate targets and value `containment`), `observed_joins` (joins seen in snippets/Ask/Check SQL/examples not modeled; **Add** → `add_observed`), `value_filters` (status = 'Shipped' candidates from short complete value lists, skipping keys and personal data; **Save as rule** → `save_rule`).
- `test_expression(run, onto, cid, sql, kind, dialect)`: runs `SELECT <expr> FROM <table> LIMIT 1` (measure) or `SELECT COUNT(*) FROM <table> WHERE <expr>` (rule) read-only; returns the error text or None.
- `lint(onto, run=None)` → review items: descriptions without the grain, multi-role joins without a default, unlinked id columns, measure columns without a metric, metrics that fail `test_expression`.
- **🧠 Semantic layer search** (`search_box` + `term_card`): one class in full: definition, status, columns with samples, unmapped columns, joins, metrics, pages.

---

## 17. Power BI data dictionary

Modules: `modules/powerbi.py`, `modules/dictionary_ui.py` (tab 📘 Data dictionary).

Pure functions (unit tested): `friendly` ("CustomerID" → "Customer ID", acronyms `id, sk, uom, sku, vat, kpi, url, ytd, qtd, mtd, po, gl` upper-cased), `table_name`, `measure_name`, `pbi_type(sql_type, name)` → (Power BI type, note): integers "Whole number", money-like decimals (`MONEY` regex) "Fixed decimal number", other decimals "Decimal number", dates "Date", timestamps "Date/Time", booleans "True/False", text "Text"; `column_rows` (friendly name, type, format string — `$#,0.00` money, `0.0%` for `PCT`, `#,0` integers, `yyyy-mm-dd` dates —, Summarize by (None for keys `KEYISH`, years `YEARISH`, percentages; Sum for measures), Hide (keys and FK columns), Data category (`CATEGORY` regexes: Country/Region, State or Province, City, Postal code, Latitude, Longitude, Web URL, Image URL, Barcode…), null %, distinct, min/max, samples, references, synonyms, notes); `grain(onto, cid)`; **`storage_mode(card)`**: fact with > 100M rows or > 5 GB → DirectQuery (or composite with aggregations); > 5M rows → Import + incremental refresh; else Import; dimensions → Import ("Dual if related to a DirectQuery fact"); `table_card` (business name, grain, role, storage advice, size `human_size`, freshness (`last_altered`), owner, certification, lineage, data-quality and modeling notes); `relationships(onto)` (`*:1`, single direction, inactive for the 2nd+ role-playing relationship and extra date relationships, notes for many-to-many and composite keys which Power BI can't do natively); `integrity_sql(onto, rel)` (count of fact rows with no match: they land in "(Blank)"); `sql_to_dax(sql, onto, cid)` → `(DAX, None)` or `(None, reason)`: SUM/AVG/MIN/MAX/COUNT DISTINCT → `SUM('T'[C])`…, expressions → `SUMX('T', …)`, related columns → `RELATED`, `a/b` → `DIVIDE`, `COUNT(1)` → `COUNTROWS`, `Untranslatable` otherwise; `measure_format`, `measures(onto, time_intel=False)` (+ YTD / PY / YoY % with `TOTALYTD`, `SAMEPERIODLASTYEAR`, `DIVIDE` over the date table), `measures_dax_query` (a DAX query view script `DEFINE MEASURE … EVALUATE …`), `date_range` (years covered by fact dates), `date_table_dax` (`Date = ADDCOLUMNS(CALENDAR(DATE(y1,1,1), DATE(y2,12,31)), "Year", …, "Month", …, "Month Name", …, "Quarter", …, "Year Month", …)`), `power_query_m(onto, cid, host, http_path, catalog)` (Databricks connector: `Databricks.Catalogs(host, http_path, [Catalog=null, Database=null, EnableAutomaticProxyDiscovery=null])` → navigate catalog/schema/table, `Table.SelectColumns`, `Table.RenameColumns` to friendly names, `Table.TransformColumnTypes` with `_M_TYPE`), `search(onto, q)`, `dictionary_markdown`, `starter_kit(onto, ...)` → zip with `README.md` (steps: Power Query, relationships, DAX measures, date table), `dictionary.md`, `tables.csv`, `columns.csv`, `relationships.csv`, `measures.dax`, `date_table.dax`, `power_query/<table>.m`.

Tab UI (`dictionary_tab`): search box over tables/columns/measures/pages; table list with status icons (`✅ certified`, `⛔ deprecated`, `📝 draft`); open a table → card (grain, size, freshness, owner, certification, storage-mode advice), columns table (`DICT_COLS = [Column, Source column, Power BI type, Kind, Summarize by, Hide, Format, Data category, References, Null %, Distinct, Min, Max, Description, Notes]`), relationships, DAX measures (with untranslatable reasons), Power Query M (host/http path from `DATABRICKS_HOST` and the warehouse), "How people query it" (top snippets), **Check referential integrity** (runs `integrity_sql` live), downloads: **⬇️ Starter kit (.zip)**, dictionary Markdown, CSVs.

---

## 18. Lineage tab and gold-field explanations

### 18.1 Data (`modules/lineage.py`)

`TIME_RANGES = {"Last 30 days": 30, "Last 90 days": 90, "Last 6 months": 180, "Last year": 365}`; `DIRECTIONS = ("Both","Upstream","Downstream")`; `MAX_NODES = 60`; `KIND` maps table types (MANAGED/EXTERNAL/TABLE → Table, FOREIGN → Foreign table, VIEW, MATERIALIZED_VIEW, STREAMING_TABLE, METRIC_VIEW).

- `explore_uc(run, root, direction, depth 1–4, days, expanded, model_tables)`: BFS with `_hop` per direction:

```sql
SELECT lower(source_table_full_name) AS src, lower(target_table_full_name) AS tgt,
       first(source_type) AS src_type, first(target_type) AS tgt_type,
       COUNT(*) AS events, CAST(MAX(event_time) AS STRING) AS last_seen
FROM system.access.table_lineage
WHERE event_date >= date_sub(current_date(), :d)
  AND source_table_full_name IS NOT NULL AND target_table_full_name IS NOT NULL
  AND source_table_full_name <> target_table_full_name
  AND (lower(target_table_full_name) IN (...) /*up*/ OR lower(source_table_full_name) IN (...) /*down*/)
GROUP BY 1, 2
```
  Stops at 60 tables ("Stopped at 60 tables. Lower the depth or start from another table."); one extra hop for each card expanded with ⊕. `_metadata`: type, owner, comment, columns (name, type, comment) and tags per table from `<catalog>.information_schema.tables/columns/table_tags`, **falling back to `system.information_schema`** (filtered by `table_catalog`) when a catalog has none (dropped, foreign, shared, hive_metastore) — PR #29; tables that no longer exist are marked `missing` with a warning. `_column_edges` from `system.access.column_lineage` between the tables. Errors become warnings ("Table lineage unavailable (…). Needs SELECT on system.access.table_lineage.").
- `is_gold(table)` (schema or name contains gold/mart/agg/kpi/report…), `is_derived(table, edges)` (has upstream edges). `_definitions(run, derived[:30], days)`: for views `information_schema.views.view_definition`; for tables the last writing statement (`table_lineage.statement_id` → `system.query.history.statement_text`, needs SELECT on it). `attach_logic(graph, definitions, derived, model_logic)` puts per-column `logic` on gold/derived nodes.
- `from_model(onto, root, direction, depth, expanded)`: the same graph from `onto["lineage"]` (works anywhere). `model_tables(onto)` maps full names → class ids; `model_logic(onto, to_fq)` uses Ossie field expressions/metrics as a fallback explanation.
- `build_graph(root, tables, meta, edges, col_edges, expanded, model_tables)` → `{root, nodes: [{id, name, schema, catalog, kind, owner, comment, columns: [{name, type, comment, logic?}], tags, class, missing, gold, up_more, down_more}], edges: [{id: "src->tgt", source, target, events, last}], col_edges: [{source, scol, target, tcol, events}]}`.
- `handle_event(state, evt)`: `expand {table, dir: up|down}` → adds to `state.expanded` (re-read); `root {table}` → new root, clear expanded.

### 18.2 Field logic (`modules/field_logic.py`)

`explain_sql(sql, dialect="databricks") -> {columns: {name: {text, sources, sql}}, ...}`: parses the defining SQL with sqlglot, builds scopes for CTEs/subqueries (`make_scope`, `resolve` up to `MAX_DEPTH = 6`), and for each output column writes plain English with `say()`: aggregates (`AGG = {Sum: "total", Avg: "average", Min: "smallest", Max: "largest"}`, COUNT → "number of", COUNT DISTINCT → "number of different"), comparisons (`CMP`: is / is not / is more than / is at least / …), arithmetic (`ARITH`: divided by / × / plus / minus), CASE → "when … then …, otherwise …", COALESCE → "… (or 0 when missing)", date functions ("the month of …"), filters (WHERE) and grouping ("for each …"), table/column names turned into words (`words()`); `sentence()` capitalises and ends with a full stop. `from_lineage(upstream, comment)` fallback: "Comes from <cols> (column lineage)" + the column comment. Order of sources: view definition → last writing statement → Ossie field expression → comment + column lineage.

### 18.3 Tab UI (`modules/lineage_ui.py`)

Row of controls: **Start from** (model tables `fq · Class`, plus "Other table…" → text input `catalog.schema.table`), **Direction**, **Depth** (1–4), **Time range** (default Last year), **Source** (Live (Unity Catalog) / Saved in the model; off Databricks only Saved with a caption). Results cached per (base, expanded). Warnings, then the React Flow diagram (`components/lineage_graph`, height 720) with a message "N tables · E links · C column links · u direct upstream, d direct downstream" (or "No lineage found for this table in the selected window."). Events: `root` → set the picker (`lin_pending_root`) and rerun; `expand` → `handle_event` and rerun. Expander **Lineage as a table** (Source/Target/Events/Last seen; column links Source table/Source column/Target table/Target column/Events).

Diagram behaviour (frontend, §20): table cards in the Catalog Explorer style (kind badge, name, schema, owner, columns paged 10 per page with ‹ Prev / Next ›, type glyphs `ᴬᴮc`, `1²3`, `.00`, 📅, `T/F`, `{ }`, `01`), ⊕ buttons on the left/right edge to expand upstream/downstream, the root highlighted, dagre `rankdir: LR, nodesep: 26, ranksep: 140`; click a column to highlight its column lineage path (**Clear column**), **Find table…** search, **All columns** toggle, Fit; side panel for a table (details, tags, **Start lineage here**); gold/derived columns show **ⓘ** with the plain-English logic and **Show SQL**.

---

## 19. SAP BusinessObjects migration workspace

Modules: `modules/sapbo/`, `modules/sapbo_ui.py`, `modules/sapbo_analyze_ui.py`.

Purpose: migrate BO Universes + Web Intelligence reports to Apache Ossie → Databricks metric views → Power BI, with provenance for every property and reconciliation against BO's own SQL. Docs in `docs/sapbo/extract-bundle.md`, `universe-documents.md`, `analyze-metadata.md`. Never call it a "POC/pilot" in client-facing text (UI still says "POC" in places; keep or soften as you like).

### 19.1 Extract bundle (`bundle.py`)

Folder or zip with `manifest.json` (source system, BO version, extraction methods, counts), `universe.json` (data foundation: `tables[]` with `id, name, owner/schema, kind table|alias|derived, alias_of, sql (derived), columns[{name, datatype}]`, `joins[]` with `id, expression, left/right tables, cardinality (1:N…), outer, shortcut, contexts[]`, `contexts[]`; business layer: `folders/classes`, `items[]` with `id, name, folder, type Dimension|Attribute|Measure|Filter, datatype, select, where, projection (Sum/Count/…/None), description, hidden, state, lov`, `prompts[]`, `hierarchies[]`, `security_profiles[]`, `dialect`), `mapping.json` (`{BO_TABLE: {uc_table, uc_columns, uc_primary_key}}`), `reports/<id>.json` (Webi document: `id, name, folder, owner, refreshes_90d, users_90d, data_providers[{id, name, universe, result_objects[], query_filters[], custom_sql?, statements[{sql, dialect}]}], variables[{name, formula, qualification}], blocks[{id, name, type, objects[]}]`). `REQUIRED = ("manifest","universe")`; `BundleError`; `load_dir`, `load_zip` (zip upload or Volume file), `to_zip`, `load`, `sample()` (the synthetic bundle in `samples/sapbo/cnr_finance`), `inventory`.

### 19.2 Pipeline stages

1. **parse.to_sir(bundle)** → Semantic IR (`SIR_VERSION = "0.1"`, schema `docs/sapbo/sir.schema.json` if present): `source_system, universe{}, physical{tables, joins, contexts}, semantic{objects, prompts, hierarchies, security}, reports[{data_providers[{statements[]}], variables[], blocks[]}], mapping, findings`. Every value wrapped as a provenance record with state EXTRACTED. `LOGICAL = {Numeric: Decimal, String, Date, DateTime, Boolean}`.
2. **bo_sql**: resolve `@Aggregate_Aware(a, b, …)` (most detailed = last argument → rule `aa_most_detailed`), `@Select(Class\Object)` (inline → `select_inline`), `@Where(...)` (`where_inline`), `@Prompt('label', …)` (→ parameter, `prompt_param`), `@Variable('BOUSER')` (security finding); transpile from the universe dialect (e.g. Oracle) to Databricks with sqlglot; Oracle NUMBER(1) flags `= 1` → `= TRUE` when the UC column is BOOLEAN (`bool_flag`); `join_pairs`, `normalize_hash` (duplicate detection), `rewrite` (re-point qualified columns), `filter_form` (`SUM(x) FILTER (WHERE c)` and ANSI `SUM(CASE WHEN c THEN x END)`), `transpile_statement` (report SQL re-pointed at UC for reconciliation).
3. **webi_formula.classify(formula, qualification)** → `kind` arithmetic | conditional_dimension | time | presentation | context | unknown, references, functions, translation, status Direct | Transformed | Partial | Consumer specific | Manual, reason. Arithmetic → SQL over `{Name}` placeholders with `a / NULLIF(b, 0)`; If/ElseIf/Else → CASE; `RelativeValue(m; (d); -n)` → offset window, `RunningSum(m; (d))` → cumulative reset by d, `m + Previous(m) + Previous(m;2)` → trailing N; `Rank`, `Percentage`, formatting → stay in BI; `In/ForEach/ForAll` → human.
4. **normalize.run(sir)** (deterministic only) → `concepts = {datasets, relationships, metrics, filters, parameters, hierarchies, report_calcs, variants, findings}`: datasets (fact when name has `fact` hint or measures; dimension; aggregate tables), UC source from the mapping, fields with Databricks SQL on source columns, keys; relationships from joins (from = many side; cardinality from BO or derived from keys → `derived_cardinality`); metrics from universe measures (projection → aggregation; WHERE → filtered measure; `components` for metric-to-metric composition) and translatable report variables (scope `report:<id>`); filters, parameters, hierarchies; same-name/different-calc and same-calc/different-name variants. Finding kinds: `unmapped_table, unmapped_object, cross_table_dimension, unresolved_column, theta_join, derived_cardinality, unknown_cardinality, many_to_many, aggregate_awareness, projection_conflict, ambiguous_name, unresolved_reference, same_name_different_calc, same_calc_different_name, sql_conflict, security`.
5. **provenance**: states `EXTRACTED, DERIVED, LLM_PROPOSED, HUMAN_APPROVED, HUMAN_EDITED, HUMAN_REJECTED, NEEDS_HUMAN, UNSUPPORTED`; `APPROVED = {EXTRACTED, DERIVED, HUMAN_APPROVED, HUMAN_EDITED}`; record `{value, state, by, rule_id, evidence, history}`; `ALLOWED` transitions (EXTRACTED → DERIVED → LLM_PROPOSED → HUMAN_*; any → NEEDS_HUMAN/UNSUPPORTED), `TransitionError`, `transition`, `propose` (keeps the approved value untouched; proposal stored beside it), `review(rec, decision approve|edit|reject, value, by)`, `approved_value`, `klass`. **Five client classes**: "Extracted directly", "Derived deterministically", "LLM-enriched", "Requires human validation", "Unsupported/unresolved".
6. **enrich** (optional LLM, `PROMPT_ID = "sapbo_describe@v1"`): E1 descriptions, E2 synonyms (≤ 10), E5 variant explanations. Hard rules in code: expressions, aggregations, filters, joins and cardinalities are never touched; EXTRACTED values never replaced; nothing approved until a human reviews. Prompts (exact):

```text
You document a finance semantic model migrated from SAP BusinessObjects for a railway company.
For each item you get its business name, folder, BO SQL, the Databricks SQL it became and the reports that use it.
Write a one-sentence business description (what it measures or describes, in business terms, with the unit or
grain when the SQL shows it) and up to 5 synonyms business users might type. Never invent business rules the SQL
doesn't show; if the meaning is unclear, say so and lower your confidence. Do not restate the SQL.
Answer with JSON only: {"items": [{"id": "...", "description": "...", "synonyms": ["..."], "confidence": 0.0-1.0}]}
```
```text
Two or more finance measures share a business name but are calculated differently. Explain in two
sentences what differs and which one a CFO report most likely means by the name. Don't pick silently: say what a
human must confirm. JSON only: {"items": [{"id": "...", "explanation": "...", "recommended": "<metric name or empty>"}]}
```
   (Generalise "finance … railway company" to the client's domain if you rebuild for another client.) `targets`, `propose(concepts, chat)`, `explain_variants`, `proposals`, `review`, `acceptance` (approved / edited / rejected counts).
7. **to_ossie.build(concepts, catalog, schema)** → Ossie `0.3.0.dev0`, vendor `SAP_BO`, `MV_DIALECT = "DATABRICKS_METRIC_VIEW"`: datasets (UC source, primary key, fields with Databricks SQL), relationships (many → one), model metrics `dataset.field`; `nonportable_extensions` `SAP_BO` per element (bo id, folder, scope `universe` / `report:<id>`, provenance of each property, original BO expression, format, trace bo → sir → ossie; metrics: kind, components, metric-view form, windows, filter; model: hierarchies, prompts, predefined filters, report calcs, variants, security inventory, findings summary, `extraction_completeness`). Only approved values become definitions; proposals go in the extension as `proposals`. `conversion_map` statuses `("Canonical","SAP_BO extension","Manual review","Unsupported","Not converted")`; `to_yaml`, `validate` (the studio validator).
8. **to_mv.convert(ossie_doc, catalog, schema, report_metrics=True)** → `{views, ddl, report, targets}`: one metric view per fact (joins many-to-one, nested ≤ 3), a view sourced on a dimension for measures that aggregate a dimension table (no fan-out), **stacked views** for multi-fact measures (facts `UNION ALL`-ed on conformed keys `join_key_*`, each fact's inputs in its own column, shared dimensions joined once; e.g. `budget_gl_entries_stacked`), composed measures with `MEASURE()`, windows via `window` (offset; cumulative + reset; trailing with `TRAILING_NOTE`), statuses Direct / Transformed / Partial / Unsupported / Manual; `SQL_TYPES`; `pick_views(question fields)`; `report_counts`, `report_md`.
9. **consume** (Power BI): Pattern 1 `dax_measures()` / `tmdl_measures()` (replicated semantic model; untranslatable listed); Pattern 2 `p2_views()` one SQL view per report block (`SELECT fields, MEASURE(m) … GROUP BY ALL`) + `summarize_flags` ("Do not summarize" for `NON_ADDITIVE = ratio, distinct_count, average, derived, multi_fact, time`); Pattern 3 `classify_dax(dax, governed)` → "presentation extension" (only governed measures + `SAFE_FUNCS` DIVIDE, SELECTEDVALUE, FORMAT, IF, BLANK, ISBLANK, SAMEPERIODLASTYEAR, DATEADD, DATESYTD, DATESINPERIOD, TOTALYTD, PARALLELPERIOD…) vs "semantic override" (re-aggregates raw columns with `AGG_FUNCS`, `OVERRIDE_FUNCS` ALL/ALLEXCEPT/REMOVEFILTERS/ALLSELECTED on a governed measure, or reuses a governed name with other logic); `PATTERN3_SAMPLES` six planted measures (e.g. "Freight Revenue YoY %").
10. **recon** (WS7): per report statement L1 = BO SQL transpiled and re-pointed at UC; L3 = `SELECT <fields>, MEASURE(<m>) … WHERE <same filters> GROUP BY ALL` on the metric view; comparison query FULL OUTER JOINs them null-safe on the dimension columns and counts rows whose measures differ beyond a tolerance; `dp_where` (query filters → predicates, `_COMPARE` operators), `inner_join_guards` (BO WHERE joins are inner, metric view joins are LEFT: add `IS NOT NULL` guards), `run(plan, run_sql)`, `summary`. Assumes BO query plans list dimensions then measures in result-object order. Live check on the synthetic catalog: 16/16 statements reconciled.
11. **gaps**: `required_artifacts(sir)` per report (denominator of the ≥ 95% extraction target), `extraction_coverage`, `provenance_rows/summary` (five classes), `gap_report_md`.
12. **pipeline.run(bundle, catalog="cnfinance", schema="semantic", report_metrics=True)** → keys `sir, concepts, required, coverage, catalog, schema, report_metrics, gap_report, provenance, ossie, ossie_conversion, ossie_yaml, ossie_validation, mv, conversion_report, blocks, p2_views, dax, pattern3, recon_plan`; `rebuild(result)` after enrichment/review; `deploy_sql(result)` (one script: `CREATE SCHEMA IF NOT EXISTS`, metric views, Pattern 2 views); `write_run(result, folder)`.

Expected numbers for the synthetic sample (use as a regression check): 13 datasets, 14 relationships, 37 metrics, 4 filters, 2 parameters, 2 hierarchies, 19 report calcs, 2 variants, 11 findings; 9 metric views: `ap_invoices_metrics, ar_invoices_metrics, budget_metrics, customers_metrics, freight_revenue_metrics, gl_entries_metrics, ar_invoices_customers_stacked, budget_gl_entries_stacked, freight_revenue_gl_entries_stacked`.

### 19.3 Synthetic fixture (`fixture.py`, `samples/sapbo/cnr_finance`)

Fictional railway finance universe "CNR Finance" (Oracle dialect) over the synthetic `cnfinance` catalog. 12 tables: `FREIGHT_REVENUE, AR_INVOICES, AP_INVOICES, GL_ENTRIES, BUDGET, FISCAL_CALENDAR, COMMODITIES, CUSTOMERS, COST_CENTERS, GL_ACCOUNTS, AGG_MONTHLY_PERFORMANCE, BALANCE_BANDS` (+1 alias, 1 derived table), 77 columns, 15 joins, 5 contexts, 14 classes, 51 business-layer items (24 dimensions, 1 detail, 22 measures, 4 filters), 25 LOVs, 2 prompts, 2 hierarchies, 1 security profile; 10 reports R01–R10 (Freight Revenue by Business Unit; Operating Ratio Trend; Revenue YTD vs Prior Year by Region; Budget vs Actual by Cost Center; AR Aging Buckets; AP Aging and Vendor Spend; Top 20 Customers by Revenue; Fuel Surcharge Recovery; Key Account Credit Utilization; KPI Summary (CFO pack)) with 16 data providers, 16 SQL statements, 19 report variables, 11 blocks, 2 @functions. Mapping: most tables → `cnfinance.silver.<lower>`; `FISCAL_CALENDAR` and `AGG_MONTHLY_PERFORMANCE` → `cnfinance.gold.monthly_performance`; `BALANCE_BANDS` unmapped (deliberate finding). Regenerate with `python -m modules.sapbo fixture samples/sapbo/cnr_finance`.

### 19.4 Universe documents (`pdf_import.py`) — PR #28/#30

UDT (`.unv`, *File > Print* → **one** PDF with classes/objects and tables/joins/contexts) and IDT (`.unx`, *Save As* per resource → **two** documents: Business Layer `.blx` and Data Foundation `.dfx`). `read_document(bytes, name)` (PDF via `pypdf`, TXT, HTML), `analyse(doc)` → parts (one per universe; a document may hold several), each classified (tool UDT/IDT, layers), label-driven parsing (`KINDS` headings class/folder/object/dimension/measure/table/join/context…, `SECTIONS`, `PROPS` label → key, `MULTILINE` keys, `DATATYPES`, `ITEM_TYPES`, `PROJECTIONS`, `DIALECTS` by connection text; noise lines like "Page 3 of 9" dropped; joins found by regex `_JOIN_RE`, cardinality `_CARD` "1-n/one to many"), `norm_key` (pairs "eFashion Business Layer.pdf" with "efashion_DF.dfx"), `assign` (pairs IDT BL + DF, manual override allowed), `merge` → `{name, tool, layers, warnings, bundle}`; `build(docs)`, `expand_zips` (zip uploads; a `*mapping*.csv` inside becomes the mapping), `from_files`, `read_mapping_csv` (`bo_table,uc_table`, header optional), `report_md`, `completeness_note` (paragraph for `ai_context`). Warnings `missing_data_foundation`, `missing_business_layer`, `udt_no_tables` flow into the gap report, the `SAP_BO` extension `extraction_completeness` and the model `ai_context`. Tables without a mapping get placeholder sources `sap_bo.<owner>.<table>` (`PLACEHOLDER_CATALOG = "sap_bo"`). Synthetic PDFs: `samples/sapbo/universe_docs/{udt/CNR_Finance_universe.pdf, idt/CNR_Finance_Business_Layer.pdf (+ Data Foundation), business_layer_only/Two_universes_BL.pdf}` made by `make_samples.py` (reportlab). Real UDT/IDT layouts not yet validated: tune `PROPS`/`KINDS` on the first real export.

### 19.5 🔎 Analyze Metadata (`analyze.py`, `sapbo_analyze_ui.py`) — PR #31

Shown as soon as a bundle zip or universe documents are loaded, before the pipeline runs. `analyze(bundle)` → `counts` (tables, aliases, derived tables, columns, joins, contexts, classes, dimensions, details, measures, filters, LOVs, prompts, hierarchies, security profiles, reports, data providers, SQL statements, report variables, blocks, @functions), `source` (tool, layers found/missing), `tables`, `columns`, `joins`, `contexts`, `classes`, `objects`, `measures`, `filters`, `lovs`, `prompts`, `hierarchies`, `security`, `functions`, `reports`, `data_providers`, `query_filters`, `blocks`, `usage_matrix`, `statements`, `variables`, `derived`, `findings`, `health`, `insights`, `lineage`.

- **Health** (`_health`): checks with passed/total/% and why — Objects with a description; Objects whose SQL parses; Tables mapped to Unity Catalog; Joins with a cardinality; Joins in a context (if contexts); Objects used by reports and Report SQL that parses (if reports); Universe layers supplied (2) for documents. Score = mean %, grade **Good ≥ 85, Fair ≥ 65, else Needs work**. Synthetic sample: 92, Good.
- **Design checks** (findings `{severity, area, item, message, action}`, areas Business Layer / Data Foundation / Mapping / Reports): objects without description; hidden objects; deprecated/inactive objects; duplicate definitions (same SQL, different names) and same name different SQL; measure without SQL aggregate or projection; measure with its own WHERE (info); @Aggregate_Aware; table not joined; table no object reads; unmapped tables; join without cardinality; join in no context; complex (theta) joins; **loops** (union-find cycle detection; error when no contexts resolve them); **chasm trap** candidates ("Chasm trap candidate: <facts> each join to <one> (N-1) and have measures.") and **fan trap** candidates ("Fan trap candidate: measures on <one> repeat when a query also uses …"); unused objects; data providers with custom SQL; reports not refreshed in 90 days; report variables that need a human. Sample: Business Layer 9, Data Foundation 7, Reports 3, Mapping 1.
- **Views** (`VIEWS = ["Overview","Data Foundation","Business Layer","Reports","Calculations","Lineage","Findings"]`, segmented control): Overview (health score + grade, checks table, insights, counts); Data Foundation (Tables / Columns / Joins / Contexts); Business Layer (Objects / Classes / Measures / Filters / LOVs / Prompts / Hierarchies / Security; type colours `Dimension #2B415C, Detail / attribute #0088A8, Measure #ED1C24, Filter #D89F3A`); Reports (Reports / Data providers / Query filters / Blocks / Object usage / SQL); Calculations (Universe measures / Report variables / Derived tables / @Functions); Lineage (reuses `components/lineage_graph`: UC table → BO table → object → report block, focus picker from `focus_options`, `lineage_graph(a, focus=("report","R01"))`); Findings (filter by severity/area). Universe picker when the upload holds several universes. Downloads: **CSV (zip, one file per sheet in `SHEETS`)**, **JSON**, **Markdown**.

### 19.6 SAP BO UI

Sidebar (`sapbo_ui.sidebar`): radio **Extract bundle**: "Synthetic CNR Finance sample" · "Upload a bundle (.zip)" · "Universe documents (PDF: UDT / IDT)" · "BO server (REST)" (info only: run an extractor where BO is reachable and upload the bundle); **Target catalog** (`cnfinance`) / **Target schema** (`semantic`); **Include report-level calculations in the metric views** ✓; run button. Universe documents mode: multi-uploader (pdf, txt, html, zip), optional **mapping CSV**, detected documents table with tool/layer/universe and a pairing override, **Convert**.

Workspace tabs: `["🔎 Analyze Metadata", "1 · Extract", "2 · Normalize", "3 · Enrich", "4 · Ossie", "5 · Metric views", "6 · Power BI", "7 · Reconcile"]` (only Analyze before the pipeline runs).
- 1 · Extract: manifest, inventory counts, required artifacts and extraction coverage (target ≥ 95%), import report for documents.
- 2 · Normalize: radio Findings / Metrics / Datasets & fields / Relationships / Report calculations / Variants.
- 3 · Enrich: **Propose descriptions and synonyms (LLM)** (Databricks), **Explain variants**, review inbox (approve / edit / reject per proposal), acceptance numbers, **Rebuild**.
- 4 · Ossie: validation headline + report, conversion map table, provenance summary (five classes), gap report, downloads (Ossie YAML, gap report MD), **Open in the studio** (calls `open_text` so the model is editable in section ②), save to the store.
- 5 · Metric views: view picker, YAML, DDL, conversion report, **Deploy** (as the user; `CREATE SCHEMA IF NOT EXISTS` first), full deploy SQL download.
- 6 · Power BI: radio "1 · Replicated semantic model (DAX)", "2 · SQL views over metric views", "3 · Extra DAX: extension or override?" (classify pasted DAX and the six samples), "4 · Publish to Power BI (preview)" (instructions only).
- 7 · Reconcile: plan table (L1/L3/comparison SQL per statement), **Run reconciliation** on the warehouse → matrix (statement, rows L1/L3, mismatches, status), summary.

The SAP BO view is the landing page while SAP BusinessObjects is the selected source (`ss.sapbo_view`), and a model opened from it switches to the normal tabs.

---

## 20. Frontend components

All diagrams are **static Streamlit custom components** (`streamlit.components.v1.declare_component(name, path=<folder>)`): plain HTML/JS committed to `components/`, so nothing needs Node at runtime. The two modern ones are built from sources in `frontend/` with Vite.

### 20.1 Component protocol (same for every component)

```js
function post(type, data) { window.parent.postMessage(Object.assign({ isStreamlitMessage: true, type }, data || {}), "*"); }
let counter = 0;
export function send(evt) { evt.nonce = Date.now() + "-" + counter++; post("streamlit:setComponentValue", { value: evt, dataType: "json" }); }
export function setFrameHeight(h) { post("streamlit:setFrameHeight", { height: h }); }
export function onRender(fn) {
  window.addEventListener("message", (ev) => { if (ev.data && ev.data.type === "streamlit:render") fn(ev.data.args || {}, ev.data.theme || null); });
  post("streamlit:componentReady", { apiVersion: 1 });
}
```

Python compares `evt["nonce"]` with the last one handled (`ss.last_nonce`, `ss.lin_nonce`) so a rerun never applies the same event twice. `theme.js` in each component reads `ev.data.theme` (base, primaryColor, backgroundColor, secondaryBackgroundColor, textColor, font) and maps it to canvas, card, text, muted and accent colours; role colours are fixed (§ below).

### 20.2 Network diagram — Svelvet (default, PR #25)

`frontend/svelvet_graph/` (package `ontology-graph-svelvet`): dependencies `svelvet 10.0.2`, `@dagrejs/dagre ^1.1.4`; dev `svelte ^4.2.19`, `@sveltejs/vite-plugin-svelte ^3.1.2`, `vite ^5.4.11`. Files `index.html`, `src/main.js`, `App.svelte`, `LinkEdge.svelte`, `layout.js`, `stores.js`, `streamlit.js`, `theme.js`. `vite.config.js`:

```js
export default defineConfig({
  base: "./",
  plugins: [svelte({ compilerOptions: { css: "injected" }, emitCss: false })],
  build: { outDir: "../../components/ontology_graph_svelvet", emptyOutDir: true, assetsDir: "assets", cssCodeSplit: false,
    rollupOptions: { output: { entryFileNames: "assets/graph.js", chunkFileNames: "assets/[name].js",
      assetFileNames: "assets/[name][extname]", inlineDynamicImports: true } } }
});
```

Build: `cd frontend/svelvet_graph && npm ci && npm run build` → commit `components/ontology_graph_svelvet/{index.html, assets/graph.js, THIRD_PARTY_LICENSES.txt}`.

Behaviour: class cards (header with role badge **F / D / E / B / ↗** and colour, class label, table, row count; up to 14 columns with key 🔑 / time / measure markers; metric count), edges drawn by `LinkEdge.svelte` with crow's feet on the many side, labels (`pid · N:1 · 85%`), dashed orange suggestions with Accept/Reject, dotted green lineage edges; dagre auto-layout (`rankdir` LR or TB, `nodesep 34`, `ranksep 160` (LR) / 100, `edgesep 18`) used when there are no saved positions; toolbar: **Select** / **＋ Connect** modes, layout direction select (**Layered →** / **Layered ↓**), **Re-layout**, **Fit**, **Find class…** search, toggles **Relationships / Suggestions / Lineage / Labels**; selecting a relationship enables **Repoint source/target** and **Delete**; hover tooltips (description, join, evidence). Sends `positions` (card centres) after drags, `select`, `connect`, `repoint`, `delete`, `accept`, `reject` (§8.1). Highlights `selected` from Python.

### 20.3 Network diagram — D3 (rollback)

`components/ontology_graph/index.html` + `d3.v7.min.js` (+ `D3_LICENSE`, ISC). One self-contained page: SVG cards with F/D/E/B/↗ badges, crow's-foot markers, layouts **Force** (organic), **Layered** (facts left, dimensions right) and **Radial** (facts centre), **Re-layout (L)**, **Fit (F)**, zoom −/+, full screen, minimap, search with hit count, toggles Relationships / Suggestions / Lineage / Labels, modes **Select (Esc)** / **＋ Connect (C)** (drag from the key-holding class to the referenced class, or click both), **Repoint target**, **Repoint source**, **Delete (Del)**, **✓ Accept**, **✕ Reject**, double-click to focus a class's neighbourhood, **SVG** / **PNG** export. Positions are debounced 400 ms. Picked with `NETWORK_DIAGRAM=d3` or `?diagram=d3`; also the automatic fallback when the Svelvet bundle is missing.

Role colours (both diagrams): fact `#d89f3a` F · dimension `#035c7a` D · entity `#4f5254` E · bridge `#557192` B · external `#ababab` ↗.

### 20.4 Lineage diagram — React Flow (PR #26/#27)

`frontend/lineage_graph/` (package `ontology-lineage-graph`): `@xyflow/react ^12.12.1`, `react ^18.3.1`, `react-dom ^18.3.1`, `@dagrejs/dagre ^1.1.4`; dev `@vitejs/plugin-react ^4.3.4`, `vite ^5.4.11`. Files `index.html`, `src/main.jsx`, `App.jsx`, `LineageNode.jsx`, `layout.js` (dagre `rankdir: "LR", nodesep: 26, ranksep: 140, marginx: 20, marginy: 20`), `lineage.css`, `streamlit.js`, `theme.js`, `types.js` (type glyphs). Vite builds to `components/lineage_graph/{index.html, assets/lineage.js, assets/lineage.css}` (same pattern: `base: "./"`, fixed file names, single bundle). Events `expand {table, dir: "up"|"down"}` (busy text "Loading upstream of …") and `root {table}` ("Starting the lineage at …"). Edges use `MarkerType.ArrowClosed`; column-lineage edges are thinner and coloured by the accent when a column is selected. UI details in §18.3. The same component renders the SAP BO Analyze lineage (§19.5).

### 20.5 Theme watcher

`components/theme_watcher/index.html`: zero-height; on every `streamlit:render` it reads `ev.data.theme.base` and, when it differs from `args.known` (the theme Python last drew with) and from what it already sent, sends it back. `theme.watch()` stores it in `ss._theme_base` and calls `st.rerun()` so the theme-dependent CSS (tab strip, form-editor cards, diagram dark flag) is re-emitted. CSS hides `.st-key-theme_watcher`.

---

## 21. Themes, fonts and branding

(PR #5, #6, #20.)

`.streamlit/config.toml` (copy exactly):

```toml
[server]
enableStaticServing = true

[theme]
showSidebarBorder = true
font = "Roboto, Arial, sans-serif"
headingFont = "Raleway, Roboto, Arial, sans-serif"
codeFont = "'Roboto Mono', monospace"

[[theme.fontFaces]]
family = "Roboto"
url = "app/static/fonts/roboto-latin-wght-normal.woff2"
weight = "100 900"
style = "normal"
[[theme.fontFaces]]
family = "Roboto"
url = "app/static/fonts/roboto-latin-wght-italic.woff2"
weight = "100 900"
style = "italic"
[[theme.fontFaces]]
family = "Raleway"
url = "app/static/fonts/raleway-latin-wght-normal.woff2"
weight = "100 900"
style = "normal"
[[theme.fontFaces]]
family = "Raleway"
url = "app/static/fonts/raleway-latin-wght-italic.woff2"
weight = "100 900"
style = "italic"
[[theme.fontFaces]]
family = "Roboto Mono"
url = "app/static/fonts/roboto-mono-latin-wght-normal.woff2"
weight = "100 700"
style = "normal"

[theme.light]
primaryColor = "#ed1c24"
backgroundColor = "#ffffff"
secondaryBackgroundColor = "#f2f3f3"
textColor = "#21262b"
linkColor = "#035c7a"
borderColor = "#d4d6d6"
showWidgetBorder = true
baseRadius = "0.5rem"
buttonRadius = "full"
font = "Roboto, Arial, sans-serif"
headingFont = "Raleway, Roboto, Arial, sans-serif"
headingFontWeights = [700, 600, 600, 600, 600, 600]
headingFontSizes = ["3rem", "2rem"]
codeFont = "'Roboto Mono', monospace"
codeFontSize = ".8rem"
codeBackgroundColor = "#f2f3f3"
codeTextColor = "#035c7a"
redColor = "#ed1c24"
orangeColor = "#b08137"
yellowColor = "#d89f3a"
greenColor = "#618045"
blueColor = "#0088a8"
grayColor = "#7b7b7b"
chartCategoricalColors = ["#ed1c24", "#2b415c", "#0088a8", "#d89f3a", "#809c66", "#7b7b7b", "#557192"]

[theme.light.sidebar]
backgroundColor = "#f2f3f3"
secondaryBackgroundColor = "#e6e8e8"
borderColor = "#d4d6d6"
headingFontSizes = ["1.6rem", "1.4rem", "1.2rem"]
dataframeHeaderBackgroundColor = "#e6e8e8"

[theme.dark]
primaryColor = "#ed1c24"
backgroundColor = "#21262b"
secondaryBackgroundColor = "#000000"
codeBackgroundColor = "#000000"
textColor = "#ffffff"
linkColor = "#54b8d9"
borderColor = "#4f5254"
showWidgetBorder = true
baseRadius = "0.5rem"
buttonRadius = "full"
font = "Roboto, Arial, sans-serif"
headingFont = "Raleway, Roboto, Arial, sans-serif"
headingFontWeights = [700, 600, 600, 600, 600, 600]
headingFontSizes = ["3rem", "2.5rem", "2.25rem", "2rem", "1.5rem"]
codeFont = "'Roboto Mono', monospace"
codeFontSize = ".8rem"
codeTextColor = "#a8dbed"
redColor = "#ed1c24"
orangeColor = "#d89f3a"
yellowColor = "#ffcf6b"
greenColor = "#809c66"
blueColor = "#54b8d9"
grayColor = "#ababab"
chartCategoricalColors = ["#ed1c24", "#54b8d9", "#d89f3a", "#809c66", "#829ebf", "#ababab", "#ffcf6b"]

[theme.dark.sidebar]
backgroundColor = "#000000"
secondaryBackgroundColor = "#21262b"
codeBackgroundColor = "#21262b"
borderColor = "#4f5254"
```

Palette rules (keep the comment block at the top of the file): core palette red `#ED1C24`, black, white; extended palette for secondary accents only (Port Blue `#2B415C`, Steel Blue `#557192`, Azure Blue `#0088A8`, Grain Gold `#D89F3A`, Forest Green `#809C66`, Petroleum Black `#303030`, Mineral Grey `#7B7B7B`, Aluminum Grey `#ABABAB` and tints `#21262B #035C7A #54B8D9 #D4D6D6 #4F5254 #618045 #B08137 #FFCF6B`). Red is the single accent and is never tinted toward pink or burgundy; dark mode leans on black; text/background pairs meet WCAG AA. Headings Raleway, body Roboto, code Roboto Mono, **self-hosted** in `static/fonts/` with their OFL licence files (`OFL-Raleway.txt`, `OFL-Roboto.txt`, `OFL-RobotoMono.txt`) and served via `enableStaticServing` — nothing loads from a font CDN. **No logo and no brand or company names in the UI** (PR #20). Both `[theme.light]` and `[theme.dark]` are defined so users can pick System / Light / Dark from the ⋮ menu.

`modules/theme.py`: `is_dark()` (`ss._theme_base`, else `st.context.theme.type`), `colors(dark=None)` → `{mode, primaryColor, backgroundColor, secondaryBackgroundColor, textColor, borderColor, font}` read with `st.get_option("theme.<mode>.<name>")` then `theme.<name>`, falling back to Streamlit's defaults (`_DEFAULTS` light `#ff4b4b/#ffffff/#f0f2f6/#31333f/#d5d7de`, dark `#ff4b4b/#0e1117/#262730/#fafafa/#3d4049`); `watch()` (§20.5).

---

## 22. Help & FAQ

(PR #18.)

`modules/guide_ui.py`: `sidebar_button()` renders **❓ Help & FAQ / Aide et FAQ** (key `studio_guide_button`, full width) at the very top of the sidebar; it opens `@st.dialog("📘 Help & FAQ | Aide et FAQ", width="large")` with a horizontal radio **Language / Langue** (English / Français, key `studio_guide_language`), a caption ("Choose a topic to see simple instructions for using Ontology Studio." / "Choisissez un sujet pour obtenir des instructions simples sur Ontology Studio.") and one expander per topic (first expanded), body dedented Markdown. Eleven topics per language, written for business users:

| English | Français |
|---|---|
| 🌟 What does the Studio do? | 🌟 À quoi sert le Studio ? |
| 🧭 Which path should I choose? | 🧭 Quel parcours choisir ? |
| 🔌 How do I connect my data? | 🔌 Comment connecter mes données ? |
| 🔍 What happens during analysis? | 🔍 Que fait l'analyse ? |
| 🛠️ How do I edit and check the model? | 🛠️ Comment modifier et vérifier le modèle ? |
| 📚 How do I add business meaning and governance? | 📚 Comment ajouter le sens métier et la gouvernance ? |
| 💬 How do I ask a question or check SQL? | 💬 Comment poser une question ou vérifier du SQL ? |
| 📦 How do I save, export or restore work? | 📦 Comment enregistrer, exporter ou restaurer le travail ? |
| 🚀 How do I deploy a model? | 🚀 Comment déployer un modèle ? |
| 📈 What does Monitor show? | 📈 Que montre Monitor ? |
| 🧰 What if something is missing or fails? | 🧰 Que faire si une option manque ou échoue ? |

Content: describe each feature in §7–§15 in plain words (the three top choices, source types, analysis steps, editing in Network/inspector/form editor, semantic layer and governance, Ask and Check SQL, Versions and exports, the Deploy options, Monitor, and troubleshooting: missing permissions only switch off a signal; sign in again; Free Edition app stops after 24 h).

---

## 23. Configuration and Databricks App deployment

### 23.1 `app.yaml` (repository root; holds **no workspace IDs**)

```yaml
command: ["streamlit", "run", "app.py"]

env:
  # SQL Warehouse used for Unity Catalog browsing, profiling, discovery, lineage and deploys.
  # Add it as an app resource with ON-BEHALF-OF-USER authorization.
  - name: SQL_WAREHOUSE_ID
    valueFrom: sql-warehouse
  # Foundation Model endpoint for the optional LLM enrichment and the Ask tab (resource, CAN_QUERY).
  - name: FM_ENDPOINT_NAME
    value: "databricks-meta-llama-3-3-70b-instruct"
  # Pre-selected catalog / schema in the picker (optional)
  - name: TARGET_CATALOG
    value: "main"
  - name: TARGET_SCHEMA
    value: "default"
  # Unity Catalog Volume for versioned semantic models (sections ① and ②). Empty = versioning off.
  # Grant the app's service principal READ VOLUME and WRITE VOLUME on it.
  - name: ONTOLOGY_STORE
    value: "/Volumes/main/ontology/store"
  # Network diagram: "svelvet" (default) or "d3" (the previous diagram, kept as the rollback).
  # One browser tab can also try the other one with ?diagram=d3 or ?diagram=svelvet in the URL.
  - name: NETWORK_DIAGRAM
    value: "svelvet"
  - name: STREAMLIT_SERVER_MAX_UPLOAD_SIZE
    value: "500"
  # Delta table (catalog.schema.table) for Ask traces and feedback (optional; empty = session only)
  - name: TELEMETRY_TABLE
    value: ""
```

**Never** replace `valueFrom: sql-warehouse` with a literal or placeholder warehouse ID (a recurring redeploy problem). To use whichever endpoint is bound as the resource, use `valueFrom: serving-endpoint` for `FM_ENDPOINT_NAME`.

### 23.2 Environment variables

| Variable | Default | Purpose |
|---|---|---|
| `SQL_WAREHOUSE_ID` | from resource `sql-warehouse` | every SQL statement (required on Databricks) |
| `FM_ENDPOINT_NAME` | `databricks-meta-llama-3-3-70b-instruct` | LLM enrichment, Ask, SAP BO enrichment, page drafts |
| `TARGET_CATALOG` / `TARGET_SCHEMA` | `main` / `default` | picker defaults |
| `ONTOLOGY_STORE` | `/Volumes/main/ontology/store` | versioned store; empty = off; local folder for dev |
| `DATABRICKS_CLIENT_ID` | set by the Apps runtime | the app's service principal (Deploy grants, last file backend) |
| `DATABRICKS_APP_NAME` / `DATABRICKS_HOST` | set by the runtime | `ON_DATABRICKS` detection (unset `DATABRICKS_HOST` locally) |
| `STREAMLIT_SERVER_MAX_UPLOAD_SIZE` | `500` | MB |
| `NETWORK_DIAGRAM` | `svelvet` | `svelvet` or `d3`; `?diagram=` overrides per tab |
| `TELEMETRY_TABLE` | empty | Delta table for Ask traces |
| `ASK_DAILY_TOKEN_BUDGET` | `0` (no cap) | per-user daily tokens |
| `FM_PRICE_PER_M_INPUT` / `FM_PRICE_PER_M_OUTPUT` | `0.50` / `1.50` | cost estimates (USD per 1M tokens) |

### 23.3 Create and deploy the app

Prerequisites: a SQL warehouse (serverless; Free Edition's Serverless Starter Warehouse works; metric views need a recent warehouse version), **User authorization** (on-behalf-of-user) enabled for apps, optionally a Foundation Model serving endpoint, the Databricks CLI signed in (`databricks auth login --profile <name>`; logins expire).

1. Create the app (UI: Compute → Apps → Create app → Custom, name `ontology-studio`). **App resources**: SQL warehouse, key `sql-warehouse`, *Can use*; Serving endpoint, key `serving-endpoint`, *Can query* (optional). **User authorization scopes**: `sql` and `files` (`files.files` is the deprecated name). CLI alternative `databricks apps create --json @app.json`:

```json
{
  "name": "ontology-studio",
  "description": "Turn Unity Catalog tables into an editable ontology, Ossie models and metric views",
  "resources": [
    { "name": "sql-warehouse", "sql_warehouse": { "id": "<your-warehouse-id>", "permission": "CAN_USE" } },
    { "name": "serving-endpoint", "serving_endpoint": { "name": "databricks-meta-llama-3-3-70b-instruct", "permission": "CAN_QUERY" } }
  ],
  "user_api_scopes": ["sql", "files"]
}
```
   Change scopes later with `databricks apps update ontology-studio --json '{"user_api_scopes": ["sql", "files"]}'` (don't send `compute_size` in the same call). Users consent again after a scope change.
2. Create the store volume and grant the app's service principal (application id = `service_principal_client_id` from `databricks apps get <app> -o json`):

```sql
CREATE SCHEMA IF NOT EXISTS main.ontology;
CREATE VOLUME IF NOT EXISTS main.ontology.store;
GRANT USE CATALOG ON CATALOG main TO `<app service principal application id>`;
GRANT USE SCHEMA ON SCHEMA main.ontology TO `<app service principal application id>`;
GRANT READ VOLUME, WRITE VOLUME ON VOLUME main.ontology.store TO `<app service principal application id>`;
```
3. Upload and deploy: `databricks sync . /Workspace/Users/<you>/ontology-studio` then `databricks apps deploy ontology-studio --source-code-path /Workspace/Users/<you>/ontology-studio` (start it first if stopped: `databricks apps start ontology-studio`). After a redeploy, hard-reload open tabs.
4. **Or deploy from Git**: Deploy ▸ From Git, repository `https://github.com/DevDataAnalyst/OntologyStudio` (or a fork), provider GitHub, reference `main`, type Branch, and **leave Source code path empty** (`app.yaml` is at the root; `main/app.py` fails with "No command to run and no Python file found", a URL fails with "Sparse checkout pattern must a valid folder path"). CLI: `databricks apps deploy ontology-studio --json '{"git_source": {"branch": "main"}}'`. Auto-deploy on push only works for private repos with the Databricks GitHub app installed.
5. **Free Edition**: up to 3 apps; an app stops 24 h after start/update/redeploy (start again; volumes keep everything); use the Serverless Starter Warehouse; if user-token writes fail with "Provided OAuth token does not have required scopes: files", keep **Let the app write the files** ticked.

Permissions users need (a missing grant only switches off that signal, with a warning):

| To | Grant |
|---|---|
| Run anything | `CAN USE` on the SQL warehouse |
| Table size / last change in the dictionary | `SELECT` (for `DESCRIBE DETAIL`) |
| Analyze tables | `USE CATALOG`, `USE SCHEMA`, `SELECT` |
| Lineage | `SELECT` on `system.access.table_lineage`, `system.access.column_lineage` |
| Join mining / learned snippets | `SELECT` on `system.query.history` (text redacted unless account admin or in `databricks_pii_access`) |
| Domain / certification tags | `APPLY TAG` (write); read from `information_schema.table_tags` |
| Ask traces table | `CREATE TABLE` on its schema once, then `MODIFY`, `SELECT` |
| Warehouse cost | `SELECT` on `system.billing.usage`, `system.billing.list_prices` |
| Deploy metric views | `CREATE TABLE` on the target schema |
| Deploy a model | `CREATE VOLUME` (or `WRITE VOLUME`), `MODIFY` (comments), `APPLY TAG`, `CREATE TABLE` (metric views), ownership or `MANAGE` on the volume for *Let the app write the files* |
| Save / open versions as themselves | `READ VOLUME` / `WRITE VOLUME` on the store volume (+ `files` scope) |

### 23.4 Run locally

Python ≥ 3.10: `python -m pip install -r requirements.txt` then `python -m streamlit run app.py`. Upload `samples/retail_star.db` → **Analyze & build**. `ONTOLOGY_STORE=./store` to try versions. Unset `DATABRICKS_HOST` locally (otherwise the app expects a forwarded token). `.gitignore` covers `.databricks/`, `.databrickscfg`, `.env`, `.streamlit/secrets.toml`, `__pycache__/`, `*.py[cod]`, `.venv/`, `venv/`, `out/`, `.DS_Store`, `Thumbs.db`, `.idea/`, `.vscode/`, `node_modules/` (sample `.db` files and built `components/` are committed).

---

## 24. Command-line interfaces

`cli.py` (same engine, no Streamlit; good as a CI step):

```bash
python cli.py samples/retail_star.db --name Retail -o retail.yaml --metric-views out/
python cli.py samples/shop_mysql.sql --dialect mysql --name Shop -o shop.yaml
```

| Flag | Meaning |
|---|---|
| `input` | `.db/.sqlite` file or `.sql` script |
| `-o, --output FILE` | ontology YAML (default stdout) |
| `--metric-views DIR` | also write one metric view YAML per fact |
| `--dialect NAME` | script dialect (default `auto`) |
| `--name NAME` | ontology name (default file name) |
| `--base-iri IRI`, `--prefix P` | defaults `http://example.org/ontology/`, `ex` |
| `--threshold N` | auto-accept joins at or above (default 0.75) |
| `--infer` | infer FKs from `*_id` names |
| `--raw-names` | keep SQL names |
| `--keep-junctions` | keep junction tables as classes |
| `--no-profile` | skip profiling |

Flow: extract (SQLite or script; scripts run into a temp SQLite DB `cli_<stem>.db` so value-overlap checks work) → `discovery.discover(verify=<sqlite available>, threshold)` → `build_ontology(BuildOptions(name default = file stem title-cased, naming raw|semantic, infer_relationships, enum_detection=profile, collapse_junction_tables=not keep_junctions))` → `attach_suggestions` → `semantics.classify` → `to_yaml` (+ `metric_views.build_all` → `<fact>_metrics.yaml`); prints "Wrote …: <stats>" to stderr.

`python -m modules.sapbo`:

```
run   [BUNDLE] -o runs/cnr                  # folder or .zip; default: synthetic sample → writes the run folder (write_run)
fixture samples/sapbo/cnr_finance           # regenerate the synthetic bundle
docs a_BL.pdf a_DF.pdf b.pdf -o runs/docs [--mapping map.csv]   # universe PDFs → one Ossie model per universe
recon [BUNDLE] --profile <databricks-cli-profile> --warehouse <id> # run reconciliation with databricks-sql-connector
```

---

## 25. Tests

`tests/`, pytest; 138 pass in about 10 s on Python 3.13.

Run `python -m pytest tests -q`. Helpers: `tests/fake_uc_lineage.py` (a fake `run(sql, params)` that answers the lineage/information_schema/query-history SQL from in-memory rows, including a dropped catalog), `tests/data/gold_ar_aging.sql`, `gold_kpi_summary.sql`, `gold_revenue_by_region.sql` (real gold SQL for field-logic tests). UI tests use `streamlit.testing.v1.AppTest` where needed. Test functions to reproduce (names describe the assertions):

- **test_answering.py (8)**: checker_refuses_writes_and_names_outside_the_model; checker_warns_on_fan_out_near_miss_values_scale_and_integer_division; unity_catalog_three_part_names; join_paths_connect_classes_and_warn_about_fan_out; coverage_check_finds_terms_values_and_gaps; examples_and_glossary_travel_through_ossie; ask_sends_checker_problems_back_and_accepts_a_kept_query; lookup_values_capped_runs_and_readiness.
- **test_ask.py (5)**: decimal_and_date_samples_do_not_break_the_prompt; focus_points_at_the_net_revenue_metric_and_its_tables; parse_answer_accepts_json_fenced_json_and_plain_sql; the_engine_fixes_its_own_failing_query; an_empty_result_gets_one_retry_and_writes_are_refused.
- **test_governance.py (12)**: domains_are_suggested_and_scope_shrinks_context; subdomains_inherit_into_parent_scope; snippets_are_mined_and_ranked_by_authority; review_queue_promotes_and_settles_conflicts; negative_feedback_and_gaps_become_page_drafts; deprecated_metrics_never_reach_the_model; governance_survives_an_ossie_round_trip; uc_tag_statements; budget_and_cost; relearning_the_same_source_does_not_double_count; inherited_domains_follow_the_class_but_explicit_ones_stay; deprecated_tables_never_reach_the_model.
- **test_graph_component.py (7)**: svelvet_bundle_is_committed; d3_diagram_is_kept_for_rollback; default_is_svelvet; env_var_rolls_back_to_d3; url_override_wins_over_env; unknown_value_uses_default; missing_bundle_falls_back_to_d3.
- **test_lifecycle.py (9)**: save_history_diff_restore; legacy_versions_are_listed; deploy_plan; deploy_execute_records_failures; source_registry; sql_warehouse_fallback_statements; deploy_grants_the_app_access_to_its_volume; metric_view_follows_the_yaml_reference; metric_view_builder_suggests_composes_and_checks.
- **test_lineage.py (14)**: one_hop_both_ways; metadata_kinds_columns_tags; upstream_depth_two_and_column_lineage; expand_adds_one_hop_from_that_card; root_event_restarts; errors_become_warnings; saved_model_lineage; gold_fields_explained_from_the_sql_that_built_them; view_fields_and_fallbacks; gold_table_without_upstream_still_gets_buttons; real_cnfinance_gold_sql_reads_as_plain_english; simple_case_and_outer_joins_are_explained; metadata_falls_back_to_system_information_schema; dropped_catalog_gives_one_plain_warning.
- **test_modeling.py (5)**: rescan_reports_and_applies_drift_keeping_the_model; roles_and_default_joins_steer_paths_the_checker_and_ossie; unlinked_ids_observed_joins_and_containment; filter_suggestions_are_tested_and_saved_as_rules; lints_change_log_and_llm_drafts.
- **test_ossie.py (4)**: official_example_is_valid; broken_files_fail_with_the_expected_checks; legacy_file_passes_and_upgrades; studio_ontology_round_trip.
- **test_ossie_form.py (6)**: unchanged_tables_round_trip_exactly; field_rename_follows_into_keys_and_relationships; dataset_rename_follows_into_relationships_and_new_row_added; new_field_metric_and_relationship_from_blank_model; dialect_only_expression_is_edited_in_place; ai_context_keeps_string_form_and_extra_keys.
- **test_powerbi.py (7)**: types_and_names; column_settings_grain_and_storage; profile_feeds_quality_notes; relationships_role_playing_dates; sql_to_dax; power_query_and_starter_kit; dictionary_metadata_survives_ossie.
- **test_profiling.py (13)**: personal_data_rules_follow_auto_ontology; date_formats_are_inferred_only_when_every_value_agrees; samples_keep_the_most_common_short_values_and_errors_are_sorted; sqlite_profile_withholds_personal_values_and_reads_text_dates; fk_to_a_table_outside_the_model_stays_a_key_column; tables_sharing_a_key_join_one_to_one_unless_the_overlap_proves_nothing; protect_keeps_an_explicit_no_and_runs_on_every_refresh; new_keys_travel_through_ossie_without_the_values; name_only_descriptions_count_as_missing; ask_prompt_explains_date_formats_and_default_joins; profiling_stops_after_three_timeouts_in_a_row; overlap_checks_stop_when_the_warehouse_stops_answering; unity_catalog_profile_never_reads_personal_values.
- **test_sapbo.py (24)**: provenance_llm_never_replaces_extracted_and_needs_review; prompt_becomes_parameter; decode_and_boolean_flags; decode_keeps_oracle_null_matching; boolean_fix_resolves_table_aliases; recon_condition_operators; webi_formula_classifier; bundle_coverage_and_reports; planted_findings_are_reported; same_name_measures_are_disambiguated; provenance_summary_uses_client_classes; ossie_is_valid; ossie_conversion_map_explains_destinations_and_gaps; ossie_conversion_map_marks_unmatched_source_items_for_review; metric_views_pass_checks_and_stack_multi_fact; deploy_script; reconciliation_plan_ready; pattern3_classifier; powerbi_helpers; enrichment_with_stub_then_review; number_format_uses_yaml_1_1_keys; windows_follow_the_webi_dimension; fixture_maps_only_to_live_cnfinance_tables; inner_join_semantics_and_p2_filters.
- **test_sapbo_analyze.py (7)**: inventory_counts_everything_in_the_bundle; usage_and_lineage_connect_reports_to_unity_catalog; design_checks; lineage_graph_focus; downloads; business_layer_only_documents_flag_missing_foundation; ui_renders_every_view.
- **test_sapbo_docs.py (14)**: udt_single_pdf_is_detected_and_complete; idt_pair_is_merged_into_one_universe; business_layer_only_pdf_with_two_universes_warns; every_import_gives_a_valid_ossie_model; complete_import_keeps_relationships_and_metrics; data_foundation_only_turns_columns_into_fields; text_exports_pair_by_data_foundation_name_and_keep_direction; unmatched_names_pair_by_elimination_and_overrides_win; udt_print_without_tables_asks_for_a_reprint; mapping_csv_points_sources_at_unity_catalog; wrapped_sql_is_closed_up_only_when_it_parses; scanned_pdf_is_reported; report_md_lists_documents_and_warnings; zip_upload_is_unpacked_with_its_mapping.

---

## 26. Samples

| File | What |
|---|---|
| `retail_star.db` + `retail_star.ontology.yaml` | SQLite star schema (`fact_sales`, `store_visits`, `dim_customer`, `dim_region`, `dim_product`, `dim_date`) and its expected ontology |
| `hr.db` + `hr.ontology.yaml` + `hr_dictionary.md` | HR SQLite DB (`departments`, `employees`, `projects`, `employee_projects` junction, `badges`) and "HR data dictionary (sample business doc for the enrichment step)" with synonyms and code meanings (Grade A/B/C, regions) |
| `shop_mysql.sql` + `shop_mysql.ontology.yaml` | MySQL DDL (ENUMs, constraints) parsed with sqlglot |
| `metric_views/sale_metrics.yaml`, `store_visit_metrics.yaml` | generated metric views for the retail sample |
| `ossie/retail_star.ossie.yaml` | valid current-version export |
| `ossie/tpcds_semantic_model.ossie.yaml` | official-style example (must validate) |
| `ossie/sales_analytics_0.2.0.dev0.yaml` | legacy version (upgrade path) |
| `ossie/broken_example.ossie.yaml`, `semantic_errors.ossie.yaml` | fail with specific checks (Schema / Reference / Arity / Scope / SQL …) |
| `query_logs/northwind_query_log.csv` | 60 Northwind queries by five people across dashboards, notebooks, Genie spaces and a job |
| `sapbo/cnr_finance/` | synthetic extract bundle (manifest, universe, mapping, reports R01–R10) |
| `sapbo/universe_docs/` | synthetic UDT / IDT / business-layer-only PDFs + `make_samples.py` |

Build these synthetic samples yourself if you rebuild from scratch; keep them small, deterministic and free of real company data.

---

## 27. Build plan (milestones in order)

Build and test each milestone before the next; keep every module pure where possible (no Streamlit) so it is unit-testable.

1. **Skeleton**: repo layout, `requirements.txt`, `app.yaml`, `.streamlit/config.toml`, `static/fonts`, `db_connection.py`, `ON_DATABRICKS`, `app.py` shell with the three sections and empty tabs.
2. **Schema + extractors**: `schema_model.py`, `extractors.py` (SQLite, SQL script), `profiling.py`, `cli.py`; samples; tests for profiling.
3. **Discovery + builder + semantics**: `discovery.py`, `ontology_builder.py`, `semantics.py`, `ontology_edit.py`; Ontology YAML tab, Tables tab.
4. **Unity Catalog**: `uc.py` (picker, extract, profile with breaker, lineage, query-history joins); runner; build() with progress.
5. **Network diagram**: D3 component + `graph_component.py` + inspector; then Svelvet (`frontend/svelvet_graph`) with the engine switch and rollback tests.
6. **LLM enrichment**: `llm_enrich.py` (chat, enrich, parse_json); Semantic layer tab.
7. **Apache Ossie**: bundle schemas, validator (all 12 checks), converter both ways, upgrade, report UI; Ossie tab; upload/paste open paths.
8. **Metric views**: generator + checks + DDL + guided builder; deploy single view.
9. **Lifecycle**: store backends, Versions tab, Deploy page (plan/execute/log), sections ①②③.
10. **Govern and learn**: governance, snippets, review queue, Domains/Knowledge/Review tabs, UC tags.
11. **Ask**: ask.py prompts + loop, answering.py, sqlcheck.py, workbench modes, telemetry + Monitor.
12. **Modeling assistant**: re-scan, worklist, lints, change log.
13. **Power BI dictionary**: powerbi.py + tab + starter kit.
14. **YAML form editor**: ossie_form.py (six steps) on landing page and as a tab; Chromium tab CSS.
15. **Themes + help**: palette, fonts, theme watcher, bilingual guide.
16. **Lineage**: lineage.py, field_logic.py, React Flow component, Lineage tab, system.information_schema fallback.
17. **SAP BO**: bundle → SIR → normalize → provenance → enrich → Ossie → metric views → Power BI patterns → recon → gaps; fixture; workspace UI; CLI.
18. **Universe documents**: pdf_import (UDT/IDT, pairing, zip + mapping CSV), sample PDFs.
19. **Analyze Metadata**: analyze.py + views + lineage focus + downloads.
20. **Docs**: README (features, deploy, Free Edition, permissions, configuration, troubleshooting, CLI, tests), `docs/sapbo/*.md`, `NOTICE`.

---

## 28. PR history #1–#31

| PR | Merged | Title / content |
|---|---|---|
| #1 | 2026-11-12 | Govern and learn: domains, certified metrics, pages, learned snippets, review queue, monitor |
| #2 | 2026-11-12 | Ask: fix Decimal error in the ontology prompt; plan, check and self-correct SQL |
| #3 | 2026-11-20 | Power BI data dictionary tab |
| #4 | 2026-11-13 | Step-by-step YAML form editor tab and Chromium-style tabs |
| #5 | 2026-11-18 | Light and dark themes |
| #6 | 2026-11-18 | Arial for every font (later superseded by the Raleway/Roboto type system) |
| #7 | 2026-11-19 | Semantic model lifecycle sections: update, create, deploy (versioned Volume store, source-type picker) |
| #8 | 2026-11-19 | Volume writes when the user token lacks the files scope (SQL warehouse PUT/GET fallback) |
| #9 | 2026-11-19 | Deploy: let the app write model files (grants to the app service principal) |
| #10 | 2026-11-19 | Metric views follow the current Databricks YAML reference |
| #11 | 2026-11-19 | README full rewrite (lifecycle, deploy, Free Edition, troubleshooting) |
| #12 | 2026-11-19 | Guided ➕ New metric view builder |
| #13 | 2026-11-20 | Ask: SQL checker, coverage check, join paths, verified examples, glossary, readiness |
| #14 | 2026-11-20 | Modeling assistant: re-scan, worklist, roles and default joins, model checks, change log |
| #15 | not merged | "Auto ontology knowledge" — still open; **not part of the target** |
| #16 | 2026-11-20 | Emojis on the top section labels |
| #17 | 2026-11-20 | Remove section numbers, enlarge labels |
| #18 | 2026-11-20 | Bilingual in-app FAQ guide |
| #19 | 2026-11-22 | NVIDIA Auto Ontology profiling rules (PII, date formats, samples, breaker) |
| #20 | 2026-11-22 | Corporate palette + Raleway/Roboto themes, no logo/brand names |
| #21 | 2026-11-22 | Lean six-step layout + Genie space + test set — merged to its branch but **NOT in `main`** (main kept the three-section layout); do **not** build it |
| #22 | 2026-11-23 | Governance clarity visualisation — **NOT in `main`**; do not build |
| #23 | 2026-11-27 | SAP BusinessObjects migration workspace (synthetic CNR Finance) |
| #24 | 2026-11-27 | SAP BO fixes from the live check (16/16 reconcile) |
| #25 | 2026-11-29 | Network tab: Svelvet diagram with auto-layout (D3 kept as rollback) |
| #26 | 2026-11-29 | Lineage tab: table and column lineage (React Flow) |
| #27 | 2026-11-29 | Lineage: ⓘ explains how gold fields are calculated |
| #28 | 2026-12-11 | Convert UDT and IDT universe PDFs to Apache Ossie |
| #29 | 2026-12-11 | Lineage catalog fallback (system.information_schema) + zip upload for universe documents |
| #30 | 2026-12-11 | Universe documents: .zip with an optional mapping CSV |
| #31 | 2026-12-14 | SAP BO: 🔎 Analyze Metadata tab for bundles and universe documents |

On `main` the theme work of #20 was re-applied in a commit without a PR number, and a later commit reordered the top sections so **Create** comes first (Create, Update, Deploy).

---

## 29. Security and governance rules

- Every SQL statement runs **as the viewer** (forwarded token); the app's service principal is only a last-resort file backend and is granted volume access explicitly (shown in the Deploy preview).
- Read-only by default: Ask/Check SQL refuse anything but one SELECT/WITH and block external/side-effect functions; writes happen only on explicit buttons (Deploy, metric view deploy, tags, telemetry insert).
- Identifiers are validated (`^[A-Za-z0-9_\-]+$`) and back-quoted; values are bound parameters (`:p0`) or escaped literals.
- **Personal data**: never read min/max, samples or enumerations of personal-data columns; `protect()` strips values on every refresh; prompts never contain personal values.
- LLM output is a proposal: descriptions fill only empty fields, never overwrite human text, unknown classes are dropped; in SAP BO nothing is approved without a human review.
- No secrets in code or `app.yaml`; tokens are never logged; the studio's own SQL carries `/* ontology-studio */` so it is never learned as business knowledge.
- Licence: the project is MIT (`LICENSE`, "Copyright (c) 2026 DevDataAnalyst"). `NOTICE` lists the Apache-2.0 material adapted from gogoymh/auto-ontology-mcp (itself derived from NVIDIA Auto Ontology) — `sqlcheck.py`, `answering.py`, the answer-prompt rules in `ask.py`, `modeling.py`, the enrichment-prompt rules in `llm_enrich.py` — and directly from NVIDIA Auto Ontology — the personal-data rules, date-format inference, sample rules and sampling circuit breaker in `profiling.py`, the same-key join and value-search ambiguity guard in `discovery.py`, the name-only-description rule in `llm_enrich.py`, the default-join/NULL/date-format prompt rules in `ask.py`. The Apache License text and the Ossie schemas' own LICENSE/NOTICE live in `modules/ossie/schemas/`. D3 ships with `D3_LICENSE` (ISC); the Svelvet and React Flow bundles ship `THIRD_PARTY_LICENSES.txt` (MIT for Svelvet, React Flow, React, dagre); the fonts ship their OFL texts. Keep `THIRD_PARTY_LICENSES.txt` next to each built component.

---

## 30. Acceptance checklist

- [ ] `python -m pytest tests -q` passes (≈138 tests in the 14 files of §25).
- [ ] Locally: upload `samples/retail_star.db` → Analyze & build → 15 tabs render; Network shows Svelvet cards; `?diagram=d3` shows D3; edits (connect/repoint/delete/accept/reject) work and persist in the YAML.
- [ ] Ossie tab: export validates with 0 errors; `samples/ossie/broken_example.ossie.yaml` fails with the expected checks; the 0.2.0.dev0 sample upgrades; studio → Ossie → studio round trip loses nothing.
- [ ] Form editor: blank model → six steps → valid Ossie → Load into the studio.
- [ ] Metric views: generated YAML passes `check()`; builder ratio + filter work; DDL text matches §11.
- [ ] Versions: with `ONTOLOGY_STORE=./store` save, history, compare, restore, open.
- [ ] Deploy page: plan preview shows files and SQL; off Databricks only downloads.
- [ ] SAP BO: synthetic sample produces the numbers in §19.2/§19.3; Analyze health 92 Good; universe PDF samples import with the expected warnings; `python -m modules.sapbo run` writes a run folder.
- [ ] On Databricks: Unity Catalog picker lists catalogs; profiling + discovery + lineage run as the user; Ask writes, checks and runs SQL; Monitor shows traces; Lineage tab expands with ⊕ and explains gold fields.
- [ ] Light/dark switch re-themes the tab strip and diagrams without a manual reload; help dialog in both languages.

---

## 31. Known limits and not-built items

- Real UDT/IDT PDF layouts have not been seen yet: label tables (`PROPS`, `KINDS`) may need tuning on the first client export. The Analyze Metadata tab has not been checked on real prints either.
- "BO server (REST)" live extraction is not built (bundle upload only). Power BI publishing (Pattern 4) is instructions only.
- Gold-field ⓘ explanations need SELECT on `system.query.history` for tables written by jobs; not validated live on every workspace.
- Genie space publishing, the six-step lean layout (#21) and the governance clarity view (#22) are **not** in `main`.
- Planned sources not built: Snowflake, PostgreSQL/Lakebase, Informatica CDGC overlay (shown as "coming soon").
- Not built: certification workflow with approvals, MCP server, Ossie → dbt / LookML / Power BI converters.
- Apache Ossie is a moving draft (0.3.0.dev0): re-sync the bundled schemas from apache/ossie when the spec changes and keep the older profiles for upgrade.
