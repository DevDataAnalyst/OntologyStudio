# Ontology Studio
<img width="1860" height="855" alt="ontologyStudio" src="https://github.com/user-attachments/assets/13a723fd-8440-4e36-8447-d4b3bc93616f" />


**Turn a set of tables into a governed, portable semantic layer: an editable ontology, an [Apache Ossie](https://github.com/apache/ossie) semantic model, Databricks metric views, and a versioned model store, deployed next to the data in Unity Catalog.**

Ontology Studio (`sql2ontology`) is a Streamlit app that runs on [Databricks Apps](https://docs.databricks.com/aws/en/dev-tools/databricks-apps/) (including **Databricks Free Edition**). Point it at up to 100 tables and views in Unity Catalog, or at a SQLite file or a SQL script. It works out how the tables fit together, even when no foreign keys are declared. You fix what it got wrong on an interactive diagram or in plain forms, then keep what you built:

1. **An ontology YAML file.** Classes, properties, relationships, code meanings, business rules, metrics, synonyms and lineage, with provenance on every element.
2. **An [Apache Ossie](https://github.com/apache/ossie) semantic model** (`0.3.0.dev0`), the vendor-neutral exchange format, checked against the official specification before you download, save or deploy it.
3. **Databricks metric views** (YAML spec 1.1, following the current [YAML reference](https://docs.databricks.com/aws/en/uc-semantics/metric-views/yaml-reference)), one per fact table.
4. **Versions** of every model in a Unity Catalog Volume (`ONTOLOGY_STORE`): who saved what, when and why; compare and restore.
5. **A deployment inside Unity Catalog**: the Ossie YAML in a volume in the same schema as its tables, plus table and column comments, tags, metric views and informational keys if you want them.

Every SQL statement runs **as the signed-in user** (on-behalf-of-user authorization), so Unity Catalog grants, row filters and column masks still apply. The app never reads data the user couldn't already read.

**Business users don't need to read a diagram or SQL.** The **[Business glossary](#business-glossary)** explains every concept in plain words, with what it connects to and what the data says about it. **[Quick Insights](#quick-insights)** charts any number by any field, checks the result automatically and lets people flag what looks wrong.

The studio also keeps the ontology governed and learning: **domains** that narrow what Ask searches, **certified** metrics and tables, governed wiki **pages**, **learned snippets** mined from query history with an authority score, a **review queue** that proposes what to promote or certify, and a **monitor** with request traces, feedback, cost and per-user budgets. An **Ask** page shows whether the ontology actually helps an LLM: it writes SQL for the same question with and without the ontology, side by side. Before any SQL it checks that the model covers the question, and a **SQL checker** tests every query against the model and the data (unknown columns, joins the model does not know, double counting, misspelled values, percent vs fraction) before you see it.

**Setting it up in your own workspace?** Follow the step-by-step [Databricks setup guide](docs/setup/databricks-setup.md). To rebuild the app from scratch with an AI coding tool, give it [the rebuild prompt](docs/rebuild/ontology-studio-rebuild-prompt.md).

No Databricks workspace handy? The same engine runs locally on a SQLite file or a `.sql` script, in the app or from a [command-line interface](#command-line-interface).

**Standalone edition (preview).** The same engine also runs outside Streamlit and Databricks Apps as a self-hosted service: a REST API, a React graph editor, a git model store and reviewed deploys to Databricks metric views, run with Docker Compose. See [docs/standalone](docs/standalone/README.md). The Streamlit app is unchanged.

<p align="center">
 <img width="2480" height="16980" alt="ontology-studio-infographic" src="https://github.com/user-attachments/assets/73b62308-11ca-488d-a18e-be863da9e818" />

</p>

## Contents

- [Navigation: one grouped sidebar](#navigation-one-grouped-sidebar)
- [Source types: Databricks and Non-Databricks](#source-types-databricks-and-non-databricks)
- [Walkthrough](#walkthrough)
- [Features](#features): [Business glossary and Quick Insights](#for-business-users-business-glossary-and-quick-insights) · [Connect](#1-connect) · [Analyze](#2-analyze) · [Edit](#3-edit) · [Export](#4-export) · [Ask](#5-ask-test-the-ontology) · [Apache Ossie](#6-apache-ossie-validation-import-and-export) · [Rule Engine](#rule-engine-yaml-rules-from-metadata-to-ossie) · [Govern and learn](#7-govern-and-learn-domains-certification-pages-learned-snippets) · [Monitor](#8-monitor-traces-feedback-cost-and-budgets) · [Data dictionary](#9--data-dictionary-for-power-bi-developers) · [Genie pop-up](#10-genie-pop-up)
- [Unity Ontology features: 🧭 Ontology Manager, OntoRank, MCP server, RDF / OWL / OKF](#unity-ontology-features-ontology-manager-ontorank-mcp-server) · [deploy plan](docs/unity/deploy-plan.md)
- [SAP BusinessObjects migration workspace](#sap-businessobjects-migration-workspace)
- [Model lifecycle: versions and deployment](#model-lifecycle-versions-and-deployment)
- [Architecture](#architecture) and [who runs what](#who-runs-what)
- [Setup guide for your own workspace](docs/setup/databricks-setup.md) · [AI rebuild prompt](docs/rebuild/ontology-studio-rebuild-prompt.md)
- [Deploy to Databricks Apps](#deploy-to-databricks-apps), [Databricks Free Edition](#databricks-free-edition) and [permissions](#permissions-users-need)
- [Configuration](#configuration) and [themes](#light-and-dark-themes)
- [Run locally](#run-locally) · [Command-line interface](#command-line-interface) · [Tests](#tests) · [Samples](#samples) · [Project layout](#project-layout)
- [Troubleshooting](#troubleshooting) · [Security and governance notes](#security-and-governance-notes) · [Change history](#change-history) · [Roadmap](#roadmap) · [License](#license)

---

## Navigation: one grouped sidebar

Every view is a page in the left sidebar, in five groups that follow the life of a model: build it, explore it, define what it means, govern it, publish it. The open model stays loaded as you move between pages, and only the page you are on runs.

<p align="center">
  <img src="docs/images/navigation/light-network.png" width="900" alt="Light theme: the sidebar shows a card for the open model MyOntology with Change source, the Genie and Help buttons, then the page groups; the Network page is open with its header, the diagram and the inspector">
</p>

| Group | Page | Use it to |
|---|---|---|
| **Build** | **New model** | Build a model from Unity Catalog tables, a SQLite / `.sql` file or SAP BusinessObjects. The app opens here. |
| | **Open saved model** | Open a version from the Volume store, an uploaded Ossie file, or pasted YAML |
| | **Describe in English** | Write what the business has, one sentence per line, and get an Ossie model with no AI call |
| | **YAML form editor** | Edit an Ossie model through six guided forms |
| | **Rule Engine** | Convert metadata to Ossie with a YAML rule set you can read and change |
| **Explore** | **Business glossary** | Read every concept in plain words: what it means, what it connects to, its numbers and its data health |
| | **Quick Insights** | Chart any number by any field, with automatic checks, and flag what looks wrong |
| | **Network** | See and edit classes and relationships on the diagram, with the inspector beside it |
| | **Lineage** | See what feeds a table and what it feeds, down to columns |
| | **Tables** | List classes, relationships and suggestions; re-scan Unity Catalog for changes |
| | **Domains** | Group tables and metrics by business area; set owners and certification |
| | **Ask (Text-to-SQL)** | Ask questions, check SQL, find join paths, look up values |
| **Define** | **Ontology Manager** | Search, health, insights, stewardship and agent access in one place |
| | **Data dictionary** | Read every table the way a Power BI developer needs it |
| | **Metric views** | Generate, build and deploy Databricks metric views |
| | **Semantic layer** | Edit value meanings and the glossary; review metrics, rules and synonyms |
| | **Knowledge** | Write governed pages and learn snippets from query history |
| | **Ontology YAML** | Edit the full ontology as text |
| **Govern** | **Review queue** | Work through proposals, doubts flagged by users, the modeling worklist and model checks |
| | **Versions** | Save, compare, open and restore versions; publish one to agents; read the change log |
| | **Monitor** | Follow Ask requests, feedback, cost and token budgets |
| **Publish** | **Apache Ossie** | Validate and export the model as Ossie YAML or JSON; save it to the store |
| | **Export** | Check what an export would lose; download graph files |
| | **Deploy to Databricks** | Put the model into Unity Catalog next to its tables |

**Top of the sidebar.** A card names the open model and where it came from, with **Change source** to start from other tables or another file. Below it are **✨ Genie** (chat in a pop-up) and **❓ Help & FAQ** in English and French.

**Page header.** Pages that work on the open model (Explore, Define, Govern, and Apache Ossie and Export) share one header:

- the group and page name,
- one row of counts: classes, facts / dims, relationships and metrics, plus suggestions and domains when there are any,
- a **readiness** button, such as *🟡 Partly described*, that opens the next step to take, the facts behind it and any notes from the build,
- **Save version**, which opens the Versions page, and **Deploy**, which opens the Deploy to Databricks page. Neither saves nor deploys by itself.

**Good to know**

- Each page has its own address, for example `/network`, `/glossary` or `/insights`; **New model** is the app's root address `/`. An address opens the page, not your model: a new browser session or a reload starts with no model open, and pages that need one offer **New model** and **Open saved model**.
- Your choices on **Business glossary** and **Quick Insights** are kept while you visit other pages.
- What you fill in on **New model** and **Open saved model** is kept while you visit other pages, uploaded files included. SAP BusinessObjects uploads are the exception: add them again if you come back before running the pipeline.
- On the other pages, press **Save & continue**, **Apply** or **Save** before you leave. Text you have not submitted is cleared when you change page.

**If you used the earlier layout**

| Before | Now |
|---|---|
| ① Create New Model | **New model** |
| ② Review & Update Existing Model | **Open saved model** |
| ③ Deploy to Databricks | **Deploy to Databricks** |
| Source, Analyze and Semantic layer settings in the sidebar | On the **New model** and **Open saved model** pages |
| 18 tabs in one row | 24 pages in five groups, including the three above and two added since: **Business glossary** and **Quick Insights** |
| Seven metric tiles, a readiness line and build warnings | The counts row and the readiness button |

### New model

<p align="center">
  <img src="docs/images/navigation/light-new.png" width="900" alt="The New model page: Source type, Connect with an upload box, Analysis options and the optional Semantic layer">
</p>

1. Pick the **source type** (see [below](#source-types-databricks-and-non-databricks)), then under **Connect** the tables or file.
2. Open **Analysis options** if you want to change profiling, join checks, query history, lineage, thresholds or naming. Under **Semantic layer (optional)**, let the LLM draft descriptions, grounded in your documents.
3. Click **Analyze & build**. The app goes to **Network**; edit there, in the YAML form editor or in the Ontology YAML.
4. Save it with **💾 Publish to the Volume store** on the Apache Ossie page or **💾 Save as new version** on the Versions page. Both save the model as Ossie YAML (studio-only details kept as extensions, so nothing is lost).

### Open saved model

1. Under **Open from**, pick where the model comes from:
   - **Volume store**: pick a **Model** (a folder under `ONTOLOGY_STORE`) and a **Version** (newest first, labelled with time, kind, author and note). **Refresh list** re-reads the store.
   - **Upload**: an Ossie `.yaml`, `.yml` or `.json` file. The validation report appears at once; a file with several models (`0.1.1`) lets you pick one.
   - **Paste**: an Ossie model *or* a studio ontology YAML; the app tells them apart (`classes` + `object_properties` means a studio ontology).
2. Ossie models are validated against the official spec first. A model with errors does not open unless you tick **Open even if it has validation errors** (or **Load it even though it has errors** for uploads); the report shows each finding with its line number and a fix.
3. The model opens on the **Network** page, and every other page now works on it.
4. On the **Versions** page, write what changed and click **💾 Save as new version**. It goes into the same model folder it came from, so the history stays in one place. The page also shows **unsaved changes** against the version you opened, as a diff.

### Deploy to Databricks

<p align="center">
  <img src="docs/images/deploy-to-databricks.png" width="900" alt="Left: Catalog Explorer showing the volume adventureworks.dbo.semantic_models with folder cnf_v3 holding a timestamped .ossie.yaml, deployments.json and latest.ossie.yaml. Right: the app's Deploy to Databricks page with a saved version cnf_v2 picked, target adventureworks / dbo / semantic_models, the options ticked (create the volume, comments, tags, let the app write the files), the preview (3 files, 92 comments, 10 tags) and the message 'Deployed cnf_v3 version 2026-11-19 08:39:28 UTC to adventureworks.dbo'">
</p>

*A saved version deployed as `cnf_v3` into `adventureworks.dbo.semantic_models`: the app (right) and the result in Catalog Explorer (left).*

1. **What to deploy:** the model open in the studio, **A saved version** from the store, or **Paste or upload Ossie YAML**. The YAML is validated; a model with errors can't be deployed (open it with **Open saved model** to fix it).
2. **Target:** **Model name** (the folder), **Catalog**, **Schema** and **Volume** (default `semantic_models`). Catalog and schema default to where most of the model's datasets live, and the page says how many datasets are Unity Catalog tables.
3. **What to deploy** (options): create the volume if missing · descriptions → table & column comments · tag tables with the model and version · create metric views (one per fact) · **let the app write the files** · informational PK / FK constraints. Options that need Unity Catalog tables are greyed out when the model has none.
4. **Preview:** counts of files, comments, tags, metric views and constraints; the list of files; every SQL statement (also downloadable as **⬇️ SQL script**); the YAML (**⬇️ YAML**).
5. **🚀 Deploy** runs it with a progress bar and reports the outcome: a success line, or each failed file with its full error and a table of every statement with its status.
6. **Previous deployments of this model here** lists what `deployments.json` recorded: version, time, who, failed steps, files.

Full details in [Model lifecycle](#model-lifecycle-versions-and-deployment).

## Source types: Databricks and Non-Databricks

The **New model** page starts with **Source type**. It decides which sources that page offers; saved models and deployments work with either.

| Source type | Source | Status | What it reads |
|---|---|---|---|
| **Databricks** | Unity Catalog tables & views | available (inside Databricks Apps) | up to 100 tables and views from any catalog and schemas you can read, with your permissions |
| **Non-Databricks** | SQLite database or `.sql` script | available | a SQLite file, or DDL in MySQL, Postgres, T-SQL, Oracle, Snowflake, Databricks, BigQuery, Redshift, DuckDB or Teradata |
| Non-Databricks | SAP BusinessObjects (Universe + reports) | available | an [extract bundle](docs/sapbo/extract-bundle.md) of one Universe and its Web Intelligence reports, [universe PDFs](docs/sapbo/universe-documents.md) from UDT or IDT, or a [live connection to the BO server](docs/sapbo/live-extraction.md); opens the SAP BO workspace below |
| Non-Databricks | Snowflake | *coming soon* (placeholder) | planned: `INFORMATION_SCHEMA` through a connection stored as an app secret |
| Non-Databricks | PostgreSQL | *coming soon* (placeholder) | planned: the catalog of a Postgres database (or Lakebase) through a secret |
| Non-Databricks | Informatica CDGC (glossary overlay) | *coming soon* (placeholder) | planned: glossary terms, owners and certification from Informatica Cloud Data Governance & Catalog, layered on top of the tables |

*Coming soon* sources are named in one line under the list and can't be picked yet. Outside Databricks Apps the Databricks type has no sources and says so. The list lives in [`modules/sources.py`](modules/sources.py): each `Source` has a `key` (what `app.py` branches on), a `label`, a `family`, `available` and a `note`. A new connector is a new entry plus an extractor that returns the source-neutral `DatabaseSchema` ([`modules/schema_model.py`](modules/schema_model.py)).

A model built from a Non-Databricks source can still be versioned and deployed: its YAML goes into the volume, and the options that change tables (comments, tags, metric views, keys) cover only datasets whose `source` is a `catalog.schema.table` name.

## Walkthrough

Steps 1 to 6 use the pages under **Build**, **Explore** and **Define**; step 7 saves and deploys. Step 1b is the one to show business users. The screenshots of single pages were taken before the grouped sidebar, so the frame around them looks different; the content is the same. They use the AdventureWorks sample tables (`adventureworks.dbo`) in Unity Catalog; the network diagram uses the bundled `retail_star.db` sample. Click an image to see it full size.

### 1. Pick tables, build, and edit the network

On the **New model** page, choose the source type **Databricks**, then **Unity Catalog**, a catalog, one or more schemas and up to 100 tables, then click **Analyze & build**. The app opens the **Network** page, which draws the concepts, their source tables, their metrics and the relationships between them. Click a class to edit its role, description, synonyms, column roles and metrics in the inspector on the right.

![Network page in the dark theme: the retail sample with its concepts, source tables and metrics, and the inspector on the right](docs/images/navigation/dark-network.png)

### 1b. Check the model with a business user

Open **Business glossary** and pick a concept: is it described the way the business would say it, and does the data health list look right? Then open **Quick Insights**, pick a number they know, split it by month or customer, and type the total from a report they trust into **Expected total**. Anything that looks wrong goes to the Review queue with **Flag for review**. Both pages are described under [For business users](#for-business-users-business-glossary-and-quick-insights).

![Quick Insights: freight by customer as a ranked bar chart, with the checks that the groups add up to the total and that every order has a customer](docs/images/explore/quick-insights-customer.png)

### 2. Review the ontology YAML

The **Ontology YAML** page shows the whole ontology, with validation notes at the top. Edit the YAML and click **Apply YAML edits** to update the diagram, or download it.

![Ontology YAML page with validation notes and the generated YAML](docs/images/ontology-yaml.png)

### 2b. Edit the model in plain forms (YAML form editor)

The **✏️ YAML form editor** page lets business users change an Apache Ossie semantic model without touching YAML. Start from the current studio model, an uploaded Ossie YAML/JSON file, or an empty model, then work through six steps: **Model info → Datasets → Fields → Relationships → Metrics → Review & submit**. Each step is a form with **Save & continue**; renaming a dataset or field updates the keys and relationships that use it, and anything the form does not show (dialect variants, vendor extensions) is kept as is. The last step validates the whole model with the same checks as the Apache Ossie page, shows a before/after diff, and lets you download the YAML or JSON or submit it to load it into the studio. The page also works before any model is open.

### 3. Generate metric views

The **Metric views** page builds one metric view per fact, with joins nested for snowflake schemas. Download it, or deploy it to Unity Catalog. To make your own, switch to **➕ New metric view** (see [Guided metric view builder](#guided-metric-view-builder)).

![Metric views page showing the YAML for the Order fact](docs/images/metric-views.png)

### 4. Check the semantic layer

The **Semantic layer** page lists code meanings, metrics and business rules, each with its provenance. Here the LLM filled in the code meanings and the business rules.

![Semantic layer page with value meanings, metrics and business rules](docs/images/semantic-layer.png)

### 5. Review tables and relationships

The **Tables** page lists every class with its source table, row count and key (ticked when the key was inferred), and every relationship with its join columns and confidence.

![Tables page with classes and relationships](docs/images/tables.png)

### 6. Ask a question

The **Ask (Text-to-SQL)** page writes SQL for a business question from the ontology and runs it as you. With **Compare with schema-only** ticked, it also shows a baseline written from the bare table and column names.

![Ask page with a question and the SQL generated from the ontology](docs/images/ask.png)

The same page has four more modes. **Check SQL** checks any query you paste against the model and the data, runs it with a row cap, and saves it as a **verified example** that Ask reuses. **Join path** gives the chain of joins between two classes as a ready `FROM ... JOIN` clause. **Look up values** shows the real values in a column. **Verified examples** lists the confirmed question and SQL pairs.

![Check SQL flags double counting, a misspelled value and a percent written against a 0 to 1 column](docs/images/check-sql.png)

### 7. Save a version and deploy it

Save the model to the Volume store from the **Apache Ossie** page (or the **Versions** page) with a note. Then open **Deploy to Databricks** (under **Publish**), choose the version, the target catalog, schema and volume, tick what to create, check the preview and click **Deploy**. The result shows each SQL step, the files written, who wrote them, and the deployment log. The screenshot under [Deploy to Databricks](#deploy-to-databricks) shows a real run: `cnf_v3` deployed to `adventureworks.dbo.semantic_models`.

---

## Features

### For business users: Business glossary and Quick Insights

Two pages at the top of **Explore** show the model without diagrams, YAML or SQL. The glossary works on any open model. The charts and live checks need live data: Unity Catalog inside Databricks Apps, where queries run with your own permissions, or an uploaded SQLite file. Without it, the glossary shows what the model itself can say (for example whether a concept has an id) and Quick Insights shows the SQL it would run.

#### Business glossary

![Business glossary: concept cards, and the Customer concept with its meaning, connections, data health, chart and tiles](docs/images/explore/glossary-customer.png)

- **Concept cards** in plain words with a record count, and a **Find a concept** box. Saved views are folded away under the core concepts. The page opens on the concept that most others link to.
- **What it means:** the description from the model, or one written from its role when there is none.
- **Connected to:** each relationship as a sentence (*A customer can have many orders*). Click one to open the other concept.
- **Numbers about it:** the metrics that belong to the concept or can be split by it.
- **Data health**, checked live: ids that repeat or are missing, links to records that don't exist, records nothing refers to (with examples), and empty descriptive fields.
- **A chart** picked for the concept, with **Open in Quick Insights** to take it further, and tiles such as the number of records and orders per customer.

#### Quick Insights

![Quick Insights: freight by month of order date, with the definition of the number on the left and the checks below the chart](docs/images/explore/quick-insights-month.png)

1. **What number?** Pick a metric by its business name. Certified ones come first and deprecated ones are left out, as are metrics whose SQL names other tables (use Ask or a metric view for those).
2. **Split it by** a month, a year or a descriptive field of the metric's table or any table it links to. **More fields…** has the rest.
3. **Only for** (optional) limits it to the values you pick, and **Expected total** (optional) compares the result with a number you trust.

You get a chart over time or a ranked bar chart (top 10, top 25 or all), a **Table** switch, the **SQL**, and the path through the model that the split followed (*Order → has customer → Customer*). A card explains the number: a plain formula (*Adds up freight over every order*), its SQL, owner, status and synonyms. Results are kept until you press **Refresh**.

Splits follow only links that lead to one record (many-to-one or one-to-one), and rows that match nothing are kept as a *(blank)* group, so a split does not double count unless the data itself breaks the model. **Checks** then look at the result:

| Check | What it tells you |
|---|---|
| **Match** / **Double counted** / **Mismatch** | For sums and counts: whether the groups add up to the total worked out straight from the metric's own table. More than the total usually means duplicate keys on the "one" side of a link. |
| **As expected** / **Differs** | Whether the total matches the number you typed |
| **Gaps** / **No gaps** | Rows with no value for the split, such as orders without a customer, and months missing from the range |
| **Part period** | The last month or year is far below the ones before it, so it may be incomplete |
| **Future dates** / **Negative** | Periods in the future; groups below zero |
| **Check** / **One value** | One group dominates the total; or every record has the same value |
| **Not additive** | An average or a ratio, whose groups don't add up to the total |
| **Capped** / **Empty** | Only the first 1,000 groups came back, so they are not compared with the total; or no data came back |

**Flag for review** (on both pages) sends a note such as *"May is far too low"* to the [Review queue](#7-govern-and-learn-domains-certification-pages-learned-snippets) as **🚩 Flagged by a user**, with who sent it and when. Flags are saved with the model.

The logic is in [`modules/explore.py`](modules/explore.py) and the pages in [`modules/explore_ui.py`](modules/explore_ui.py).

### 1. Connect

On the **New model** page, first pick the **source type**. **Databricks** reads Unity Catalog. **Non-Databricks** takes files today; Snowflake, PostgreSQL and Informatica CDGC are named as *coming soon* (see `modules/sources.py`, the registry new connectors plug into).

- **Unity Catalog** (on Databricks): pick a catalog, one or more of its schemas, and up to 100 tables and views from those schemas. Declared foreign keys that point into another schema or catalog are resolved too.
- **Upload a file**: a SQLite database (`.db`, `.sqlite`, `.sqlite3`) or a SQL script (`.sql`, `.ddl`, `.txt`). With the dialect on **auto**, a script first runs in an in-memory SQLite database, so dumps with `INSERT`s get profiled too. Otherwise, or if that fails, the DDL is parsed with [sqlglot](https://github.com/tobymao/sqlglot) in the dialect you pick: MySQL, Postgres, T-SQL, Oracle, Snowflake, Databricks, BigQuery, Redshift, DuckDB or Teradata.
- **Ossie YAML** (**Open saved model** → *Upload*): an [Apache Ossie](https://github.com/apache/ossie) semantic model (`.yaml`, `.yml` or `.json`). It is validated first (see [Apache Ossie](#6-apache-ossie-validation-import-and-export)) and loads into the editor when it passes.
- **Saved version** (**Open saved model** → *Volume store*): open any version saved to the Volume store (needs [`ONTOLOGY_STORE`](#configuration)).
- **Paste** (**Open saved model** → *Paste*): paste an Ossie model or a studio ontology YAML. The **Ontology YAML** page also accepts a pasted Ossie model: it is validated, then opened.
- **SAP BusinessObjects**: an extract bundle, universe PDFs or a live BO server. See the [SAP BusinessObjects migration workspace](#sap-businessobjects-migration-workspace).
- **Describe in English**: no database at all. Write one sentence per line (*A Customer has a name, an email (key) and a tier (one of gold, silver or bronze). An Order is placed by one Customer. Revenue is the sum of Order total.*) and the app builds an Ossie model from it, with no AI call. Lines it can't read are listed. **Open in the studio** loads the result.

### 2. Analyze

| Step | What it does |
|---|---|
| **Objects** | Reads `information_schema` in each catalog: tables, views, columns, comments, and primary key, unique and foreign key constraints. Declared foreign keys resolve across schemas and catalogs. |
| **Profiling** | Row counts, distinct counts (`approx_count_distinct` on Unity Catalog), non-null counts, the 5 most common values per column, and the distinct values of low-cardinality text columns (enumerations). On Unity Catalog it profiles 8 tables in parallel and skips complex types (`ARRAY`, `MAP`, `STRUCT`, `VARIANT`, …). The rules below come from [NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology). |
| **Primary keys** | Uses declared keys. Where there are none, it infers one from a unique, non-null column with a key-like name (`*_id`, `*_key`, `*_sk`, `*_code`, …) or a name that starts with the table's entity. Needs profiling, which is on by default. |
| **Relationships** | Scores every candidate join from five signals (below). Strong joins are accepted; the rest become suggestions for you to review. |
| **Lineage** | Reads `system.access.table_lineage` and `system.access.column_lineage` (last 180 days by default). Upstream and downstream tables outside your selection appear as external nodes. |
| **Semantics** | Classifies each class as **fact**, **dimension** or **entity**, and each column as **key**, **time**, **measure** or **dimension**. Measures get a default aggregation: `AVG` for prices, rates and ratios, otherwise `SUM`. Every fact gets base metrics: a row count plus one metric per measure. |
| **LLM enrichment** (optional) | Fills in descriptions, synonyms, code meanings, business rules and metrics, grounded in documents you upload (below). |

#### What profiling keeps, skips and infers

| Rule | What happens |
|---|---|
| **Personal data** | Columns whose names mark personal data are tagged `pii: <category>` (`email_address`, `phone_number`, `government_id`, `date_of_birth`, `payment_card`, `banking`, `credential`, …). Names, addresses, ids, age, gender and salary count only in a table of people (`customers`, `employees`, `users`, also `dim_customer` or `silver_customers`). Their values are never read: no samples, no list of values, no min/max, only counts. A model opened from a file or edited by hand gets the same treatment, so personal values never reach the LLM, an Ossie export or a saved version. The rules read names only: a column they cannot place, such as `contact_name` or `employee_name`, keeps its values until you tag it (`pii: person_name` in the YAML), and `pii: false` stops the tagging for a column. |
| **Text dates** | A text column whose values all read as one date notation gets `date_format` (`YYYY-MM-DD`, `MM/DD/YYYY`, `YYYYMMDD`, `YYYY-MM`, …). `13/07/2011` settles day-first; when every value reads both ways, nothing is claimed. Ask is told to write literals in that notation and to parse the column with it. |
| **Samples** | The 5 most common values (of a 200-row sample on Unity Catalog), keeping numbers, dates and flags, and text of 30 characters or less (longer text is prose, not a useful example). |
| **Key columns to other tables** | A foreign key to a table outside the model stays a column, with `references: table.column` and the key role, instead of vanishing. |
| **Circuit breaker** | After 3 tables in a row time out or cannot reach the SQL warehouse, profiling stops and says how many tables it skipped; overlap checks stop the same way. |
| **Descriptions** | A description that only repeats the name (`customer_id`: "Customer ID") counts as missing in the worklist and readiness, and LLM enrichment may replace it when it was copied from a database comment. What a person wrote is never replaced. |

#### How relationships are found

Unity Catalog constraints are informational and often missing, so each candidate join collects evidence and gets one confidence score between 0 and 1:

| Signal | Effect on the score |
|---|---|
| Declared foreign key | Taken as given (1.0). |
| Naming | Same name as the target's key, e.g. `fact_sales.customer_key = dim_customer.customer_key` (0.60). A column that names the entity, e.g. `cust_id → customers` (0.55). A column that ends with the key's name (0.40). |
| Same key | Two tables keyed by the same specific column, e.g. `customer_scores.customer_id` and `customers.customer_id`, hold one row per customer each: a one-to-one join to the table with more rows (0.60). Generic key names (`id`, `key`, `code`, …) never count, and copies of one table (`stg_customers`, `customers_2024`) are left apart. |
| Type check | −0.30 when one side is numeric and the other is text. |
| Value overlap | A sampled `LEFT JOIN` for the top 80 candidates: what share of up to 5,000 distinct child values exist in the parent key. ≥ 98% adds 0.35, ≥ 90% adds 0.25, ≥ 70% adds 0.10, anything lower subtracts 0.50. For a same-key join whose key values are all shorter than 3 characters (1, 2, 3 sit inside any key), are labels, or are withheld as personal data and number under 100, a high overlap adds nothing, so the join stays a suggestion. |
| Query history | Equality joins that people actually ran, parsed with sqlglot from finished `SELECT`s in `system.query.history` (last 90 days, up to 3,000 statements). Raises the score to at least 0.45, plus up to 0.30 more the more often the join appears. |

The best target per child column wins. Joins at or above the threshold (0.75 by default, adjustable under **Analysis options**) become relationships. Joins between 0.30 and the threshold become **suggestions**, with their evidence attached, which you accept or reject. Nothing is added silently.

If the query text in `system.query.history` is redacted for the user, the app skips that signal and says so.

#### LLM enrichment, grounded in your documents

On Databricks, tick the LLM option and upload a data dictionary, KPI definitions or code lists (`.md`, `.txt`, `.csv`, `.json`, `.yaml`). The Foundation Model endpoint then adds:

- descriptions and synonyms for classes and columns,
- **value meanings** for coded columns (`line_cd: M → Mountain`),
- **business rules** with SQL hints (*fiscal year starts 1 July*),
- **metrics** with SQL expressions (*AOV = SUM(subtotal) / COUNT(order)*).

Guardrails:

- The model is told to use only the classes and columns it was given.
- It only fills **empty** descriptions and code meanings. It never overwrites what came from the schema.
- Rules and metrics that point at unknown classes are dropped.
- **Evidence check** ([`modules/grounding.py`](modules/grounding.py)): when the LLM says something comes from your document, the exact sentence it quotes must be found there. Proven items are tagged `provenance: docs/<file>` and keep the file, line and quote.
- Code meanings, rules and metrics need that proof (and a metric must aggregate). What can't be proven is **held**, not added: it waits in the Review queue as **🔒 Unproven AI proposal**. Descriptions and synonyms that claim no document are added as `provenance: llm`.

Classes go to the model in batches of 25, with up to 60,000 characters of your documents. Answers are cached, so enriching the same model and documents again makes no new call; clear the cache on the **Export** page.

### 3. Edit

**The network diagram** comes in three versions that read the same model and make the same edits. All are bundled with the app (no CDN, no Node at runtime):

- **Unity** (default) — [`components/ontology_graph_unity`](components/ontology_graph_unity), a D3.js knowledge graph drawn like the graph view of Databricks Unity Ontology's Ontology Manager: a white canvas with round nodes (a type icon inside, the name underneath), thin grey edges with the relationship's name in the middle, an organic force layout, a breadcrumb and **Filter** box along the top, an asset-type checklist with counts at the top right (**Concepts**, **Tables**, **Metrics**, **Lineage**, **Suggestions**, **Edge labels**, **Show all**) and zoom controls at the bottom left. Concepts are pale yellow (bigger when they have more relationships, name in bold when certified or a fact), each concept's source table is a lavender node linked *is recorded in*, and each metric is a rose node linked *is derived from* (models with more than 30 metrics open with metrics unticked). Clicking a relationship or suggestion opens a small action bar at the bottom (**Repoint target / source**, **Delete**, **✓ Accept / ✕ Reject**); the header has **Select**, **＋ Connect**, **Re-layout**, **SVG**, **PNG** and full screen. `Esc` cancels, `Del` deletes, `/` jumps to Filter, `F` fits, `L` re-runs the layout.
- **Svelvet** — [`components/ontology_graph_svelvet`](components/ontology_graph_svelvet), built from [`frontend/svelvet_graph`](frontend/svelvet_graph) with [Svelvet](https://github.com/open-source-labs/Svelvet) and a [dagre](https://github.com/dagrejs/dagre) auto-layout. Cards, crow's-foot edges, suggestions and lineage look as below; the toolbar has **Select**, **＋ Connect** (click the class that holds the key, then the class it points to), **Repoint target / source**, **Delete**, **✓ Accept / ✕ Reject**, **Layered →/↓** with **Re-layout** and **Fit**, **Find class…**, show/hide toggles, plus Svelvet's zoom controls and minimap. `Esc` cancels, `Del` deletes the selected relationship.
- **D3.js** (the card diagram, kept as a rollback) — [`components/ontology_graph`](components/ontology_graph), described in detail below. It also has force/radial layouts, full screen and SVG/PNG download.

Switch with `NETWORK_DIAGRAM` in `app.yaml` (`unity`, `svelvet` or `d3`), or try another one for your own session by adding `?diagram=svelvet` (or `?diagram=d3`, `?diagram=unity`) to the app URL. All save positions to the same `layout:` block, so switching keeps your arrangement. If a diagram's files are missing, the app uses D3.

The D3.js diagram:

- **Nodes** are cards with a role badge (**F** fact, **D** dimension, **E** entity, **B** bridge) and their row, column and measure counts. Dashed outlines are external tables that only appear in lineage. Hover a card for its table, description and columns (🔑 keys, 🕒 time, Σ measures).
- **Edges:** relationships are labelled with name, cardinality and confidence, with crow's-foot ends (many-to-one, one-to-one, many-to-many). Dashed orange lines are suggestions. Animated dotted green lines are lineage. Parallel relationships curve apart and self-references loop.
- **Toolbar:**
  - **＋ Connect:** drag from the class that holds the key to the class it points to (or click both). The app guesses the join columns; check them in the inspector.
  - **Repoint target / Repoint source:** select a relationship, then click its new class.
  - **Delete** the selected relationship. **✓ Accept** or **✕ Reject** the selected suggestion.
  - **Layouts:** force-directed, layered (facts on the left, dimensions to the right) and radial (facts in the centre). **Re-layout**, **Fit**, zoom, full screen, **Find class…**, a minimap, and show/hide toggles for relationships, suggestions, lineage, labels and the minimap.
  - **SVG / PNG** download of the diagram.
  - Keyboard: `C` connect, `Del` delete, `Esc` cancel, `F` fit, `L` re-layout, `/` find. Double-click a class to focus on it and its neighbours.
- **Drag nodes** to arrange them. Positions are saved in the ontology (`layout:`), so the diagram looks the same next time.

**The 🧬 Lineage page** shows what feeds a table and what it feeds, the way Catalog Explorer does, without leaving the app:

- Pick a start table (any class of the model, or any `catalog.schema.table`), a **direction** (both, upstream, downstream), a **depth** (1–4 hops) and a **time range** (30 days to a year).
- **Source:** *Unity Catalog (live)* reads `system.access.table_lineage` and `column_lineage` plus each catalog's `information_schema` (type, owner, comment, columns, tags) with your own permissions. *Saved with the model* uses the lineage read at build time and works anywhere, including local runs.
- Each card shows its kind (table, view, metric view, materialized view …), owner, tags, a column search and paged columns with type icons. **Click a column** to trace its column-level lineage upstream and downstream across every card. **⊕** on a card's left or right loads one more hop from that card. **Click a card** for its details panel (upstream and downstream with event counts and last-seen times), **double-click** to start the lineage there.
- **ⓘ on a gold field** (and any derived column) opens a short plain-English note on how it is calculated, for example *"Total open amount where aging bucket is 'Current', or 0 when there is none, from ar_invoices."* It lists the filters, the grouping and the bronze or silver columns it is built from, with the SQL one click away. The note comes from the view definition or the statement that last wrote the table (`system.query.history`, needs SELECT on it), else the Ossie field expression, else the column comment and column lineage. Esc or a click on the canvas closes it.
- *Lineage as a table* lists the table and column links, with a CSV download.
- Drawn with React Flow and dagre, bundled in [`components/lineage_graph`](components/lineage_graph) (source in [`frontend/lineage_graph`](frontend/lineage_graph)).

**The inspector** (right panel) edits whatever you click:

- **Class:** rename it, set its role (fact, dimension, entity or bridge), description, synonyms and a reviewer note; set each column's role, aggregation and description; add, replace or delete metrics. A new metric is run read-only on the data first and is not saved if the database rejects it. Changing the name or description of a certified class puts it back to draft.
- **Relationship:** name, cardinality, the join columns on both sides, a **role** (billing vs delivery) and description, and whether it is the **default** join between its two classes, or delete it.
- **Suggestion:** confidence and evidence, then accept or reject.
- **Lineage edge:** event count, when it was last seen, and the column mappings.
- **Nothing selected:** add a relationship from a form, accept every suggestion at 60% or more, reject them all, or re-run the classification.

**Other pages:**

- **Apache Ossie:** the validation report of the uploaded file, the export of the current ontology, and a box to validate any pasted document. See [below](#6-apache-ossie-validation-import-and-export).
- **Ontology YAML:** edit the YAML and click **Apply YAML edits** to redraw the diagram. Validation notes flag relationships that point at missing classes, inverses that don't point back, classes without an identifier, and coded values that still have no meaning.
- **Semantic layer:** search the model (classes, columns, metrics, rules, pages, glossary, stored values) and open a **Term card** with a class's definition, columns and samples, unmapped columns, joins, metrics and pages; edit value meanings and the glossary; review metrics, business rules and the synonyms index.
- **Tables:** classes (with unmapped and new columns), relationships and suggestions as plain tables, and **🔄 Re-scan the tables in Unity Catalog** (below).

#### Modeling assistant: re-scan, worklist and relationship review

- **Re-scan** (🗂️ Tables page, models built from Unity Catalog): reads the model's tables again and lists new, dropped and retyped columns and tables that are gone. **Apply** adds the new columns, removes the dropped ones, updates types, row counts and profiles, and keeps descriptions, synonyms, roles, certification, joins and metrics; it names relationships that used a dropped column. **List tables** finds tables in the same schemas that the model does not have, with filters such as `SALES_*, HR.EMP*, !*_LOG`; **Add selected** reads them, adds them as classes and proposes their joins with the model (declared keys first, then name and value-overlap evidence) for review in the Network page.
- **🧭 Modeling worklist** (✅ Review queue page): tables with new columns, no description, a description that does not say what one row is, or undescribed columns, most urgent first. **✨ Draft with the LLM** fills only what is empty for one table, with descriptions that state the grain ("One row per order line"); drafts stay drafts until a person certifies them.
- **Relationship review** (same page): pairs of classes joined more than once, where you pick the **default** join; identifier columns with no relationship and the classes their values could point at (with a value check); and joins people run in Ask, 🧪 Check SQL or verified examples that the model does not have, each one click from becoming a relationship.
- **Filters to save as rules**: named filters from short value lists (`dim_customer.segment = 'Retail'`), tested on the data before they are saved.
- **🧹 Model checks** in the review queue: tables that do not say what one row is, multi-role joins without a default, unlinked identifier columns, measure columns without a metric, and metrics whose SQL fails the checker (including metrics that read a table no modeled join reaches).
- **Change log** (🕘 Versions page): every edit with who made it and when, saved with each version.

Join paths, Ask and the SQL checker use the default join of a pair; the checker notes when a query uses another role.

![Modeling worklist: tables to describe, relationships to review, filters to save as rules](docs/images/modeling-worklist.png)

### 4. Export

**Ontology YAML.** Readable and diff-able, so it can live in git. Trimmed from [`samples/retail_star.ontology.yaml`](samples/retail_star.ontology.yaml):

```yaml
classes:
  Customer:
    source_table: dim_customer
    identifier: [customerKey]
    identifier_inferred: true
    role: dimension
object_properties:
  hasRegion:
    domain: Customer
    range: Region
    cardinality: many-to-one
    inverse: hasCustomers
    join:
      from: [dim_customer.region_code]
      to: [dim_region.region_code]
    confidence: 0.95
    provenance: discovered
```

The file also carries `value_meanings`, `rules`, `metrics`, `suggested_relationships`, `lineage`, a `synonyms_index` (business term → class, column, metric or rule), the diagram `layout`, and standard RDF/OWL/XSD prefixes.

**Databricks metric views** (YAML spec 1.1), one per fact:

- many-to-one joins from the fact, nested for snowflake schemas (up to 3 levels deep), with `rely: {at_most_one_match: true}` when a join lands on the joined table's declared key (never on an inferred one),
- `fields` (the current name for `dimensions`, which Databricks still accepts) from the fact and from every class it joins to,
- measures from the ontology's metrics, plus an aggregate for each measure column that has no metric yet. Metrics whose SQL doesn't aggregate are left out (the spec requires measures to aggregate) and listed in the view's comment.

Names are unique across fields and measures (ignoring case), display names are capped at 255 characters and synonyms at 10, as the [metric view YAML reference](https://docs.databricks.com/aws/en/uc-semantics/metric-views/yaml-reference) requires.

Trimmed from [`samples/metric_views/sale_metrics.yaml`](samples/metric_views/sale_metrics.yaml):

```yaml
version: '1.1'
source: fact_sales
joins:
- name: customer
  source: dim_customer
  'on': source.customer_key = customer.customer_key
  joins:
  - name: region
    source: dim_region
    'on': customer.region_code = region.region_code
fields:
- name: region_name
  expr: customer.region.region_name
  display_name: Region Name
measures:
- name: sum_net_amount
  expr: SUM(net_amount)
  display_name: Sum Net Amount
```

In the **Metric views** page you can:

- download one view as YAML,
- download a zip with every view, its `CREATE OR REPLACE VIEW … WITH METRICS LANGUAGE YAML` statement, and the ontology,
- or click **🚀 Deploy to Unity Catalog**. This runs the `CREATE` statement as you, so you need `CREATE TABLE` on the target schema. It is available when the source is Unity Catalog. The target defaults to `<fact's catalog>.<fact's schema>.<fact>_metrics`, and you can change it.

#### Guided metric view builder

**➕ New metric view** (in the Metric views page) builds a metric view step by step. Every step is pre-filled and each suggestion says why it is there:

| Step | What you get |
|---|---|
| ① Start from | Fact tables first, with how many metrics the model has for each. |
| ② Joins | The many-to-one relationships of that table (key joins get `rely: at_most_one_match`). Untick one and its fields and measures leave the lists. |
| ③ Fields | The generated view's fields, time columns first, with profiled values (`3 values: Store, Web, Catalog`) and how often colleagues' queries use the column. Month and year versions of date fields are offered unticked. |
| ④ Measures | The model's metrics, ticked. Offered unticked: a row count, a distinct count per joined table, and the aggregates your team actually runs (learned query snippets, ranked by authority). Metrics a metric view can't hold (window functions, tables the view doesn't join) stay unticked with the reason. **Quick add** makes `SUM` / `AVG` / `MIN` / `MAX` / `COUNT DISTINCT` of a column, or a ratio of two measures (`MEASURE(a) / NULLIF(MEASURE(b), 0)`), without writing SQL; you can also type your own rows. |
| ⑤ Filter | Conditions your team often filters on, or **Keep rows where** a column is one of its profiled values. |
| ⑥ Name, check and save | Live checks (unique names, aggregating measures, joins in place, no tables outside the view) and the YAML. **💾 Add to the model** lists the view under **📄 Views** with a ★ and saves it with the model (it travels in the Apache Ossie export and versions); you can also download it or deploy it to Unity Catalog. |

**Apache Ossie.** The **Apache Ossie** page exports the ontology as an Ossie `0.3.0.dev0` document (YAML or JSON) and validates it before you download it. See [below](#6-apache-ossie-validation-import-and-export).

**The Export page** shows what a hand-off to another tool would lose. It writes the model in each format (Apache Ossie with and without the studio extension, metric views, Power BI, RDF / OWL, Neo4j CSV, GraphML and a Mermaid diagram), reads it back and counts what survived. Download the loss report as Markdown, and the graph files: Mermaid for GitHub or Confluence, GraphML for yEd or Gephi, and a zip for Neo4j. The page also sums up the evidence behind AI-written items.

**Versions.** With `ONTOLOGY_STORE` set, **💾 Publish to the Volume store** (Apache Ossie page) or **💾 Save as new version** (🕘 Versions page) saves the model as Ossie YAML; **💾 Save version to Volume** in the Ontology YAML page saves the studio ontology. See [Model lifecycle](#model-lifecycle-versions-and-deployment).

### 5. Ask: test the ontology

Type a business question. The Foundation Model writes SQL **from the ontology** (classes, synonyms, joins, code meanings, rules and metrics). With **Compare with schema-only** on, it also writes a **baseline** query from the bare table and column names, so you can see both SQL statements and both result sets side by side.

How Ask works out an answer:

1. **Coverage check** (*Coverage check first*, on by default). The model pulls 1 to 5 phrases out of the question, and each is looked up in the model: a class, column, metric, rule or page (**covered**), a glossary abbreviation that leads to one, a value stored in the data such as a product or a country (**covered by a stored value**, found in the profiled values or with one small query), a **weak** match, or **not covered**. When nothing is covered, Ask writes no SQL and says what data would be needed. When part is missing, it says so above the answer and tells the model not to substitute a similar measure.
2. **Focus.** It matches the question's words against class, column and metric names, labels, synonyms and page titles, and puts the best matches at the top of the prompt: tables, metrics with their SQL (certified first), the **join path** between the matched classes as a `FROM ... JOIN` clause with fan-out notes, **verified examples** for similar questions, the **glossary**, and the exact stored values to use as literals.
3. **Plan and write.** The model answers with JSON: a short reasoning, the assumptions it made, and one query. The prompt tells it to reuse metric and snippet definitions instead of inventing formulas, follow the join path hop by hop, aggregate detail rows before joining them to a parent, respect the grain ("for each month in 1997" means one row per month, filtered to 1997, in order), return readable labels, and use the dialect's date functions.
4. **Check.** The query must parse and be a single read-only `SELECT` / `WITH`, and then goes through the **SQL checker** (below). Its errors go back to the model before anything runs.
5. **Run and self-correct.** It runs on Unity Catalog as you, or on the uploaded SQLite file. If it fails, the error goes back to the model to fix its own query (up to three attempts in total); an empty result, or a query the checker warns about, gets one more try. A query the model keeps on purpose is not run twice. **How it answered** shows the reasoning, assumptions, every corrected attempt and the checker's findings; warnings stay on screen next to the answer.

Profiled sample values (Decimal, dates, bytes from Unity Catalog) are converted before they go into the prompt. The Ask mode needs the model endpoint, so it works on Databricks only; the other modes below work anywhere.

#### Check SQL, join paths, values and verified examples

The SQL checker (`modules/sqlcheck.py`) reads a query without returning rows and reports:

- anything that is not a single read-only `SELECT`, reads a table outside the model, or calls a function that reaches outside the query (`read_files`, `http_request`, `ai_query` …),
- unknown tables or columns, with the model's name for them ("did you mean"), including Unity Catalog `catalog.schema.table` names,
- joins the model does not know, joins it rejected or only suggests, and joins on the wrong columns when the model joins those tables differently (with a value-containment probe for unknown joins),
- double counting: `SUM` / `AVG` / `COUNT` over the one side of a one-to-many join, or over a table whose sibling branch fans out through a shared parent,
- a many-side column selected next to a `GROUP BY` on its parent, a `GROUP BY` on a primary key, integer division in SQLite and similar dialects, and placeholder queries (`WHERE 1 = 0`),
- with live data: text values that match no row, with the closest real values (`'retail'` → `'Retail'`); thresholds on the wrong scale (`discount_pct > 5` on a 0 to 1 column, or "below 0.18%" written as `0.18`); a dry run,
- which classes and metrics the query relies on, and which of them are not certified yet.

Probes are small read-only queries with the viewer's permissions, capped per check. The Ask page's other modes use the same engine:

| Mode | What it does |
|---|---|
| 🧪 Check SQL | Check any query, run it with a 200-row cap (traced in Monitor), save it as a verified example |
| 🔗 Join path | The shortest chain of modeled joins between two classes, its `FROM ... JOIN` clause, fan-out and shared-parent notes, other roles for the same hop |
| 🔎 Look up values | Real values in a column: matches for a word with row counts, close spellings, or the most common values |
| ✅ Verified examples | The confirmed question and SQL pairs: open one in Check SQL or delete it |

A 👍 on an Ask answer also keeps it as a verified example. Verified examples and the **glossary** (abbreviations and jargon, edited in the 🧠 Semantic layer page) are saved with the model: in Ossie, the example questions go to the model's `ai_context.examples` and the rest travels in the `ONTOLOGY_STUDIO` extension. The **readiness** button in the page header says whether SQL can run on the model's data, how much is described, joined and certified, and what to do next.

![Join path from Customer to Date through Sale, with the one-to-many note](docs/images/join-path.png)

These checks, the coverage check, join paths and the modeling rules in the prompt are adapted from [auto-ontology-mcp](https://github.com/gogoymh/auto-ontology-mcp), which ports [NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology); both are Apache-2.0 (see [NOTICE](NOTICE)).

### 6. Apache Ossie: validation, import and export

[Apache Ossie](https://github.com/apache/ossie) (incubating, formerly Open Semantic Interchange) is a vendor-neutral YAML/JSON format for one semantic model: datasets, relationships, fields and metrics, with per-dialect SQL and AI context.

**Validation.** On the **Open saved model** page, choose **Upload** and add a file. It is checked against the official JSON Schema of the version it declares, bundled from apache/ossie in [`modules/ossie/schemas/`](modules/ossie/schemas/):

| Declared `version` | Status | Notes |
|---|---|---|
| `0.3.0.dev0` | current development version | `nonportable_extensions` with object `data` |
| `0.2.0.dev0` | former development label | `custom_extensions` with JSON-string `data`; passes with a warning |
| `0.1.1` | first release (2025-12-11) | models wrapped in a `semantic_model` list; passes with a warning |

Tick **Require the current spec version** to treat anything older than `0.3.0.dev0` as an error. After the schema, the semantic checks follow the reference validator (`validation/validate.py` in apache/ossie):

| Check | Severity |
|---|---|
| YAML/JSON parses as one document, no duplicate keys, a mapping at the root | error |
| JSON Schema: required properties, types, `DataType` values, expression shape, no unknown keys (with "did you mean" hints and migration hints such as `custom_extensions` → `nonportable_extensions`) | error |
| Extension `data` is JSON: no dates, NaN or non-string keys; unquoted YAML scalars that readers disagree on | error / warning |
| Unique dataset, field, metric and relationship names; fields and dataset-scoped metrics share one namespace | error |
| Relationships name declared datasets; keys and join columns name declared fields | error (warning for older versions) |
| `from_columns` and `to_columns` have the same length | error |
| Dataset-scoped metrics use their own fields unqualified, or `source.column` | error |
| Every SQL-family expression parses as one expression (sqlglot) | error |
| Model metrics use `dataset.field`; `to_columns` covers a key; field shadowing; dialect variants agree; no `NOW()` / `RANDOM()` | warning |
| Modelling lints: aggregates in fields, metrics without an aggregate, duplicate dialects or relationships, case-only name clashes, fieldless or isolated datasets, ambiguous synonyms | warning / note |

As in the reference validator, the semantic checks run once the schema errors are fixed. The report lists each finding with its path, line number and a fix, and downloads as Markdown. Older documents get an **Upgrade to 0.3.0.dev0** button that rewrites them in the current shape (unwraps `semantic_model`, renames `custom_extensions`, turns JSON-string data into objects, declares fields that keys name) and re-validates the result.

**Import.** **Load Ossie model** turns datasets into classes, fields into properties (`datatype` → XSD range, `is_time` → time role, computed expressions kept), relationships into many-to-one joins, and metrics into metrics whose SQL is rewritten to source columns, so metric views and the Ask page work on imported models. When every dataset source is a `catalog.schema.table` name, Ask and metric view deploys run against Unity Catalog.

**Export.** The **Apache Ossie** page exports any ontology as `0.3.0.dev0`. Join columns become declared fields, many-to-many relationships become their junction dataset plus two relationships, and code meanings go into `ai_context`. Studio-only details (roles, aggregations, rules, provenance, optionally the layout) travel in `nonportable_extensions` under `ONTOLOGY_STUDIO`, so a round trip through Ossie loses nothing. The export is validated before you download it.

#### Rule Engine: YAML rules from metadata to Ossie

The **⚙️ Rule Engine** page (also a tab in the SAP BO workspace) converts metadata
into an Ossie model with a YAML rule set you can read and change. Inputs: a SAP BO extract bundle or universe
documents, the open catalog model, an `information_schema.columns` CSV or a metadata JSON. The rules adapt to the
input: `auto` variables (table prefixes, key suffixes, audit columns, catalog, dialect) are detected from it, rules
for elements the input lacks show as *not applicable*, and rules for patterns the set misses are suggested. Switch
rules on and off, edit one in the rule editor, add suggestions, change the type map, and the validated Ossie preview
and per-element trace update at once; **Open in Ontology Studio** loads the result. CLI: `python -m modules.rules
<file> -o out/ --report`. The rule language is in [docs/rules/rule-engine.md](docs/rules/rule-engine.md).

### 7. Govern and learn: domains, certification, pages, learned snippets

These features follow the ideas in Databricks' Genie ontology (a curated, *modeled* head plus a *learned* tail), built from what a Databricks App can reach: Unity Catalog, system tables and the SQL warehouse.

**🏠 Domains (ontology home).** A domain is a tag for a logical group of assets: Sales, Finance, Supply chain, a region. Subdomains have a parent (`Supply chain/Logistics`), and a table can live in several domains. **✨ Suggest domains** guesses them from table names and joins (a fact takes the domain of the dimensions it references); metrics and rules inherit their base class's domains. The Domains page shows a domain map with the tables, metrics, pages and snippets of each domain, and lets you assign tables, certify them and set owners. **Unity Catalog tags** writes `ontology_domain`, `ontology_certification` and `ontology_owner` tags on the source tables (`ALTER TABLE … SET TAGS`, needs `APPLY TAG`), and **Read tags** loads them back; analysis also reads them, so domains tagged once show up in every new ontology.

**Governed metrics.** Every metric, rule, page and table has a status: `draft`, `certified` or `deprecated`, with an owner and who certified it when. Ask marks certified definitions `certified: true` so the model prefers them, and never sends deprecated ones. Editing a certified metric sets it back to draft.

**📚 Pages.** A page is the qualitative counterpart of a metric: a governed Markdown wiki page that explains a concept (net vs gross revenue, what "late" means). Pages have domains, an owner, a status, synonyms and links to classes, metrics and rules. Certified pages go into the Ask prompt first. Download them all as a zip of Markdown files with front matter.

**🧠 Learned snippets.** The studio parses the SQL people actually run (sqlglot) into snippets:

| Kind | Example |
|---|---|
| join | `OrderDetail.ProductID = Product.ProductID` |
| filter | `Order.ShippedDate > Order.RequiredDate` (each `WHERE` condition) |
| expression | `SUM(OrderDetail.UnitPrice * OrderDetail.Quantity * (1 - OrderDetail.Discount))` named `net_revenue` |

Sources: `system.query.history` for the ontology's tables (with `executed_by` and `query_source`, so it knows whether a query came from a dashboard, Genie space, notebook, job, alert or the SQL editor), an uploaded `.sql` / `.csv` query log, and Ask answers that got a 👍. Each snippet gets an **authority score** from 0 to 1, a transparent weighted blend shown for every snippet:

| Signal | Weight | Meaning |
|---|---|---|
| popularity | 0.30 | how often it is used (log scale) |
| reach | 0.20 | how many different people use it |
| author | 0.15 | how authoritative its authors are: volume of work, how much of it is shared, how often others reuse their snippets, plus a +0.3 boost for **trusted authors** you name |
| sharing | 0.15 | share of uses in shared assets (dashboards, Genie spaces, jobs, alerts) |
| documented | 0.10 | someone explained it in a SQL comment |
| recency | 0.10 | halves every 90 days |

Snippets with authority ≥ 0.35 (or promoted ones) go into the Ask prompt as examples of how colleagues query the data. **🧑‍🏫 Experts** ranks people per table by authority-weighted use, so you know whom to ask. Try it with **Sample: Northwind query log** ([`samples/query_logs/northwind_query_log.csv`](samples/query_logs/northwind_query_log.csv), 60 queries by five people) on a Northwind SQLite database.

**✅ Review queue.** The studio proposes what an admin should promote, certify or explain, highest priority first:

| Item | Fires when | Actions |
|---|---|---|
| 🔥 Popular snippet | authority ≥ 0.5 and not yet a relationship, metric or rule | promote to metric / rule / relationship, draft a page, dismiss |
| ⚖️ Conflicting definitions | one name with several formulas (`net_revenue` vs `revenue`) | draft a page that settles it, certify one metric (the others are deprecated) |
| 📝 Needs certification | a draft metric, rule or page that Ask uses, or that came from the LLM, a snippet or a review | certify with an owner, deprecate |
| 👎 Feedback hotspot | 👎 or failed Ask requests, clustered by domain and the tables their SQL touched | draft a page |
| 🕳️ Knowledge gap | words asked about twice or more that match nothing in the ontology | draft a page |
| 🗂️ No domain | tables without a domain (domain-scoped questions skip them) | suggest domains |
| 🧹 Model check | the model breaks a modeling rule (see [Modeling assistant](#modeling-assistant-re-scan-worklist-and-relationship-review)) | fix it in the model, dismiss |
| 🔒 Unproven AI proposal | the LLM proposed a code meaning, rule or metric with no evidence in your documents | accept as reviewed, dismiss |
| 🚩 Flagged by a user | someone pressed **Flag for review** in Business glossary or Quick Insights | draft a page, dismiss |

Drafted pages use the Foundation Model when **Draft pages with the LLM** is on, otherwise a template filled with the evidence. They arrive as drafts, so they come back to the queue for certification.

### 8. Monitor: traces, feedback, cost and budgets

**Ask** has a **domain scope**: only that domain's tables (plus the tables they join to), metrics, rules, pages and snippets go to the model, and the page shows how much smaller the prompt is. Every request is traced; rate answers with 👍 / 👎 and a note.

**📈 Monitor** lists the traces with filters (user, domain, status, feedback), and opens any request step by step: scope, the assets in the prompt, model call (tokens, time), warehouse run (rows, time), result. It charts model cost per user and tokens per domain, using editable prices per million input and output tokens. A **daily token budget per user** makes Ask refuse new questions once a user has spent it. **Load warehouse cost** reads `system.billing.usage` and `system.billing.list_prices` for the app's SQL warehouse and splits the spend per user by their share of query time in `system.query.history`.

Traces live in the session. Set `TELEMETRY_TABLE` to a `catalog.schema.table` and every trace is also written to that Delta table as the user (created if missing), so traces survive restarts, budgets hold across sessions and you can build dashboards on them.

**Not built, because a Databricks App can't do it:** Genie Search (the managed enterprise search index over Gmail, SharePoint, Confluence and Google Drive), learning from Power BI / Tableau / SharePoint documents, the Workday connector and org chart, Unity AI Gateway tool policies and hard budget caps for Genie itself, and traces of Genie's own agents. The studio's versions cover its own Ask requests and the data in Unity Catalog and system tables.

### 9. 📘 Data dictionary for Power BI developers

The **📘 Data dictionary** page shows each data object the way a Power BI developer needs it. Search finds tables, columns, measures and pages by business word ("country", "freight", "ship date"). The model overview lists every table with its role, rows, grain, recommended storage mode, last change and owner. Opening a table shows:

- **The table:** source (`catalog.schema.table`, table or view), grain ("one row per order and product combination"), role, rows, size and last change (from `DESCRIBE DETAIL` and `information_schema.tables`), owner, domains, certification, lineage, and a storage-mode recommendation (Import, Import + incremental refresh, or DirectQuery/composite, by size). Modeling warnings cover multi-column keys, missing or inferred keys, views, self-referencing hierarchies and always-empty columns.
- **Columns:** Power BI name, SQL type → Power BI data type (Fixed decimal for money, Date for text dates), kind (key, foreign key, date, measure source, attribute), Summarize by, Hide, format string, data category (Country/Region, City, Postal Code…), the column it references, Q&A synonyms, and the profile: null %, distinct count, min/max and samples. Notes flag foreign keys with blanks, 0/1 flags, codes that look like amounts, high-cardinality text, money stored as floating point and date/time columns to split.
- **Relationships:** the Power BI relationships to create (*:1, single direction), role-playing tables and dates set inactive with the `USERELATIONSHIP` pattern, many-to-many through a bridge, suggested keys, and a **Check now** button that counts rows with an empty or unmatched key (the rows that turn into (Blank)).
- **Measures (DAX):** the ontology's metrics translated from SQL to DAX (`SUM`/`SUMX`, `RELATED` across *:1 joins, `DIVIDE`, `COUNTROWS`, `DISTINCTCOUNT`, `SWITCH`), with format strings, display folders and optional YTD / prior year / YoY %. The script pastes into DAX query view ("Update model with changes"). Metrics that can't be translated, or that add up a key, are flagged.
- **Power Query (M):** a script for the Databricks connector that navigates to the table, keeps the useful columns, renames them and sets types, with an optional incremental-refresh filter.
- **Usage and docs:** how people query the table (learned snippets by authority), who to ask, pages, code values and business rules.

**Take it to Power BI** downloads a starter kit (data dictionary in Markdown, tables/columns/relationships/measures CSVs, `measures.dax`, a Date table and one `.pq` script per table). Profiling (row counts, nulls, distinct values, min/max) needs the build's profiling option; without it the dictionary still shows types, keys, relationships and measures.

### 10. Genie pop-up

**✨ Genie** in the sidebar opens a chat with a Databricks AI/BI Genie space on the same page: ask a question, see Genie's answer, its SQL and the result table, then ask follow-ups. Set `GENIE_SPACE_ID` to always use one space, or leave it empty to pick from the spaces you can see. It answers with your permissions and needs the `genie` user authorization scope.

---

## Unity Ontology features: Ontology Manager, OntoRank, MCP server

Modelled on Databricks [Unity Ontology](https://www.databricks.com/blog/introducing-unity-ontology-open-governed-context-layer-enterprise-ai)
(December 2026). The **🧭 Ontology Manager** page puts governed knowledge (pages, metrics, certified tables, rules,
actions) and learned knowledge (query and document snippets) in one index ranked by **OntoRank**, with a domain view,
health metrics, insights, source management, delegated stewardship, agent-assisted authoring, a registry of business
actions, drift benchmarks, RDF / OWL / JSON-LD / OKF 0.3 / glossary / ontology-as-code import and export, and push / pull
of Pages with the Databricks Pages API. Ask now records what it retrieved and what the answer cited.

A second app, **`mcp-ontology-studio`** ([`mcp_server/`](mcp_server/README.md)), serves the **published** version of the ontology (see [Publish to agents](#publish-to-agents)) to any MCP agent with
`ontology_search`, `ontology_get_asset_info`, `ontology_list_domains`, `ontology_list_actions`,
`ontology_create_page` and `ontology_submit_feedback`. Results are filtered to what the caller can read; agents can only
draft pages and send feedback, which stewards review.

- Feature-by-feature map: [docs/unity/README.md](docs/unity/README.md)
- Deployment plan for both apps on Databricks Apps: [docs/unity/deploy-plan.md](docs/unity/deploy-plan.md)
- CLI: `python -m modules.unity export | validate | apply | okf | rdf | push-pages`

## SAP BusinessObjects migration workspace

Picking **SAP BusinessObjects** as the source opens a workspace for the BO → Ossie → metric views → Power BI POC. It
reads an [extract bundle](docs/sapbo/extract-bundle.md), universe documents or a live BO server; the synthetic *CNR Finance* bundle (a fictional railway's
finance Universe over the `cnfinance` catalog, 10 reports that exercise contexts, aggregate awareness, prompts,
derived tables, custom SQL and report variables) is built in. Pick catalog and schema for the views, then **Run SAP BO
pipeline**.

| Tab | What it does |
|---|---|
| 🔎 Analyze Metadata | opens as soon as a bundle or universe documents are loaded, before the pipeline runs: metadata health score, Data Foundation (tables, columns, joins, contexts), Business Layer (classes, objects, measures, filters, LOVs, prompts, hierarchies, security, `@functions`), reports (data providers, query filters, blocks, object usage), calculations, column lineage from Unity Catalog to report, and design checks (loops, chasm/fan traps, duplicates, unused content); CSV/JSON/Markdown downloads. See [docs/sapbo/analyze-metadata.md](docs/sapbo/analyze-metadata.md) |
| ⚙️ Rule Engine | converts the loaded universe with the YAML rule set instead of the fixed pipeline: view, switch, edit and add rules, see what each did, preview the validated Ossie model. See [docs/rules/rule-engine.md](docs/rules/rule-engine.md) |
| 1 · Extract | extraction coverage per artifact type and report, the manual comparison checklist (CSV), BO → UC mapping, captured SQL |
| 2 · Normalize | provenance counts in the client's five classes, findings (unmapped tables, missing cardinalities, theta joins, same-name measures…), metrics, datasets, relationships, report calculations, gap report |
| 3 · Enrich | LLM proposals for missing descriptions and synonyms (Databricks Apps only) and the review inbox; nothing is exported as a definition until approved |
| 4 · Ossie | a source → normalized concept → Ossie destination map that distinguishes portable canonical elements from `SAP_BO` extensions, with counts and findings for manual review, unsupported, and not-converted items; validated YAML; **Open in Ontology Studio** opens it on the Network page |
| 5 · Metric views | conversion status per element (Direct, Transformed, Partial, Unsupported, Manual), per-view DDL, `deploy.sql` |
| 6 · Power BI | P1 DAX/TMDL measures, P2 SQL views per report block, P3 DAX extension-vs-override classifier, P4 Publish-to-Power BI notes |
| 7 · Reconcile | BO SQL (transpiled to Databricks) vs. the metric view, per statement; runs on the warehouse in Databricks Apps |

### Live extraction from a BO server

Choose **BO server (live, no upload)**, enter the RESTful web services URL and a BO login, pick a universe and click **Extract from BO**. The app builds the same bundle in memory, with the Web Intelligence documents built on the universe if you want them. It needs BI 4.2 SP5 or later, and the app must be able to reach the server. REST alone does not return everything: the Data Foundation and object SQL come from the optional Java extractor in [`tools/sapbo-sl-extractor`](tools/sapbo-sl-extractor). Details and the CLI (`python -m modules.sapbo live`): [docs/sapbo/live-extraction.md](docs/sapbo/live-extraction.md).

For **complete metadata** across the whole repository, open **📚 Complete repository scan** under the same option. It reads folders, every universe (`.unv` and `.unx`), connections, documents, users, groups and schedules from the CMS in resumable batches, then extracts each universe with its Web Intelligence documents. Security rights, Audit DB usage and `.unv`/Crystal Reports definitions are added from the extractor tools. The **📚 Repository** tab lists every layer as captured, partial or missing, says how to complete each one, and exports staging tables keyed by BO ids. CLI: `python -m modules.sapbo repo`. See [docs/sapbo/complete-metadata.md](docs/sapbo/complete-metadata.md).

### Universe documents (UDT / IDT PDFs)

When nobody can run an extractor against the BO server, pick **Universe documents (PDF: UDT / IDT)** on the New model page
and drop the universe PDFs (or TXT/HTML exports) in one go. The app works out, per document, whether it is a
**Universe Designer (UDT, .unv)** print (one document with classes/objects *and* tables/joins/contexts) or an
**Information Design Tool (IDT, .unx)** export (one document per layer: **Business Layer** and **Data Foundation**),
splits documents that hold several universes, pairs each IDT Business Layer with its Data Foundation, and merges them
into one Ossie model per universe. A missing layer is never silent: *Business Layer only* means no joins,
cardinalities or table definitions (no relationships, datasets inferred from object SQL), and *Data Foundation only*
means no business objects or metrics. Both are shown under the upload, in the Extract tab, the gap report, the Ossie
`SAP_BO` extension (`extraction_completeness`) and the model's `ai_context`. An optional CSV (`bo_table,uc_table`)
points the datasets at Unity Catalog; otherwise sources are placeholders `sap_bo.<owner>.<table>`. Details:
[docs/sapbo/universe-documents.md](docs/sapbo/universe-documents.md). CLI:
`python -m modules.sapbo docs <pdf>... -o runs/docs [--mapping map.csv]`.

Deployment stays manual (download `deploy.sql`). Not done by the app: building the
Power BI model or reports, and Publish to Power BI (a Databricks private preview). The CLI runs the same pipeline:
`python -m modules.sapbo run -o runs/cnr`, and `python -m modules.sapbo recon --profile <p> --warehouse <id>`.

The Ossie conversion map traces Universe tables, objects and joins, Webi variables, prompts and hierarchies from
their extracted IDs through normalized concepts to their destination. Portable datasets, fields, metrics and
relationships are labeled **Canonical**; BO-specific details such as filters, prompts and hierarchies are labeled
**SAP_BO extension**. **Manual review** and **Unsupported** rows call out unresolved or nonportable semantics;
captured Webi SQL is marked **Not converted** because it is used as a reconciliation baseline, not an Ossie
definition. Any extracted prompt or hierarchy without a normalized counterpart is still listed for review.

## Model lifecycle: versions and deployment

### Versioned store (`ONTOLOGY_STORE`)

Set `ONTOLOGY_STORE` in [`app.yaml`](app.yaml) to a Volume path such as `/Volumes/main/ontology/store` (the default in this repository). Create the volume once and give the app's service principal access:

```sql
CREATE SCHEMA IF NOT EXISTS main.ontology;
CREATE VOLUME IF NOT EXISTS main.ontology.store;
GRANT USE CATALOG ON CATALOG main TO `<app service principal application id>`;
GRANT USE SCHEMA ON SCHEMA main.ontology TO `<app service principal application id>`;
GRANT READ VOLUME, WRITE VOLUME ON VOLUME main.ontology.store TO `<app service principal application id>`;
```

(The application id is `service_principal_client_id` in `databricks apps get <app> -o json`.) Every save is a new file, so no version is overwritten; only the `latest` and `published` copies change:

```
<ONTOLOGY_STORE>/<model>/versions/<UTC stamp>.ossie.yaml      Apache Ossie model
<ONTOLOGY_STORE>/<model>/versions/<UTC stamp>.ontology.yaml   studio ontology (Ontology YAML page)
<ONTOLOGY_STORE>/<model>/latest.ossie.yaml                    newest Ossie version (a draft for agents)
<ONTOLOGY_STORE>/<model>/published.ossie.yaml                 the version agents read
<ONTOLOGY_STORE>/<model>/published.json                       which version that is, who published it and when
<ONTOLOGY_STORE>/<model>/history.jsonl                        one JSON line per save
```

`<model>` is the model name in lower case with anything other than letters, digits, `_` and `-` turned into `-`. The UTC stamp has microseconds (`20261119T064934025539Z`), so two saves never clash. Each line of `history.jsonl` records:

| Key | Meaning |
|---|---|
| `model`, `version`, `path`, `kind` | folder, stamp, file path, `ossie` or `ontology` |
| `saved_at`, `saved_by`, `note` | UTC time, the signed-in user's email, the "what changed" note |
| `sha256`, `bytes` | content hash and size, to spot identical versions |
| `spec_version`, `errors`, `warnings` | Ossie version and validation counts at save time |
| `restored_from` | for a restore, the path of the version it copied |

Where you save from:

| Place | Saves | Kind |
|---|---|---|
| 🕘 Versions → **💾 Save as new version** | the open model, exported to Ossie (studio details kept as `ONTOLOGY_STUDIO` extensions) | `ossie` |
| 🧩 Apache Ossie → **💾 Publish to the Volume store** | the same export | `ossie` |
| 🧾 Ontology YAML → **💾 Save version to Volume** | the studio ontology as is (layout, suggestions, lineage, snippets…) | `ontology` |

The **🕘 Versions** page:

- **Save the open model** with a model folder and a note, plus a validation headline of what will be saved.
- **Unsaved changes since version …**: a diff between the version you opened (or last saved) and the open model.
- **History**: a table of every version (time, kind, saved by, note, spec, errors, warnings, hash).
- **Compare** any two versions as a unified diff, **Open in the studio**, **Restore as newest** (copies an old version forward as a new version; the history keeps everything) and **⬇️ Download**.

<a id="publish-to-agents"></a>**Publish to agents.** Saving a version does not change what agents see. On the Versions page, **📣 Publish to agents** makes one saved Ossie version, with no validation errors, the one the MCP server reads. The page shows which version that is. The server picks up a change within 5 minutes by default.

Saves from the older layout (`<model>/<stamp>.yaml`, before versions had their own folder) are listed as *legacy*. For local runs `ONTOLOGY_STORE` can be a plain folder (`./store`).

**How files are read and written** ([`modules/store.py`](modules/store.py)), first that works wins:

1. **As you, through the Files API**, when your sign-in has the `files` user authorization scope. Unity Catalog checks your own `READ VOLUME` / `WRITE VOLUME`.
2. **As you, through the SQL warehouse** (`PUT` / `GET` / `LIST` with the SQL connector's staging path). Workspaces that also enforce the `files` scope here refuse it, so it is a fallback only.
3. **As the app's service principal**, which needs `READ VOLUME` / `WRITE VOLUME` on the volume (and `USE` on its catalog and schema).

When all three fail, the error lists each attempt and a hint on what to grant.

### How a deployment works

The idea: a semantic model should live **next to the data it describes**, inherit its permissions, and be findable from Catalog Explorer. A deployment therefore writes the Ossie YAML into a volume inside the tables' own schema and, if you ask for it, annotates the tables themselves.

| Option | Default | What runs (as you, one statement at a time) |
|---|---|---|
| Create the volume if missing | on | `CREATE VOLUME IF NOT EXISTS <catalog>.<schema>.<volume> COMMENT 'Semantic models (Apache Ossie YAML) deployed by Ontology Studio'` |
| Let the app write the files | on inside Databricks Apps | `GRANT USE CATALOG ON CATALOG <catalog> TO <app>`, `GRANT USE SCHEMA ON SCHEMA <catalog>.<schema> TO <app>`, `GRANT READ VOLUME, WRITE VOLUME ON VOLUME <catalog>.<schema>.<volume> TO <app>`, where `<app>` is the app's service principal (`DATABRICKS_CLIENT_ID`). The preview names it. This lets the files be written even when your sign-in has no `files` scope. |
| Descriptions → table & column comments | on | `COMMENT ON TABLE … IS …` from dataset descriptions (views: `ALTER VIEW … SET TBLPROPERTIES ('comment' = …)`), and `ALTER TABLE … ALTER COLUMN … COMMENT …` from field descriptions where the field is a plain column (fallback `COMMENT ON COLUMN`) |
| Tag tables with the model and version | on | `ALTER TABLE … SET TAGS ('semantic_model' = '<model>', 'semantic_model_version' = '<stamp>')` (views: `ALTER VIEW … SET TAGS`) |
| Create metric views (one per fact) | off | `CREATE OR REPLACE VIEW <catalog>.<schema>.<fact>_metrics WITH METRICS LANGUAGE YAML AS $$ … $$` (see [metric views](#4-export)) |
| Informational PK / FK constraints | off | `ALTER TABLE … ADD CONSTRAINT pk_<table> PRIMARY KEY (…) NOT ENFORCED` from `primary_key`, and `… FOREIGN KEY (…) REFERENCES … NOT ENFORCED` from relationships. Primary keys need `NOT NULL` columns, and an existing constraint makes the statement fail. |

Then the files, always:

```
/Volumes/<catalog>/<schema>/<volume>/<model>/<UTC stamp>.ossie.yaml   the deployed version
/Volumes/<catalog>/<schema>/<volume>/<model>/latest.ossie.yaml        what consumers read
/Volumes/<catalog>/<schema>/<volume>/<model>/deployments.json         every deployment, appended
```

Each `deployments.json` entry holds `version`, `deployed_at`, `deployed_by`, `model`, `target`, the files written, any `file_errors`, and every step with `kind`, `target`, `status` (`ok` / `failed`) and `message`.

How it behaves:

- **Preview first.** Nothing runs until you click **🚀 Deploy**; the SQL and YAML can be downloaded instead.
- **Per-statement.** A failing statement is recorded with its error and the rest continue. Statements aimed at a table that turns out to be a view retry with the view form.
- **SQL before files.** The volume and the grants exist before the files are written.
- **Non-Unity Catalog datasets** (a source that is not `catalog.schema.table`, for example from a Non-Databricks source) are covered by the YAML file only, and the page says how many there are.
- **Re-deploying** the same model writes a new stamped file, replaces `latest.ossie.yaml`, re-applies comments and tags (tags carry the new version) and appends to `deployments.json`.

---

## Architecture

```mermaid
flowchart LR
    U(["Signed-in user"])
    subgraph APP["Databricks App · Streamlit (app.py)"]
        SEC["Build · Explore · Define · Govern · Publish"]
        UI["New model · Open saved model: source, analysis options<br/>Explore: Business glossary · Quick Insights · Network · Lineage · Tables · Domains · Ask<br/>Define: Ontology Manager · Data dictionary · Metric views · Semantic layer · Knowledge · YAML<br/>Govern: Review queue · Versions · Monitor<br/>Publish: Apache Ossie · Export · Deploy"]
        ENG["Engine (modules/)"]
        SEC --> UI --> ENG
    end
    U --> SEC
    ENG -- "SQL as the user" --> WH[("SQL warehouse")]
    WH --> UCT["Unity Catalog<br/>information_schema · your tables<br/>comments · tags · metric views · keys"]
    WH --> SYS["System tables<br/>access.table_lineage · access.column_lineage<br/>query.history · billing.usage"]
    WH --> TEL[("Delta table<br/>Ask traces (optional)")]
    ENG -- "app service principal" --> FM["Foundation Model endpoint"]
    ENG -- "as the user, else the app service principal" --> VOL[("UC Volume ONTOLOGY_STORE<br/>versioned models")]
    VOL -- "published version" --> MCP["MCP server app<br/>(mcp_server/)"]
    MCP --> AG(["AI agents"])
    ENG -- "as the user, else the app service principal" --> DVOL[("UC Volume in the tables' schema<br/>deployed model + deployments.json")]
```

The engine is a pipeline over one source-neutral model ([`modules/schema_model.py`](modules/schema_model.py)), so a new source only needs a new extractor:

```
sources.py              source types offered on the New model page (Databricks / Non-Databricks)
uc.py / extractors.py  →  DatabaseSchema
  → discovery.py         keys, join candidates, confidence scores
  → ontology_builder.py  classes, properties, relationships, YAML, validation
  → semantics.py         fact/dimension, measure/dimension, base metrics
  → llm_enrich.py        optional semantic layer from your documents
  → graph_component.py + ontology_edit.py   diagram and edits
  → metric_views.py                         Databricks metric views (YAML 1.1)
ossie/validator.py + ossie/convert.py       Apache Ossie checks, import and export
store.py      versioned model store (history, diff, restore)      deploy.py   plan + run a deployment
lifecycle_ui.py  Versions page, publish box, Deploy page
governance.py  domains, certification, pages, UC tags      snippets.py  learned snippets + authority
review.py      review queue, promotion, page drafts         telemetry.py traces, cost, budgets
explore.py     glossary, splits, checks and data health     explore_ui.py  Business glossary and Quick Insights pages
grounding.py   evidence check for AI proposals             loss_report.py what each export format keeps
unity/         OntoRank, Ontology Manager, interchange      sapbo/, rules/ SAP BO pipeline and the rule engine
```

### Who runs what

| Operation | Runs as | Needs |
|---|---|---|
| Browsing, profiling, discovery, lineage, query history, Business glossary, Quick Insights and Ask queries, metric view deploys | **The signed-in user.** Databricks Apps forwards the user's token (`X-Forwarded-Access-Token`) and the app connects to the SQL warehouse with it. | The `sql` user authorization scope, and the user's own grants. |
| LLM enrichment and Ask SQL generation | **The app's service principal** | `CAN_QUERY` on the serving endpoint (the `serving-endpoint` app resource). |
| Deploying a model: every SQL statement, including the grants to the app | **The signed-in user** | `USE CATALOG` / `USE SCHEMA`, `CREATE VOLUME`, `MODIFY` (comments), `APPLY TAG`, `CREATE TABLE` (metric views), and the right to grant on the volume (owner or `MANAGE`) for *Let the app write the files* — as ticked. |
| Saving and loading versions, writing deployed model files | **The user first** (Files API with the `files` scope, then the SQL warehouse), **then the app's service principal** | The user's `READ VOLUME` / `WRITE VOLUME`; for the service principal, the same grants (set once for `ONTOLOGY_STORE`, and by *Let the app write the files* for deploy targets). |

---

## Deploy to Databricks Apps

### Prerequisites

- A Databricks workspace with Unity Catalog and Databricks Apps. [Free Edition](#databricks-free-edition) works.
- A SQL warehouse. A serverless one is a good fit (Free Edition's *Serverless Starter Warehouse* works); metric view deploys need a recent warehouse version.
- User authorization (on-behalf-of-user) for apps. If you don't see a **User authorization** section when you edit an app, ask a workspace admin to enable it.
- Optional: a Foundation Model serving endpoint, e.g. the pay-per-token `databricks-meta-llama-3-3-70b-instruct`.
- The [Databricks CLI](https://docs.databricks.com/aws/en/dev-tools/cli/install), signed in to the workspace (`databricks auth login --profile <name>`; run it again when the login expires).

### Steps

1. **Get the code.**

   ```bash
   git clone https://github.com/DevDataAnalyst/OntologyStudio.git
   cd OntologyStudio
   ```

2. **Create the app** with its resources and user authorization scopes.

   In the UI: **Compute → Apps → Create app → Custom**, named `ontology-studio`. Then, under **App resources**, add:

   | Resource | Key (must match `app.yaml`) | Permission | Used for |
   |---|---|---|---|
   | SQL warehouse | `sql-warehouse` | Can use | Required. Every SQL statement. Injected as `SQL_WAREHOUSE_ID`. |
   | Serving endpoint | `serving-endpoint` | Can query | Optional. LLM enrichment and the Ask page. |

   Under **User authorization**, add the **`sql`** scope, **`files`** so the app can read and write volume files as the user, and **`genie`** for the ✨ Genie pop-up. (`files.files` is the deprecated name of the same scope; use `files`.) Users are asked to consent again whenever the scope list changes.

   Or with the CLI: save this as `app.json`, put in your warehouse ID, and run `databricks apps create --json @app.json`.

   ```json
   {
     "name": "ontology-studio",
     "description": "Turn Unity Catalog tables into an editable ontology, Ossie models and metric views",
     "resources": [
       { "name": "sql-warehouse",
         "sql_warehouse": { "id": "<your-warehouse-id>", "permission": "CAN_USE" } },
       { "name": "serving-endpoint",
         "serving_endpoint": { "name": "databricks-meta-llama-3-3-70b-instruct", "permission": "CAN_QUERY" } }
     ],
     "user_api_scopes": ["sql", "files", "genie"]
   }
   ```

   To change scopes later: `databricks apps update ontology-studio --json '{"user_api_scopes": ["sql", "files", "genie"]}'` (don't send `compute_size` in the same call; that API refuses it).

3. **Review [`app.yaml`](app.yaml).** It holds no workspace IDs: the warehouse comes from the `sql-warehouse` resource (`valueFrom: sql-warehouse`). Don't replace that with a literal ID or a placeholder. Set `TARGET_CATALOG` / `TARGET_SCHEMA` and `ONTOLOGY_STORE` (see [Configuration](#configuration)).

4. **Create the store volume** for `ONTOLOGY_STORE` and grant the app's service principal access (SQL in [Versioned store](#versioned-store-ontology_store)).

5. **Upload the code** to your workspace.

   ```bash
   databricks sync . /Workspace/Users/<you>/ontology-studio
   ```

6. **Deploy.** If the app is stopped, run `databricks apps start ontology-studio` first.

   ```bash
   databricks apps deploy ontology-studio --source-code-path /Workspace/Users/<you>/ontology-studio
   ```

7. **Open the app** from **Compute → Apps**, or get its URL with `databricks apps get ontology-studio`. Each user is asked once to allow the app to act on their behalf (and again after a scope change).

To ship a change, repeat steps 5 and 6. After a redeploy, reload open browser tabs (Ctrl+F5): a tab opened earlier keeps showing the old screens.

### Or deploy straight from GitHub

Databricks can read the code from this repository instead of a workspace folder, so steps 1, 5 and 6 go away.

1. Open the app, click the arrow next to **Deploy** and pick **From Git** (or set the repository under **App settings**). Repository `https://github.com/DevDataAnalyst/OntologyStudio` (or your fork), provider **GitHub**, Git reference `main`, reference type **Branch**.
2. **Leave Source code path empty.** `app.yaml` sits at the repository root, and the field only takes a folder inside the repository. A file such as `main/app.py` fails with *"No command to run and no Python file found"*, and a GitHub URL fails with *"Sparse checkout pattern must a valid folder path"*.
3. Click **Deploy**. Databricks deploys the latest commit on `main`.

The same deploy from the CLI, once the app's Git repository is set:

```bash
databricks apps deploy ontology-studio --json '{"git_source": {"branch": "main"}}'
```

Push your changes, then deploy again to pick them up. Databricks' **Auto deploy on push events** only works with a private repository that has the Databricks GitHub app installed; it doesn't support public repositories.

### Databricks Free Edition

The app runs on [Free Edition](https://docs.databricks.com/aws/en/getting-started/free-edition) with these points in mind:

| Limit / behaviour | What it means for Ontology Studio |
|---|---|
| Up to **3 apps** per account | Ontology Studio uses one. |
| An app **stops 24 hours** after it was started, updated or redeployed | Start it again from **Compute → Apps** (or `databricks apps start ontology-studio`); a redeploy also restarts the 24-hour clock. Saved versions and deployments are in volumes, so nothing is lost. |
| Serverless Starter Warehouse | Use it as the `sql-warehouse` resource. |
| User authorization scopes | Use `sql`, `files` and `genie` (✨ Genie pop-up) (not the deprecated `files.files`). If writes as the user still fail with *"Provided OAuth token does not have required scopes: files"*, keep **Let the app write the files** ticked on the Deploy page: the app's service principal then writes the YAML. |

### Permissions users need

| To | Grant |
|---|---|
| Run anything | `CAN USE` on the SQL warehouse |
| See table size and last change in the data dictionary | `SELECT` on the table (for `DESCRIBE DETAIL`) |
| Analyze tables | `USE CATALOG`, `USE SCHEMA` and `SELECT` on them |
| Use Business glossary and Quick Insights | `SELECT` on the model's tables |
| Chat in the Genie pop-up | access to the Genie space and its tables (with the `genie` scope on the app) |
| See lineage | `SELECT` on `system.access.table_lineage` and `system.access.column_lineage` |
| Mine joins and learned snippets from query history | `SELECT` on `system.query.history`. The SQL text is redacted unless the user is an account admin or in the `databricks_pii_access` group. |
| Write or read domain / certification tags | `APPLY TAG` on the tables (write); tags are read from `information_schema.table_tags` |
| Keep Ask traces in a table | `CREATE TABLE` on the schema of `TELEMETRY_TABLE` the first time, then `MODIFY` and `SELECT` on the table |
| See warehouse cost | `SELECT` on `system.billing.usage` and `system.billing.list_prices` |
| Deploy metric views | `CREATE TABLE` on the target schema |
| Deploy a model | `CREATE VOLUME` on the schema (or `WRITE VOLUME` on an existing volume), `MODIFY` for comments, `APPLY TAG` for tags, `CREATE TABLE` for metric views, ownership or `MANAGE` on the volume for *Let the app write the files* |
| Save and open versions as themselves | `READ VOLUME` / `WRITE VOLUME` on the `ONTOLOGY_STORE` volume (with the `files` scope on the app) |

A missing grant only switches off that signal or step. The app shows a warning and carries on.

---

## Configuration

[`app.yaml`](app.yaml) sets the start command and most of these environment variables. Add the ones marked *not set* when you need them:

| Variable | In `app.yaml` | What it does |
|---|---|---|
| `SQL_WAREHOUSE_ID` | `valueFrom: sql-warehouse` | Warehouse for every SQL statement. Required on Databricks. |
| `FM_ENDPOINT_NAME` | `databricks-meta-llama-3-3-70b-instruct` | Serving endpoint for LLM enrichment and Ask. To use whatever endpoint you picked as the resource instead, replace its `value:` line with `valueFrom: serving-endpoint`. |
| `TARGET_CATALOG` / `TARGET_SCHEMA` | `main` / `default` | Catalog and schema pre-selected in the picker. Optional. |
| `ONTOLOGY_STORE` | `/Volumes/main/ontology/store` | Volume path for the versioned model store (Open saved model, Versions, Apache Ossie and Deploy pages). Empty switches versioning off. Grant the app's service principal `READ VOLUME` / `WRITE VOLUME` on it. Locally, any folder (e.g. `./store`). |
| `DATABRICKS_CLIENT_ID` | set by the Apps runtime | The app's service principal. Shown on the Deploy page and used by *Let the app write the files* for its grants, and as the last way to read and write volume files. |
| `STREAMLIT_SERVER_MAX_UPLOAD_SIZE` | `500` | Upload limit in MB. |
| `NETWORK_DIAGRAM` | `unity` | Network diagram: `unity` (default, Unity Ontology graph-view look), `svelvet` or `d3` (the earlier diagrams, rollbacks). `?diagram=svelvet` in the URL overrides it for your own session, on every page. |
| `GENIE_SPACE_ID` | empty | Genie space for the ✨ Genie pop-up. Empty lets each user pick from the spaces they can see. Optional. |
| `TELEMETRY_TABLE` | empty (off) | `catalog.schema.table` to keep Ask traces and feedback in a Delta table. Optional. |
| `ASK_DAILY_TOKEN_BUDGET` | *not set* (`0`, no cap) | Default daily token budget per user for Ask; editable in the Monitor page. Optional. |
| `FM_PRICE_PER_M_INPUT` / `FM_PRICE_PER_M_OUTPUT` | *not set* (`0.50` / `1.50`) | USD per million tokens used for cost estimates. Optional. |
| `LLM_CACHE` / `LLM_CACHE_DIR` | *not set* (on, temporary folder) | `LLM_CACHE=off` stops caching enrichment answers; `LLM_CACHE_DIR` picks the folder. `LLM_REPLAY_ONLY=1` replays recorded answers and never calls the endpoint, for tests. Optional. |
| `BO_REST_URL` / `BO_USER` / `BO_PASSWORD` / `BO_AUTH` / `BO_SDK_EXTRACT` | *not set* | Pre-fill the live SAP BO connection. Keep the password in a secret, not in `app.yaml`. Optional. |

The MCP server app has its own settings (`ONTOLOGY_MODEL`, `READ_ONLY`, `ALLOWED_AGENTS` and others) in [`mcp_server/app.yaml`](mcp_server/app.yaml).

The app knows it is on Databricks when the Apps runtime sets `DATABRICKS_APP_NAME` (or `DATABRICKS_HOST`). Without them, the Unity Catalog source, live lineage, query history, LLM enrichment and questions in Ask are switched off. Ask's other modes, Business glossary and Quick Insights still work on an uploaded SQLite file.

### Light and dark themes

[`.streamlit/config.toml`](.streamlit/config.toml) defines two themes built from one corporate colour palette and type system:

| Mode | Section | Look |
|---|---|---|
| Light | `[theme.light]` | Red on white: white page (`#ffffff`), light grey panels (`#f2f3f3`), near-black text (`#21262b`), red accent (`#ed1c24`) |
| Dark | `[theme.dark]` | White and red on black: charcoal page (`#21262b`), black panels and sidebar (`#000000`), white text, red accent (`#ed1c24`) |

Red is the single accent (buttons, selected states, focus). The palette's secondary colours (port and steel blue, azure, grain gold, forest green, mineral and aluminum grey) are used only for chart series, status colours and the network diagram's class types (fact, dimension, entity, bridge, external).

The app follows the browser's light or dark setting, and users can pick **System**, **Light** or **Dark** from the ⋮ menu at the top right. Headings use **Raleway**, body text uses **Roboto** and code uses **Roboto Mono**, in both themes. The fonts are self-hosted in [`static/fonts/`](static/fonts/) (SIL Open Font License, served with `server.enableStaticServing`), so nothing loads from a font CDN.

The app's own HTML follows the active theme too: the sidebar and page header, the Chromium-style tabs inside a page and the YAML form editor's step cards read their colours from `config.toml` ([`modules/theme.py`](modules/theme.py)), and the network diagram takes its canvas, card, text and accent colours from the theme Streamlit sends it. Streamlit doesn't rerun the script when someone switches theme, so a hidden helper ([`components/theme_watcher/`](components/theme_watcher/)) notices the switch and reruns once. To restyle the app, edit the colours in `config.toml`; nothing else needs to change.

---

## Run locally

Locally the app works on uploaded files. Unity Catalog needs the Apps runtime, which forwards the user's token. Python 3.10 or later.

```bash
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

Upload `samples/retail_star.db` and click **Analyze & build**, then open **Business glossary** and **Quick Insights** to see the model with live data. To try versioning, set `ONTOLOGY_STORE=./store` before starting: versions are then saved as files in that folder. To try the Ossie checks, choose **Ossie YAML** and upload a file from `samples/ossie/`.

If `DATABRICKS_HOST` is set in your shell, unset it first. Otherwise the app thinks it is on Databricks and asks for a forwarded user token.

## Command-line interface

The CLI runs the same engine on a SQLite file or a SQL script, so an ontology rebuild can be a CI step:

```bash
python cli.py samples/retail_star.db --name Retail -o retail.yaml --metric-views out/
python cli.py samples/shop_mysql.sql --dialect mysql --name Shop -o shop.yaml
```

| Flag | Meaning |
|---|---|
| `-o, --output FILE` | Write the ontology YAML here (default: stdout). |
| `--metric-views DIR` | Also write one metric view YAML per fact into `DIR`. |
| `--dialect NAME` | SQL dialect of a script (default `auto`). |
| `--name NAME` | Ontology name (default: the file name). |
| `--base-iri IRI`, `--prefix P` | IRI and prefix for the ontology (defaults `http://example.org/ontology/`, `ex`). |
| `--threshold N` | Accept discovered joins at or above this confidence (default `0.75`). |
| `--infer` | Also infer foreign keys from `*_id` column names. |
| `--raw-names` | Keep SQL names instead of `Customer` / `firstName` style names. |
| `--keep-junctions` | Keep junction tables as classes instead of many-to-many relationships. |
| `--no-profile` | Skip data profiling. |

Value-overlap checks run when the input can be loaded into SQLite. Validation notes and warnings go to stderr.

The rule engine has its own CLI: `python -m modules.rules <metadata file> [-r rules.yaml] [-o out/] [--report]`
(see [docs/rules/rule-engine.md](docs/rules/rule-engine.md)).

Two more: `python -m modules.sapbo` for the [SAP BusinessObjects pipeline](#sap-businessobjects-migration-workspace), and `python -m modules.unity` for [ontology-as-code, RDF and page sync](docs/unity/README.md).

## Tests

```bash
python -m pip install -r requirements.txt pytest "mcp>=1.12,<2"
python -m pytest tests -q
```

274 tests, no workspace needed (Databricks calls are faked). Three of them test the MCP server and need `mcp` 1.x: with 2.x they fail with `No module named 'mcp.server.fastmcp'`.

| File | Covers |
|---|---|
| `tests/test_ossie.py` | Ossie schema and semantic checks, the `0.2.0.dev0` upgrade, the studio ⇄ Ossie round trip |
| `tests/test_ossie_form.py` | The YAML form editor: renames that follow keys and relationships, untouched extensions, submit |
| `tests/test_governance.py` | Domains, certification, learned snippets, the review queue, governance through Ossie |
| `tests/test_ask.py` | Ask: Decimal-safe prompts, focus, JSON answers, self-correction |
| `tests/test_answering.py` | The SQL checker (guard, unknown names, joins, fan-out, values, scale, dry run, Unity Catalog names), join paths, the coverage check, verified examples and glossary through Ossie, Ask's repair loop, value lookups, readiness |
| `tests/test_modeling.py` | Re-scan drift and table filters, roles and default joins (paths, checker, Ossie, edits), unlinked id columns, observed joins, filter rules tested on data, model checks, the change log, one-table LLM drafts and tolerant JSON parsing |
| `tests/test_lifecycle.py` | The versioned store (save, history, diff, restore, legacy files), the SQL warehouse fallback statements, deployment plans and grants, execute with fallbacks, the source registry, the metric view spec (`fields`, `rely`, aggregate-only measures) |
| `tests/test_powerbi.py` | The data dictionary: Power BI types, column settings, relationships, DAX, M, the starter kit |
| `tests/test_profiling.py` | Personal-data rules and value withholding (SQLite, Unity Catalog, Ossie, hand edits), text date formats, samples, FK columns to tables outside the model, same-key one-to-one joins and the short-value guard, name-only descriptions, the profiling circuit breaker |
| `tests/test_explore.py` | Business glossary and Quick Insights: plain names, splits, SQL on real data, every result check, data health, flags, the two pages |
| `tests/test_navigation.py` | Every page opens, with and without a model |
| `tests/test_graph_component.py`, `tests/test_lineage.py` | The network diagram switch; the lineage explorer and field explanations |
| `tests/test_grounding_exports.py` | The evidence check, the AI answer cache, the loss report, graph exports, Describe in English |
| `tests/test_genie_link.py` | The Genie pop-up |
| `tests/test_rules.py` | The rule engine |
| `tests/test_sapbo*.py` (5 files) | The SAP BO pipeline, Analyze Metadata, universe documents, live extraction, the repository scan |
| `tests/test_unity.py` | OntoRank, Ontology Manager, agent tools, interchange formats, drift, page sync |

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `Provided OAuth token does not have required scopes: files` when saving or deploying | The app's user authorization lacks the `files` scope. Add `files` (not the deprecated `files.files`) under **User authorization**, then reload the app and consent again. Until then, keep **Let the app write the files** ticked on the Deploy page and grant the app's service principal access to `ONTOLOGY_STORE`: the service principal writes the files instead. |
| Deploy shows ✅ for the SQL steps but ❌ for the files | The volume exists but neither you nor the app could write to it. Tick **Let the app write the files** (you need to own the volume or have `MANAGE` on it), or ask the volume owner to grant the service principal `READ VOLUME, WRITE VOLUME`. The full error is shown in the result box. |
| `GRANT … TO <service principal>` fails while deploying | You can't grant on that catalog, schema or volume. Ask its owner to run the three grants shown in the plan preview, or untick the option and rely on your own `files` scope. |
| `CREATE VOLUME` fails | You lack `CREATE VOLUME` on the schema. Pick a schema you can create in, or ask for an existing volume and untick **Create the volume**. |
| A metric view fails with a YAML error | Your warehouse may predate metric view YAML 1.1. Use a current serverless or Pro warehouse. Non-aggregate metrics are skipped on purpose and named in the view's comment. |
| `ADD CONSTRAINT` fails | The constraint already exists, or the primary key columns are nullable. The other steps still run. |
| *Versioning is off* on a page | `ONTOLOGY_STORE` is empty, or the volume doesn't exist. Create it (see [Versioned store](#versioned-store-ontology_store)) and redeploy. |
| The app shows old screens after a deploy | Reload the tab with Ctrl+F5. |
| `Failed to fetch dynamically imported module: …/ArrowVegaLiteChart….js` where a chart should be | The tab was opened before a deploy that changed the Streamlit version, so it asks for a file that is gone. Reload with Ctrl+F5 (save your model first: a reload closes it). `requirements.txt` pins Streamlit so that a normal redeploy keeps the same files. |
| The app is *Stopped* on Free Edition | Free Edition stops apps 24 hours after a start or deploy. Start it again. |
| `SQL_WAREHOUSE_ID` looks like a placeholder after a redeploy | Keep `valueFrom: sql-warehouse` in `app.yaml` and add the warehouse as the `sql-warehouse` app resource. |
| Git deploy fails with *No command to run* or *Sparse checkout pattern* | Leave **Source code path** empty. |
| Locally the app asks for a forwarded user token | `DATABRICKS_HOST` is set in your shell; unset it. |
| Quick Insights says *Live data isn't connected* | The model came from a file with no data (Ossie, YAML or DDL), or its tables are in Unity Catalog and the app runs locally. Build it from Unity Catalog in Databricks Apps, or from a SQLite file. |
| Quick Insights has no numbers to pick, or one is missing | The model has no metric yet, or the metric is deprecated or its SQL names another table. Add one on **Metric views** or **Semantic layer**. |
| Agents still get the old model after a save | Saving makes a draft. Press **📣 Publish to agents** on the Versions page. |

## Samples

| File | What it shows |
|---|---|
| `samples/retail_star.db` | A retail star schema with **no declared foreign keys**, so discovery has to find every join. Its outputs are `retail_star.ontology.yaml` and `metric_views/`. |
| `samples/hr.db` + `samples/hr_dictionary.md` | An HR schema with declared foreign keys, a junction table and a view, plus a short data dictionary (grades, regions, KPIs, a rule) to try LLM enrichment with. Output: `hr.ontology.yaml`. |
| `samples/shop_mysql.sql` | MySQL DDL with a self-reference, an `ENUM`, an `ALTER TABLE` foreign key and a junction table that collapses into a many-to-many relationship. Output: `shop_mysql.ontology.yaml`. |
| `samples/ossie/tpcds_semantic_model.ossie.yaml` | The official Apache Ossie TPC-DS example (Apache-2.0): valid, with dataset- and model-scoped metrics. |
| `samples/ossie/retail_star.ossie.yaml` | The retail sample exported to Ossie `0.3.0.dev0` by the app. |
| `samples/ossie/sales_analytics_0.2.0.dev0.yaml` | A model in the former `0.2.0.dev0` shape: passes with a warning and offers the upgrade. |
| `samples/ossie/broken_example.ossie.yaml`, `semantic_errors.ossie.yaml` | Deliberately broken files: schema errors, then semantic errors (references, arity, scoping, SQL). |
| `samples/sapbo/universe_docs/` | Synthetic universe PDFs: a UDT print, an IDT Business Layer + Data Foundation pair, and a Business-Layer-only PDF holding two universes (`make_samples.py` rebuilds them). |
| `samples/sapbo/cnr_finance/` | Synthetic SAP BO extract bundle: the CNR Finance Universe, 10 Web Intelligence reports and the BO → `cnfinance` table mapping. |
| `samples/query_logs/northwind_query_log.csv` | 60 Northwind queries by five people from dashboards, notebooks, Genie spaces, a job and the SQL editor, with comments, a popular `net_revenue` and a competing naive `revenue`, for learned snippets and the review queue. |
| `samples/unity/` | A Northwind business glossary in Markdown and CSV, to try document snippets and glossary import in the Ontology Manager. |

## Project layout

```
app.py                          Streamlit UI: grouped navigation · connect · analyze · network + inspector · exports · Ask
app.yaml                        Databricks Apps start command and environment
cli.py                          The same engine from the command line
requirements.txt                Python dependencies
NOTICE                          Credits for the Apache-2.0 code adapted from auto-ontology-mcp and NVIDIA Auto Ontology
components/ontology_graph/      Editable network diagram (D3.js, bundled)
components/ontology_graph_unity/, ontology_graph_svelvet/   The default Unity-style diagram and the Svelvet one
components/lineage_graph/       Lineage diagram (React Flow, bundled)
frontend/                       Sources of the Svelvet and React Flow components
components/theme_watcher/       Hidden helper that reruns the app when the user switches light/dark
.streamlit/config.toml          Light ([theme.light]) and dark ([theme.dark]) themes, fonts
static/fonts/                   Self-hosted Raleway, Roboto and Roboto Mono (OFL)
modules/theme.py                Active theme and its colours for the app's own CSS and the diagram
modules/db_connection.py        On-behalf-of-user SQL warehouse connection
modules/uc.py                   Unity Catalog browse, extract (up to 100 objects), profile, lineage, query-history joins
modules/extractors.py           SQLite and SQL-script extractors
modules/schema_model.py         Source-neutral relational model
modules/profiling.py            Personal-data rules, text date formats, samples, the circuit breaker (from NVIDIA Auto Ontology)
modules/discovery.py            Primary key inference, relationship discovery and scoring
modules/ontology_builder.py     Relational → ontology mapping, YAML, validation, synonyms index
modules/semantics.py            Fact/dimension and measure/dimension classification, base metrics
modules/explore.py              Business glossary and Quick Insights: plain names, splits, SQL, result checks, data health
modules/explore_ui.py           The two pages and their charts
modules/ontology_edit.py        Edits: add, repoint and delete relationships, rename, roles, metrics
modules/graph_component.py      Diagram ⇄ ontology bridge
modules/metric_views.py         Databricks metric view YAML 1.1 and DDL; suggestions and checks for the builder
modules/mv_builder_ui.py        Metric views page → ➕ New metric view (guided builder)
modules/store.py                Versioned model store in a Unity Catalog Volume (history, diff, restore)
modules/deploy.py               Plan and run a deployment next to the tables
modules/lifecycle_ui.py         🕘 Versions page, publish box and the Deploy page
modules/sources.py              Source types (Databricks / Non-Databricks) and planned connectors
modules/llm_enrich.py           Optional LLM semantic layer
modules/grounding.py            Evidence check for what the LLM proposes
modules/llm_cache.py            Cache of LLM answers
modules/ask.py                  Text-to-SQL test bench (ontology vs. baseline)
modules/sqlcheck.py             SQL checker: guard, model names, joins, fan-out, value and scale probes; value lookups
modules/answering.py            Join paths, coverage check, verified examples, glossary, readiness, prompt context
modules/workbench_ui.py         Ask page modes (Check SQL, Join path, Look up values, Verified examples), glossary, readiness
modules/modeling.py             Re-scan drift, new tables, worklist, relationship review, filter rules, model checks, change log
modules/modeling_ui.py          Re-scan box, Modeling worklist, search and Term card, change log
modules/ossie/                  Apache Ossie validator, converter and bundled official schemas
modules/ossie_ui.py             Validation report views
modules/rules/                  ⚙️ Rule Engine: metadata adapters, YAML rule language and runner, adaptation, default.rules.yaml, CLI
modules/rule_engine_ui.py       ⚙️ Rule Engine page
modules/governance.py           Domains and subdomains, certification, pages, Unity Catalog tags, domain scoping
modules/snippets.py             Learned snippets from query history / logs, authority score, experts
modules/review.py               Review queue, promotion of snippets, page drafts
modules/telemetry.py            Ask traces, feedback, token cost, budgets, warehouse spend
modules/governance_ui.py        Domains, Knowledge, Review queue, Ask and Monitor pages
modules/powerbi.py              Power BI view: types, column settings, grain, relationships, SQL→DAX, M, starter kit
modules/dictionary_ui.py        📘 Data dictionary page
modules/ossie_form.py           YAML form editor
modules/plain_schema.py         Describe in English: sentences → Ossie
modules/loss_report.py          What each export format keeps
modules/graph_export.py         Mermaid, GraphML and Neo4j files
modules/export_ui.py            Export and Describe in English pages
modules/lineage.py              Lineage explorer data (Unity Catalog or saved with the model)
modules/lineage_ui.py           🧬 Lineage page
modules/field_logic.py          Plain-language notes on how a derived column is calculated
modules/genie_link.py           ✨ Genie pop-up
modules/guide_ui.py             ❓ Help & FAQ in English and French
modules/unity/                  OntoRank, documents, stewardship, benchmarks, interchange, Databricks page sync, CLI
modules/unity_ui.py             🧭 Ontology Manager page
modules/sapbo/                  SAP BO bundles, universe documents, live extraction, pipeline, CLI
modules/sapbo_ui.py             SAP BusinessObjects workspace
modules/sapbo_analyze_ui.py     🔎 Analyze Metadata tab
mcp_server/                     MCP server app that serves the published model to agents
scripts/build_mcp_app.py        Builds the MCP server app folder for deployment
tools/sapbo-sl-extractor/       Java extractor for the Data Foundation and object SQL of a universe
tests/                          Test suite, file by file under Tests above
samples/                        Sample databases, scripts, docs and their generated outputs
docs/images/                    Screenshots and the network diagram used in this README
docs/setup/, docs/rebuild/      Databricks setup guide; AI rebuild prompt
docs/sapbo/, docs/rules/, docs/unity/   Guides to the SAP BO workspace, the rule engine and the Unity Ontology features
```

## Change history

| PR | Merged | Change |
|---|---|---|
| [#1](https://github.com/DevDataAnalyst/OntologyStudio/pull/1) | 2026-11-12 | Govern and learn: domains, certified metrics, pages, learned snippets, review queue, Monitor tab |
| [#2](https://github.com/DevDataAnalyst/OntologyStudio/pull/2) | 2026-11-12 | Ask: Decimal-safe ontology prompt; plan, check and self-correct the SQL |
| [#3](https://github.com/DevDataAnalyst/OntologyStudio/pull/3) | 2026-11-20 | Data dictionary for Power BI developers |
| [#4](https://github.com/DevDataAnalyst/OntologyStudio/pull/4) | 2026-11-13 | Step-by-step YAML form editor tab and Chromium-style tabs |
| [#5](https://github.com/DevDataAnalyst/OntologyStudio/pull/5) | 2026-11-18 | Light (Anthropic-inspired) and dark (Spotify-inspired) themes with a theme watcher |
| [#6](https://github.com/DevDataAnalyst/OntologyStudio/pull/6) | 2026-11-18 | Arial for every font in the UI |
| [#7](https://github.com/DevDataAnalyst/OntologyStudio/pull/7) | 2026-11-19 | Lifecycle sections ① Update, ② Create, ③ Deploy; source-type picker; versioned Volume store; 🕘 Versions tab |
| [#8](https://github.com/DevDataAnalyst/OntologyStudio/pull/8) | 2026-11-19 | Volume files through the SQL warehouse (PUT/GET/LIST) when the user token lacks the `files` scope |
| [#9](https://github.com/DevDataAnalyst/OntologyStudio/pull/9) | 2026-11-19 | Deploy: *Let the app write the files* grants the app's service principal access to the target volume |
| [#10](https://github.com/DevDataAnalyst/OntologyStudio/pull/10) | 2026-11-19 | Metric views follow the current Databricks YAML 1.1 reference (`fields`, `rely`, aggregate-only measures, synonyms, display names) |
| [#11](https://github.com/DevDataAnalyst/OntologyStudio/pull/11) | 2026-11-19 | README: full rewrite with lifecycle, deploy, Free Edition and troubleshooting |
| [#12](https://github.com/DevDataAnalyst/OntologyStudio/pull/12) | 2026-11-19 | Metric views: guided ➕ New metric view builder |
| [#13](https://github.com/DevDataAnalyst/OntologyStudio/pull/13) | 2026-11-20 | Ask: SQL checker, coverage check, join paths, verified examples, glossary, readiness |
| [#14](https://github.com/DevDataAnalyst/OntologyStudio/pull/14) | 2026-11-20 | Modeling assistant: re-scan, worklist, roles and default joins, model checks, change log |
| [#16](https://github.com/DevDataAnalyst/OntologyStudio/pull/16) | 2026-11-20 | Emojis on the section labels |
| [#17](https://github.com/DevDataAnalyst/OntologyStudio/pull/17) | 2026-11-20 | Section numbers removed, larger labels |
| [#18](https://github.com/DevDataAnalyst/OntologyStudio/pull/18) | 2026-11-20 | Help & FAQ in English and French |
| [#19](https://github.com/DevDataAnalyst/OntologyStudio/pull/19) | 2026-11-22 | NVIDIA Auto Ontology's profiling rules |
| [#20](https://github.com/DevDataAnalyst/OntologyStudio/pull/20) | 2026-11-22 | Light and dark themes in the corporate palette, Raleway and Roboto |
| [#21](https://github.com/DevDataAnalyst/OntologyStudio/pull/21) | 2026-11-22 | Six-step lean layout (no longer in `main`) |
| [#22](https://github.com/DevDataAnalyst/OntologyStudio/pull/22) | 2026-11-23 | Governance visualization on top of #21 (no longer in `main`) |
| [#23](https://github.com/DevDataAnalyst/OntologyStudio/pull/23) | 2026-11-27 | SAP BusinessObjects migration workspace |
| [#24](https://github.com/DevDataAnalyst/OntologyStudio/pull/24) | 2026-11-27 | SAP BO fixes from the live check on `cnfinance` |
| [#25](https://github.com/DevDataAnalyst/OntologyStudio/pull/25) | 2026-11-29 | Svelvet network diagram |
| [#26](https://github.com/DevDataAnalyst/OntologyStudio/pull/26) | 2026-11-29 | Lineage page: table and column lineage |
| [#27](https://github.com/DevDataAnalyst/OntologyStudio/pull/27) | 2026-11-29 | Lineage: how a gold field is calculated |
| [#28](https://github.com/DevDataAnalyst/OntologyStudio/pull/28) | 2026-12-11 | SAP BO universe PDFs (UDT and IDT) to Ossie |
| [#29](https://github.com/DevDataAnalyst/OntologyStudio/pull/29) | 2026-12-11 | Lineage catalog fallback; zip upload for universe documents |
| [#30](https://github.com/DevDataAnalyst/OntologyStudio/pull/30) | 2026-12-11 | Universe document zips with a mapping CSV |
| [#31](https://github.com/DevDataAnalyst/OntologyStudio/pull/31) | 2026-12-14 | SAP BO: Analyze Metadata |
| [#32](https://github.com/DevDataAnalyst/OntologyStudio/pull/32) | 2026-12-14 | Databricks setup guide and AI rebuild prompt |
| [#33](https://github.com/DevDataAnalyst/OntologyStudio/pull/33) | 2026-12-15 | Rule Engine |
| [#34](https://github.com/DevDataAnalyst/OntologyStudio/pull/34) | 2026-12-17 | Ontology Manager, OntoRank, MCP server, RDF / OWL / OKF |
| [#35](https://github.com/DevDataAnalyst/OntologyStudio/pull/35) | 2026-12-17 | Unity-style network diagram, now the default |
| [#36](https://github.com/DevDataAnalyst/OntologyStudio/pull/36) | 2026-12-18 | Genie shortcut in the sidebar |
| [#37](https://github.com/DevDataAnalyst/OntologyStudio/pull/37) | 2026-12-18 | Genie opens in a pop-up |
| [#38](https://github.com/DevDataAnalyst/OntologyStudio/pull/38) | 2026-12-18 | Genie pop-up: the `genie` scope, and recovery when spaces can't be listed |
| [#39](https://github.com/DevDataAnalyst/OntologyStudio/pull/39) | 2026-12-21 | Evidence-checked enrichment, export loss report, graph files, Describe in English |
| [#42](https://github.com/DevDataAnalyst/OntologyStudio/pull/42) | 2026-12-24 | Live extraction from a BO server |
| [#43](https://github.com/DevDataAnalyst/OntologyStudio/pull/43) | 2026-12-24 | Agents read only the published version; metrics use real column names |
| [#44](https://github.com/DevDataAnalyst/OntologyStudio/pull/44) | 2026-12-25 | Grouped sidebar navigation instead of the section switch and 18 tabs; compact page header |
| [#45](https://github.com/DevDataAnalyst/OntologyStudio/pull/45) |  | Business glossary and Quick Insights pages; README update |

## Security and governance notes

- **No credentials in the code or config.** The app uses the identity the Apps runtime injects, plus the user's forwarded token. The warehouse ID comes from an app resource.
- **Parameterized SQL.** Values go through named parameters. Catalog, schema and table names are checked against `[A-Za-z0-9_-]` and back-quoted.
- **Read-only Ask.** Generated SQL runs only if it is a single `SELECT` or `WITH` statement.
- **Quick Insights and Business glossary** build their own `SELECT` queries from the model; no LLM is involved. They read values live with your permissions and do not add query results to the model.
- **Flags carry names.** A flag keeps the note, who sent it and when, and is saved and exported with the model.
- **Agents see only what was published**, filtered to the tables the caller can read. They can draft pages and send feedback, never change the model directly.
- **Personal data stays out of the model.** Columns named like personal data (emails, phones, names and addresses of people, …) are never sampled; the model keeps their counts and a `pii` tag, not their values, so the LLM, exports and saved versions never see them.
- **What the LLM sees.** Enrichment sends class, column and relationship names, comments, sample values and enumerations, plus the documents you upload, to the serving endpoint in your workspace. Turn off profiling for tables whose values should not be in a prompt.
- **Provenance.** Classes, columns, relationships, code meanings, rules and metrics carry a `provenance` tag: `schema`, `profile`, `inferred`, `discovered`, `heuristic`, `manual`, `docs/<file>`, `llm`, `learned` (promoted from a snippet) or `review` (drafted from the review queue).
- **Learned snippets keep names.** Snippets store who ran each query (`executed_by`) and where. They are saved with the ontology, so treat saved versions and Ossie exports like query history.
- **Uploaded Ossie files are data.** They are read with a safe YAML loader, their SQL is only parsed (never run), and their text is escaped before the diagram shows it.
- **Deploys run as you.** Every deploy statement runs with your token, so it can only do what your grants allow. The only grants it makes are the three on the target catalog, schema and volume for the app's own service principal, and only when **Let the app write the files** is ticked; the preview lists them before anything runs.
- **What the service principal can touch.** It writes model files only to `ONTOLOGY_STORE` and to volumes it was granted, and every write is recorded (who saved it, `written_as`) in `history.jsonl` or `deployments.json`.
- **No CDN.** D3.js ships with the app, so the diagram loads nothing from the internet.

## Roadmap

Ideas the current design leaves room for, none of them built yet:

- live connectors for Snowflake, PostgreSQL and Informatica CDGC,
- running the golden questions automatically on every ontology change (today you run them under **📏 Drift** in the Ontology Manager),
- a clarifying question when the coverage check finds a gap (today Ask names the gap and answers the rest),
- converters from Ossie to dbt and LookML.

## License

[MIT](LICENSE). [D3.js](https://d3js.org/), bundled in `components/ontology_graph/`, is ISC licensed; see [`D3_LICENSE`](components/ontology_graph/D3_LICENSE). The Apache Ossie schemas in [`modules/ossie/schemas/`](modules/ossie/schemas/) and `samples/ossie/tpcds_semantic_model.ossie.yaml` are Apache-2.0; see the `LICENSE` and `NOTICE` in that folder. The SQL checker, coverage check, join paths and modeling rules adapt Apache-2.0 code from auto-ontology-mcp and NVIDIA Auto Ontology; see [NOTICE](NOTICE).
