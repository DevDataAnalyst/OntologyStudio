# SAP BO metadata extractor (standalone)

One folder in, one JSON out. Put your SAP BusinessObjects zip(s) and, optionally, universe PDFs in a folder and run
one command. You get `bo_metadata.json` with every universe, connection, table, column, join, context, business
object, prompt, list of values, hierarchy, security rule, report query, SQL statement, report variable and
repository object found, plus lineage, a completeness matrix and findings. Each business meaning appears once.

It runs offline. It needs no BO server, no Databricks and no Ontology Studio.

## Run it

Windows, with the exe (no Python needed):

```
copy bo-extract.exe D:\BO\finance
cd D:\BO\finance
bo-extract
```

Or double-click `bo-extract.exe` inside the folder. With Python 3.9+ instead:

```
pip install pypdf                 # only needed for universe PDFs
python bo_extract.py              # reads the current folder
python bo_extract.py D:\BO\finance -o finance_metadata.json
python bo_extract.py D:\BO\finance --mapping table_mapping.csv
```

Build the exe once with `build_exe.bat` (Windows) or `build_exe.sh` (macOS/Linux). PyInstaller can't
cross-compile, so build the Windows exe on Windows.

## What it reads

| Input | Read | Notes |
|---|---|---|
| Extract bundle zip (`manifest.json`, `universe.json`, `mapping.json`, `reports/*.json`) | fully | from Ontology Studio's live extraction or `tools/sapbo-sl-extractor`; several bundles in one zip are fine |
| Repository scan zip (`staging/bo_*.csv`, `completeness.csv`, `bundles/*.zip`) | fully | Ontology Studio "Complete repository scan" |
| `universe.json` (Semantic Layer SDK), Starschema folders JSON, `crystal.json` | fully | Starschema holds names only, no SQL |
| Audit usage CSV, security rights CSV, mapping CSV (`bo_table,uc_table`) | fully | |
| Universe PDFs / TXT / HTML: UDT print, IDT Business Layer + Data Foundation | fully | pairs BL + DF by universe name; one PDF may hold several universes |
| Unzipped bundle files lying loose in the folder | fully | |
| `.unx`, `.unv`, `.lcmbiar`, `.biar`, `.wid`, `.rep`, `.rpt`, `.blx`, `.dfx`, `.cnx`, `.cns` | inventory only | SAP binary formats. Listed with size and SHA-256, and readable parts inside archives are read. The completeness matrix says how to get the content |

Zips inside zips are opened up to 4 levels deep.

## No duplicate meanings

* One universe seen in several inputs (say a bundle and its IDT PDFs) is merged. Every element lists its `sources`.
* When two sources give different values for the same thing, the first is kept, the other goes under
  `alternatives`, and a `source_disagreement` finding is raised.
* Business objects with the same definition (type + normalized SELECT/WHERE + projection) share one `concept`,
  across folders and universes. Their other names become `synonyms`.
* Same name, different logic: both are kept, each gets `conflicts_with`, and a `conflict` finding names them.
  Name-only objects (no SQL in any input) are never merged on name; they get `possibly_same_as`.
* Rules live once in `rules` (deduplicated by type and normalized logic) and are referenced by id from objects,
  joins, contexts, prompts and reports.
* Report variables with the same formula are one `calculation` with `used_in` listing every report.

## Output: `bo_metadata.json` (schema `bo-metadata/1.0`)

| Key | Holds |
|---|---|
| `tool`, `inputs` | version, time, folder; every file looked at with kind and status; native SAP files; warnings |
| `summary` | counts per section and findings by severity |
| `completeness` | per universe and layer: captured / partial / missing / not provided / inventoried only, with how to complete |
| `universes` | name, cuid, type, connection, layers present, counts, extraction method per source |
| `connections` | name, dialect, qualifier, universes |
| `tables`, `columns` | kind (table / alias / derived), alias_of, derived SQL, columns with types and keys, target table from the mapping, `inferred` when only seen in object SQL |
| `joins` | expression, kind (equi / theta / complex), column pairs, cardinality + label, outer, shortcut, contexts, rules |
| `contexts` | joins in each context, its rule |
| `concepts` | one per business meaning: definition, aggregation, description, synonyms, objects, tables, columns, rules, conflicts |
| `business_objects` | every dimension, attribute, measure and filter as defined in BO, pointing at its concept |
| `prompts`, `lists_of_values`, `hierarchies` | prompt settings and where they are used; LOVs and their objects; drill levels |
| `rules` | predefined filters, object restrictions, row security, aggregate awareness, contexts, prompts, theta/outer/shortcut joins, derived tables, report filters, conditional report calculations |
| `reports` | Webi documents: data providers (objects, conditions, rules, prompts, generated SQL with tables and columns), variables, blocks, usage |
| `calculations` | report variables: formula, functions, resolved references, used_in |
| `crystal_reports`, `repository` | Crystal internals; CMS folders, universes, connections, documents, users, groups, schedules, rights, usage |
| `lineage` | edges: report → query → object → column → table → connection, object → concept, filters, drills, joins |
| `findings` | conflicts, disagreements, missing layers, joins without cardinality, isolated tables, loops, chasm trap candidates, unknown objects, missing SQL or descriptions, unused objects |
| `glossary_index` | every term (names and synonyms) → its concept or calculation |

IDs are stable text keys such as `table:cnr_finance/FREIGHT_REVENUE` or `concept:measure/freight_revenue`, so
two runs over the same inputs give the same IDs.

## Limits

* Built and tested on synthetic samples (CNR Finance bundle, UDT/IDT PDFs, a fake repository scan). No real
  BusinessObjects export has been run through it yet. Real UDT/IDT PDF layouts may need the label tables in
  `bo_pdf.py` (`KINDS`, `SECTIONS`, `PROPS`) tuned.
* SQL is read with patterns, not a full parser: table and column references, `@Select`, `@Where`, `@Prompt`,
  `@Aggregate_Aware`, `@Variable`, aggregations and join shapes. Unusual SQL may be partly read.
* SAP binary files (`.unx`, `.unv`, `.wid`, `.lcmbiar`...) can't be decoded offline. Use the SDK extractor or the
  universe PDFs for their content.

`bo_pdf.py` is vendored from `modules/sapbo/pdf_import.py`; the only change is a standard-library SQL check in
place of sqlglot. Tests: `python -m pytest tests/test_bo_metadata_extractor.py`.
To rebuild the tool elsewhere with Claude, use [REBUILD_WITH_CLAUDE.md](REBUILD_WITH_CLAUDE.md).
