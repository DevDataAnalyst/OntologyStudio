#!/usr/bin/env python3
"""Writes REBUILD_WITH_CLAUDE.md: the spec plus the full source of every file, so Claude on another system can
recreate the tool byte for byte and check it. Run after any change: python build_rebuild_md.py"""
import hashlib
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
FILES = ["requirements.txt", "bo_extract.py", "bo_pdf.py", "make_sample.py", "test_sample.py", "build_exe.bat",
         "build_exe.sh", "README.md"]
LANG = {".py": "python", ".bat": "bat", ".sh": "sh", ".md": "markdown", ".txt": "text"}

INTRO = r'''# Rebuild the SAP BusinessObjects metadata extractor with Claude

This one file holds everything needed to recreate **bo-extract**, a standalone, offline tool that reads a folder
holding SAP BusinessObjects zips (and, optionally, universe PDFs) and writes one JSON file with all the metadata:
universes, connections, tables, columns, joins, contexts, business objects, prompts, lists of values,
hierarchies, row security, rules, Web Intelligence reports (queries, SQL, variables, blocks), repository
inventory, lineage, a completeness matrix and findings, with no duplicate meanings.

You don't need the original repository or project. Sections 1 to 4 are the specification; section 5 has the
complete source of every file; section 6 is how to check the result.

## 0. How to use this file

Open Claude (Claude Code, or a Claude chat with a code tool) on the new system, attach this file and paste:

```text
Recreate the tool described in the attached REBUILD_WITH_CLAUDE.md.
1. Create a folder bo-metadata-extractor and write every file from section 5 into it exactly as given
   (same names, same content; don't shorten or "improve" anything).
2. Check each file's SHA-256 against the table in section 5.
3. Install the requirements (pip install pypdf pytest) and run the checks in section 6. All must pass.
4. If I'm on Windows, build the exe with build_exe.bat and run it on the sample folder.
Then tell me what you created and the test results.
```

If a file can't be written verbatim (for example the chat cuts long output), ask Claude to write it in parts
and to compare the SHA-256 at the end. To change behaviour later, change the spec below and the code together.

## 1. What the tool must do

* **One command, one folder, one JSON.** `bo-extract` (Windows exe) or `python bo_extract.py [folder]` reads the
  current folder (or the one given), every file in it and below it, and every zip (zips inside zips up to 4
  levels). It writes `bo_metadata.json` into that folder (`-o` changes it) and prints a summary, including
  which layers are missing. Double-clicking the exe reads the exe's own folder and waits for Enter at the end.
* **Standalone.** Python standard library only, plus `pypdf` for PDFs. No BO server, no network, no database.
  Python 3.9+. A one-file exe is built with PyInstaller.
* **Read everything it can understand** (section 2) and **inventory what it can't** (SAP binary files),
  saying how to get their content.
* **Complete or say what is missing.** Never present a partial extract as complete: a completeness matrix lists
  every layer per universe (Data Foundation, Business Layer, object SQL, join cardinalities, connection),
  reports, repository, security, usage and native files, with status `captured`, `partial`, `missing`,
  `not provided` or `inventoried only` and how to complete it.
* **No duplicate meanings** (section 3.2): merge the same thing seen in several inputs, keep each business
  meaning once, keep alternative values and raise findings when sources disagree, and never merge two things
  that share a name but differ in logic (report a conflict instead).
* **Rules everywhere are captured once**: predefined filters, object WHERE restrictions, row-level security,
  `@Aggregate_Aware`, contexts (query paths), prompts, theta / outer / shortcut joins, derived tables, report
  query filters and conditional Web Intelligence formulas.
* **Lineage**: report → data provider → business object → column → table → connection, object → concept,
  filters, prompts, drill paths, joins, alias and derived-table dependencies, report variables → references.
* **Stable IDs**: text keys such as `table:<universe>/<TABLE>`, `object:<universe>/<folder>/<name>`,
  `concept:<kind>/<name>`, `rule:<type>/<name>`, `calc:<name>`, `report:<cuid>`, so the same inputs give the
  same IDs.

## 2. Inputs

| Input | How it is recognised | What is read |
|---|---|---|
| **Extract bundle** (zip or loose files) | a `universe.json` with `dataFoundation`/`businessLayer`; `manifest.json`, `mapping.json`, `reports/*.json` next to it | everything (format below). Several bundles in one zip: one per folder holding a `universe.json` |
| **Repository scan zip** | `staging/bo_*.csv` | each CSV becomes `repository.<name>` (folders, universes, connections, documents, users, groups, schedules, instances, usage, security, crystal_*); `staging/bo_edges.csv` becomes lineage; `completeness.csv` is copied into the matrix; `bundles/*.zip` are read as bundles |
| `inventory.json` alone | keys `raw` + `supplements` | supplements (usage, security, crystal, SDK universes), deep bundles, raw CMS rows |
| SDK `universe.json` | `dataFoundation`/`businessLayer` keys, no manifest | as a bundle without reports |
| Starschema folders JSON | `{"folders": {"folders": [{name, path, attributes, measures, filters}]}}` | names only (no SQL), flagged |
| `crystal.json` | `reports[]` with `tables`/`formulas` | Crystal tables, links, formulas, parameters, commands, record selection |
| CSV | header with `bo_table` (or "mapping" in the name) / `principal_name` / `event_type` | table mapping / security rights / Audit usage |
| Report JSON alone | has `dataProviders` | attached to the universe named in `dataSourceId` |
| Universe documents `.pdf` `.txt` `.htm(l)` | extension (not README) | UDT print (one doc per universe, objects + tables + joins) and IDT Business Layer / Data Foundation docs, paired by universe name; one doc may hold several universes |
| **Native SAP files** `.unx .unv .lcmbiar .biar .wid .rep .rpt .blx .dfx .dfs .cnx .cns .lcmjar` | extension | size, SHA-256, zip entry list when the file is a zip container; readable entries inside (zip/json/csv/pdf) are read; status `inventoried only` |

Skipped: the output file, `bo_metadata*`, `.py .pyc .exe .bat .spec .md`, hidden files, `~$` files,
`__MACOSX`.

### 2.1 Extract bundle format

```text
manifest.json   {bundle_version, source_system{type,version}, extracted_at, extractor, universe, reports[],
                 extraction_methods{...}, counts{...}, document_import{tool, layers_found, layers_missing, warnings[]}}
universe.json   {id, cuid, name, type (unx|unv), description,
                 connection{name, dialect, qualifier},
                 dataFoundation{tables[{id, name, type (table|alias|derived), aliasOf, qualifier, sql,
                                        columns[{name, dataType}], primary_key[]}],
                                joins[{id, expression, cardinality (N-1|1-N|1-1|N-N|null), outer, shortcut}],
                                contexts[{id, name, description, joins[join ids]}]},
                 businessLayer{items[{id, type (Dimension|Attribute|Measure|Filter), path ("Universe\\Folder"),
                                      name, description, state, hidden, select, where, projection, dataType,
                                      format{numberFormat}, lov{name,...}, parent}],
                               parameters[{id, name, dataType, multi, optional, default[], boundObject}],
                               hierarchies[{id, name, levels[item ids]}],
                               securityProfiles[{id, type, name, table, where, groups[]}]}}
mapping.json    {tables[{bo_table, uc_table, uc_columns{col: type}, uc_primary_key[]}]}
reports/R.json  {id, cuid, name, folder, usage{refreshes_90d, users_90d}, constructs_intended[],
                 dataProviders[{id, name, dataSourceId, dataSourceType,
                                querySpecification{resultObjects[item ids],
                                                   filters{operator, conditions[{predefinedFilter} |
                                                                               {object, operator, values|prompt}]}},
                                customSql, promptValues{}, queryPlan{statements[SQL]}}],
                 variables[{id, name, qualification, formula}],
                 reports[{id, name, blocks[{id, type, axes[], measures[]}]}]}
```

### 2.2 Universe documents

Label-driven parsing (`bo_pdf.py`): `Label: value` lines (Name, Type, Qualification, Select, Where, Data type,
Projection function, Expression, Cardinality, Columns...), `Kind: Name` record headings (Class, Folder, Object,
Dimension, Measure, Detail, Filter/Condition, Table, Join, Context...), section headings (Tables, Joins,
Contexts, Objects...) and bare join expressions under Joins. It detects UDT vs IDT and the layer(s) in each
document, splits documents holding several universes, pairs IDT Business Layer and Data Foundation documents
of the same universe, infers tables from object SQL when there's no Data Foundation (marked `inferred`) and
raises `missing_data_foundation` / `missing_business_layer` warnings. IDs it makes up (`O_<NAME>`, `T_<NAME>`,
a hashed cuid) are only used inside the same document and never to match other inputs. A document's "no"
flags (e.g. prompt `optional: false`) are treated as "not stated".

## 3. Output `bo_metadata.json` (schema `bo-metadata/1.0`)

### 3.1 Sections

`schema, tool, inputs{files[], native_sap_files[], warnings}, summary, completeness[], universes[],
connections[], tables[], columns[], joins[], contexts[], concepts[], business_objects[], prompts[],
lists_of_values[], hierarchies[], rules[], reports[], calculations[], crystal_reports, repository, lineage[],
findings[], glossary_index[]`.

* `universes[]`: id, key, name, bo_ids, cuid, type, description, connection, sources, extraction[] (method,
  extractor, layers found/missing per source), counts, layers{data_foundation, tables_inferred_from_object_sql,
  business_layer, object_sql}.
* `tables[]`: kind, alias_of, qualifier, sql (derived), reads_tables, columns (ids), primary_key,
  target_table (mapping), inferred. `columns[]`: table, name, datatype, is_key.
* `joins[]`: expression, kind (`equi` | `theta` | `complex` | `self_restriction`), operator, left/right table,
  column_pairs, extra_predicates, cardinality + cardinality_label (many_to_one...), outer, shortcut,
  contexts, rules.
* `concepts[]`: one per meaning: kind (dimension | attribute | measure | filter), definition{select, where,
  aggregation, projection}, description (+ other_descriptions), datatype, synonyms, objects, universes,
  tables, columns, rules, folders, conflicts_with / possibly_same_as.
* `business_objects[]`: as defined in BO (type, folder, select, where, projection, datatype, format, lov,
  hidden, state, parent, columns, tables, aggregation, references (@Select/@Where), rules, concept,
  used_by_reports=false when no given report uses it, alternatives).
* `rules[]`: type, name, logic, applies_to, universes, names, note, sources (+ alternatives_in_order for
  aggregate awareness, groups for row security, defaults for prompts, also_used_as).
* `reports[]`: bo_id, cuid, name, folder, usage, data_providers[{objects, conditions, rules, prompts,
  prompt_values, custom_sql, sql_statements[{sql, tables, columns}]}], variables (calc ids), blocks,
  constructs.
* `calculations[]`: name, qualification, formula, functions, references[{name, ref, ambiguous?}],
  conditional_or_contextual, synonyms, used_in, rule.
* `lineage[]`: {from, rel, to, ...}. Relations: IN_UNIVERSE, IN_CONNECTION, USES_CONNECTION, ALIAS_OF,
  DERIVED_FROM, JOINS, READS_COLUMN, REFERENCES, PROMPTS_WITH, BOUND_TO, DRILLS_TO, MEANS, HAS_QUERY,
  QUERIES, USES, FILTERED_BY, SQL_READS, DEFINES, plus repository-scan edges and READS_TABLE for Crystal.
* `findings[]`: {severity error|warning|info, code, message, refs}. Codes: conflict, name_only_match,
  shared_definition, duplicate_definition, source_disagreement, join_without_cardinality,
  join_on_unknown_table, context_unknown_join, object_uses_unknown_table, unresolved_reference,
  object_without_sql, missing_description, unknown_object, missing_sql, unused_objects, isolated_table,
  loops, chasm_trap_candidate, and document-import codes (missing_data_foundation, inferred_tables, ...).

### 3.2 Merge and de-duplication rules

1. **Universe key** = slug of the name without `.unx/.unv`. Inputs with the same key are one universe.
2. Inside a universe: tables by upper-case name; columns by table + name; joins by a normalized expression
   (case, spaces and schema qualifiers dropped, `A=B` and `B=A` the same, AND-parts sorted); contexts,
   prompts, hierarchies, LOVs and security profiles by normalized name; business objects by real BO id,
   else (folder, name, filter-or-not).
3. **Value merge**: an empty value is filled; an equal value (SQL compared normalized, text case-insensitive,
   lists element-wise) is ignored; a different value keeps the first, goes under `alternatives` with its
   source, and raises `source_disagreement`.
4. **Concepts**: objects with the same kind + normalized SELECT (WHERE for filters) + normalized WHERE +
   explicit projection are one concept, across folders and universes. Other names → `synonyms`. Several
   objects in one universe → `duplicate_definition`; across universes → `shared_definition`.
5. **Conflicts**: concepts whose name or synonym match but whose definitions differ → `conflicts_with` on each
   and one `conflict` finding. Concepts with no SQL never match on name; they get `possibly_same_as` and a
   `name_only_match` info.
6. **Rules** are keyed by type family + normalized logic; `predefined_filter` and `object_restriction` are one
   family (both add a WHERE), so the same WHERE used both ways is one rule with `also_used_as`.
7. **Calculations** are keyed by qualification + formula without spaces/case; other names → synonyms; same
   name with another formula → `conflict`. References resolve to calculations of the same reports first, then
   to concepts used by those reports, then any concept with that name (several → `ambiguous`).
8. Reports are keyed by cuid (else id, else name); repository rows by id/cuid.

## 4. Design

`collect()` walks the folder → `ingest()` classifies each file / zip entry (`read_zip`, `native`,
`classify_json`, `classify_csv`) into an `Inputs` object → `read_documents()` runs the PDF/TXT importer over all
documents together (pairing needs them all) → `add_bundle()` merges each universe source into a `Model`
(universes with private `_tables`, `_joins`, `_contexts`, `_items`, `_prompts`, `_hier`, `_security`,
`_lov` maps) → `build()` resolves references, parses joins and SQL, builds concepts, rules, reports,
calculations, lineage, graph checks (isolated tables, loops = edges − vertices + components, chasm-trap
candidates) and the completeness matrix → JSON is written atomically (`.tmp` then replace).

SQL is read with patterns (no SQL parser): `TABLE.COLUMN` references outside string literals, `FROM`/`JOIN`
table lists (skipping `EXTRACT(x FROM y)`), `@Select`, `@Where`, `@Prompt(text, type, lov, flags...)`,
`@Aggregate_Aware(a, b, ...)`, `@Variable`, aggregate functions and join shapes (`A.x=B.y AND ...`, BETWEEN,
`<`, `>`, `<>`...).

## 5. Source files

Write these files into one folder `bo-metadata-extractor/`. SHA-256 of each file (UTF-8, LF line endings):

'''

