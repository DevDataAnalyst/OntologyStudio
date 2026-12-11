# SAP BO universe documents (UDT / IDT PDFs) → Apache Ossie

Use this when you have the universe *documentation* (PDF, TXT or HTML) instead of an [extract bundle](extract-bundle.md).
In the app: **① Create New Model → 0 · Non-Databricks → SAP BusinessObjects → Universe documents (PDF: UDT / IDT)**,
then drop every file at once. CLI: `python -m modules.sapbo docs <files>... -o runs/docs [--mapping map.csv]`.

## What to ask the BO team for

| Universe built in | Documents per universe | How to produce them |
|---|---|---|
| **Universe Designer (UDT, `.unv`)** | **1**: classes/objects *and* tables/joins/contexts in one print | Designer → *File > Print* (to a PDF printer). In *Tools > Options > Print/PDF* tick *General information*, *Component lists* and *Component descriptions* for **Objects, Conditions, Hierarchies, Tables, Joins and Contexts**. |
| **Information Design Tool (IDT, `.unx`)** | **2**: the **Business Layer** (`.blx`) and the **Data Foundation** (`.dfx`) | In the Local Projects view right-click the `.blx` → *Save As* → PDF (or TXT), keep the object definitions (SQL) selected. Repeat for the `.dfx` with tables, columns, joins and contexts selected. |

A *Business Layer only* PDF (the common mistake) has the objects but none of the physical layer.

## How the import decides

1. **Text**: PDFs are read with `pypdf`. A scanned PDF with no text layer is reported, not guessed at.
2. **Split**: a document whose universe / business layer / data foundation name changes part-way holds several
   universes and is split there (a single PDF with two business layers becomes two universes).
3. **Layers**: a part has the *Business Layer* when it has objects (dimensions, details/attributes, measures,
   conditions/filters) and the *Data Foundation* when it has joins, tables with columns, or contexts.
4. **Tool**: Designer markers (`.unv`, *Universe Designer*, *Class*, *Qualification*, *Detail*, *Condition*,
   *Component descriptions*) vs IDT markers (`.unx`/`.blx`/`.dfx`, *Information Design Tool*, *Business Layer*,
   *Data Foundation*, *Folder*, *Attribute*, *Projection function*). With no markers: both layers in one document
   means UDT, one layer means IDT.
5. **Pairing (IDT)**: a Data Foundation joins the Business Layer that names it (`Data Foundation: x.dfx`), else the
   one with the same name (ignoring *Business Layer*, *Data Foundation*, `_BL`, `_DF`, extensions). If exactly one
   Business Layer and one Data Foundation are left unpaired, they are paired and flagged *check this*. In the app,
   edit the **universe** column under *Documents and grouping* to regroup by hand (CLI: rename the files).
6. **Merge**: one extract bundle per universe (`manifest`, `universe`, `mapping`, no reports), which the normal
   pipeline turns into Ossie, metric views and the gap report.

Parsing is label-driven, because layouts differ by BO version and print options: `Label: value` lines (*Name, Type,
Qualification, Data type, Select / SQL definition, Where, Projection / Aggregation function, Expression,
Cardinality, Columns, Joins, Alias of, …*), `Kind: Name` headings (*Class, Folder, Object, Dimension, Detail,
Attribute, Measure, Condition, Filter, Table, Alias, Derived table, Join, Context, Prompt, Hierarchy*), section
headings (*Tables, Joins, Contexts, Classes, Objects, …*) and bare join expressions in a *Joins* section. SQL wrapped
over several lines is re-joined; a break inside a word is closed up only when that makes the SQL parse.

## Warnings you can get

| Code | Meaning | What to do |
|---|---|---|
| `missing_data_foundation` ⛔ | IDT Business Layer without its Data Foundation: no table definitions, column types, joins, cardinalities or contexts. Datasets are inferred from object SQL and the model has **no relationships**. | Ask for the `.dfx` PDF and add it. |
| `missing_business_layer` ⛔ | IDT Data Foundation without its Business Layer: every column becomes a plain field, **no metrics**. | Ask for the `.blx` PDF. |
| `udt_no_tables` ⛔ | Designer print without the Tables/Joins/Contexts descriptions. | Reprint with those components ticked. |
| `inferred_tables` ⚠️ | Tables/columns taken from object SQL; types and keys unknown. | Comes with a missing Data Foundation. |
| `objects_on_unknown_tables` ⚠️ | Objects read tables the Data Foundation doesn't list. | Check the two PDFs belong to the same universe. |
| `joins_without_cardinality` ⚠️ | Joins become relationships only where a primary key gives the direction. | Set cardinalities in the universe and re-export. |
| `objects_without_sql` ⚠️ | Objects printed without their Select/Where. | Re-export with object definitions. |
| `context_joins_unresolved` ⚠️ | A context lists a join that isn't in the Data Foundation. | Check the export. |
| `sources_are_bo_tables` ℹ️ | No Unity Catalog mapping: Ossie `source` is the placeholder `sap_bo.<owner>.<table>`. | Upload a CSV `bo_table,uc_table`. |
| `projection_assumed`, `unknown_dialect`, `no_contexts` ℹ️ | Defaults applied (Sum projection, generic SQL). | Review. |

The same status lands in the gap report (first section), in the Ossie model's `SAP_BO` extension as
`extraction_completeness`, and, when a layer is missing, in the model's `ai_context` so agents don't join datasets
the universe never related.

## Limits

* Universe documents carry no Web Intelligence reports, so report coverage, report calculations and reconciliation
  are empty; add an extract bundle for those.
* Security profiles, LOVs and aggregate navigation are only captured if the document prints them.
* Real BO layouts vary; if a document isn't recognised, the import report shows what was found per file. Synthetic
  examples of each shape are in [`samples/sapbo/universe_docs`](../../samples/sapbo/universe_docs).
