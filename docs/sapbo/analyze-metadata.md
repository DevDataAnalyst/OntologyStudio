# 🔎 Analyze Metadata

As soon as an SAP BO upload is loaded (an [extract bundle](extract-bundle.md) `.zip`, or
[universe documents](universe-documents.md)), the SAP BO workspace opens on **🔎 Analyze Metadata**: everything the
upload holds, read and checked before anything is converted. Run the pipeline afterwards for the conversion tabs.

A `.zip` given to *Upload a bundle (.zip)* that holds universe PDFs instead of `universe.json` is detected and read
as universe documents (with its mapping CSV, if any). An upload with several universes gets a **Universe** picker.

| View | What it shows |
|---|---|
| **Overview** | Highlights, a **metadata health** score (descriptions, SQL that parses, tables mapped to Unity Catalog, joins with cardinality, joins in contexts, objects used by reports, report SQL that parses, layers supplied), universe and connection properties, how and when it was extracted, inventory counts, objects per class by type |
| **Data Foundation** | Tables, aliases and derived tables (columns, joins, objects and reports that read them, Unity Catalog table, primary key), every column and the objects built on it, joins (tables, expression, cardinality, outer, shortcut, contexts), contexts |
| **Business Layer** | Objects (filter by type, class, text), class tree, measures, predefined filters, LOVs, prompts (parameters and inline `@Prompt`), hierarchies, security profiles, `@functions` and how they resolve |
| **Reports** | Web Intelligence documents (folder, refreshes and users in 90 days), data providers, query filters and prompts, blocks, an object × report usage matrix, generated SQL |
| **Calculations** | Universe measures (SQL aggregate, own filter, projection), report variables (formula, references, whether they convert to a governed metric), derived table SQL |
| **Lineage** | Column-level diagram Unity Catalog → Data Foundation → Business Layer class → report, centred on a report, class or table (reuses the 🧬 Lineage component; ⓘ explains an object or variable), plus the lineage as a table |
| **Findings** | Design checks: missing layers, missing descriptions, hidden or inactive objects, same name in several classes, identical definitions, measures with no aggregation, objects on tables the Data Foundation doesn't list, unjoined or unused tables, unmapped tables, joins without cardinality or outside every context, complex joins, join-graph loops, chasm and fan trap candidates (aggregate-aware alternatives excluded), objects no report uses, custom SQL, reports not refreshed in 90 days, Webi formulas that need a person |

Downloads: every section as CSV (one file each, in a `.zip`), the whole analysis as JSON, and a Markdown summary.

Code: `modules/sapbo/analyze.py` (no Streamlit; reuses `parse.to_sir`, `bo_sql`, `webi_formula`) and
`modules/sapbo_analyze_ui.py`.

![Overview](../images/analyze-metadata-overview.png)
![Lineage](../images/analyze-metadata-lineage.png)