VERIFY = r'''
## 6. Check the rebuild

```text
pip install pypdf pytest
python make_sample.py sample_folder
python bo_extract.py sample_folder
python -m pytest -q test_sample.py
```

Expected: `pytest` reports **4 passed**, and the run on `sample_folder` prints 2 universes, 1 connection,
6 tables, 15 columns, 4 joins, 2 contexts, 12 business objects, 11 concepts, 1 prompt, 1 list of values,
1 hierarchy, 11 rules, 2 reports, 2 calculations, 1 native SAP file, findings 1 error / 3 warning / 3 info, and
"NOT complete" with the Marketing Data Foundation missing and Legacy.unv inventoried only.

On Windows: `build_exe.bat`, then copy `dist\bo-extract.exe` into a folder with your BO zip/PDFs and run
`bo-extract` there (or double-click it).

## 7. Known limits and where to tune

* Built and tested on synthetic samples only. Real UDT/IDT PDF layouts differ between BO versions and print
  options: tune `KINDS`, `SECTIONS` and `PROPS` in `bo_pdf.py` when a real document reads badly
  (compare `bo_metadata.json` with the PDF).
* SAP binary files (`.unx`, `.unv`, `.wid`, `.lcmbiar`, ...) can't be decoded offline; their content comes from
  the Semantic Layer SDK extractor (universe.json), the BO REST APIs (bundle) or universe PDFs.
* Pattern-based SQL reading can miss references in unusual SQL (nested derived tables, quoted identifiers with
  spaces). Findings such as `object_uses_unknown_table` point at them.
'''


def main() -> None:
    parts = [INTRO]
    rows = ["| File | Lines | SHA-256 |", "|---|---|---|"]
    bodies = []
    for name in FILES:
        text = (HERE / name).read_text(encoding="utf-8").replace("\r\n", "\n")
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        rows.append(f"| `{name}` | {text.count(chr(10))} | `{digest}` |")
        lang = LANG.get(pathlib.Path(name).suffix, "text")
        bodies.append(f"\n### 5.{len(bodies) + 1} `{name}`\n\n````{lang}\n{text.rstrip(chr(10))}\n````\n")
    parts.append("\n".join(rows) + "\n")
    parts += bodies
    parts.append(VERIFY)
    (HERE / "REBUILD_WITH_CLAUDE.md").write_text("".join(parts), encoding="utf-8")
    print(f"Wrote {HERE / 'REBUILD_WITH_CLAUDE.md'}")


if __name__ == "__main__":
    main()
