# Rebuild the SAP BusinessObjects metadata extractor with Claude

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

| File | Lines | SHA-256 |
|---|---|---|
| `requirements.txt` | 2 | `ea212fade7cf9e491623cc80b769dffac328b1b97ff29d17a451935413286d12` |
| `bo_extract.py` | 1848 | `d7e074680aa3b4b1b123f0b0fef5ae0a21c2f6e81c8c5a3645a0e35b45394958` |
| `bo_pdf.py` | 1172 | `fc77c911a9f525c41e85b1fbfb3d72de552bdcc9a6106389d5ff490ee11039f8` |
| `make_sample.py` | 188 | `4d2e132ee420fc7fa170ee4a28851c75f98ac9f8aff1b8f5f75333cb808497ba` |
| `test_sample.py` | 76 | `6f21ac97aa406f8270e94984a10cfa96f508571b6ad8bc84fbef085d36b3cd56` |
| `build_exe.bat` | 17 | `7b93eeaf8024b11251b39426588ae32fc003958c6be89aaf01e24fd2a960195c` |
| `build_exe.sh` | 9 | `de08d4451e77b1dbefbc8aac2aa2d4eacb907431a8daa157506c6b1f571138c7` |
| `README.md` | 97 | `971c2517dba339ca68326635fb64aa69857e3d3e047f397dc3ab4650be1d3fa9` |

### 5.1 `requirements.txt`

````text
# Only needed to read universe PDFs; everything else is the Python standard library.
pypdf>=4.0
````

### 5.2 `bo_extract.py`

````python
#!/usr/bin/env python3
"""
SAP BusinessObjects metadata extractor (standalone, offline).

Put this tool (or bo-extract.exe) in a folder that holds your SAP BO zip(s) and, optionally, universe PDFs,
then run ONE command:

    bo-extract                      (Windows exe)        or        python bo_extract.py
    bo-extract D:\\BO\\finance -o finance_metadata.json

It reads every file in the folder (and every zip, nested zips included) and writes ONE JSON file,
``bo_metadata.json``, holding everything it found: universes, connections, tables, columns, joins, contexts,
business objects (dimensions, attributes, measures, filters), prompts, lists of values, hierarchies, row
security, rules, Web Intelligence reports (queries, generated SQL, variables, blocks), repository inventory
(folders, documents, users, groups, schedules, rights, usage), lineage edges, a completeness matrix and
findings.

"No duplicate meanings": every business meaning appears once.
* The same universe seen in several inputs (bundle + PDFs) is merged; each element lists its ``sources``.
* Business objects with the same definition (same SQL, same filter, same type), wherever they live, share one
  ``concept``; their different names become ``synonyms``.
* Rules (filters, restrictions, security, prompts, aggregate awareness, theta/outer joins...) are kept once in
  ``rules`` and referenced by id from objects, reports and joins.
* Report variables with the same formula are one ``calculation`` used by several reports.
* Two things with the same name but different logic are NOT merged: both are kept and a ``conflict`` finding
  names them.

Inputs it reads fully
* Extract bundles (manifest.json, universe.json, mapping.json, reports/*.json) from Ontology Studio's live
  extraction or tools/sapbo-sl-extractor, including several bundles in one zip.
* Repository scans (Ontology Studio "Complete repository scan" zip: staging/bo_*.csv, completeness.csv,
  bundles/*.zip).
* Semantic Layer SDK files: universe.json (sl-extractor), Starschema folders JSON, crystal.json.
* Audit usage CSV and security rights CSV.
* Universe documents: Universe Designer (UDT, .unv) prints and IDT Business Layer + Data Foundation
  "Save as" PDFs/TXT/HTML (needs the ``pypdf`` package, bundled in the exe).
* mapping CSV (bo_table,uc_table).

Inputs it can only inventory (SAP binary formats): .unx, .unv, .lcmbiar, .biar, .wid, .rep, .rpt, .blx, .dfx,
.cnx, .cns. They are listed with size and checksum and flagged; get their content with the extractor tools or
universe PDFs (the completeness matrix says how).

Standard library only (plus pypdf for PDFs). Python 3.9+.
"""
from __future__ import annotations

import argparse
import csv
import datetime as _dt
import hashlib
import io
import json
import os
import pathlib
import re
import sys
import zipfile
from collections import OrderedDict, defaultdict

TOOL = "bo-metadata-extractor"
VERSION = "1.0.0"
SCHEMA = "bo-metadata/1.0"
DEFAULT_OUT = "bo_metadata.json"
MAX_ZIP_DEPTH = 4

NATIVE = {
    ".unx": "IDT universe (.unx, SAP binary)",
    ".unv": "Universe Designer universe (.unv, SAP binary)",
    ".lcmbiar": "Promotion Management / LCM archive (.lcmbiar)",
    ".biar": "Import Wizard archive (.biar)",
    ".wid": "Web Intelligence document (.wid, SAP binary)",
    ".rep": "Desktop Intelligence document (.rep)",
    ".rpt": "Crystal Reports file (.rpt)",
    ".blx": "IDT business layer resource (.blx)",
    ".dfx": "IDT data foundation resource (.dfx)",
    ".dfs": "IDT data foundation resource (.dfs)",
    ".cnx": "IDT relational connection (.cnx)",
    ".cns": "IDT secured connection shortcut (.cns)",
    ".lcmjar": "LCM job archive (.lcmjar)",
}
DOC_EXT = (".pdf", ".txt", ".htm", ".html")
CARD = {"N-1": "many_to_one", "1-N": "one_to_many", "1-1": "one_to_one", "N-N": "many_to_many",
        "M-N": "many_to_many", "N-M": "many_to_many", "1-M": "one_to_many", "M-1": "many_to_one"}
INVERSE = {"many_to_one": "one_to_many", "one_to_many": "many_to_one", "one_to_one": "one_to_one",
           "many_to_many": "many_to_many"}
AGG_FUNCS = ("COUNT DISTINCT", "COUNT", "SUM", "AVG", "MIN", "MAX", "MEDIAN", "STDDEV", "VARIANCE")
WEBI_CONDITIONAL = re.compile(r"\b(If|Where|In|ForEach|ForAll|Previous|RelativeValue|RunningSum|RunningCount|"
                              r"RunningAverage|Rank|Percentage)\b")


# =============================================================================================== small helpers
def now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def slug(s, keep_case=False) -> str:
    s = str(s or "").strip()
    s = s if keep_case else s.lower()
    s = re.sub(r"%", " pct ", s)
    return re.sub(r"[^\w]+", "_", s).strip("_") or "x"


def nkey(name) -> str:
    """Name key used to decide that two names mean the same thing ('Fiscal Year' == 'fiscal_year')."""
    return re.sub(r"[^a-z0-9%]+", "", str(name or "").lower())


def norm_sql(s) -> str:
    """SQL key: case and whitespace insensitive, schema qualifiers dropped (CNR_FIN.FREIGHT -> FREIGHT)."""
    if not s:
        return ""
    s = re.sub(r"'(?:[^']|'')*'", lambda m: m.group(0).replace(" ", "\u0001"), str(s))
    s = re.sub(r"\s+", " ", s).strip().upper()
    s = re.sub(r"\b[A-Z_][\w$#]*\.([A-Z_][\w$#]*\.[A-Z_][\w$#]*)\b", r"\1", s)
    s = re.sub(r"\s*([(),=<>+\-*/])\s*", r"\1", s)
    return s.replace("\u0001", " ")


def h8(*parts) -> str:
    return hashlib.sha1("\u0000".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:8]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def first(*vals):
    for v in vals:
        if v not in (None, "", [], {}):
            return v
    return None


def uniq(seq):
    return list(OrderedDict.fromkeys(x for x in seq if x not in (None, "")))


def jload(data: bytes):
    return json.loads(data.decode("utf-8-sig"))


def csv_rows(data: bytes) -> list[dict]:
    text = data.decode("utf-8-sig", errors="replace")
    return [{(k or "").strip(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(io.StringIO(text))]


def ckey(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def pick(row: dict, *names):
    idx = {ckey(k): v for k, v in row.items()}
    for n in names:
        v = idx.get(ckey(n))
        if v not in (None, ""):
            return v
    return None


# =============================================================================================== SQL helpers
_ID = r"[A-Za-z_\"\[][\w$#\"\]]*"
_COLREF = re.compile(rf"(?<![\w.@'])((?:{_ID}\.)?{_ID})\.({_ID})(?![\w(])")
_SELECT_REF = re.compile(r"@Select\s*\(\s*([^)]*?)\s*\)", re.I)
_WHERE_REF = re.compile(r"@Where\s*\(\s*([^)]*?)\s*\)", re.I)
_PROMPT = re.compile(r"@Prompt\s*\(", re.I)
_AGG_AWARE = re.compile(r"@Aggregate_Aware\s*\(", re.I)
_VARIABLE = re.compile(r"@Variable\s*\(\s*'([^']*)'\s*\)", re.I)


def _strip_ident(s: str) -> str:
    return s.strip().strip('"[]').upper()


def _strings_blanked(s: str) -> str:
    return re.sub(r"'(?:[^']|'')*'", lambda m: "'" + " " * (len(m.group(0)) - 2) + "'", s or "")


def col_refs(sql) -> list[tuple[str, str]]:
    """TABLE.COLUMN references (schema qualifier dropped), outside string literals."""
    out = []
    for m in _COLREF.finditer(_strings_blanked(sql or "")):
        tbl = _strip_ident(m.group(1).split(".")[-1])
        col = _strip_ident(m.group(2))
        out.append((tbl, col))
    return list(OrderedDict.fromkeys(out))


def balanced_args(s: str, start: int) -> tuple[list[str], int]:
    """Arguments of the call whose '(' is at s[start]; returns (args, index after ')')."""
    depth, cur, args, i, q = 0, [], [], start, False
    while i < len(s):
        ch = s[i]
        if ch == "'" and not (i + 1 < len(s) and s[i + 1] == "'" and q):
            q = not q
        elif q and ch == "'":
            cur.append(ch)
            i += 1
        if not q:
            if ch == "(":
                depth += 1
                if depth == 1:
                    i += 1
                    continue
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    args.append("".join(cur).strip())
                    return args, i + 1
            elif ch == "," and depth == 1:
                args.append("".join(cur).strip())
                cur = []
                i += 1
                continue
        cur.append(ch)
        i += 1
    args.append("".join(cur).strip())
    return args, len(s)


def prompts_in(sql) -> list[dict]:
    out = []
    s = sql or ""
    for m in _PROMPT.finditer(s):
        args, _end = balanced_args(s, m.end() - 1)
        a = [x.strip() for x in args]

        def unq(x):
            return x[1:-1].replace("''", "'") if len(x) >= 2 and x[0] == x[-1] == "'" else x
        p = {"text": unq(a[0]) if a else None,
             "datatype": {"N": "Numeric", "C": "String", "D": "Date", "DT": "DateTime", "U": "Unicode"}.get(
                 unq(a[1]).upper(), unq(a[1])) if len(a) > 1 else None,
             "lov": unq(a[2]) if len(a) > 2 else None}
        flags = [x.lower() for x in a[3:]]
        p["multi"] = "multi" in flags if flags else None
        p["constrained"] = ("constrained" in flags) if flags else None
        p["persistent"] = ("persistent" in flags) if flags else None
        p["optional"] = "optional" in " ".join(flags) if flags else None
        defaults = [unq(x) for x in a[6:] if x and x.lower() not in ("mono", "multi", "free", "constrained",
                                                                       "persistent", "not_persistent",
                                                                       "primary_key", "optional")]
        if defaults:
            p["defaults"] = defaults
        out.append(p)
    return out


def aggregate_aware(sql) -> list[str] | None:
    s = sql or ""
    m = _AGG_AWARE.search(s)
    if not m:
        return None
    args, _ = balanced_args(s, m.end() - 1)
    return [a for a in args if a]


def aggregation(sql, projection=None) -> str | None:
    s = _strings_blanked(sql or "").upper()
    if re.search(r"\bCOUNT\s*\(\s*DISTINCT\b", s):
        return "COUNT_DISTINCT"
    for f in AGG_FUNCS[1:]:
        if re.search(rf"\b{f}\s*\(", s):
            return f
    if projection and str(projection).lower() not in ("none", "", "null"):
        return str(projection).upper()
    return None


def parse_join(expr: str) -> dict:
    """'A.X=B.Y AND A.Z=B.Z' -> pairs; BETWEEN / <> / >= ... -> theta; anything else -> complex."""
    e = " ".join((expr or "").split())
    out = {"pairs": [], "operator": None, "kind": "complex", "left_table": None, "right_table": None,
           "extra_predicates": []}
    if not e:
        return out
    parts = re.split(r"\s+AND\s+(?![^()]*\))", e, flags=re.I)
    # BETWEEN x AND y was split: glue it back
    glued, i = [], 0
    while i < len(parts):
        p = parts[i]
        if re.search(r"\bBETWEEN\b", p, re.I) and i + 1 < len(parts):
            p = p + " AND " + parts[i + 1]
            i += 1
        glued.append(p)
        i += 1
    tables = []
    theta = False
    for p in glued:
        m = re.fullmatch(rf"\(?\s*((?:{_ID}\.){{1,2}}{_ID})\s*(=|<>|!=|<=|>=|<|>)\s*((?:{_ID}\.){{1,2}}{_ID})\s*\)?",
                         p.strip())
        if m:
            lt, lc = [_strip_ident(x) for x in m.group(1).split(".")[-2:]]
            rt, rc = [_strip_ident(x) for x in m.group(3).split(".")[-2:]]
            if m.group(2) == "=" and lt != rt:
                out["pairs"].append({"left": {"table": lt, "column": lc}, "right": {"table": rt, "column": rc}})
                tables += [lt, rt]
                continue
            theta = True
        elif re.search(r"\bBETWEEN\b", p, re.I):
            theta = True
        out["extra_predicates"].append(p)
        tables += [t for t, _ in col_refs(p)]
    tables = uniq(tables)
    if tables:
        out["left_table"] = tables[0]
        out["right_table"] = tables[1] if len(tables) > 1 else None
    if out["pairs"] and not out["extra_predicates"]:
        out["kind"], out["operator"] = "equi", "="
    elif out["pairs"] or theta:
        out["kind"] = "theta"
        m = re.search(r"\b(BETWEEN)\b|(<>|!=|<=|>=|<|>)", " ".join(out["extra_predicates"]), re.I)
        out["operator"] = (m.group(1) or m.group(2)).upper() if m else "complex"
    if len(tables) == 1:
        out["kind"] = "self_restriction"
    return out


def join_key(expr: str) -> str:
    """Same join written either way round ('A.X=B.Y' / 'B.Y = A.X') -> one key."""
    n = norm_sql(expr)
    parts = sorted(re.split(r"\bAND\b(?![^()]*\))", n))
    out = []
    for p in parts:
        if "=" in p and not re.search(r"[<>!]=|BETWEEN", p) and p.count("=") == 1:
            a, b = p.split("=")
            out.append("=".join(sorted([a.strip(), b.strip()])))
        else:
            out.append(p.strip())
    return " AND ".join(sorted(out))


def webi_refs(formula) -> list[str]:
    return uniq(m.strip() for m in re.findall(r"\[([^\]]+)\]", formula or ""))


def webi_functions(formula) -> list[str]:
    return uniq(re.findall(r"\b([A-Z][A-Za-z]+)\s*\(", formula or ""))


def norm_formula(f) -> str:
    s = re.sub(r"\s+", "", str(f or "")).lower()
    return s[1:] if s.startswith("=") else s


# =============================================================================================== input collection
class Inputs:
    """Everything found in the folder, classified, before it is merged."""

    def __init__(self):
        self.files: list[dict] = []          # one row per file / zip entry looked at
        self.bundles: list[dict] = []        # {"universe": {...}, "manifest", "mapping", "reports", "origin", "method"}
        self.loose_reports: list[dict] = []  # report JSON with no universe next to it
        self.docs: list[tuple[str, bytes, str]] = []   # universe PDFs / TXT / HTML (name, bytes, origin)
        self.mapping: dict[str, str] = {}    # BO table -> target table
        self.usage: list[dict] = []
        self.security: list[dict] = []
        self.crystal: list[dict] = []
        self.repo_tables: dict[str, list[dict]] = defaultdict(list)
        self.repo_completeness: list[dict] = []
        self.native: list[dict] = []

    def note(self, path, kind, status, **extra):
        row = {"path": path, "kind": kind, "status": status, **{k: v for k, v in extra.items() if v is not None}}
        self.files.append(row)
        return row


def classify_json(doc) -> str:
    if isinstance(doc, dict):
        if "dataFoundation" in doc or "businessLayer" in doc:
            return "universe"
        if "dataProviders" in doc:
            return "report"
        if "bundle_version" in doc or ("extraction_methods" in doc and "source_system" in doc):
            return "manifest"
        if isinstance(doc.get("tables"), list) and all(isinstance(t, dict) and "bo_table" in t
                                                       for t in doc["tables"][:5]):
            return "mapping"
        if isinstance(doc.get("reports"), list) and any(isinstance(r, dict) and ("formulas" in r or "tables" in r)
                                                        for r in doc["reports"]):
            return "crystal"
        if "folders" in doc and not ("raw" in doc and "supplements" in doc):
            return "starschema"
        if "raw" in doc and "supplements" in doc:
            return "inventory"
    return "unknown"


def classify_csv(rows: list[dict], name: str) -> str:
    head = {ckey(k) for k in (rows[0].keys() if rows else [])}
    low = name.lower()
    if "botable" in head or ("mapping" in low and len(head) >= 2):
        return "mapping"
    if "principalname" in head or "principalid" in head:
        return "security"
    if "eventtype" in head or "objectname" in head and "events" in head:
        return "usage"
    return "unknown"


def collect(root: pathlib.Path, out_path: pathlib.Path) -> Inputs:
    inp = Inputs()
    skip = {out_path.resolve()}
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.resolve() in skip:
            continue
        rel = str(p.relative_to(root)).replace("\\", "/")
        if p.name.startswith(("~$", ".")) or p.suffix.lower() in (".exe", ".py", ".pyc", ".bat", ".spec", ".md"):
            continue
        if p.name.lower() == out_path.name.lower() or p.name.lower().startswith("bo_metadata"):
            continue
        try:
            data = p.read_bytes()
        except OSError as e:
            inp.note(rel, "unreadable", "error", error=str(e))
            continue
        ingest(inp, rel, data, depth=0)
    return inp


def ingest(inp: Inputs, path: str, data: bytes, depth: int) -> None:
    low = path.lower()
    ext = os.path.splitext(low)[1]
    if ext in NATIVE:
        native(inp, path, data, ext)
        return
    if ext == ".zip" or (zipfile.is_zipfile(io.BytesIO(data)) and ext not in DOC_EXT + (".json", ".csv")):
        if depth >= MAX_ZIP_DEPTH:
            inp.note(path, "zip", "skipped", error="zip nested too deep")
            return
        read_zip(inp, path, data, depth + 1)
        return
    if ext in DOC_EXT:
        if os.path.basename(low).startswith("readme"):
            inp.note(path, "readme", "ignored")
            return
        inp.docs.append((os.path.basename(path), data, path))
        inp.note(path, "universe_document", "read")
        return
    if ext == ".json":
        try:
            doc = jload(data)
        except ValueError as e:
            inp.note(path, "json", "error", error=f"not valid JSON: {e}")
            return
        kind = classify_json(doc)
        if kind == "universe":
            inp.bundles.append({"universe": doc, "manifest": {}, "mapping": {"tables": []}, "reports": [],
                                "origin": [path], "method": "universe.json (SDK / sl-extractor)"})
        elif kind == "report":
            inp.loose_reports.append({"report": doc, "origin": path})
        elif kind == "mapping":
            for t in doc.get("tables", []):
                if t.get("bo_table") and t.get("uc_table"):
                    inp.mapping[t["bo_table"].upper()] = t["uc_table"]
        elif kind == "crystal":
            for r in doc.get("reports") or []:
                if isinstance(r, dict):
                    inp.crystal.append({**r, "_origin": path})
        elif kind == "starschema":
            inp.bundles.append({"universe": starschema_universe(doc, path), "manifest": {},
                                "mapping": {"tables": []}, "reports": [], "origin": [path],
                                "method": "Starschema extractor folders JSON (names only, no SQL)"})
        elif kind == "inventory":
            read_inventory(inp, path, doc)
        inp.note(path, f"json:{kind}", "read" if kind != "unknown" else "ignored")
        return
    if ext == ".csv":
        rows = csv_rows(data)
        kind = classify_csv(rows, path)
        if kind == "mapping":
            for r in rows:
                bo = pick(r, "bo_table", "bo table", "source_table")
                tgt = pick(r, "uc_table", "target_table", "target", "uc table")
                if not bo and len(r) >= 2:
                    vals = list(r.values())
                    bo, tgt = vals[0], vals[1]
                if bo and tgt:
                    inp.mapping[bo.upper()] = tgt
        elif kind == "security":
            inp.security += [{**read_security_row(r), "_origin": path} for r in rows]
        elif kind == "usage":
            inp.usage += [{**r, "_origin": path} for r in rows]
        inp.note(path, f"csv:{kind}", "read" if kind != "unknown" else "ignored", rows=len(rows))
        return
    inp.note(path, "other", "ignored")


def native(inp: Inputs, path: str, data: bytes, ext: str) -> None:
    row = {"path": path, "format": NATIVE[ext], "extension": ext, "bytes": len(data), "sha256": sha256(data),
           "container": None, "entries": []}
    if zipfile.is_zipfile(io.BytesIO(data)):
        row["container"] = "zip"
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                infos = [i for i in z.infolist() if not i.is_dir()]
                row["entries"] = [{"name": i.filename, "bytes": i.file_size} for i in infos[:500]]
                row["entry_count"] = len(infos)
                # an LCMBIAR / BIAR can carry readable parts (nested zips, XML/JSON manifests): read what we can
                for i in infos:
                    sub_ext = os.path.splitext(i.filename.lower())[1]
                    if sub_ext in (".zip", ".json", ".csv") + DOC_EXT or sub_ext in NATIVE:
                        ingest(inp, f"{path}!/{i.filename}", z.read(i), depth=1)
        except zipfile.BadZipFile:
            pass
    inp.native.append(row)
    inp.note(path, "native_sap_file", "inventoried_only",
             error="SAP binary format: the content can't be read without SAP's SDK. See completeness.")


def read_zip(inp: Inputs, path: str, data: bytes, depth: int) -> None:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        inp.note(path, "zip", "error", error=str(e))
        return
    with z:
        names = [n for n in z.namelist() if not n.endswith("/") and "__MACOSX" not in n
                 and not os.path.basename(n).startswith(".")]
        norm = {n: n.replace("\\", "/") for n in names}
        inp.note(path, "zip", "read", entries=len(names))
        used = set()
        # 1) repository scan (staging CSVs)
        staging = [n for n in names if re.search(r"(^|/)staging/bo_[\w]+\.csv$", norm[n])]
        if staging:
            for n in staging:
                table = re.search(r"bo_([\w]+)\.csv$", norm[n]).group(1)
                rows = csv_rows(z.read(n))
                inp.repo_tables[table] += [{**r, "_origin": f"{path}!/{n}"} for r in rows]
                used.add(n)
            for n in names:
                if norm[n].endswith("completeness.csv"):
                    inp.repo_completeness += csv_rows(z.read(n))
                    used.add(n)
                elif re.search(r"(inventory\.json|REPORT\.md|\.sql|\.parquet)$", norm[n]):
                    used.add(n)          # derived files of the scan; the staging CSVs already hold their rows
            inp.note(path, "repository_scan", "read", tables=len(staging))
        # 2) extract bundles: every folder holding a universe.json
        uni = [n for n in names if norm[n].split("/")[-1].lower() == "universe.json"]
        for n in uni:
            prefix = norm[n][: -len("universe.json")]
            def member(base):
                for m in names:
                    if norm[m].lower() == (prefix + base).lower():
                        return m
                return None
            try:
                u = jload(z.read(n))
            except ValueError as e:
                inp.note(f"{path}!/{n}", "json", "error", error=str(e))
                used.add(n)
                continue
            if classify_json(u) != "universe":
                continue
            man_n, map_n = member("manifest.json"), member("mapping.json")
            reps = [m for m in names if norm[m].lower().startswith((prefix + "reports/").lower())
                    and norm[m].lower().endswith(".json")]
            b = {"universe": u, "manifest": jload(z.read(man_n)) if man_n else {},
                 "mapping": jload(z.read(map_n)) if map_n else {"tables": []},
                 "reports": [], "origin": [f"{path}!/{prefix or ''}"],
                 "method": "extract bundle" if man_n else "universe.json (SDK / sl-extractor)"}
            for m in sorted(reps):
                try:
                    b["reports"].append(jload(z.read(m)))
                except ValueError as e:
                    inp.note(f"{path}!/{m}", "json", "error", error=str(e))
                used.add(m)
            inp.bundles.append(b)
            used.update(x for x in (n, man_n, map_n) if x)
            inp.note(f"{path}!/{prefix}", "extract_bundle" if man_n else "universe_json", "read",
                     reports=len(b["reports"]))
        # 3) everything else, one by one (PDFs, CSVs, nested zips, native files, loose JSON)
        for n in names:
            if n in used:
                continue
            ingest(inp, f"{path}!/{norm[n]}", z.read(n), depth)


def read_inventory(inp: Inputs, path: str, inv: dict) -> None:
    """inventory.json alone (no staging CSVs): take the supplements and deep bundles it carries."""
    sup = inv.get("supplements") or {}
    inp.usage += [{**r, "_origin": path} for r in sup.get("usage", [])]
    inp.security += [{**r, "_origin": path} for r in sup.get("security", [])]
    inp.crystal += [{**r, "_origin": path} for r in sup.get("crystal", [])]
    for s in sup.get("universes", []):
        u = (s.get("sdk") or {}).get("universe") or {}
        u = {**u, "name": u.get("name") or s.get("name")}
        inp.bundles.append({"universe": u, "manifest": {}, "mapping": {"tables": []}, "reports": [],
                            "origin": [f"{path} (supplement {s.get('file')})"], "method": "repository supplement"})
    for k, d in (inv.get("deep") or {}).items():
        if isinstance(d, dict) and d.get("bundle"):
            b = d["bundle"]
            inp.bundles.append({**b, "origin": [f"{path} (deep {k})"], "method": "repository scan (deep)"})
    for part, rows in (inv.get("raw") or {}).items():
        for r in rows:
            inp.repo_tables[part].append({"id": str(r.get("SI_ID", "")), "cuid": str(r.get("SI_CUID", "")),
                                          "name": str(r.get("SI_NAME", "")), "kind": str(r.get("SI_KIND", "")),
                                          "parent_id": str(r.get("SI_PARENTID", "")), "_origin": path})


def read_security_row(r: dict) -> dict:
    g = str(pick(r, "granted") or "").strip().lower()
    return {"object_id": pick(r, "object_id") or "", "object_cuid": pick(r, "object_cuid") or "",
            "object_name": pick(r, "object_name") or "", "object_kind": pick(r, "object_kind") or "",
            "principal_id": pick(r, "principal_id") or "", "principal_name": pick(r, "principal_name") or "",
            "principal_kind": pick(r, "principal_kind") or "", "role": pick(r, "role") or "",
            "right": pick(r, "right") or "", "granted": {"true": True, "1": True, "yes": True, "granted": True,
                                                         "false": False, "0": False, "no": False,
                                                         "denied": False}.get(g),
            "inherited": pick(r, "inherited") or "", "scope": pick(r, "scope") or ""}


def starschema_universe(doc: dict, path: str) -> dict:
    folders = (doc.get("folders") or {}).get("folders") if isinstance(doc.get("folders"), dict) else doc.get("folders")
    items = []
    for f in folders or []:
        fpath = "\\".join(x for x in [f.get("path") or "", f.get("name") or ""] if x)
        for key, kind in (("attributes", "Dimension"), ("measures", "Measure"), ("filters", "Filter")):
            for o in f.get(key) or []:
                name = o.get("Name") or o.get("name")
                items.append({"id": str(o.get("Id") or o.get("id") or name), "type": kind, "path": fpath,
                              "name": name, "description": o.get("description") or ""})
    name = doc.get("name") or re.sub(r"\.json$", "", path.replace("\\", "/").split("/")[-1], flags=re.I)
    if name.lower() in ("universe", "folders"):
        name = path.replace("\\", "/").split("/")[-2] if "/" in path else name
    return {"name": name, "businessLayer": {"items": items}, "dataFoundation": {}}


def read_documents(inp: Inputs, warnings: list) -> None:
    if not inp.docs:
        return
    try:
        here = pathlib.Path(__file__).resolve().parent
        if str(here) not in sys.path:
            sys.path.insert(0, str(here))
        import bo_pdf
    except Exception as e:  # noqa: BLE001
        warnings.append(f"Universe documents found but the PDF reader isn't available: {e}")
        for _, _, origin in inp.docs:
            inp.note(origin, "universe_document", "error", error=str(e))
        return
    docs = []
    for name, data, origin in inp.docs:
        try:
            d = bo_pdf.read_document(name, data)
            d["_origin"] = origin
            docs.append(d)
        except Exception as e:  # noqa: BLE001
            docs.append({"file": name, "error": str(e)})
            inp.note(origin, "universe_document", "error", error=str(e))
    imp = bo_pdf.build(docs, mapping={k: v for k, v in inp.mapping.items()} or None)
    origin_of = {os.path.basename(o): o for _, _, o in inp.docs}
    for u in imp["universes"]:
        b = u["bundle"]
        di = (b.get("manifest") or {}).get("document_import") or {}
        files = [f if isinstance(f, str) else (f.get("file") or "") for f in di.get("files", [])]
        b = {**b, "origin": [origin_of.get(f, f) for f in files] or ["universe documents"],
             "method": f"universe document ({di.get('tool') or 'PDF'})", "doc_import": di}
        inp.bundles.append(b)
    for e in imp.get("errors", []):
        warnings.append(f"{e['file']}: {e['error']}")


# =============================================================================================== the model
class Model:
    def __init__(self):
        self.universes: "OrderedDict[str, dict]" = OrderedDict()
        self.connections: "OrderedDict[str, dict]" = OrderedDict()
        self.reports: "OrderedDict[str, dict]" = OrderedDict()
        self.findings: list[dict] = []
        self.sources: list[str] = []

    def find(self, severity, code, message, refs=None, **extra):
        self.findings.append({"severity": severity, "code": code, "message": message,
                              "refs": uniq(refs or []), **extra})


def merge_value(m: Model, rec: dict, key: str, val, src: str, ref: str, label: str) -> None:
    """Fill a field; when two sources disagree keep the first, record the other, and raise a finding."""
    if val in (None, "", [], {}):
        return
    cur = rec.get(key)
    if cur in (None, "", [], {}):
        rec[key] = val
        return
    if key in ("select", "where", "sql", "expression"):
        same = norm_sql(cur) == norm_sql(val)
    elif isinstance(cur, (list, tuple)) and isinstance(val, (list, tuple)):
        same = [str(x).strip().lower() for x in cur] == [str(x).strip().lower() for x in val]
    elif isinstance(cur, str) and isinstance(val, str):
        same = cur.strip().lower() == val.strip().lower()
    else:
        same = cur == val
    if same:
        return
    alt = rec.setdefault("alternatives", {}).setdefault(key, [])
    if not any(a["value"] == val for a in alt):
        alt.append({"value": val, "source": src})
        m.find("warning", "source_disagreement",
               f"{label}: '{key}' differs between sources ('{str(cur)[:80]}' vs '{str(val)[:80]}'). "
               "The first is kept; the other is under alternatives.", [ref])


def add_source(rec: dict, src: str) -> None:
    rec.setdefault("sources", [])
    if src not in rec["sources"]:
        rec["sources"].append(src)


def universe_key(u: dict, origin: str) -> str:
    name = u.get("name") or u.get("id") or origin
    name = re.sub(r"\.(unx|unv)$", "", str(name), flags=re.I)
    return slug(name)


def add_bundle(m: Model, b: dict, mapping_overrides: dict) -> None:
    u = b.get("universe") or {}
    src = " + ".join(b.get("origin") or ["?"])
    m.sources.append(src)
    ukey = universe_key(u, src)
    U = m.universes.get(ukey)
    if U is None:
        U = m.universes[ukey] = {
            "id": f"universe:{ukey}", "key": ukey, "name": re.sub(r"\.(unx|unv)$", "", str(u.get("name") or ukey),
                                                                  flags=re.I),
            "bo_ids": [], "cuid": None, "type": None, "description": None, "connection": None, "sources": [],
            "extraction": [], "_tables": OrderedDict(), "_joins": OrderedDict(), "_contexts": OrderedDict(),
            "_items": OrderedDict(), "_item_ids": {}, "_prompts": OrderedDict(), "_hier": OrderedDict(),
            "_security": OrderedDict(), "_mapping": {}, "_lov": OrderedDict()}
    add_source(U, src)
    ref = U["id"]
    # universe documents (PDF) carry made-up ids (O_<NAME>, T_<NAME>, a hashed cuid): use them only to resolve
    # references inside the same document, never to match other sources.
    synthetic = str(b.get("method") or "").startswith("universe document")
    if synthetic:
        u = {**u, "cuid": None, "id": None}
    for k in ("cuid", "type", "description"):
        merge_value(m, U, k, u.get(k), src, ref, f"Universe {U['name']}")
    if u.get("id"):
        U["bo_ids"] = uniq(U["bo_ids"] + [str(u["id"])])
    man = b.get("manifest") or {}
    di = b.get("doc_import") or man.get("document_import") or {}
    U["extraction"].append({k: v for k, v in {
        "source": src, "method": b.get("method"), "extractor": man.get("extractor"),
        "extracted_at": man.get("extracted_at"), "source_system": man.get("source_system"),
        "methods": man.get("extraction_methods"), "layers_found": di.get("layers_found"),
        "layers_missing": di.get("layers_missing"), "warnings": di.get("warnings") or None}.items() if v})

    df_missing = "Data Foundation" in (di.get("layers_missing") or [])
    for w in di.get("warnings") or []:
        if isinstance(w, dict) and w.get("code") not in ("joins_without_cardinality", "sources_are_bo_tables"):
            m.find(w.get("severity") or "warning", w.get("code") or "document_import",
                   f"Universe {U['name']} ({src}): {w.get('message')}", [U["id"]])
    conn = {k: v for k, v in (u.get("connection") or {}).items() if v not in (None, "")}
    if conn.get("name") or conn.get("dialect") and not synthetic:
        cname = re.sub(r"\.(cnx|cns)$", "", str(conn.get("name") or ""), flags=re.I)
        ck = slug(cname or f"{ukey}_connection")
        C = m.connections.setdefault(ck, {"id": f"connection:{ck}", "name": cname or ck, "dialect": None,
                                          "qualifier": None, "database": None, "universes": [], "sources": []})
        for k in ("dialect", "qualifier", "database"):
            merge_value(m, C, k, conn.get(k), src, C["id"], f"Connection {C['name']}")
        C["universes"] = uniq(C["universes"] + [U["id"]])
        add_source(C, src)
        U["connection"] = C["id"]

    df = u.get("dataFoundation") or {}
    bl = u.get("businessLayer") or {}
    for row in (b.get("mapping") or {}).get("tables", []) or []:
        if row.get("bo_table") and row.get("uc_table"):
            U["_mapping"][row["bo_table"].upper()] = row["uc_table"]
    U["_mapping"].update(mapping_overrides)

    # ---- tables
    tid_to_name = {}
    for t in df.get("tables") or []:
        if df_missing:
            t = {**t, "inferred": True}       # read off object SQL, not a Data Foundation
        name = _strip_ident(t.get("name") or "")
        if not name:
            continue
        tid_to_name[str(t.get("id") or name)] = name
        T = U["_tables"].setdefault(name, {"id": f"table:{ukey}/{name}", "universe": U["id"], "name": name,
                                           "bo_ids": [], "kind": None, "alias_of": None, "qualifier": None,
                                           "owner": None, "sql": None, "description": None, "_cols": OrderedDict(),
                                           "primary_key": [], "inferred": bool(t.get("inferred")),
                                           "sources": []})
        add_source(T, src)
        if not t.get("inferred"):
            T["inferred"] = False         # a real Data Foundation saw it
        if t.get("id") and not synthetic:
            T["bo_ids"] = uniq(T["bo_ids"] + [str(t["id"])])
        merge_value(m, T, "kind", (t.get("type") or "table").lower(), src, T["id"], f"Table {name}")
        merge_value(m, T, "alias_of", _strip_ident(t.get("aliasOf") or t.get("alias_of") or "") or None, src,
                    T["id"], f"Table {name}")
        merge_value(m, T, "qualifier", t.get("qualifier"), src, T["id"], f"Table {name}")
        merge_value(m, T, "owner", t.get("owner"), src, T["id"], f"Table {name}")
        merge_value(m, T, "sql", t.get("sql"), src, T["id"], f"Derived table {name}")
        merge_value(m, T, "description", t.get("description"), src, T["id"], f"Table {name}")
        for c in t.get("columns") or []:
            cn = _strip_ident(c.get("name") or "")
            if not cn:
                continue
            Cc = T["_cols"].setdefault(cn, {"id": f"column:{ukey}/{name}.{cn}", "name": cn, "datatype": None,
                                            "description": None, "is_key": False, "sources": []})
            add_source(Cc, src)
            merge_value(m, Cc, "datatype", c.get("dataType") or c.get("datatype"), src, Cc["id"],
                        f"Column {name}.{cn}")
            merge_value(m, Cc, "description", c.get("description"), src, Cc["id"], f"Column {name}.{cn}")
            if c.get("key") or c.get("primaryKey") or c.get("is_key"):
                Cc["is_key"] = True
        pk = [_strip_ident(x) for x in (t.get("primary_key") or t.get("primaryKey") or [])]
        T["primary_key"] = uniq(T["primary_key"] + pk)

    # ---- joins
    jid_to_key = {}
    for j in df.get("joins") or []:
        expr = j.get("expression") or ""
        if not expr.strip():
            continue
        k = join_key(expr)
        jid_to_key[str(j.get("id") or k)] = k
        J = U["_joins"].setdefault(k, {"id": f"join:{ukey}/{h8(k)}", "universe": U["id"], "bo_ids": [],
                                       "expression": " ".join(expr.split()), "cardinality": None, "outer": None,
                                       "shortcut": None, "contexts": [], "sources": []})
        add_source(J, src)
        if j.get("id") and not synthetic:
            J["bo_ids"] = uniq(J["bo_ids"] + [str(j["id"])])
        merge_value(m, J, "cardinality", j.get("cardinality"), src, J["id"], f"Join {expr}")
        for flag in ("outer", "shortcut"):
            v = j.get(flag)
            if v is not None and J[flag] in (None, False):
                J[flag] = v
        if j.get("outerSide") or j.get("outer_side"):
            J["outer_side"] = j.get("outerSide") or j.get("outer_side")

    # ---- contexts
    for c in df.get("contexts") or []:
        name = c.get("name") or c.get("id")
        if not name:
            continue
        X = U["_contexts"].setdefault(nkey(name), {"id": f"context:{ukey}/{slug(name)}", "universe": U["id"],
                                                    "name": name, "description": None, "_join_keys": [],
                                                    "sources": []})
        add_source(X, src)
        merge_value(m, X, "description", c.get("description"), src, X["id"], f"Context {name}")
        for jid in c.get("joins") or []:
            k = jid_to_key.get(str(jid)) or (join_key(jid) if "=" in str(jid) or " " in str(jid) else None)
            if k:
                X["_join_keys"] = uniq(X["_join_keys"] + [k])
            else:
                X.setdefault("_unresolved", []).append(str(jid))

    # ---- business layer items
    local: dict[str, dict] = {}          # this source's own object ids -> merged object
    parents: list[tuple[dict, str]] = []
    for it in bl.get("items") or []:
        name = (it.get("name") or "").strip()
        if not name:
            continue
        itype = (it.get("type") or "Dimension").strip()
        path = (it.get("path") or "").replace("/", "\\")
        folder = path.split("\\", 1)[1] if "\\" in path else path
        if nkey(folder) == nkey(U["name"]):
            folder = ""
        k = (nkey(folder), nkey(name), itype.lower() if itype.lower() == "filter" else "obj")
        bo_id = str(it.get("id") or "")
        if bo_id and not synthetic and bo_id in U["_item_ids"]:
            k = U["_item_ids"][bo_id]
        O = U["_items"].get(k)
        if O is None:
            O = U["_items"][k] = {"id": f"object:{ukey}/{slug(folder) + '/' if folder else ''}{slug(name)}"
                                        + ("" if itype.lower() != "filter" else "#filter"),
                                  "universe": U["id"], "bo_ids": [], "name": name, "type": itype,
                                  "folder": folder or None, "description": None, "select": None, "where": None,
                                  "projection": None, "datatype": None, "format": None, "lov": None,
                                  "hidden": None, "state": None, "parent": None, "sources": []}
        add_source(O, src)
        if bo_id:
            local[bo_id] = O
        if bo_id and not synthetic:
            O["bo_ids"] = uniq(O["bo_ids"] + [bo_id])
            U["_item_ids"][bo_id] = k
        lbl = f"Object {folder + chr(92) if folder else ''}{name}"
        merge_value(m, O, "type", itype, src, O["id"], lbl)
        for kk, vv in (("description", it.get("description")), ("select", it.get("select")),
                       ("where", it.get("where")), ("datatype", it.get("dataType")),
                       ("state", it.get("state"))):
            merge_value(m, O, kk, vv, src, O["id"], lbl)
        if it.get("parent"):
            parents.append((O, str(it["parent"])))
        proj = it.get("projection")
        if proj and not it.get("projection_assumed"):
            merge_value(m, O, "projection", proj, src, O["id"], lbl)
        elif proj and not O.get("projection"):
            O["projection"], O["projection_assumed"] = proj, True
        fmt = it.get("format")
        if isinstance(fmt, dict):
            fmt = fmt.get("numberFormat") or fmt.get("format") or json.dumps(fmt, sort_keys=True)
        merge_value(m, O, "format", fmt, src, O["id"], lbl)
        if it.get("hidden") is not None and O["hidden"] in (None, False):
            O["hidden"] = bool(it.get("hidden"))
        lov = it.get("lov")
        if lov:
            lname = lov.get("name") if isinstance(lov, dict) else str(lov)
            L = U["_lov"].setdefault(nkey(lname), {"id": f"lov:{ukey}/{slug(lname)}", "universe": U["id"],
                                                   "name": lname, "objects": [], "properties": {}, "sources": []})
            add_source(L, src)
            if isinstance(lov, dict):
                L["properties"].update({k2: v2 for k2, v2 in lov.items() if k2 != "name"})
            L["objects"] = uniq(L["objects"] + [O["id"]])
            O["lov"] = L["id"]
        for extra in ("synonyms", "technicalName", "businessName", "keys", "navigationPath", "aggregateAware"):
            if it.get(extra):
                O.setdefault("extra", {})[extra] = it[extra]

    by_name_local = defaultdict(list)
    for O in U["_items"].values():
        by_name_local[nkey(O["name"])].append(O)

    def resolve_obj(ref):
        ref = str(ref)
        O = local.get(ref)
        if O is None:
            c = by_name_local.get(nkey(ref.replace("/", "\\").split("\\")[-1]), [])
            O = c[0] if len(c) == 1 else None
        return O
    for O, pref in parents:
        P = resolve_obj(pref)
        merge_value(m, O, "parent", P["id"] if P else pref, src, O["id"], f"Object {O['name']}")

    # ---- prompts, hierarchies, security
    for p in bl.get("parameters") or []:
        name = p.get("name") or p.get("id")
        P = U["_prompts"].setdefault(nkey(name), {"id": f"prompt:{ukey}/{slug(name)}", "universe": U["id"],
                                                  "name": name, "bo_ids": [], "text": None, "datatype": None,
                                                  "multi": None, "optional": None, "constrained": None,
                                                  "persistent": None, "defaults": None, "bound_object": None,
                                                  "defined_in": "business_layer", "sources": []})
        add_source(P, src)
        if p.get("id") and not synthetic:
            P["bo_ids"] = uniq(P["bo_ids"] + [str(p["id"])])
        for kk, vv in (("text", p.get("text") or p.get("question") or p.get("name")), ("datatype", p.get("dataType")),
                       ("multi", p.get("multi")), ("optional", p.get("optional")),
                       ("constrained", p.get("constrained")), ("persistent", p.get("persistent")),
                       ("defaults", p.get("default"))):
            if synthetic and vv is False:
                continue                     # documents only say "yes"; a missing flag isn't a "no"
            merge_value(m, P, kk, vv, src, P["id"], f"Prompt {name}")
        if p.get("boundObject"):
            Ob = resolve_obj(p["boundObject"])
            merge_value(m, P, "bound_object", Ob["id"] if Ob else str(p["boundObject"]), src, P["id"],
                        f"Prompt {name}")
    for h in bl.get("hierarchies") or []:
        name = h.get("name") or h.get("id")
        H = U["_hier"].setdefault(nkey(name), {"id": f"hierarchy:{ukey}/{slug(name)}", "universe": U["id"],
                                               "name": name, "_levels": [], "sources": []})
        add_source(H, src)
        if not H["_levels"]:
            H["_levels"] = [(resolve_obj(x) or {}).get("id") or str(x) for x in h.get("levels") or []]
    for s in bl.get("securityProfiles") or []:
        name = s.get("name") or s.get("id")
        S = U["_security"].setdefault(nkey(name), {"name": name, "type": s.get("type"), "table": s.get("table"),
                                                   "where": s.get("where"), "groups": s.get("groups") or [],
                                                   "sources": []})
        add_source(S, src)
        for kk in ("type", "table", "where"):
            merge_value(m, S, kk, s.get(kk), src, f"universe:{ukey}", f"Security profile {name}")
        if isinstance(s.get("groups"), list):
            S["groups"] = uniq([json.dumps(g, sort_keys=True) if isinstance(g, dict) else g for g in S["groups"]]
                               + [json.dumps(g, sort_keys=True) if isinstance(g, dict) else g
                                  for g in s["groups"]])

    for r in b.get("reports") or []:
        add_report(m, r, src, U)


def add_report(m: Model, r: dict, src: str, U: dict | None) -> None:
    key = str(r.get("cuid") or r.get("id") or r.get("name"))
    R = m.reports.get(key)
    if R is None:
        R = m.reports[key] = {"id": f"report:{slug(r.get('cuid') or r.get('id') or r.get('name'), True)}",
                              "bo_id": r.get("id"), "cuid": r.get("cuid"), "name": r.get("name"),
                              "type": r.get("type") or "Webi", "folder": r.get("folder"), "usage": r.get("usage"),
                              "_raw": json.loads(json.dumps(r)), "_universe": U["id"] if U else None,
                              "sources": []}
    else:
        merge_report(m, R, r, src)
    add_source(R, src)


def merge_report(m: Model, R: dict, r: dict, src: str) -> None:
    """The same report from another input: add what the first copy lacks, record what differs."""
    raw = R["_raw"]
    for k in ("folder", "usage", "name", "type"):
        if r.get(k) not in (None, "", {}, []):
            if R.get(k) in (None, "", {}, []):
                R[k] = r[k]
            elif k != "usage" and str(R[k]).strip().lower() != str(r[k]).strip().lower():
                merge_value(m, R, k, r[k], src, R["id"], f"Report {R['name']}")
    def merge_list(key, ident, label, compare):
        have = raw.setdefault(key, [])
        index = {str(x.get(ident) or x.get("name")): x for x in have if isinstance(x, dict)}
        for x in r.get(key) or []:
            if not isinstance(x, dict):
                continue
            k = str(x.get(ident) or x.get("name"))
            cur = index.get(k)
            if cur is None:
                have.append(json.loads(json.dumps(x)))
                index[k] = have[-1]
                continue
            for f in compare:
                a, b = cur.get(f), x.get(f)
                if b in (None, "", [], {}):
                    continue
                if a in (None, "", [], {}):
                    cur[f] = b
                elif json.dumps(a, sort_keys=True) != json.dumps(b, sort_keys=True):
                    alt = R.setdefault("alternatives", {}).setdefault(f"{key}/{k}/{f}", [])
                    if not any(y["value"] == b for y in alt):
                        alt.append({"value": b, "source": src})
                        m.find("warning", "source_disagreement", f"Report {R['name']}: {label} {k} '{f}' differs "
                               "between sources. The first is kept; the other is under alternatives.", [R["id"]])
    merge_list("dataProviders", "id", "data provider", ("name", "dataSourceId", "querySpecification", "queryPlan",
                                                         "customSql", "promptValues"))
    merge_list("variables", "id", "variable", ("name", "qualification", "formula"))
    tabs = raw.setdefault("reports", [])
    tindex = {str(t.get("id") or t.get("name")): t for t in tabs if isinstance(t, dict)}
    for t in r.get("reports") or []:
        k = str(t.get("id") or t.get("name"))
        if k not in tindex:
            tabs.append(json.loads(json.dumps(t)))
            continue
        bl = tindex[k].setdefault("blocks", [])
        bids = {str(b.get("id")) for b in bl}
        bl += [json.loads(json.dumps(b)) for b in t.get("blocks") or [] if str(b.get("id")) not in bids]
    for k in ("constructs_intended",):
        if r.get(k):
            raw[k] = uniq((raw.get(k) or []) + list(r[k]))


# =============================================================================================== resolve + dedupe
def build(m: Model, inp: Inputs, root: pathlib.Path, warnings: list) -> dict:
    out = OrderedDict()
    out["schema"] = SCHEMA
    out["tool"] = {"name": TOOL, "version": VERSION, "generated_at": now(),
                   "folder": str(root), "python": sys.version.split()[0]}
    tables, columns, joins, contexts, objects, prompts, lovs, hiers = [], [], [], [], [], [], [], []
    rules: "OrderedDict[str, dict]" = OrderedDict()
    edges: list[dict] = []
    edge_seen = set()

    def edge(a, rel, b, **extra):
        if not a or not b:
            return
        k = (a, rel, b)
        if k in edge_seen:
            return
        edge_seen.add(k)
        edges.append({"from": a, "rel": rel, "to": b, **extra})

    family = {"object_restriction": "where", "predefined_filter": "where"}   # both are a WHERE added to SQL

    def rule(rtype, name, logic, applies_to, universe=None, src=None, **extra):
        k = f"{family.get(rtype, rtype)}|{norm_sql(logic) if rtype not in ('context', 'aggregate_awareness') else logic}"
        R = rules.get(k)
        if R is not None and R["type"] != rtype:
            R["also_used_as"] = uniq((R.get("also_used_as") or []) + [rtype])
        if R is None:
            R = rules[k] = {"id": f"rule:{rtype}/{slug(name)}", "type": rtype, "name": name, "logic": logic,
                            "applies_to": [], "universes": [], "names": [], **extra, "sources": []}
            ids = {x["id"] for x in rules.values() if x is not R}
            if R["id"] in ids:
                R["id"] += f"_{h8(k)}"
        R["applies_to"] = uniq(R["applies_to"] + list(applies_to or []))
        if universe:
            R["universes"] = uniq(R["universes"] + [universe])
        R["names"] = uniq(R["names"] + [name])
        if src:
            for s in (src if isinstance(src, list) else [src]):
                add_source(R, s)
        return R["id"]

    obj_by_univ_name: dict[tuple[str, str], list[dict]] = defaultdict(list)
    obj_by_univ_boid: dict[tuple[str, str], dict] = {}
    all_objects: list[dict] = []

    for ukey, U in m.universes.items():
        uid = U["id"]
        # ---- tables (+ tables only seen in object SQL, marked inferred)
        for name, T in U["_tables"].items():
            T["target_table"] = U["_mapping"].get(name) or U["_mapping"].get(T.get("alias_of") or "")
            cols = list(T.pop("_cols").values())
            for c in cols:
                c["table"] = T["id"]
                if c["name"] in T["primary_key"]:
                    c["is_key"] = True
            T["columns"] = [c["id"] for c in cols]
            columns += cols
            if T.get("alias_of"):
                base = U["_tables"].get(T["alias_of"])
                edge(T["id"], "ALIAS_OF", base["id"] if base else f"table:{ukey}/{T['alias_of']}")
            if T.get("sql"):
                T["reads_tables"] = [f"table:{ukey}/{t}" for t in uniq(_derived_tables(T["sql"]))]
                for t in T["reads_tables"]:
                    edge(T["id"], "DERIVED_FROM", t)
                rule("derived_table", T["name"], " ".join(T["sql"].split()), [T["id"]], uid, T["sources"])
            if U.get("connection"):
                edge(T["id"], "IN_CONNECTION", U["connection"])
            edge(T["id"], "IN_UNIVERSE", uid)
            T = {k: v for k, v in T.items() if v not in (None, [], {}) or k in ("columns",)}
            tables.append(T)
        # ---- joins
        ctx_of_join = defaultdict(list)
        for X in U["_contexts"].values():
            for k in X["_join_keys"]:
                ctx_of_join[k].append(X["id"])
        for k, J in U["_joins"].items():
            pj = parse_join(J["expression"])
            card = CARD.get(str(J.get("cardinality") or "").upper().replace(" ", "").replace("..", "-"))
            J.update({"kind": pj["kind"], "operator": pj["operator"],
                      "left_table": f"table:{ukey}/{pj['left_table']}" if pj["left_table"] else None,
                      "right_table": f"table:{ukey}/{pj['right_table']}" if pj["right_table"] else None,
                      "column_pairs": [{"left": f"column:{ukey}/{p['left']['table']}.{p['left']['column']}",
                                        "right": f"column:{ukey}/{p['right']['table']}.{p['right']['column']}"}
                                       for p in pj["pairs"]],
                      "extra_predicates": pj["extra_predicates"] or None,
                      "cardinality_label": card, "contexts": ctx_of_join.get(k, [])})
            if not J.get("cardinality"):
                m.find("warning", "join_without_cardinality", f"Join {J['expression']} has no cardinality.",
                       [J["id"]])
            for side in ("left_table", "right_table"):
                tn = (J.get(side) or "").split("/", 1)[-1]
                if J.get(side) and tn not in U["_tables"] and U["_tables"]:
                    m.find("warning", "join_on_unknown_table", f"Join {J['expression']} uses table {tn}, which "
                           "isn't in the data foundation.", [J["id"]])
            J["rules"] = []
            if pj["kind"] in ("theta", "complex", "self_restriction"):
                J["rules"].append(rule("join_condition", f"{pj['left_table']} {pj['operator'] or ''} "
                                       f"{pj['right_table'] or ''}".strip(), J["expression"], [J["id"]], uid,
                                       J["sources"], note="Not a key equality: range/theta or complex join."))
            if J.get("outer"):
                J["rules"].append(rule("outer_join", J["expression"], J["expression"], [J["id"]], uid, J["sources"],
                                       note="Outer join: rows without a match are kept"
                                            + (f" on the {J['outer_side']} side." if J.get("outer_side") else ".")))
            if J.get("shortcut"):
                J["rules"].append(rule("shortcut_join", J["expression"], J["expression"], [J["id"]], uid,
                                       J["sources"], note="Shortcut join: an optional short path the SQL "
                                                          "generator may take instead of the full join path."))
            edge(J["left_table"], "JOINS", J["right_table"], via=J["id"])
            J = {kk: vv for kk, vv in J.items() if vv not in (None, [], {})}
            joins.append(J)
        for X in U["_contexts"].values():
            X["joins"] = [U["_joins"][k]["id"] for k in X.pop("_join_keys") if k in U["_joins"]]
            unresolved = X.pop("_unresolved", None)
            if unresolved:
                m.find("warning", "context_unknown_join", f"Context {X['name']} lists joins that aren't in the "
                       f"data foundation: {', '.join(unresolved)}.", [X["id"]])
            X["rule"] = rule("context", X["name"], " AND ".join(sorted(
                U["_joins"][k2]["expression"] for k2 in U["_joins"] if U["_joins"][k2]["id"] in X["joins"])),
                [X["id"]], uid, X["sources"], note="Query path: the SQL generator only combines the joins of one "
                                                   "context in one statement (loops are resolved this way).")
            contexts.append(X)
        # ---- objects
        for O in U["_items"].values():
            obj_by_univ_name[(uid, nkey(O["name"]))].append(O)
            for b in O["bo_ids"]:
                obj_by_univ_boid[(uid, b)] = O
            all_objects.append(O)
        for L in U["_lov"].values():
            lovs.append(L)
        for P in U["_prompts"].values():
            prompts.append(P)

    # second pass on objects (needs every object for @Select)
    prompt_index: dict[tuple[str, str], dict] = {(P["universe"], nkey(P["text"] or P["name"])): P for P in prompts}
    for O in all_objects:
        uid = O["universe"]
        U = next(x for x in m.universes.values() if x["id"] == uid)
        ukey = U["key"]
        sel, wh = O.get("select") or "", O.get("where") or ""
        refs = col_refs(sel + " " + wh)
        O["columns"] = uniq(f"column:{ukey}/{t}.{c}" for t, c in refs)
        O["tables"] = uniq(f"table:{ukey}/{t}" for t, _ in refs)
        for t, _ in refs:
            if U["_tables"] and t not in U["_tables"]:
                m.find("warning", "object_uses_unknown_table", f"Object '{O['name']}' reads {t}, which isn't in "
                       "the data foundation.", [O["id"]])
        if not U["_tables"] and refs:
            O["tables_inferred_from_sql"] = True
        O["aggregation"] = aggregation(sel, O.get("projection")) if O["type"].lower() == "measure" else None
        O["references"] = []
        for mm in list(_SELECT_REF.finditer(sel + " " + wh)) + list(_WHERE_REF.finditer(sel + " " + wh)):
            target = mm.group(1).replace("/", "\\")
            tname = target.split("\\")[-1]
            tfold = target.split("\\")[0] if "\\" in target else ""
            cands = [x for x in obj_by_univ_name.get((uid, nkey(tname)), [])
                     if not tfold or nkey(x.get("folder")) == nkey(tfold) or nkey(tfold) in nkey(x.get("folder"))]
            if cands:
                O["references"].append(cands[0]["id"])
                edge(O["id"], "REFERENCES", cands[0]["id"])
            else:
                m.find("warning", "unresolved_reference", f"Object '{O['name']}' refers to {mm.group(0)}, which "
                       "isn't in the business layer.", [O["id"]])
        O["references"] = uniq(O["references"])
        O["variables"] = uniq(_VARIABLE.findall(sel + " " + wh)) or None
        O["rules"] = []
        aa = aggregate_aware(sel)
        if aa:
            O["rules"].append(rule("aggregate_awareness", O["name"], " | ".join(aa), [O["id"]], uid, O["sources"],
                                   alternatives_in_order=aa,
                                   note="@Aggregate_Aware: the first expression whose tables are compatible with "
                                        "the query is used (most aggregated first)."))
        if wh and O["type"].lower() != "filter":
            O["rules"].append(rule("object_restriction", O["name"], wh, [O["id"]], uid, O["sources"],
                                   note="WHERE clause added to every query that uses this object."))
        if O["type"].lower() == "filter":
            O["rules"].append(rule("predefined_filter", O["name"], wh or sel, [O["id"]], uid, O["sources"],
                                   description=O.get("description")))
        for p in prompts_in(sel + " " + wh):
            key = (uid, nkey(p["text"]))
            P = prompt_index.get(key)
            if P is None:
                pname = p["text"] or "prompt"
                P = {"id": f"prompt:{ukey}/{slug(pname)}", "universe": uid, "name": pname, "bo_ids": [],
                     "text": p["text"], "datatype": p["datatype"], "multi": p["multi"], "optional": p["optional"],
                     "constrained": p["constrained"], "persistent": p["persistent"], "defaults": p.get("defaults"),
                     "lov_reference": p["lov"], "defined_in": "object_sql", "sources": list(O["sources"])}
                prompts.append(P)
                prompt_index[key] = P
            else:
                for kk in ("datatype", "multi", "optional", "constrained", "persistent"):
                    if P.get(kk) is None and p.get(kk) is not None:
                        P[kk] = p[kk]
                if p["lov"] and not P.get("lov_reference"):
                    P["lov_reference"] = p["lov"]
            P.setdefault("used_by", [])
            P["used_by"] = uniq(P["used_by"] + [O["id"]])
            edge(O["id"], "PROMPTS_WITH", P["id"])
        for c in O["columns"]:
            edge(O["id"], "READS_COLUMN", c)
        if not O.get("description"):
            m.find("info", "missing_description", f"Object '{O['name']}' has no description.", [O["id"]])
        if O["type"].lower() != "filter" and not sel:
            m.find("warning", "object_without_sql", f"Object '{O['name']}' has no SELECT in any input (names-only "
                   "source such as REST or Starschema); add the SDK universe.json or universe PDFs.", [O["id"]])
        edge(O["id"], "IN_UNIVERSE", uid)

    for P in prompts:
        if str(P.get("bound_object") or "").startswith("object:"):
            edge(P["id"], "BOUND_TO", P["bound_object"])
        P["rule"] = rule("prompt", P["name"], f"{P.get('text') or P['name']} ({P.get('datatype') or '?'}"
                         f"{', multi' if P.get('multi') else ''}{', optional' if P.get('optional') else ''})",
                         [P["id"]] + (P.get("used_by") or []), P["universe"], P.get("sources"),
                         defaults=P.get("defaults"))

    for U in m.universes.values():
        for H in U["_hier"].values():
            lv = H.pop("_levels")
            H["levels"] = lv
            for a, b in zip(lv, lv[1:]):
                edge(a, "DRILLS_TO", b, hierarchy=H["id"])
            hiers.append(H)
        for S in U["_security"].values():
            tname = _strip_ident(S.get("table") or "")
            rule("row_security", S["name"], S.get("where") or "", [f"table:{U['key']}/{tname}"] if tname else [],
                 U["id"], S["sources"], groups=S.get("groups") or None, profile_type=S.get("type"))

    # ---- concepts: one per meaning
    concepts: "OrderedDict[str, dict]" = OrderedDict()
    for O in all_objects:
        t = O["type"].lower()
        kind = "filter" if t == "filter" else ("measure" if t == "measure" else
                                               "attribute" if t in ("attribute", "detail") else "dimension")
        definition = norm_sql(O.get("where") if kind == "filter" else O.get("select"))
        if not definition:
            definition = f"(no sql) {nkey(O['name'])}"          # names only: the name is all we know
        key = f"{kind}|{definition}|{norm_sql(O.get('where')) if kind != 'filter' else ''}|" \
              f"{(O.get('projection') or '').lower() if kind == 'measure' and not O.get('projection_assumed') else ''}"
        C = concepts.get(key)
        if C is None:
            C = concepts[key] = {"id": None, "name": O["name"], "kind": kind,
                                 "definition": {"select": O.get("select"), "where": O.get("where"),
                                                "aggregation": O.get("aggregation"),
                                                "projection": O.get("projection")},
                                 "description": O.get("description"), "datatype": O.get("datatype"),
                                 "synonyms": [], "objects": [], "universes": [], "tables": [], "columns": [],
                                 "rules": [], "folders": []}
        C["objects"].append(O["id"])
        C["universes"] = uniq(C["universes"] + [O["universe"]])
        C["tables"] = uniq(C["tables"] + O["tables"])
        C["columns"] = uniq(C["columns"] + O["columns"])
        C["rules"] = uniq(C["rules"] + O["rules"])
        C["folders"] = uniq(C["folders"] + [O.get("folder")])
        if nkey(O["name"]) != nkey(C["name"]):
            C["synonyms"] = uniq(C["synonyms"] + [O["name"]])
        if not C.get("description") and O.get("description"):
            C["description"] = O["description"]
        elif O.get("description") and C["description"] and O["description"].strip() != C["description"].strip():
            C.setdefault("other_descriptions", [])
            if O["description"] not in C["other_descriptions"]:
                C["other_descriptions"].append(O["description"])
        O["_concept_key"] = key
    used_ids = set()
    by_name = defaultdict(list)
    for key, C in concepts.items():
        base = f"concept:{C['kind']}/{slug(C['name'])}"
        cid = base
        n = 2
        while cid in used_ids:
            cid = f"{base}_{n}"
            n += 1
        used_ids.add(cid)
        C["id"] = cid
        by_name[nkey(C["name"])].append(C)
        for s in C["synonyms"]:
            by_name[nkey(s)].append(C)
        if len(C["objects"]) > 1:
            same_u = len(C["universes"]) == 1
            m.find("info", "shared_definition" if not same_u else "duplicate_definition",
                   f"{len(C['objects'])} business objects share one definition ({C['name']}"
                   f"{', synonyms: ' + ', '.join(C['synonyms']) if C['synonyms'] else ''})"
                   + (" in one universe: a likely duplicate." if same_u else " across universes: kept as one "
                      "concept."), C["objects"])
    for nm, cs in by_name.items():
        cs = list({c["id"]: c for c in cs}.values())
        named_only = [c for c in cs if not (c["definition"].get("select") or c["definition"].get("where"))]
        cs = [c for c in cs if c not in named_only]
        for c in named_only:                 # names only (no SQL): can't tell, so say so instead of a conflict
            others = [x["id"] for x in cs + named_only if x is not c]
            if others:
                c["possibly_same_as"] = uniq((c.get("possibly_same_as") or []) + others)
                m.find("info", "name_only_match", f"'{c['name']}' has no SQL in the inputs; it may mean the same as "
                       f"{', '.join(others)}. Add its SQL to decide.", [c["id"]] + others)
        if len(cs) > 1:
            for c in cs:
                c["conflicts_with"] = uniq((c.get("conflicts_with") or []) + [x["id"] for x in cs if x is not c])
            m.find("warning", "conflict", f"'{cs[0]['name']}' has {len(cs)} different definitions: "
                   + "; ".join(f"{c['id']} = {(c['definition'].get('select') or c['definition'].get('where') or '?')[:80]}"
                               for c in cs) + ". They are kept apart; pick the right one per use.",
                   [c["id"] for c in cs])
    for O in all_objects:
        O["concept"] = concepts[O.pop("_concept_key")]["id"]
        edge(O["id"], "MEANS", O["concept"])

    # ---- reports
    calcs: "OrderedDict[str, dict]" = OrderedDict()
    reports_out = []
    used_objects = set()
    concept_by_name = {}
    for C in concepts.values():
        for n in [C["name"]] + C["synonyms"]:
            concept_by_name.setdefault(nkey(n), C["id"])
    univ_lookup = {}
    for U in m.universes.values():
        for k in [U["key"], nkey(U["name"]), U.get("cuid")] + U["bo_ids"]:
            if k:
                univ_lookup[str(k)] = U
                univ_lookup[nkey(k)] = U
    for R in m.reports.values():
        r = R.pop("_raw")
        default_u = R.pop("_universe")
        dps = []
        for dp in r.get("dataProviders") or []:
            ds = str(dp.get("dataSourceId") or "")
            U = univ_lookup.get(ds) or univ_lookup.get(nkey(ds)) or (
                next((x for x in m.universes.values() if x["id"] == default_u), None) if default_u else None)
            uid = U["id"] if U else None
            qs = dp.get("querySpecification") or {}
            objs = []
            for oid in qs.get("resultObjects") or []:
                O = obj_by_univ_boid.get((uid, str(oid))) if uid else None
                if O is None and uid:
                    O = next(iter(obj_by_univ_name.get((uid, nkey(oid)), [])), None)
                if O:
                    objs.append(O["id"])
                    used_objects.add(O["id"])
                else:
                    objs.append(f"unknown:{oid}")
                    m.find("error", "unknown_object", f"{R['name']} / {dp.get('name') or dp.get('id')} uses object "
                           f"{oid}, which isn't in universe {ds or '?'}.", [R["id"]])
            conds, filt_rules, prm = [], [], []
            for c in ((qs.get("filters") or {}).get("conditions")) or []:
                if "predefinedFilter" in c:
                    O = obj_by_univ_boid.get((uid, str(c["predefinedFilter"]))) if uid else None
                    if O:
                        used_objects.add(O["id"])
                        filt_rules += O["rules"]
                    else:
                        conds.append({"predefined_filter": c["predefinedFilter"], "resolved": False})
                    continue
                O = obj_by_univ_boid.get((uid, str(c.get("object")))) if uid else None
                cond = {"object": O["id"] if O else c.get("object"), "operator": c.get("operator"),
                        "values": c.get("values"), "prompt": None}
                if c.get("prompt"):
                    P = next((p for p in prompts if p["universe"] == uid and str(c["prompt"]) in p.get("bo_ids", [])),
                             None)
                    cond["prompt"] = P["id"] if P else c["prompt"]
                    prm.append(cond["prompt"])
                if O:
                    used_objects.add(O["id"])
                pn = next((p["name"] for p in prompts if p["id"] == cond["prompt"]), c.get("prompt"))
                logic = f"[{O['name'] if O else c.get('object')}] {c.get('operator')} " + (
                    f"@Prompt('{pn}')" if c.get("prompt") else json.dumps(c.get("values")))
                filt_rules.append(rule("report_filter", f"{O['name'] if O else c.get('object')} "
                                       f"{c.get('operator')}", logic, [R["id"]], uid, R["sources"]))
                conds.append(cond)
            stmts = []
            for i, sql in enumerate((dp.get("queryPlan") or {}).get("statements") or []):
                st_tables = uniq(_derived_tables(sql))
                aliases = set(st_tables) | {a.upper() for a in re.findall(
                    r"\b(?:FROM|JOIN|,)\s*(?:[\w$#\"]+\.)*[\w$#\"]+\s+(?:AS\s+)?([A-Za-z_][\w$#]*)", sql or "", re.I)}
                refs = [(t, c) for t, c in col_refs(sql) if t in aliases and c not in set(st_tables)]
                stmts.append({"index": i + 1, "sql": sql, "tables": st_tables,
                              "columns": uniq(f"{t}.{c}" for t, c in refs)})
                for t in st_tables:
                    if uid:
                        edge(dpid_of(R, dp), "SQL_READS", f"table:{U['key']}/{t}")
            if not stmts:
                m.find("warning", "missing_sql", f"{R['name']} / {dp.get('name') or dp.get('id')}: no generated SQL "
                       "captured.", [R["id"]])
            dpid = dpid_of(R, dp)
            dps.append({k: v for k, v in {
                "id": dpid, "name": dp.get("name"), "universe": uid, "source_type": dp.get("dataSourceType"),
                "objects": objs, "conditions": conds or None, "rules": uniq(filt_rules) or None,
                "prompts": uniq(prm) or None, "prompt_values": dp.get("promptValues") or None,
                "custom_sql": dp.get("customSql") or None, "sql_statements": stmts}.items() if v is not None})
            edge(R["id"], "HAS_QUERY", dpid)
            if uid:
                edge(dpid, "QUERIES", uid)
            for o in objs:
                edge(dpid, "USES", o)
            for ru in filt_rules:
                edge(dpid, "FILTERED_BY", ru)
        var_ids = []
        for v in r.get("variables") or []:
            f = v.get("formula") or ""
            q = v.get("qualification") or "Measure"
            k = f"{q.lower()}|{norm_formula(f)}"
            Cc = calcs.get(k)
            if Cc is None:
                Cc = calcs[k] = {"id": None, "name": v.get("name"), "qualification": q, "formula": f,
                                 "functions": webi_functions(f), "references": webi_refs(f),
                                 "conditional_or_contextual": bool(WEBI_CONDITIONAL.search(f)),
                                 "synonyms": [], "used_in": [], "sources": []}
            if nkey(v.get("name")) != nkey(Cc["name"]):
                Cc["synonyms"] = uniq(Cc["synonyms"] + [v.get("name")])
            Cc["used_in"] = uniq(Cc["used_in"] + [R["id"]])
            for s in R["sources"]:
                add_source(Cc, s)
            var_ids.append(k)
        blocks = []
        for tab in r.get("reports") or []:
            for blk in tab.get("blocks") or []:
                blocks.append({"report_tab": tab.get("name"), "id": blk.get("id"), "type": blk.get("type"),
                               "axes": blk.get("axes"), "measures": blk.get("measures"),
                               **{k: blk[k] for k in ("filters", "sorts", "breaks", "ranking") if blk.get(k)}})
        R.update({"data_providers": dps, "_var_keys": var_ids, "blocks": blocks or None,
                  "constructs": r.get("constructs_intended") or None})
        reports_out.append(R)
    # calculation ids, conflicts, references
    cused = set()
    cby_name = defaultdict(list)
    for k, Cc in calcs.items():
        base = f"calc:{slug(Cc['name'])}"
        cid, n = base, 2
        while cid in cused:
            cid, n = f"{base}_{n}", n + 1
        cused.add(cid)
        Cc["id"] = cid
        cby_name[nkey(Cc["name"])].append(Cc)
    for nm, cs in cby_name.items():
        if len(cs) > 1:
            for c in cs:
                c["conflicts_with"] = [x["id"] for x in cs if x is not c]
            m.find("warning", "conflict", f"Report variable '{cs[0]['name']}' has {len(cs)} different formulas: "
                   + "; ".join(f"{c['id']} = {c['formula'][:80]}" for c in cs) + ".", [c["id"] for c in cs])
    calc_by_name = defaultdict(list)
    for c in calcs.values():
        for n in [c["name"]] + c["synonyms"]:
            calc_by_name[nkey(n)].append(c)
    concepts_by_name = defaultdict(list)
    for C in concepts.values():
        for n in [C["name"]] + C["synonyms"]:
            concepts_by_name[nkey(n)].append(C["id"])
    obj_concept = {O["id"]: O["concept"] for O in all_objects}
    report_concepts = {R["id"]: {obj_concept.get(o) for dp in R["data_providers"] for o in dp["objects"]}
                       for R in reports_out}
    for Cc in calcs.values():
        refs_out = []
        in_reports = set().union(*[report_concepts.get(r_, set()) for r_ in Cc["used_in"]]) if Cc["used_in"] else set()
        for ref in Cc["references"]:
            cands = [c["id"] for c in calc_by_name.get(nkey(ref), []) if set(c["used_in"]) & set(Cc["used_in"])]
            if not cands:
                cands = [x for x in concepts_by_name.get(nkey(ref), []) if x in in_reports] or \
                        concepts_by_name.get(nkey(ref), [])
            row = {"name": ref, "ref": cands[0] if cands else f"unresolved:{ref}"}
            if len(cands) > 1:
                row["ambiguous"] = cands
            refs_out.append(row)
        Cc["references"] = refs_out
        for x in Cc["references"]:
            if not x["ref"].startswith("unresolved:"):
                edge(Cc["id"], "REFERENCES", x["ref"])
        if Cc["conditional_or_contextual"]:
            Cc["rule"] = rule("report_calculation", Cc["name"], Cc["formula"], Cc["used_in"], None, Cc["sources"],
                              note="Web Intelligence formula with conditional or context logic.")
    for R in reports_out:
        R["variables"] = uniq(calcs[k]["id"] for k in R.pop("_var_keys")) or None
        for v in R["variables"] or []:
            edge(R["id"], "DEFINES", v)

    if reports_out:
        for O in all_objects:
            if O["id"] not in used_objects:
                O["used_by_reports"] = False
        n_unused = sum(1 for O in all_objects if O.get("used_by_reports") is False)
        if n_unused:
            m.find("info", "unused_objects", f"{n_unused} business objects aren't used by any report in the "
                   "inputs (only the reports provided were checked).",
                   [O["id"] for O in all_objects if O.get("used_by_reports") is False][:200])

    # ---- graph checks: tables with no join, loops not covered by contexts
    for U in m.universes.values():
        jt = defaultdict(set)
        for J in joins:
            if J["universe"] == U["id"] and J.get("left_table") and J.get("right_table"):
                jt[J["left_table"]].add(J["right_table"])
                jt[J["right_table"]].add(J["left_table"])
        for T in tables:
            if T["universe"] == U["id"] and T["id"] not in jt and len(U["_tables"]) > 1 and U["_joins"]:
                m.find("warning", "isolated_table", f"Table {T['name']} has no join.", [T["id"]])
        n_e = sum(1 for J in joins if J["universe"] == U["id"] and J.get("left_table") and J.get("right_table")
                  and J.get("kind") == "equi" and not J.get("shortcut"))
        n_v = len(jt)
        comps = _components(jt)
        cycles = n_e - n_v + comps
        if cycles > 0:
            m.find("info" if U["_contexts"] else "warning", "loops",
                   f"Universe {U['name']}: the join graph has {cycles} independent loop(s); "
                   + ("contexts are defined to resolve them." if U["_contexts"] else
                      "no contexts are defined, so queries may return wrong results."), [U["id"]])
        # fan / chasm trap candidates: a table on the one side of two or more one-to-many joins
        many_side = defaultdict(list)
        for J in joins:
            if J["universe"] != U["id"] or J.get("kind") != "equi":
                continue
            lab = J.get("cardinality_label")
            if lab == "many_to_one":
                many_side[J["right_table"]].append(J["left_table"])
            elif lab == "one_to_many":
                many_side[J["left_table"]].append(J["right_table"])
        for one, manys in many_side.items():
            if len(set(manys)) >= 2:
                m.find("info", "chasm_trap_candidate", f"{one.split('/')[-1]} is on the one side of joins to "
                       f"{', '.join(sorted(x.split('/')[-1] for x in set(manys)))}: measures from these tables in "
                       "one query need separate SQL (contexts or multiple statements).", [one] + sorted(set(manys)))

    # ---- assemble
    ulist = []
    for U in m.universes.values():
        ulist.append({k: v for k, v in U.items() if not k.startswith("_") and v not in (None, [], {})} | {
            "counts": {"tables": len(U["_tables"]), "joins": len(U["_joins"]), "contexts": len(U["_contexts"]),
                       "objects": len(U["_items"]), "prompts": sum(1 for p in prompts if p["universe"] == U["id"]),
                       "hierarchies": len(U["_hier"]), "row_security": len(U["_security"])},
            "layers": {"data_foundation": bool(U["_joins"] or any(not t.get("inferred")
                                                                  for t in U["_tables"].values())),
                       "tables_inferred_from_object_sql": sum(1 for t in U["_tables"].values() if t.get("inferred")),
                       "business_layer": bool(U["_items"]),
                       "object_sql": any(o.get("select") or o.get("where") for o in U["_items"].values())}})
        if U.get("connection"):
            edge(U["id"], "USES_CONNECTION", U["connection"])

    for O in all_objects:
        for kk in list(O):
            if O[kk] in (None, [], {}) and kk not in ("rules",):
                del O[kk]
        objects.append(O)

    repo = repository_section(inp, m, edge)
    crystal = crystal_section(inp, edge)
    out["inputs"] = {"files": inp.files, "native_sap_files": inp.native, "warnings": warnings or None}
    out["summary"] = OrderedDict([
        ("universes", len(ulist)), ("connections", len(m.connections)), ("tables", len(tables)),
        ("columns", len(columns)), ("joins", len(joins)), ("contexts", len(contexts)),
        ("business_objects", len(objects)), ("concepts", len(concepts)), ("prompts", len(prompts)),
        ("lists_of_values", len(lovs)), ("hierarchies", len(hiers)), ("rules", len(rules)),
        ("reports", len(reports_out)), ("calculations", len(calcs)), ("lineage_edges", len(edges)),
        ("repository_objects", sum(len(v) for v in (repo or {}).values() if isinstance(v, list))),
        ("crystal_reports", len(crystal or [])), ("native_sap_files", len(inp.native)),
        ("findings", None)])
    out["completeness"] = completeness(m, inp, ulist, reports_out, repo)
    out["universes"] = ulist
    out["connections"] = list(m.connections.values())
    out["tables"] = tables
    out["columns"] = columns
    out["joins"] = joins
    out["contexts"] = contexts
    out["concepts"] = list(concepts.values())
    out["business_objects"] = objects
    out["prompts"] = [{k: v for k, v in p.items() if v not in (None, [], {})} for p in prompts]
    out["lists_of_values"] = lovs
    out["hierarchies"] = hiers
    out["rules"] = list(rules.values())
    out["reports"] = [{k: v for k, v in R.items() if v not in (None, [], {})} for R in reports_out]
    out["calculations"] = list(calcs.values())
    out["crystal_reports"] = crystal
    out["repository"] = repo
    out["lineage"] = edges
    sev = {"error": 0, "warning": 1, "info": 2}
    m.findings.sort(key=lambda f: (sev.get(f["severity"], 3), f["code"]))
    out["findings"] = m.findings
    out["summary"]["findings"] = {s: sum(1 for f in m.findings if f["severity"] == s) for s in sev}
    out["glossary_index"] = sorted(
        [{"term": n, "ref": C["id"], "kind": C["kind"]} for C in concepts.values() for n in [C["name"]] + C["synonyms"]]
        + [{"term": n, "ref": c["id"], "kind": "calculation"} for c in calcs.values() for n in [c["name"]] + c["synonyms"]],
        key=lambda x: (x["term"].lower(), x["ref"]))
    return out


def dpid_of(R, dp) -> str:
    return f"{R['id']}/dp/{slug(dp.get('id') or dp.get('name'), True)}"


def _derived_tables(sql) -> list[str]:
    s = _strings_blanked(sql or "")
    s = re.sub(r"\b(EXTRACT|TRIM|SUBSTRING|POSITION|OVERLAY)\s*\(([^()]*?)\bFROM\b", r"\1(\2 _FROM_ ", s, flags=re.I)
    out = []
    for m in re.finditer(r"\b(?:FROM|JOIN)\s+([^;]+?)(?=\bWHERE\b|\bGROUP\b|\bORDER\b|\bHAVING\b|\bUNION\b|\)|$)",
                         s, re.I | re.S):
        for part in re.split(r",|\bJOIN\b", m.group(1), flags=re.I):
            part = re.sub(r"\b(INNER|LEFT|RIGHT|FULL|OUTER|CROSS)\b", " ", part, flags=re.I).strip()
            part = re.split(r"\bON\b", part, flags=re.I)[0].strip()
            tok = part.split()
            if tok and not tok[0].startswith("("):
                out.append(_strip_ident(tok[0].split(".")[-1]))
    return uniq(out)


def _components(adj) -> int:
    seen, n = set(), 0
    for v in adj:
        if v in seen:
            continue
        n += 1
        stack = [v]
        while stack:
            x = stack.pop()
            if x in seen:
                continue
            seen.add(x)
            stack += list(adj[x] - seen)
    return n


def repository_section(inp: Inputs, m: Model, edge) -> dict | None:
    if not inp.repo_tables and not inp.usage and not inp.security:
        return None
    rep = OrderedDict()
    for name, rows in inp.repo_tables.items():
        if name in ("edges",):
            continue
        seen, out = set(), []
        for r in rows:
            r = {k: v for k, v in r.items() if v not in ("", None)}
            key = r.get("id") or r.get("si_id") or r.get("cuid") or json.dumps(r, sort_keys=True)
            if (name, key) in seen:
                continue
            seen.add((name, key))
            out.append(r)
        rep[name] = out
    if inp.repo_tables.get("edges"):
        for e in inp.repo_tables["edges"]:
            edge(f"bo:{e.get('src_type')}:{e.get('src_id')}", e.get("rel") or "RELATED",
                 f"bo:{e.get('dst_type')}:{e.get('dst_id')}", source="repository scan")
    if inp.security and "security" not in rep:
        rep["security"] = inp.security
    if inp.usage and "usage" not in rep:
        rep["usage"] = inp.usage
    return rep


def crystal_section(inp: Inputs, edge) -> list | None:
    seen, out = set(), []
    for r in inp.crystal:
        key = str(r.get("cuid") or r.get("id") or r.get("name"))
        if key in seen:
            continue
        seen.add(key)
        rid = f"crystal:{slug(key, True)}"
        rec = {"id": rid, "bo_id": r.get("id"), "cuid": r.get("cuid"), "name": r.get("name"), "path": r.get("path"),
               "tables": r.get("tables") or [], "links": r.get("links") or [], "formulas": r.get("formulas") or [],
               "parameters": r.get("parameters") or [], "commands": r.get("commands") or [],
               "record_selection": r.get("selection") or r.get("recordSelection") or None,
               "groups": r.get("groups") or [], "subreports": r.get("subreports") or [],
               "source": r.get("_origin")}
        for t in rec["tables"]:
            if isinstance(t, dict) and t.get("name"):
                edge(rid, "READS_TABLE", f"physical:{(t.get('qualifier') + '.') if t.get('qualifier') else ''}"
                                         f"{t['name']}")
        out.append({k: v for k, v in rec.items() if v not in (None, [], {})})
    return out or None


def completeness(m: Model, inp: Inputs, ulist, reports, repo) -> list[dict]:
    rows = []

    def add(area, layer, status, count, source, how=""):
        rows.append({"area": area, "layer": layer, "status": status, "count": count, "source": source,
                     "how_to_complete": how or None})
    for U in ulist:
        a = f"Universe {U['name']}"
        L = U["layers"]
        src = "; ".join(uniq(e.get("method") or "" for e in U.get("extraction", [])))
        add(a, "Data Foundation (tables, columns, joins, contexts)", "captured" if L["data_foundation"] else "missing",
            U["counts"]["tables"] - L["tables_inferred_from_object_sql"], src,
            "" if L["data_foundation"] else "Add the Data Foundation: run the Semantic Layer SDK extractor "
            "(universe.json), or for IDT add the Data Foundation PDF (Save As on the .dfx); for UDT print the "
            "universe with tables and joins.")
        add(a, "Business Layer (folders, dimensions, measures, filters)", "captured" if L["business_layer"]
            else "missing", U["counts"]["objects"], src,
            "" if L["business_layer"] else "Add the Business Layer PDF (IDT .blx Save As) or the universe.json.")
        add(a, "Object SQL (SELECT / WHERE of every object)", "captured" if L["object_sql"] else "missing",
            sum(1 for o in m.universes[U["key"]]["_items"].values() if o.get("select") or o.get("where")), src,
            "" if L["object_sql"] else "The source held names only (REST or Starschema). Add the SDK universe.json "
            "or universe PDFs.")
        add(a, "Joins with cardinality", "captured" if U["counts"]["joins"] and not any(
            f["code"] == "join_without_cardinality" and any(r.startswith(f"join:{U['key']}/") for r in f["refs"])
            for f in m.findings) else ("partial" if U["counts"]["joins"] else "missing"), U["counts"]["joins"], src,
            "Set cardinalities in IDT/Designer (Detect cardinalities) and extract again." if U["counts"]["joins"]
            else "")
        add(a, "Connection", "captured" if U.get("connection") else "missing", 1 if U.get("connection") else 0, src,
            "" if U.get("connection") else "The connection comes with the SDK universe.json or the repository "
                                           "scan.")
    add("Reports", "Web Intelligence documents (queries, SQL, variables, blocks)",
        "captured" if reports else "not provided", len(reports), "extract bundle reports/*.json",
        "" if reports else "Run the live extraction (Raylight REST) or the repository scan's deep step to add "
                           "reports.")
    if repo:
        for k in ("folders", "universes", "connections", "documents", "users", "groups", "schedules", "security",
                  "usage"):
            add("Repository (CMS)", k, "captured" if repo.get(k) else "missing", len(repo.get(k) or []),
                "repository scan", "" if repo.get(k) else f"Include {k} in the repository scan.")
    else:
        add("Repository (CMS)", "Folders, documents, users, groups, schedules", "not provided", 0, "",
            "Run the repository scan (Ontology Studio: Complete repository scan) and put its zip in the folder.")
    sec = (repo or {}).get("security") or inp.security
    use = (repo or {}).get("usage") or inp.usage
    add("Security", "Rights on folders, universes, connections, documents", "captured" if sec else
        "not provided", len(sec), "security CSV / repository scan", "" if sec else
        "Run the SL extractor with --security and put security.csv in the folder.")
    add("Usage", "Audit database usage (views, refreshes, users)", "captured" if use or any(
        r.get("usage") for r in reports) else "not provided", len(use), "Audit CSV / repository scan / report usage",
        "" if use or any(r.get("usage") for r in reports) else "Run the Audit query (audit_usage.sql from the repository scan) and save it as CSV.")
    for n in inp.native:
        add("Native SAP files", n["path"], "inventoried only", 1, n["format"],
            "SAP binary: its content isn't readable offline. Open it on the BO server and extract with the SDK "
            "tool, or export the universe documentation to PDF (IDT: Business Layer + Data Foundation; UDT: "
            "File > Print) and drop the PDFs here.")
    for r in inp.repo_completeness:
        add(f"Repository scan: {r.get('area')}", r.get("layer") or "", r.get("status") or "", r.get("count") or "",
            r.get("source") or "", r.get("how_to_complete") or "")
    return rows


# =============================================================================================== CLI
def run(folder: str, out: str | None = None, mapping_csv: str | None = None, quiet: bool = False) -> dict:
    root = pathlib.Path(folder).expanduser().resolve()
    if not root.is_dir():
        raise SystemExit(f"Not a folder: {root}")
    out_path = pathlib.Path(out).expanduser() if out else root / DEFAULT_OUT
    if not out_path.is_absolute():
        out_path = (pathlib.Path.cwd() / out_path).resolve()
    warnings: list[str] = []
    inp = collect(root, out_path)
    if mapping_csv:
        ingest(inp, mapping_csv, pathlib.Path(mapping_csv).read_bytes(), 0)
    read_documents(inp, warnings)
    m = Model()
    mp = {k.upper(): v for k, v in inp.mapping.items()}
    for b in inp.bundles:
        add_bundle(m, b, mp)
    for lr in inp.loose_reports:
        r = lr["report"]
        ds = None
        for dp in r.get("dataProviders") or []:
            ds = ds or dp.get("dataSourceId")
        U = next((u for u in m.universes.values() if ds and (ds in u["bo_ids"] or nkey(ds) == nkey(u["name"]))),
                 None)
        add_report(m, r, lr["origin"], U)
    if not m.universes and not m.reports and not inp.repo_tables and not inp.native:
        warnings.append("No SAP BO metadata found in the folder (expected a bundle zip, a repository scan zip, "
                        "universe PDFs or native SAP files).")
    doc = build(m, inp, root, warnings)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(out_path.suffix + ".tmp")
    tmp.write_text(json.dumps(doc, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    os.replace(tmp, out_path)
    if not quiet:
        s = doc["summary"]
        print(f"{TOOL} {VERSION}: read {len(inp.files)} file(s) in {root}")
        for k, v in s.items():
            if k != "findings":
                print(f"  {k.replace('_', ' '):<20} {v}")
        print(f"  findings             {s['findings']['error']} error, {s['findings']['warning']} warning, "
              f"{s['findings']['info']} info")
        missing = [r for r in doc["completeness"] if r["status"] in ("missing", "inventoried only")]
        if missing:
            print("  NOT complete. Missing layers:")
            for r in missing[:15]:
                print(f"   - {r['area']}: {r['layer']} ({r['status']})")
        for w in warnings:
            print(f"  ! {w}")
        print(f"Wrote {out_path}")
    return doc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="bo-extract", description="Extract all SAP BusinessObjects metadata found in "
                                 "a folder (bundle zips, repository scans, universe PDFs) into one JSON file.")
    ap.add_argument("folder", nargs="?", default=None, help="folder to read (default: the current folder)")
    ap.add_argument("-o", "--out", help=f"output JSON (default: <folder>/{DEFAULT_OUT})")
    ap.add_argument("-m", "--mapping", help="optional CSV bo_table,target_table")
    ap.add_argument("-q", "--quiet", action="store_true")
    ap.add_argument("--version", action="version", version=f"{TOOL} {VERSION} ({SCHEMA})")
    a = ap.parse_args(argv)
    folder = a.folder
    if folder is None:
        folder = os.getcwd()
        if getattr(sys, "frozen", False):          # double-clicked exe: read the exe's own folder
            exe_dir = os.path.dirname(sys.executable)
            if pathlib.Path(folder).resolve() != pathlib.Path(exe_dir).resolve():
                folder = exe_dir
    try:
        run(folder, a.out, a.mapping, a.quiet)
        code = 0
    except SystemExit as e:
        print(e, file=sys.stderr)
        code = 2
    if getattr(sys, "frozen", False) and len(sys.argv) == 1 and sys.stdin and sys.stdin.isatty():
        try:
            input("Press Enter to close...")
        except EOFError:
            pass
    return code


if __name__ == "__main__":
    sys.exit(main())
````

### 5.3 `bo_pdf.py`

````python
"""
Vendored from Ontology Studio modules/sapbo/pdf_import.py for the standalone BO metadata extractor.
The only change: _parses() is a stdlib heuristic instead of sqlglot, so the tool needs pypdf and nothing else.

SAP BusinessObjects universe documents (PDF or text) -> extract bundles, one per universe.

Teams often can't run an extractor against the BO server, so they send the universe documentation instead:

* **UDT** (classic Universe Designer, ``.unv``): *File > Print* (to PDF) gives **one** document with the classes and
  objects *and* the tables, joins and contexts.
* **IDT** (Information Design Tool, ``.unx``): *Save As* (PDF/TXT) is run once per resource, so each universe needs
  **two** documents: the **Business Layer** (``.blx``: folders, dimensions, attributes, measures, filters) and the
  **Data Foundation** (``.dfx``: tables, columns, joins, contexts).

This module reads any number of such documents, works out for each one which tool and which layer(s) it holds and
which universe(s) it describes (one document may hold several universes), pairs IDT Business Layer and Data
Foundation documents of the same universe, merges them, and writes a regular extract bundle
(``manifest`` / ``universe`` / ``mapping``, no reports) that the existing pipeline turns into Apache Ossie.

Nothing is guessed silently: a missing layer, an inferred table or a join without cardinality becomes a warning in
the import report, in the gap report and in the Ossie model's ``SAP_BO`` extension and ``ai_context``.

The document layout differs between BO versions and print options, so parsing is label-driven and tolerant:
``Label: value`` lines (Name, Type, Qualification, Select, Where, Data type, Projection function, Expression,
Cardinality, Columns, ...), ``Kind: Name`` record headings (Class, Folder, Dimension, Table, Join, Context, ...),
section headings (Tables, Joins, Contexts, Objects, ...) and bare join expressions in a Joins section.

    docs = [pdf_import.read_document(name, data) for name, data in files]
    imp = pdf_import.build(docs)                # {"documents": [...], "universes": [...]}
    for u in imp["universes"]:
        bundle = u["bundle"]                    # feed to pipeline.run(bundle, ...)
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import html
import io
import re
from collections import OrderedDict

BUSINESS, FOUNDATION = "business", "foundation"
LAYER_LABEL = {BUSINESS: "Business Layer", FOUNDATION: "Data Foundation"}
UDT, IDT, UNKNOWN = "UDT", "IDT", "unknown"
PLACEHOLDER_CATALOG = "sap_bo"          # catalog used in Ossie sources for BO tables with no Unity Catalog mapping

# ------------------------------------------------------------------------------------------------ text extraction


class DocumentError(ValueError):
    pass


def pdf_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as e:  # pragma: no cover
        raise DocumentError("Reading PDFs needs the 'pypdf' package (pip install pypdf).") from e
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as e:  # noqa: BLE001
                raise DocumentError("the PDF is password protected") from e
        pages = [(p.extract_text() or "") for p in reader.pages]
    except DocumentError:
        raise
    except Exception as e:  # noqa: BLE001
        raise DocumentError(f"the PDF can't be read ({str(e).splitlines()[0]})") from e
    text = "\n".join(pages)
    if len(text.strip()) < 20:
        raise DocumentError("the PDF has no text layer (it is probably scanned). Export it again from Designer/IDT "
                            "or run OCR first.")
    return text


def _html_text(s: str) -> str:
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d|table)>", "\n", s)
    s = re.sub(r"(?i)</t[dh]>", "  ", s)
    return html.unescape(re.sub(r"<[^>]+>", "", s))


def read_document(name: str, data: bytes) -> dict:
    """Bytes of an uploaded file -> {"file", "text"} (PDF, TXT or HTML)."""
    low = name.lower()
    if low.endswith(".pdf") or data[:5] == b"%PDF-":
        text = pdf_text(data)
    else:
        text = data.decode("utf-8-sig", errors="replace")
        if low.endswith((".htm", ".html")) or "<html" in text[:500].lower():
            text = _html_text(text)
    return {"file": name, "text": text}


# ------------------------------------------------------------------------------------------------ vocabulary
def _k(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


# record headings ("Kind: Name" or a bare "Kind" heading followed by Name:)
KINDS = {
    "class": "folder", "folder": "folder", "subclass": "folder", "sub class": "folder", "sub folder": "folder",
    "subfolder": "folder",
    "object": "object", "business object": "object", "dimension": "Dimension", "detail": "Attribute",
    "attribute": "Attribute", "measure": "Measure", "condition": "Filter", "filter": "Filter",
    "predefined condition": "Filter", "predefined filter": "Filter", "business filter": "Filter",
    "table": "table", "database table": "table", "standard table": "table", "alias": "alias",
    "alias table": "alias", "derived table": "derived", "join": "join", "context": "context",
    "prompt": "prompt", "parameter": "prompt", "hierarchy": "hierarchy", "navigation path": "hierarchy",
}
# section headings: kind of the records that follow
SECTIONS = {
    "classes": "folder", "folders": "folder", "classes and objects": "object", "objects": "object",
    "business objects": "object", "dimensions": "Dimension", "details": "Attribute", "attributes": "Attribute",
    "measures": "Measure", "conditions": "Filter", "filters": "Filter", "predefined conditions": "Filter",
    "predefined filters": "Filter", "tables": "table", "database tables": "table", "standard tables": "table",
    "aliases": "alias", "alias tables": "alias", "derived tables": "derived", "joins": "join", "contexts": "context",
    "prompts": "prompt", "parameters": "prompt", "hierarchies": "hierarchy", "navigation paths": "hierarchy",
    "business layer": None, "data foundation": None, "general information": "general", "general": "general",
    "summary": "general", "universe parameters": "general", "universe information": "general",
    "list of components": None, "component descriptions": None, "full description": None,
    "component description": None, "list of values": "lovs", "lists of values": "lovs", "strategies": "general",
    "connection": "general", "connections": "general", "security": "security", "security profiles": "security",
    "access restrictions": "security", "row restrictions": "security", "columns": "columns",
}
# property labels -> canonical key
PROPS = {
    "name": "name", "object name": "name", "class name": "name", "folder name": "name", "table name": "name",
    "context name": "name", "join name": "name", "description": "description", "business name": "business_name",
    "type": "type", "object type": "type", "qualification": "qualification", "data type": "datatype",
    "datatype": "datatype", "select": "select", "sql definition": "select", "select statement": "select",
    "select clause": "select", "sql select": "select", "sql": "sql", "definition": "select", "formula": "select",
    "where": "where", "where clause": "where", "sql where": "where", "filter": "where",
    "projection": "projection", "projection function": "projection", "projection aggregate": "projection",
    "aggregation": "projection", "aggregation function": "projection", "aggregate function": "projection",
    "how is it projected": "projection", "aggregation projection": "projection",
    "folder": "folder", "class": "folder", "parent class": "folder", "parent folder": "folder", "path": "path",
    "location": "path", "parent": "parent", "associated dimension": "parent", "dimension": "parent",
    "state": "state", "status": "state", "visible": "visible", "hidden": "hidden", "show": "visible",
    "expression": "expression", "join expression": "expression", "join": "expression",
    "cardinality": "cardinality", "cardinalities": "cardinality", "outer join": "outer", "outer": "outer",
    "join type": "join_type", "shortcut": "shortcut", "shortcut join": "shortcut",
    "contexts": "contexts", "joins": "joins", "joins in context": "joins", "included joins": "joins",
    "columns": "columns", "table columns": "columns", "table": "table", "tables": "tables",
    "alias of": "alias_of", "original table": "alias_of", "aliased table": "alias_of", "source table": "alias_of",
    "derived table sql": "sql", "sql expression": "sql", "list of values": "lov", "lov": "lov",
    "associate a list of values": "lov", "format": "format", "number format": "format", "display format": "format",
    "connection": "connection", "connection name": "connection", "database": "database",
    "database engine": "database", "dbms": "database", "middleware": "database", "data source": "database",
    "owner": "qualifier", "qualifier": "qualifier", "schema": "qualifier", "universe": "universe",
    "universe name": "universe", "universe file": "universe", "universe file name": "universe",
    "file name": "file_name", "filename": "file_name", "short name": "file_name", "business layer": "business_layer",
    "business layer name": "business_layer", "data foundation": "data_foundation",
    "data foundation name": "data_foundation", "levels": "levels", "objects": "levels", "default values": "default",
    "default value": "default", "prompt text": "prompt_text", "question": "prompt_text", "multiple values": "multi",
    "allow multiple values": "multi", "optional": "optional", "primary key": "primary_key", "key": "primary_key",
    "keys": "primary_key", "created": "created", "modified": "modified", "author": "author", "revision": "revision",
    "comments": "description", "comment": "description", "id": "bo_id", "identifier": "bo_id",
}
# labels whose value can run over several lines
MULTILINE = {"description", "select", "where", "sql", "expression", "columns", "joins", "levels", "default",
             "primary_key", "contexts", "tables"}

DATATYPES = {"character": "String", "char": "String", "string": "String", "text": "String", "long text": "String",
             "varchar": "String", "number": "Numeric", "numeric": "Numeric", "integer": "Numeric",
             "decimal": "Numeric", "double": "Numeric", "float": "Numeric", "real": "Numeric", "date": "Date",
             "datetime": "DateTime", "date time": "DateTime", "timestamp": "DateTime", "boolean": "Boolean",
             "blob": "String"}
ITEM_TYPES = {"dimension": "Dimension", "detail": "Attribute", "attribute": "Attribute", "measure": "Measure",
              "condition": "Filter", "filter": "Filter", "predefined condition": "Filter",
              "predefined filter": "Filter", "business filter": "Filter"}
PROJECTIONS = {"none": "None", "sum": "Sum", "max": "Max", "maximum": "Max", "min": "Min", "minimum": "Min",
               "count": "Count", "average": "Average", "avg": "Average", "delegated": "Delegated",
               "database delegated": "Delegated", "db delegated": "Delegated"}
DIALECTS = [("sql server", "tsql"), ("ms sql", "tsql"), ("mssql", "tsql"), ("microsoft sql", "tsql"),
            ("oracle", "oracle"), ("teradata", "teradata"), ("postgres", "postgres"), ("mysql", "mysql"),
            ("snowflake", "snowflake"), ("redshift", "redshift"), ("bigquery", "bigquery"), ("hive", "hive"),
            ("spark", "spark"), ("databricks", "databricks"), ("netezza", "postgres"), ("sybase", "tsql"),
            ("db2", ""), ("hana", ""), ("odbc", "")]

_ID = r"[A-Za-z_\"\[][\w$#\"\]]*"
_JOIN_RE = re.compile(rf"(?:{_ID}\.){{1,2}}{_ID}\s*(?:=|<=|>=|<>|<|>|\bbetween\b)\s*(?:{_ID}\.){{1,2}}{_ID}",
                      re.I)
_COLREF = re.compile(rf"(?<![\w.@'])((?:{_ID}\.)?{_ID})\.({_ID})(?![\w(])")
_CARD = re.compile(r"\b(1|n|m|one|many)\s*(?:-|,|:|\bto\b|_)\s*(1|n|m|one|many)\b", re.I)
_NOISE = re.compile(r"^(page\s*\d+(\s*(of|/)\s*\d+)?|\d+\s*(of|/)\s*\d+|\d+|-+\s*\d+\s*-+)$", re.I)
_LABEL = re.compile(r"^\s*([A-Za-z][A-Za-z /()_-]{0,40}?)\s*[:=]\s*(.*)$")
_KIND_HEAD = re.compile(r"^\s*(" + "|".join(sorted((re.escape(k) for k in KINDS), key=len, reverse=True))
                        + r")\s*(?:[:\-–]\s*|\s+)(\S.*)$", re.I)
_SQL_WORDS = {"select", "from", "where", "and", "or", "case", "when", "then", "else", "end", "sum", "count", "max",
              "min", "avg", "distinct", "null", "not", "in", "is", "like", "between", "as", "on"}


# ------------------------------------------------------------------------------------------------ records
def _clean_lines(text: str) -> list[str]:
    out, seen_counts = [], {}
    raw = [re.sub(r"[ \t ]+", " ", ln).strip() for ln in text.replace("\r", "\n").split("\n")]
    for ln in raw:
        if ln:
            seen_counts[ln] = seen_counts.get(ln, 0) + 1
    pages = text.count("\f") + 1
    for ln in raw:
        if not ln or _NOISE.match(ln):
            continue
        # running page headers/footers repeat on many pages and carry no structure
        if pages > 2 and seen_counts.get(ln, 0) >= max(3, pages - 1) and not _LABEL.match(ln) and len(ln) > 25:
            continue
        out.append(ln)
    return out


def _section_of(line: str):
    key = _k(line.rstrip(":"))
    key = re.sub(r"^\d+(\s\d+)*\s", "", key)                 # "3.2 Joins" -> "joins"
    if key in SECTIONS and len(line) <= 60:
        return True, SECTIONS[key]
    return False, None


def _records(lines: list[str]) -> list[dict]:
    """Group lines into records: {"kind", "props": {key: value}, "lines": [...]}."""
    recs: list[dict] = []
    section = None
    cur = None
    last_key = None

    def new(kind, name=None):
        nonlocal cur, last_key
        cur = {"kind": kind, "section": section, "props": OrderedDict(), "lines": []}
        if name:
            cur["props"]["name"] = name.strip()
        recs.append(cur)
        last_key = None
        return cur

    for ln in lines:
        is_sec, sec_kind = _section_of(ln)
        m_prop = _LABEL.match(ln)
        if is_sec and cur is not None and m_prop and _k(m_prop.group(1)) in PROPS and ln.rstrip().endswith(":"):
            is_sec = False                                  # "Joins:" / "Columns:" inside a record is a property
        if is_sec:
            section = sec_kind
            cur, last_key = None, None
            if sec_kind == "general":
                new("general")
            continue
        m_kind = _KIND_HEAD.match(ln)
        m_lab = _LABEL.match(ln)
        lab = _k(m_lab.group(1)) if m_lab else None
        if m_kind and not (m_lab and lab in PROPS and lab not in KINDS):
            kind_word = _k(m_kind.group(1))
            rest = m_kind.group(2).strip()
            # "Table: X" is a heading; "Type: Dimension" is not (handled above). Skip SQL-looking lines.
            if not (kind_word == "table" and section == "join") and not re.match(r"(?i)^(of|is|in|the)\b", rest):
                if KINDS[kind_word] == "join" and _JOIN_RE.search(rest):
                    new("join")
                    cur["props"]["expression"] = rest
                    last_key = "expression"
                else:
                    new(KINDS[kind_word], rest.rstrip(":"))
                continue
        if m_lab and lab in PROPS:
            key, val = PROPS[lab], m_lab.group(2).strip()
            if key == "name" and (cur is None or "name" in cur["props"]):
                new(section if section not in (None, "general") else "unknown")
            elif key == "expression" and cur is not None and cur["props"].get("expression") \
                    and cur["kind"] in ("join", "unknown", None) and last_key != "expression":
                new("join")                                 # next join in a list of Expression:/Cardinality: pairs
            elif cur is None:
                new(section or "unknown")
            if key in cur["props"] and key not in MULTILINE:
                cur["props"].setdefault("_dups", []).append((key, val))
            else:
                cur["props"][key] = val if key not in cur["props"] else cur["props"][key] + "\n" + val
            last_key = key
            continue
        # a bare join expression in a Joins section starts a join record
        if section == "join" and _JOIN_RE.search(ln) and (cur is None or cur["props"].get("expression")
                                                          and last_key != "expression"):
            new("join")
            cur["props"]["expression"] = ln
            last_key = "expression"
            continue
        if cur is None:
            if section in ("table", "alias", "derived", "context", "folder", "object", "Dimension", "Attribute",
                           "Measure", "Filter", "prompt", "hierarchy") and _looks_like_name(ln):
                new(section, ln)
            continue
        if last_key in MULTILINE:
            cur["props"][last_key] = (cur["props"].get(last_key, "") + "\n" + ln).strip()
        elif section == "columns" or cur["kind"] in ("table", "alias", "derived") and _looks_like_column(ln):
            cur["props"]["columns"] = (cur["props"].get("columns", "") + "\n" + ln).strip()
        else:
            cur["lines"].append(ln)
    return recs


def _looks_like_name(ln: str) -> bool:
    return 0 < len(ln) <= 80 and not _JOIN_RE.search(ln) and not ln.lower().startswith(("select ", "where "))


def _looks_like_column(ln: str) -> bool:
    return bool(re.match(r"^[A-Za-z_][\w$#]*\s*(?:[:\-]\s*|\s+|\()[A-Za-z]", ln)) and len(ln) < 100


# ------------------------------------------------------------------------------------------------ interpretation
def _datatype(s: str | None):
    if not s:
        return None
    key = _k(s)
    for k in sorted(DATATYPES, key=len, reverse=True):
        if key == k or key.startswith(k + " "):
            return DATATYPES[k]
    return None


def _cardinality(s: str | None):
    """'1-N' / 'N-1' / '1-1' / 'N-N' or None. In BO notation the first side is the left table of the join."""
    if not s:
        return None
    m = _CARD.search(s)
    if not m:
        return None
    side = {"1": "1", "one": "1", "n": "N", "m": "N", "many": "N"}
    return f"{side[m.group(1).lower()]}-{side[m.group(2).lower()]}"


def _bool(s: str | None):
    if s is None:
        return None
    return _k(s) in ("yes", "true", "y", "1", "checked", "on", "hidden")


def _split_list(s: str | None) -> list[str]:
    if not s:
        return []
    parts = re.split(r"\n|;|,(?![^(]*\))", s)
    return [p.strip(" -•*\t") for p in parts if p.strip(" -•*\t")]


def _join_list(s: str | None) -> list[str]:
    """Join references of a context, one per line; an expression wrapped over two lines is put back together."""
    out: list[str] = []
    for ln in (s or "").split("\n"):
        ln = ln.strip(" -•*\t")
        if not ln:
            continue
        if out and not _JOIN_RE.match(ln) and (_JOIN_RE.search(out[-1]) or re.search(r"(?i)(\band|=|between)$", out[-1])):
            out[-1] = _sql(out[-1] + "\n" + ln, True)
        else:
            out += [x.strip() for x in re.split(r";|,(?![^(]*\))", ln) if x.strip()] if not _JOIN_RE.search(ln) \
                else [ln]
    return out


def _first_line(s: str | None) -> str:
    return (s or "").strip().split("\n")[0].strip()


_SQL_KEYWORDS = {
    "select", "from", "where", "and", "or", "not", "in", "is", "null", "like", "between", "case", "when", "then",
    "else", "end", "as", "on", "join", "inner", "left", "right", "outer", "full", "cross", "group", "by", "order",
    "having", "distinct", "union", "all", "exists", "asc", "desc", "interval", "year", "month", "day", "over",
    "partition", "rows", "range", "preceding", "following", "current", "row", "unbounded", "with", "top", "limit",
    "escape", "date", "timestamp", "cast", "extract", "true", "false", "mono", "multi", "free", "constrained",
    "persistent", "primary_key", "not_persistent", "sysdate", "current_date", "current_timestamp"}
_TOKEN = re.compile(r"'(?:[^']|'')*'|\"[^\"]*\"|\[[^\]]*\]|@\w+|[A-Za-z_][\w$#]*(?:\.[A-Za-z_][\w$#]*)*|\d+(?:\.\d+)?|"
                    r"<>|<=|>=|!=|\|\||[(),=<>+\-*/%;:]|\S")


def _parses(sql: str) -> bool:
    """Standalone stand-in for a SQL parser (no sqlglot): balanced brackets and quotes, and no two bare words
    side by side that aren't keywords, which is what a word broken by PDF wrapping looks like."""
    s = sql or ""
    if s.count("'") % 2 or s.count('"') % 2:
        return False
    depth = 0
    for ch in re.sub(r"'(?:[^']|'')*'", "''", s):
        depth += ch == "("
        depth -= ch == ")"
        if depth < 0:
            return False
    if depth:
        return False
    toks = _TOKEN.findall(s)
    prev_word = False
    prev = ""
    for t in toks:
        word = bool(re.fullmatch(r"[A-Za-z_][\w$#]*(?:\.[A-Za-z_][\w$#]*)*", t)) and t.lower() not in _SQL_KEYWORDS
        if word and prev_word and prev.lower() != "as":
            return False
        prev_word = word
        prev = t
    return True


def _sql(s: str | None, sql: bool = False) -> str | None:
    """Join wrapped lines. For SQL, a break inside a word (PDF wrapping) is closed up when that makes it parse."""
    if not s:
        return None
    parts = [x.strip() for x in s.split("\n") if x.strip()]
    if not parts:
        return None
    out = " ".join(parts)
    if sql and len(parts) > 1 and not _parses(out):
        joined = parts[0]
        for nxt in parts[1:]:
            glue = "" if re.search(r"[\w$#]$", joined) and re.match(r"[\w$#]", nxt) else " "
            cand_tight, cand_space = joined + glue + nxt, joined + " " + nxt
            joined = cand_tight if glue == "" and _parses(cand_tight) and not _parses(cand_space) \
                else cand_space
        if _parses(joined):
            out = joined
        else:
            tight = re.sub(r"([\w$#])\n([\w$#])", r"\1\2", "\n".join(parts)).replace("\n", " ")
            out = tight if _parses(tight) else out
    return out


def _column(line: str):
    """'CUSTOMER_ID VARCHAR2(20) PK' / 'CUSTOMER_ID (Number)' / 'CUSTOMER_ID: Date' -> (name, type, is_key)."""
    m = re.match(r"^\s*([A-Za-z_\"\[](?:[\w$#\"\] ]*?[\w$#\"\]])?)\s*(?:[:\-]\s*|\(\s*|\s+)(.*)$", line)
    if not m:
        nm = line.strip().strip('"[]')
        return (nm, None, False) if re.fullmatch(r"[\w$#]+", nm) else None
    name, rest = m.group(1).strip().strip('"[]'), m.group(2).strip()
    if rest.count(")") > rest.count("("):                 # "CUSTOMER_ID (Number)" -> "Number"
        rest = rest[:rest.rfind(")")] + rest[rest.rfind(")") + 1:]
    if " " in name or not re.fullmatch(r"[\w$#]+", name):
        return None
    if _k(name) in ("name", "column", "column name", "type", "data type"):
        return None                                     # table header row
    key = bool(re.search(r"\b(pk|primary key|key)\b", rest, re.I))
    typ = re.sub(r"\b(pk|primary key|key|not null|null|yes|no)\b", "", rest, flags=re.I).strip(" ,")
    if typ.startswith("(") and typ.endswith(")"):
        typ = typ[1:-1].strip()
    return name, (typ or None), key


def _universe_name_from_file(fn: str) -> str:
    stem = re.sub(r"(?i)\.(pdf|txt|html?)$", "", fn.replace("\\", "/").split("/")[-1])
    return stem


def norm_key(name: str | None) -> str:
    """Name -> pairing key: 'eFashion Business Layer.pdf' and 'efashion_DF.dfx' both -> 'efashion'."""
    if not name:
        return ""
    s = name.replace("\\", "/").split("/")[-1].lower()
    s = re.sub(r"\.(pdf|txt|html?|unx|unv|blx|dfx|dfs|cnx|cns)\b", " ", s)
    s = re.sub(r"(business[\s_-]*layer|data[\s_-]*foundation|universe|layer|foundation|report|export|extract|"
               r"documentation|document|print|summary)", " ", s)
    s = re.sub(r"(^|[\s_\-.])(bl|df|blx|dfx|unx|unv|idt|udt|v\d+)(?=$|[\s_\-.])", " ", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def _scores(text: str, recs: list[dict]) -> dict:
    t = text.lower()

    def n(pat):
        return len(re.findall(pat, t))
    udt = (3 * n(r"\.unv\b") + 3 * n(r"universe designer") + 2 * n(r"\bdesigner\b") + 3 * n(r"list of components")
           + 2 * n(r"component descriptions?") + 2 * n(r"^\s*qualification\s*:", ) + n(r"\bstrateg(y|ies)\b")
           + sum(1 for r in recs if r["kind"] == "folder" and r.get("_word") == "class")
           + 2 * n(r"(?m)^\s*class\s*[:\-]") + 2 * n(r"(?m)^\s*qualification\s*[:]") + n(r"(?m)^\s*detail\b")
           + n(r"(?m)^\s*condition\s*[:\-]"))
    idt = (3 * n(r"\.unx\b") + 3 * n(r"\.blx\b") + 3 * n(r"\.dfx\b") + 2 * n(r"\.cnx\b|\.cns\b")
           + 3 * n(r"information design tool") + 2 * n(r"business layer") + 2 * n(r"data foundation")
           + 2 * n(r"(?m)^\s*folder\s*[:\-]") + n(r"(?m)^\s*attribute\b") + 2 * n(r"projection function")
           + n(r"(?m)^\s*filter\s*[:\-]"))
    return {"udt": udt, "idt": idt}


def _split_universes(lines: list[str]) -> list[tuple[str | None, list[str]]]:
    """Split a document where the universe (or business layer / data foundation) identity changes."""
    pats = [re.compile(r"(?i)^(universe(?: name| file(?: name)?)?|business layer(?: name)?)\s*[:\-]\s*(\S.*)$"),
            re.compile(r"(?i)^(data foundation(?: name)?)\s*[:\-]\s*(\S.*)$")]
    for pat in pats:
        hits = [(i, m.group(2).strip()) for i, ln in enumerate(lines) if (m := pat.match(ln))]
        names = list(dict.fromkeys(norm_key(h[1]) for h in hits if norm_key(h[1])))
        if len(names) >= 2:
            cuts, cur = [], None
            for i, nm in hits:
                if norm_key(nm) and norm_key(nm) != cur:
                    cur = norm_key(nm)
                    start = i
                    # include a section heading right above the identity line
                    while start > 0 and _section_of(lines[start - 1])[0]:
                        start -= 1
                    cuts.append((start, nm))
            cuts[0] = (0, cuts[0][1])
            out = []
            for k, (start, nm) in enumerate(cuts):
                end = cuts[k + 1][0] if k + 1 < len(cuts) else len(lines)
                out.append((nm, lines[start:end]))
            return out
        if pat is pats[0] and names:
            return [(hits[0][1], lines)]
    return [(None, lines)]


def _ident(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_").upper() or "X"


def parse_part(lines: list[str]) -> dict:
    """Records of one universe part -> business-layer and data-foundation content."""
    recs = _records(lines)
    info: dict = {}
    folders, items, tables, joins, contexts, prompts, hierarchies, security = [], [], [], [], [], [], [], []
    current_folder = None
    for r in recs:
        p = r["props"]
        kind = r["kind"]
        typ_raw = _first_line(p.get("type"))
        qual = _first_line(p.get("qualification"))
        # general/unknown records and property-only records feed universe-level info
        for key in ("universe", "business_layer", "data_foundation", "connection", "database", "qualifier",
                    "file_name"):
            if p.get(key) and key not in info:
                info[key] = _first_line(p[key])
        if kind in ("general", "lovs"):
            if kind == "general" and p.get("description") and "description" not in info:
                info["description"] = _sql(p["description"])
            if kind == "general" and p.get("name") and "name" not in info:
                info["name"] = _first_line(p["name"])
            continue
        if kind in ("unknown", None) or kind == "object":
            t = _k(qual or typ_raw)
            if t in ITEM_TYPES:
                kind = ITEM_TYPES[t]
            elif kind == "unknown" and _k(typ_raw) in KINDS:
                kind = KINDS[_k(typ_raw)]
            elif p.get("expression") and _JOIN_RE.search(p["expression"]):
                kind = "join"
            elif p.get("columns"):
                kind = "table"
            elif p.get("joins"):
                kind = "context"
            elif p.get("select"):
                kind = "Dimension" if kind == "object" else "object_untyped"
            elif kind == "unknown":
                continue
        if kind == "folder":
            nm = _first_line(p.get("name"))
            if nm:
                parent = _first_line(p.get("folder") or p.get("parent"))
                path = _first_line(p.get("path")) or (f"{parent}\\{nm}" if parent else nm)
                current_folder = path.replace("/", "\\")
                folders.append({"name": nm, "path": current_folder, "description": _sql(p.get("description"))})
            continue
        if kind in ("Dimension", "Attribute", "Measure", "Filter", "object_untyped"):
            nm = _first_line(p.get("name"))
            if not nm:
                continue
            t = _k(qual or typ_raw)
            itype = ITEM_TYPES.get(t) or (kind if kind != "object_untyped" else
                                          ("Measure" if re.match(r"(?i)\s*(sum|count|avg|max|min)\s*\(",
                                                                 p.get("select") or "") else "Dimension"))
            dt = _datatype(p.get("datatype")) or (_datatype(typ_raw) if _k(typ_raw) not in ITEM_TYPES else None)
            folder = _first_line(p.get("path") or p.get("folder")) or current_folder or ""
            folder = folder.replace("/", "\\")
            sel, where = _sql(p.get("select"), True), _sql(p.get("where"), True)
            if itype == "Filter" and sel and not where:
                sel, where = None, sel
            proj = PROJECTIONS.get(_k(_first_line(p.get("projection")))) if p.get("projection") else None
            hidden = _bool(p.get("hidden"))
            if hidden is None and p.get("visible") is not None:
                hidden = not _bool(p.get("visible"))
            if hidden is None and p.get("state"):
                hidden = _k(p["state"]) == "hidden"
            items.append({"type": itype, "name": nm, "folder": folder, "description": _sql(p.get("description")),
                          "select": sel, "where": where, "dataType": dt, "projection": proj,
                          "parent": _first_line(p.get("parent")) or None, "hidden": bool(hidden),
                          "state": "Active" if _k(p.get("state") or "active") not in ("deprecated", "hidden")
                          else _first_line(p.get("state")).title(),
                          "format": _first_line(p.get("format")) or None, "lov": _first_line(p.get("lov")) or None,
                          "qualification_raw": qual or typ_raw or None})
            continue
        if kind in ("table", "alias", "derived"):
            nm = _first_line(p.get("name"))
            if not nm:
                continue
            ttype = {"alias": "alias", "derived": "derived"}.get(kind, "table")
            tk = _k(typ_raw)
            if "alias" in tk:
                ttype = "alias"
            elif "derived" in tk:
                ttype = "derived"
            qual_t, base = None, nm
            if "." in nm and " " not in nm:
                qual_t, base = nm.rsplit(".", 1)
            cols, pk = [], [c.strip() for c in _split_list(p.get("primary_key"))]
            for ln in (p.get("columns") or "").split("\n"):
                col = _column(ln) if ln.strip() else None
                if col:
                    cols.append({"name": col[0], "dataType": col[1]})
                    if col[2]:
                        pk.append(col[0])
            tables.append({"name": base.strip('"[]'), "qualifier": qual_t or _first_line(p.get("qualifier")) or None,
                           "type": ttype, "aliasOf": _first_line(p.get("alias_of")) or None,
                           "sql": _sql(p.get("sql"), True) if ttype == "derived" else None,
                           "columns": cols, "primary_key": list(dict.fromkeys(pk)),
                           "description": _sql(p.get("description"))})
            continue
        if kind == "join":
            expr = _sql(p.get("expression"), True) or _sql(p.get("name")) or ""
            if not _JOIN_RE.search(expr):
                expr = next((x for x in r["lines"] if _JOIN_RE.search(x)), expr)
            if not _JOIN_RE.search(expr):
                continue
            card_src = p.get("cardinality") or " ".join(r["lines"]) or ""
            jt = _k(p.get("join_type") or "")
            joins.append({"name": _first_line(p.get("name")) if p.get("name") and not
                          _JOIN_RE.search(p.get("name")) else None,
                          "expression": expr, "cardinality": _cardinality(card_src),
                          "outer": bool(_bool(p.get("outer")) or "outer" in jt or "(+)" in expr),
                          "shortcut": bool(_bool(p.get("shortcut")) or "shortcut" in jt)})
            continue
        if kind == "context":
            nm = _first_line(p.get("name"))
            if nm:
                contexts.append({"name": nm, "description": _sql(p.get("description")),
                                 "joins": _join_list(p.get("joins") or "\n".join(r["lines"]))})
            continue
        if kind == "prompt":
            nm = _first_line(p.get("prompt_text") or p.get("name"))
            if nm:
                prompts.append({"name": nm, "dataType": _datatype(p.get("datatype")),
                                "multi": bool(_bool(p.get("multi"))), "optional": bool(_bool(p.get("optional"))),
                                "default": _split_list(p.get("default"))})
            continue
        if kind == "hierarchy":
            nm = _first_line(p.get("name"))
            if nm:
                hierarchies.append({"name": nm, "levels": _split_list(p.get("levels") or "\n".join(r["lines"]))})
            continue
        if kind == "security":
            nm = _first_line(p.get("name"))
            if nm:
                security.append({"name": nm, "table": _first_line(p.get("table")) or None,
                                 "where": _sql(p.get("where"), True)})
    return {"info": info, "folders": folders, "items": items, "tables": tables, "joins": joins,
            "contexts": contexts, "prompts": prompts, "hierarchies": hierarchies, "security": security}


def analyse(doc: dict) -> list[dict]:
    """One document -> parts (one per universe it describes), each classified (tool, layers)."""
    lines = _clean_lines(doc["text"])
    parts = []
    split = _split_universes(lines)
    for idx, (ident, plines) in enumerate(split):
        parsed = parse_part(plines)
        info = parsed["info"]
        text = "\n".join(plines)
        sc = _scores(text, [])
        has_bl = bool(parsed["items"])
        has_df = bool(parsed["joins"] or any(t["columns"] for t in parsed["tables"]) or parsed["contexts"])
        layers = [x for x, ok in ((BUSINESS, has_bl), (FOUNDATION, has_df)) if ok]
        # IDT data foundation report names the .dfx; a business layer report names its .blx / universe
        if sc["udt"] > sc["idt"]:
            tool, why = UDT, f"Designer (UDT) markers {sc['udt']} vs IDT {sc['idt']}"
        elif sc["idt"] > sc["udt"]:
            tool, why = IDT, f"Information Design Tool markers {sc['idt']} vs UDT {sc['udt']}"
        elif has_bl and has_df:
            tool, why = UDT, "objects and tables/joins in one document (UDT print layout)"
        elif layers:
            tool, why = IDT, "a single layer per document (IDT 'Save As' layout)"
        else:
            tool, why = UNKNOWN, "no universe structure recognised"
        if layers == [FOUNDATION]:
            own = info.get("data_foundation") or info.get("name") or ident
        else:
            own = info.get("universe") or info.get("business_layer") or ident or info.get("name")
        name = own or _universe_name_from_file(doc["file"])
        df_ref = info.get("data_foundation") if BUSINESS in layers else None
        parts.append({"file": doc["file"], "part": idx + 1, "parts_in_file": len(split), "tool": tool,
                      "tool_reason": why, "layers": layers, "name": _clean_name(name), "key": norm_key(name),
                      "df_ref": norm_key(df_ref) if df_ref else None, "parsed": parsed,
                      "counts": {"folders": len(parsed["folders"]), "objects": len(parsed["items"]),
                                 "tables": len(parsed["tables"]), "joins": len(parsed["joins"]),
                                 "contexts": len(parsed["contexts"])}})
    return parts


def _clean_name(s: str) -> str:
    s = re.sub(r"(?i)\.(pdf|txt|html?|unx|unv|blx|dfx)$", "", (s or "").strip())
    return s.strip(" -_") or "Universe"


# ------------------------------------------------------------------------------------------------ grouping
def assign(parts: list[dict], overrides: dict | None = None) -> None:
    """Set part['universe'] (group label). Pairs IDT Data Foundation parts with their Business Layer part.

    overrides: {"<file>#<part>": "<universe label>"} from the UI wins over everything."""
    overrides = overrides or {}
    for p in parts:
        p["universe"], p["paired_by"] = None, None
    bls = [p for p in parts if BUSINESS in p["layers"]]
    dfs = [p for p in parts if p["layers"] == [FOUNDATION]]
    for p in bls:
        p["universe"], p["paired_by"] = p["name"], "own name"
    used = set()
    for d in dfs:
        match = ([b for b in bls if b["df_ref"] and b["df_ref"] == d["key"]]
                 or [b for b in bls if b["key"] and b["key"] == d["key"]]
                 or [b for b in bls if b["key"] and d["key"] and (b["key"] in d["key"] or d["key"] in b["key"])])
        match = [b for b in match if FOUNDATION not in b["layers"]]
        if match:
            d["universe"] = match[0]["universe"]
            d["paired_by"] = "data foundation named by the business layer" if match[0]["df_ref"] == d["key"] \
                else "matching names"
            used.add(id(match[0]))
    # one leftover business layer + one leftover data foundation: pair them, and say so
    lone_b = [b for b in bls if FOUNDATION not in b["layers"] and id(b) not in used
              and not any(d["universe"] == b["universe"] for d in dfs)]
    lone_d = [d for d in dfs if d["universe"] is None]
    if len(lone_b) == 1 and len(lone_d) == 1:
        lone_d[0]["universe"] = lone_b[0]["universe"]
        lone_d[0]["paired_by"] = "the only unpaired business layer and data foundation (check this)"
    for p in parts:
        if p["universe"] is None:
            p["universe"], p["paired_by"] = p["name"], "own name"
        o = overrides.get(f"{p['file']}#{p['part']}")
        if o:
            p["universe"], p["paired_by"] = o, "set by you"


# ------------------------------------------------------------------------------------------------ merge -> bundle
def _dialect(text: str) -> tuple[str, str | None]:
    t = (text or "").lower()
    for word, d in DIALECTS:
        if word in t:
            return d, word
    return "", None


def _infer_tables(items: list[dict]) -> dict[str, dict]:
    """Tables and columns referenced by object SQL (used when there is no Data Foundation)."""
    found: dict[str, dict] = OrderedDict()
    for it in items:
        for sql in (it.get("select"), it.get("where")):
            if not sql:
                continue
            s = re.sub(r"'[^']*'", "''", sql)
            s = re.sub(r"@\w+\s*\(", "(", s)
            for m in _COLREF.finditer(s):
                tbl, col = m.group(1).strip('"[]'), m.group(2).strip('"[]')
                if tbl.lower() in _SQL_WORDS or re.fullmatch(r"\d+", col):
                    continue
                qual = None
                if "." in tbl:
                    qual, tbl = tbl.rsplit(".", 1)
                t = found.setdefault(tbl.upper(), {"name": tbl.upper(), "qualifier": qual, "type": "table",
                                                   "columns": OrderedDict(), "inferred": True})
                t["columns"][col.upper()] = None
    for t in found.values():
        t["columns"] = [{"name": c, "dataType": None} for c in t["columns"]]
    return found


def _join_key(expr: str) -> str:
    return re.sub(r"\s+", "", expr).upper()


def merge(label: str, parts: list[dict], mapping: dict | None = None) -> dict:
    """Parts assigned to one universe -> {"name", "tool", "layers", "warnings", "bundle", ...}."""
    mapping = {k.upper(): v for k, v in (mapping or {}).items()}
    tools = {p["tool"] for p in parts if p["tool"] != UNKNOWN}
    tool = tools.pop() if len(tools) == 1 else (UNKNOWN if not tools else "mixed")
    warnings: list[dict] = []

    def warn(sev, code, msg):
        warnings.append({"severity": sev, "code": code, "message": msg})

    info: dict = {}
    folders, items, tables, joins, contexts, prompts, hierarchies, security = (OrderedDict(), OrderedDict(),
                                                                               OrderedDict(), OrderedDict(), [], [],
                                                                               [], [])
    bl_files, df_files = [], []
    for p in parts:
        pr = p["parsed"]
        for k, v in pr["info"].items():
            info.setdefault(k, v)
        if BUSINESS in p["layers"]:
            bl_files.append(p["file"])
        if FOUNDATION in p["layers"]:
            df_files.append(p["file"])
        for f in pr["folders"]:
            folders.setdefault(f["path"].upper(), f)
        for it in pr["items"]:
            items.setdefault((it["folder"].upper(), it["name"].upper(), it["type"]), it)
        for t in pr["tables"]:
            key = t["name"].upper()
            if key in tables and t["columns"] and not tables[key]["columns"]:
                tables[key] = t
            tables.setdefault(key, t)
        for j in pr["joins"]:
            joins.setdefault(_join_key(j["expression"]), j)
        contexts += pr["contexts"]
        prompts += pr["prompts"]
        hierarchies += pr["hierarchies"]
        security += pr["security"]

    has_bl, has_df = bool(items), bool(joins or any(t["columns"] for t in tables.values()) or contexts)
    layers = [x for x, ok in ((BUSINESS, has_bl), (FOUNDATION, has_df)) if ok]
    missing = [x for x in (BUSINESS, FOUNDATION) if x not in layers]
    files = list(dict.fromkeys(p["file"] for p in parts))

    # ---------------- completeness warnings
    if tool == "mixed":
        warn("warning", "mixed_tools", "These documents look like they come from both Designer (UDT) and the "
             "Information Design Tool (IDT). Check that they really describe the same universe.")
    if FOUNDATION in missing and has_bl:
        if tool == UDT:
            warn("error", "udt_no_tables", "This Designer (UDT) print has classes and objects but no tables or "
                 "joins. Print the universe again with Tables, Joins and Contexts selected under Component "
                 "descriptions, so tables, join keys and cardinalities come through.")
        else:
            warn("error", "missing_data_foundation", "Only the Business Layer was supplied. An IDT universe needs "
                 "two documents: the Business Layer and the Data Foundation. Without the Data Foundation there "
                 "are no table definitions, column types, joins, cardinalities or contexts, so the Ossie model "
                 "has no relationships and its datasets are inferred from the objects' SQL. Ask for the Data "
                 "Foundation PDF (in IDT: right-click the .dfx > Save As > PDF) and add it here.")
    if BUSINESS in missing and has_df:
        warn("error", "missing_business_layer", "Only the Data Foundation was supplied, so there are no business "
             "objects (dimensions, attributes, measures, filters). Every column was turned into a plain field and "
             "the model has no metrics. Ask for the Business Layer PDF (in IDT: right-click the .blx > Save As > "
             "PDF) and add it here.")
    if not layers:
        warn("error", "nothing_found", "No universe objects, tables or joins were recognised in "
             f"{', '.join(files)}. Check that the file is a Designer print or an IDT 'Save As' report with a "
             "text layer.")
    if len(bl_files) > 1 and tool == IDT:
        warn("info", "several_business_layers", f"Business Layer content came from {len(bl_files)} documents "
             f"({', '.join(bl_files)}); objects with the same folder and name were kept once.")

    # ---------------- tables
    inferred = _infer_tables(list(items.values()))
    if not has_df:
        for k, t in inferred.items():
            tables.setdefault(k, t)
        if inferred:
            warn("warning", "inferred_tables", f"{len(inferred)} tables were inferred from object SQL "
                 f"({', '.join(list(inferred)[:8])}{'…' if len(inferred) > 8 else ''}). Their column types and "
                 "keys are unknown.")
    else:
        missing_tbl = [k for k in inferred if k not in tables and not any(
            (t.get("aliasOf") or "").upper() == k for t in tables.values())]
        for k in missing_tbl:
            tables[k] = inferred[k]
        if missing_tbl:
            warn("warning", "objects_on_unknown_tables", f"Objects read {len(missing_tbl)} tables that the Data "
                 f"Foundation document doesn't list ({', '.join(missing_tbl[:8])}). Check that the Data Foundation "
                 "PDF belongs to this universe.")
        # columns used by objects/joins but not listed on the table
        for k, t in tables.items():
            if t.get("inferred"):
                continue
            listed = {c["name"].upper() for c in t["columns"]}
            for c in (inferred.get(k) or {}).get("columns", []):
                if listed and c["name"] not in listed:
                    t["columns"].append({"name": c["name"], "dataType": None})

    qualifier = info.get("qualifier") or next((t["qualifier"] for t in tables.values() if t.get("qualifier")), None)
    dialect, engine = _dialect(" ".join(str(info.get(k) or "") for k in ("database", "connection")) + " "
                               + " ".join(p["parsed"]["info"].get("database", "") for p in parts))
    if not engine:
        warn("info", "unknown_dialect", "The database engine isn't named in the documents, so object SQL is "
             "parsed as generic SQL.")

    # ---------------- ids, joins, contexts
    df_tables = []
    for i, t in enumerate(tables.values(), 1):
        df_tables.append({"id": f"T_{_ident(t['name'])}", "name": t["name"].upper(), "type": t["type"],
                          "qualifier": t.get("qualifier") or qualifier,
                          **({"aliasOf": t["aliasOf"].upper()} if t.get("aliasOf") else {}),
                          **({"sql": t["sql"]} if t.get("sql") else {}),
                          "columns": [{"name": c["name"].upper(), "dataType": c.get("dataType")} for c in t["columns"]],
                          **({"description": t["description"]} if t.get("description") else {}),
                          "extraction": "inferred from object SQL" if t.get("inferred") else "data foundation"})
    df_joins, by_expr, by_name = [], {}, {}
    no_card = 0
    for i, j in enumerate(joins.values(), 1):
        jid = f"J{i:02d}"
        expr = re.sub(r"\s*=\s*", "=", j["expression"]) if " between " not in j["expression"].lower() \
            else j["expression"]
        expr = re.sub(r'["\[\]]', "", expr)
        card = j.get("cardinality")
        if card is None:
            no_card += 1
        df_joins.append({"id": jid, "expression": expr, "cardinality": card, "outer": j.get("outer", False),
                         "shortcut": j.get("shortcut", False)})
        by_expr[_join_key(expr)] = jid
        if j.get("name"):
            by_name[j["name"].upper()] = jid
    if no_card and has_df:
        warn("warning", "joins_without_cardinality", f"{no_card} of {len(df_joins)} joins have no cardinality in "
             "the document. They become relationships only where a primary key tells the direction; set the "
             "cardinality in the universe (or in mapping) and re-import.")
    df_contexts, unresolved_ctx = [], 0
    for c in contexts:
        ids = []
        for ref in c["joins"]:
            jid = by_expr.get(_join_key(re.sub(r'["\[\]]', "", ref))) or by_name.get(ref.upper())
            if jid:
                ids.append(jid)
            elif _JOIN_RE.search(ref) or ref.upper().startswith("J"):
                unresolved_ctx += 1
        df_contexts.append({"id": f"C_{_ident(c['name'])}", "name": c["name"], "description": c.get("description")
                            or "", "joins": list(dict.fromkeys(ids))})
    if unresolved_ctx:
        warn("warning", "context_joins_unresolved", f"{unresolved_ctx} join references in contexts didn't match "
             "a join of the Data Foundation.")
    if has_df and not contexts and len(df_joins) > 1:
        warn("info", "no_contexts", "No contexts were found. If the universe has several fact tables, check that "
             "the Contexts section was included in the export.")

    # ---------------- business layer
    uname = label
    bl_items, ids = [], set()
    if not has_bl and has_df:
        # Data Foundation only: one plain dimension per column so the datasets still carry fields
        for t in df_tables:
            if t["type"] == "derived" and not t["columns"]:
                continue
            for c in t["columns"]:
                bl_items.append({"type": "Dimension", "name": c["name"].replace("_", " ").title(),
                                 "folder": t["name"].title(), "description": None,
                                 "select": f"{t['name']}.{c['name']}", "where": None,
                                 "dataType": _datatype(c.get("dataType")) or "String", "projection": None,
                                 "parent": None, "hidden": False, "state": "Active", "format": None, "lov": None,
                                 "generated": True})
    for it in list(items.values()) + bl_items:
        base = f"O_{_ident(it['name'])}"
        oid, n = base, 2
        while oid in ids:
            oid, n = f"{base}_{n}", n + 1
        ids.add(oid)
        it["_id"] = oid
    name_to_id = {}
    for it in list(items.values()) + bl_items:
        name_to_id.setdefault(it["name"].upper(), it["_id"])
    out_items, no_sql = [], []
    for it in list(items.values()) + bl_items:
        folder = it["folder"] or ""
        path = folder if folder.upper().startswith(uname.upper() + "\\") else (
            f"{uname}\\{folder}" if folder else uname)
        rec = {"id": it["_id"], "type": it["type"], "path": path, "name": it["name"],
               "description": it.get("description") or "", "state": it.get("state", "Active"),
               "hidden": it.get("hidden", False), "select": it.get("select") or "",
               "projection": it.get("projection") or ("Sum" if it["type"] == "Measure" else "None"),
               "dataType": it.get("dataType") or ("Numeric" if it["type"] == "Measure" else "String")}
        if it.get("where"):
            rec["where"] = it["where"]
        if it.get("parent") and it["parent"].upper() in name_to_id:
            rec["parent"] = name_to_id[it["parent"].upper()]
        if it.get("format"):
            rec["format"] = {"numberFormat": it["format"]}
        if it.get("lov"):
            rec["lov"] = {"name": it["lov"], "automaticRefresh": None}
        if it.get("generated"):
            rec["extraction"] = "generated from a Data Foundation column (no Business Layer)"
        if it["type"] == "Measure" and not it.get("projection"):
            rec["extraction"] = "projection not in the document; Sum assumed"
        if it["type"] != "Filter" and not rec["select"]:
            no_sql.append(it["name"])
        if it["type"] == "Filter" and not rec.get("where") and not rec["select"]:
            no_sql.append(it["name"])
        out_items.append(rec)
    if no_sql:
        warn("warning", "objects_without_sql", f"{len(no_sql)} objects have no SQL definition in the document "
             f"({', '.join(no_sql[:6])}{'…' if len(no_sql) > 6 else ''}). Print/save with the object "
             "definitions (Select/Where) included.")
    measures_no_proj = sum(1 for it in items.values() if it["type"] == "Measure" and not it.get("projection"))
    if measures_no_proj:
        warn("info", "projection_assumed", f"{measures_no_proj} measures have no projection function in the "
             "document; Sum was assumed.")

    params = [{"id": f"P_{_ident(p['name'])}", "name": p["name"], "dataType": p.get("dataType") or "String",
               "multi": p.get("multi", False), "optional": p.get("optional", False), "default": p.get("default", [])}
              for p in prompts]
    hiers = [{"id": f"H_{_ident(h['name'])}", "name": h["name"],
              "levels": [name_to_id[x.upper()] for x in h["levels"] if x.upper() in name_to_id]}
             for h in hierarchies]
    secs = [{"id": f"S_{_ident(s['name'])}", "type": "rowRestriction", "name": s["name"], "table": s.get("table"),
             "where": s.get("where"), "groups": []} for s in security]

    # ---------------- mapping: BO table -> source used in Ossie
    obj_logical = {"Numeric": "Decimal", "String": "String", "Date": "Date", "DateTime": "DateTime",
                   "Boolean": "Boolean"}
    direct_types = {re.sub(r'["\[\]\s]', "", it["select"]).upper(): obj_logical[it["dataType"]]
                    for it in items.values() if it.get("select") and it.get("dataType") in obj_logical
                    and re.fullmatch(r"[\w$#\"\[\]]+\.[\w$#\"\[\]]+", it["select"].strip())}
    map_rows, unmapped = [], 0
    for t in df_tables:
        if t["type"] == "derived":
            continue
        base = (t.get("aliasOf") or t["name"]).upper()
        uc = mapping.get(t["name"]) or mapping.get(base)
        if not uc:
            unmapped += 1
            q = t.get("qualifier") or "bo"
            uc = f"{PLACEHOLDER_CATALOG}.{q}.{base}".lower()
        src = next((x for x in df_tables if x["name"] == base), t)
        pk = []
        for p in parts:
            for pt in p["parsed"]["tables"]:
                if pt["name"].upper() == base:
                    pk = pk or [c.lower() for c in pt.get("primary_key", [])]
        cols = {}
        for c in src["columns"]:
            if c.get("dataType"):
                cols[c["name"].lower()] = _logical(c["dataType"])
            elif f"{base}.{c['name']}" in direct_types:      # type known only from the object that reads it
                cols[c["name"].lower()] = direct_types[f"{base}.{c['name']}"]
        map_rows.append({"bo_table": t["name"], "uc_table": uc, "uc_columns": cols,
                         "uc_primary_key": pk})
    if unmapped:
        warn("info", "sources_are_bo_tables", f"{unmapped} tables have no Unity Catalog mapping, so their Ossie "
             f"`source` is a placeholder `{PLACEHOLDER_CATALOG}.<owner>.<table>` named after the BO table. Upload a mapping CSV (bo_table,uc_table) to "
             "point them at Unity Catalog.")

    universe_type = "unv" if tool == UDT else "unx"
    status = {"tool": tool, "layers_found": [LAYER_LABEL[x] for x in layers],
              "layers_missing": [LAYER_LABEL[x] for x in missing], "complete": not missing,
              "files": files, "business_layer_files": bl_files, "data_foundation_files": df_files,
              "warnings": warnings}
    now = _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    uid = "UNV_" + _ident(uname)
    manifest = {
        "bundle_version": "0.1",
        "source_system": {"type": "sap_bo", "version": f"{'Universe Designer (UDT, .unv)' if tool == UDT else ''}"
                          f"{'Information Design Tool (IDT, .unx)' if tool == IDT else ''}" or "unknown"},
        "extracted_at": now, "extractor": "Ontology Studio universe document import (PDF/TXT)",
        "universe": uid, "reports": [],
        "extraction_methods": {
            "universe.businessLayer": f"document:{', '.join(bl_files)}" if bl_files else "not supplied",
            "universe.dataFoundation": f"document:{', '.join(df_files)}" if df_files else "not supplied",
            "reports": "not supplied"},
        "counts": {"tables": len(df_tables), "joins": len(df_joins), "contexts": len(df_contexts),
                   "items": len(out_items), "reports": 0},
        "document_import": status,
    }
    universe = {
        "id": uid, "cuid": hashlib.sha1(uname.encode()).hexdigest()[:20], "name": uname, "type": universe_type,
        "description": info.get("description") or "",
        "connection": {"name": info.get("connection"), "dialect": dialect, "qualifier": qualifier,
                       "engine": info.get("database")},
        "dataFoundation": {"tables": df_tables, "joins": df_joins, "contexts": df_contexts},
        "businessLayer": {"items": out_items, "parameters": params, "hierarchies": hiers, "securityProfiles": secs},
    }
    return {"name": uname, "tool": tool, "layers": layers, "missing": missing, "complete": not missing,
            "files": files, "warnings": warnings, "status": status,
            "bundle": {"manifest": manifest, "universe": universe, "mapping": {"tables": map_rows}, "reports": []}}


def _logical(t: str | None) -> str:
    s = (t or "").lower()
    if re.search(r"date|time", s):
        return "Date" if "date" in s and "time" not in s else "DateTime" if "time" in s else "Date"
    if re.search(r"num|int|dec|float|double|real|money", s):
        return "Integer" if re.search(r"\bint|number\(\d+\)$|number\(\d+,\s*0\)", s) else "Decimal"
    if "bool" in s or s == "bit":
        return "Boolean"
    return "String"


# ------------------------------------------------------------------------------------------------ entry points
def build(docs: list[dict], overrides: dict | None = None, mapping: dict | None = None) -> dict:
    """Documents -> {"documents": [part rows], "universes": [merge results]}."""
    parts = []
    errors = []
    for d in docs:
        if d.get("error"):
            errors.append({"file": d["file"], "error": d["error"]})
            continue
        parts += analyse(d)
    assign(parts, overrides)
    groups: dict[str, list[dict]] = OrderedDict()
    for p in parts:
        groups.setdefault(p["universe"], []).append(p)
    universes = [merge(label, ps, mapping) for label, ps in groups.items()]
    rows = [{"file": p["file"], "part": p["part"], "parts_in_file": p["parts_in_file"], "detected_name": p["name"],
             "universe": p["universe"], "tool": p["tool"], "layers": [LAYER_LABEL[x] for x in p["layers"]],
             "paired_by": p["paired_by"], "tool_reason": p["tool_reason"], **p["counts"]} for p in parts]
    return {"documents": rows, "universes": universes, "errors": errors}


def expand_zips(files: list[tuple[str, bytes]]) -> tuple[list[tuple[str, bytes]], dict | None]:
    """Unpack .zip uploads: universe documents inside become files; a *mapping*.csv inside becomes the mapping."""
    import zipfile
    out, mapping = [], None
    for name, data in files:
        if not name.lower().endswith(".zip"):
            out.append((name, data))
            continue
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in sorted(z.infolist(), key=lambda i: i.filename):
                fn = info.filename.replace("\\", "/")
                base = fn.split("/")[-1]
                if info.is_dir() or base.startswith(".") or "__MACOSX" in fn:
                    continue
                low = base.lower()
                if low.endswith((".pdf", ".txt", ".htm", ".html")) and not low.startswith("readme"):
                    out.append((base, z.read(info)))
                elif low.endswith(".csv") and "mapping" in low:
                    mapping = {**(mapping or {}), **read_mapping_csv(z.read(info).decode("utf-8-sig"))}
    return out, mapping


def from_files(files: list[tuple[str, bytes]], overrides: dict | None = None, mapping: dict | None = None) -> dict:
    files, zmap = expand_zips(files)
    if zmap:
        mapping = {**zmap, **(mapping or {})}
    docs = []
    for name, data in files:
        try:
            docs.append(read_document(name, data))
        except DocumentError as e:
            docs.append({"file": name, "error": str(e)})
    return build(docs, overrides, mapping)


def read_mapping_csv(text: str) -> dict:
    """CSV with columns bo_table,uc_table (header optional) -> {BO_TABLE: uc_table}."""
    import csv
    out = {}
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 2 or not row[0].strip():
            continue
        if _k(row[0]) in ("bo table", "bo_table", "table") and _k(row[1]).startswith("uc"):
            continue
        out[row[0].strip().upper()] = row[1].strip()
    return out


def report_md(imp: dict) -> str:
    """Import report (Markdown): documents, detected tool/layers, pairing and warnings per universe."""
    lines = ["# Universe document import", "", "| File | Part | Universe | Tool | Layers | Objects | Tables | Joins | "
             "Paired by |", "|---|---|---|---|---|---|---|---|---|"]
    for r in imp["documents"]:
        lines.append(f"| {r['file']} | {r['part']}/{r['parts_in_file']} | {r['universe']} | {r['tool']} | "
                     f"{', '.join(r['layers']) or 'none'} | {r['objects']} | {r['tables']} | {r['joins']} | "
                     f"{r['paired_by']} |")
    for e in imp.get("errors", []):
        lines.append(f"| {e['file']} | – | – | – | unreadable: {e['error']} | | | | |")
    for u in imp["universes"]:
        lines += ["", f"## {u['name']} ({u['tool']})", "",
                  f"Layers found: {', '.join(LAYER_LABEL[x] for x in u['layers']) or 'none'} · "
                  f"missing: {', '.join(LAYER_LABEL[x] for x in u['missing']) or 'none'}", ""]
        icon = {"error": "⛔", "warning": "⚠️", "info": "ℹ️"}
        lines += [f"- {icon.get(w['severity'], '')} **{w['code']}**: {w['message']}" for w in u["warnings"]] or \
                 ["- No warnings."]
    return "\n".join(lines) + "\n"


def completeness_note(status: dict | None) -> str | None:
    """One paragraph for the Ossie model's ai_context when the universe was imported incomplete."""
    if not status or status.get("complete"):
        return None
    miss = " and ".join(status.get("layers_missing") or [])
    if "Data Foundation" in miss and "Business Layer" not in miss:
        return ("This model was built from the SAP BO Business Layer only (no Data Foundation), so table joins "
                "are unknown: do not combine datasets in one query unless a relationship is listed, and treat "
                "dataset sources as unverified.")
    if "Business Layer" in miss and "Data Foundation" not in miss:
        return ("This model was built from the SAP BO Data Foundation only (no Business Layer): fields are raw "
                "columns without business names or descriptions, and there are no governed metrics.")
    return f"This model was built from an incomplete SAP BO universe export (missing: {miss})."
````

### 5.4 `make_sample.py`

````python
#!/usr/bin/env python3
"""
Writes a small, synthetic test folder for the extractor (no SAP data needed):

    <out>/Mini_Sales_bundle.zip      extract bundle: universe "Mini Sales" + 2 Web Intelligence reports
    <out>/Mini_Sales_universe.txt    Universe Designer (UDT) print of the same universe, as text
    <out>/Marketing_BL.txt           IDT Business Layer of a 2nd universe, no Data Foundation
    <out>/Legacy.unv                 a stand-in for a native SAP binary file

Expected result of `python bo_extract.py <out>`: 2 universes (Mini Sales merged from the zip and the UDT text),
4 tables, 4 joins, 2 contexts, 1 conflict ('Revenue'), 1 shared definition ('Sales Amount' = 'Revenue' in Mini
Sales), 1 shared WHERE rule (filter 'Open Orders' = restriction of 'Open Order Amount'), 1 shared calculation used by both reports, Marketing's Data Foundation reported missing, Legacy.unv
inventoried only.

    python make_sample.py sample_folder
"""
import json
import pathlib
import sys
import zipfile

UNIVERSE = {
    "id": "UNX_MINI", "cuid": "AZminiSales000000001", "name": "Mini Sales", "type": "unv",
    "description": "Small sales universe for testing.",
    "connection": {"name": "MINI_ORACLE", "dialect": "oracle", "qualifier": "SALES"},
    "dataFoundation": {
        "tables": [
            {"id": "T_ORDERS", "name": "ORDERS", "type": "table", "qualifier": "SALES",
             "columns": [{"name": "ORDER_ID", "dataType": "NUMBER(10)"}, {"name": "CUSTOMER_ID", "dataType": "NUMBER(10)"},
                         {"name": "ORDER_DATE", "dataType": "DATE"}, {"name": "AMOUNT", "dataType": "NUMBER(12,2)"},
                         {"name": "STATUS", "dataType": "VARCHAR2(10)"}], "primary_key": ["ORDER_ID"]},
            {"id": "T_CUSTOMERS", "name": "CUSTOMERS", "type": "table", "qualifier": "SALES",
             "columns": [{"name": "CUSTOMER_ID", "dataType": "NUMBER(10)"}, {"name": "CUSTOMER_NAME", "dataType": "VARCHAR2(100)"},
                         {"name": "REGION", "dataType": "VARCHAR2(20)"}], "primary_key": ["CUSTOMER_ID"]},
            {"id": "T_BANDS", "name": "AMOUNT_BANDS", "type": "table", "qualifier": "SALES",
             "columns": [{"name": "BAND", "dataType": "VARCHAR2(10)"}, {"name": "LO", "dataType": "NUMBER"},
                         {"name": "HI", "dataType": "NUMBER"}]},
            {"id": "T_BILL_TO", "name": "BILL_TO", "type": "alias", "aliasOf": "CUSTOMERS", "qualifier": "SALES",
             "columns": [{"name": "CUSTOMER_ID", "dataType": "NUMBER(10)"}, {"name": "CUSTOMER_NAME", "dataType": "VARCHAR2(100)"}]},
        ],
        "joins": [
            {"id": "J1", "expression": "ORDERS.CUSTOMER_ID=CUSTOMERS.CUSTOMER_ID", "cardinality": "N-1"},
            {"id": "J2", "expression": "ORDERS.AMOUNT BETWEEN AMOUNT_BANDS.LO AND AMOUNT_BANDS.HI", "cardinality": "N-1"},
            {"id": "J3", "expression": "ORDERS.CUSTOMER_ID=BILL_TO.CUSTOMER_ID", "cardinality": "N-1", "outer": True},
            {"id": "J4", "expression": "CUSTOMERS.REGION=BILL_TO.CUSTOMER_NAME", "cardinality": None, "shortcut": True},
        ],
        "contexts": [
            {"id": "C1", "name": "Orders by customer", "joins": ["J1", "J2"]},
            {"id": "C2", "name": "Orders by bill-to", "joins": ["J3", "J2"]},
        ],
    },
    "businessLayer": {
        "items": [
            {"id": "O_CUST", "type": "Dimension", "path": "Mini Sales\\Customer", "name": "Customer",
             "description": "Customer name.", "select": "CUSTOMERS.CUSTOMER_NAME", "dataType": "String",
             "lov": {"name": "LOV Customer"}},
            {"id": "O_REG", "type": "Dimension", "path": "Mini Sales\\Customer", "name": "Region",
             "description": "Sales region.", "select": "CUSTOMERS.REGION", "dataType": "String"},
            {"id": "O_DATE", "type": "Dimension", "path": "Mini Sales\\Time", "name": "Order Date",
             "description": "Order date.", "select": "ORDERS.ORDER_DATE", "dataType": "Date"},
            {"id": "O_BAND", "type": "Dimension", "path": "Mini Sales\\Orders", "name": "Amount Band",
             "description": "Order size band.", "select": "AMOUNT_BANDS.BAND", "dataType": "String"},
            {"id": "M_REV", "type": "Measure", "path": "Mini Sales\\Measures", "name": "Revenue",
             "description": "Sum of order amounts.", "select": "SUM(ORDERS.AMOUNT)", "projection": "Sum",
             "dataType": "Numeric"},
            {"id": "M_SALES", "type": "Measure", "path": "Mini Sales\\Legacy", "name": "Sales Amount",
             "description": "Old name for revenue.", "select": "sum( orders.amount )", "projection": "Sum",
             "dataType": "Numeric"},
            {"id": "M_OPEN", "type": "Measure", "path": "Mini Sales\\Measures", "name": "Open Order Amount",
             "description": "Amount of open orders.", "select": "SUM(ORDERS.AMOUNT)", "where": "ORDERS.STATUS = 'OPEN'",
             "projection": "Sum", "dataType": "Numeric"},
            {"id": "M_CNT", "type": "Measure", "path": "Mini Sales\\Measures", "name": "Order Count",
             "description": "Number of orders.", "select": "COUNT(DISTINCT ORDERS.ORDER_ID)", "projection": "Sum",
             "dataType": "Numeric"},
            {"id": "F_OPEN", "type": "Filter", "path": "Mini Sales\\Filters", "name": "Open Orders",
             "description": "Only open orders.", "where": "ORDERS.STATUS = 'OPEN'"},
            {"id": "F_REG", "type": "Filter", "path": "Mini Sales\\Filters", "name": "Region Prompt",
             "description": "Asks for regions.",
             "where": "@Select(Customer\\Region) IN @Prompt('Select Region(s):','A','Customer\\Region',multi,constrained,persistent)"},
        ],
        "parameters": [{"id": "P_REG", "name": "Select Region(s):", "dataType": "String", "multi": True,
                        "optional": False, "boundObject": "O_REG"}],
        "hierarchies": [{"id": "H_GEO", "name": "Geography", "levels": ["O_REG", "O_CUST"]}],
        "securityProfiles": [{"id": "S_EAST", "type": "rowRestriction", "name": "East team", "table": "CUSTOMERS",
                              "where": "CUSTOMERS.REGION = 'East'", "groups": ["East sales"]}],
    },
}

SQL = ("SELECT CUSTOMERS.REGION, SUM(ORDERS.AMOUNT) FROM SALES.ORDERS ORDERS, SALES.CUSTOMERS CUSTOMERS "
       "WHERE ORDERS.CUSTOMER_ID=CUSTOMERS.CUSTOMER_ID AND ORDERS.STATUS = 'OPEN' GROUP BY CUSTOMERS.REGION")


def report(rid, name, objects, conditions, variables):
    return {"id": rid, "cuid": f"AZmini{rid}000000000000", "name": name, "folder": "Public Folders/Sales",
            "usage": {"refreshes_90d": 10, "users_90d": 3},
            "dataProviders": [{"id": "DP0", "name": "Query 1", "dataSourceId": "UNX_MINI", "dataSourceType": "unx",
                               "querySpecification": {"resultObjects": objects,
                                                      "filters": {"operator": "And", "conditions": conditions}},
                               "customSql": False, "promptValues": {}, "queryPlan": {"statements": [SQL]}}],
            "variables": variables,
            "reports": [{"id": "RPT1", "name": "Report 1",
                         "blocks": [{"id": "B1", "type": "Table", "axes": ["Region"], "measures": ["Revenue"]}]}]}


SHARE = {"id": "V1", "name": "Share %", "qualification": "Measure", "formula": "=[Revenue]/[Revenue] In Report"}
REPORTS = [
    report("R1", "R1 Open revenue by region", ["O_REG", "M_REV"], [{"predefinedFilter": "F_OPEN"}],
           [SHARE, {"id": "V2", "name": "Big Region", "qualification": "Dimension",
                    "formula": "=If([Revenue] > 1000) Then \"Big\" Else \"Small\""}]),
    report("R2", "R2 Revenue share", ["O_REG", "O_CUST", "M_REV"], [{"predefinedFilter": "F_OPEN"}],
           [{**SHARE, "id": "V9", "name": "Revenue Share"}]),
]

UDT_TEXT = """Universe Designer - universe documentation
General Information
Universe Name: Mini Sales
Connection: MINI_ORACLE
Database engine: Oracle 19c
Classes
Class: Customer
Object: Customer
Qualification: Dimension
Type: Character
Description: Customer name.
Select: CUSTOMERS.CUSTOMER_NAME
Object: Region
Qualification: Dimension
Type: Character
Description: Sales region.
Select: CUSTOMERS.REGION
Class: Measures
Object: Revenue
Qualification: Measure
Type: Number
Description: Sum of order amounts.
Select: SUM(ORDERS.AMOUNT)
Projection function: Sum
Tables
Table: ORDERS
Columns:
ORDER_ID (NUMBER(10))
CUSTOMER_ID (NUMBER(10))
ORDER_DATE (DATE)
AMOUNT (NUMBER(12,2))
STATUS (VARCHAR2(10))
Table: CUSTOMERS
Columns:
CUSTOMER_ID (NUMBER(10))
CUSTOMER_NAME (VARCHAR2(100))
REGION (VARCHAR2(20))
Joins
Join: ORDERS.CUSTOMER_ID=CUSTOMERS.CUSTOMER_ID
Cardinality: n-1
Outer join: No
"""

MARKETING_BL = """Information Design Tool - Business Layer
Business Layer: Marketing
Folder: Campaigns
Dimension: Campaign
Description: Campaign name.
Select: CAMPAIGNS.NAME
Measure: Revenue
Description: Campaign revenue.
Select: SUM(CAMPAIGN_RESULTS.REVENUE)
Projection function: Sum
"""


def main(out: str) -> None:
    d = pathlib.Path(out)
    d.mkdir(parents=True, exist_ok=True)
    manifest = {"bundle_version": "0.1", "source_system": {"type": "sap_bo", "version": "synthetic"},
                "extracted_at": "2026-12-31T00:00:00Z", "extractor": "make_sample.py", "universe": "UNX_MINI",
                "reports": [r["id"] for r in REPORTS]}
    with zipfile.ZipFile(d / "Mini_Sales_bundle.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
        z.writestr("universe.json", json.dumps(UNIVERSE, indent=2))
        for r in REPORTS:
            z.writestr(f"reports/{r['id']}.json", json.dumps(r, indent=2))
    (d / "Mini_Sales_universe.txt").write_text(UDT_TEXT, encoding="utf-8")
    (d / "Marketing_BL.txt").write_text(MARKETING_BL, encoding="utf-8")
    (d / "Legacy.unv").write_bytes(b"\x00\x01SAP-binary-stand-in")
    print(f"Wrote sample folder {d.resolve()}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "sample_folder")
````

### 5.5 `test_sample.py`

````python
"""Self-contained checks for the standalone extractor: python -m pytest test_sample.py (needs pytest + pypdf)."""
import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bo_extract  # noqa: E402
import make_sample  # noqa: E402


def _run(tmp_path):
    make_sample.main(str(tmp_path))
    return bo_extract.run(str(tmp_path), quiet=True)


def test_single_command_writes_the_json(tmp_path):
    make_sample.main(str(tmp_path))
    r = subprocess.run([sys.executable, str(HERE / "bo_extract.py"), str(tmp_path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    d = json.loads((tmp_path / "bo_metadata.json").read_text(encoding="utf-8"))
    assert d["schema"] == "bo-metadata/1.0"


def test_counts_and_merge(tmp_path):
    d = _run(tmp_path)
    s = d["summary"]
    assert (s["universes"], s["connections"], s["joins"], s["contexts"], s["reports"], s["calculations"]) == \
        (2, 1, 4, 2, 2, 2)
    mini = next(u for u in d["universes"] if u["name"] == "Mini Sales")
    assert len(mini["sources"]) == 2                       # zip + UDT text merged into one universe
    assert mini["counts"]["tables"] == 4 and mini["counts"]["objects"] == 10


def test_no_duplicate_meanings(tmp_path):
    d = _run(tmp_path)
    ids = [x["id"] for k in ("tables", "columns", "joins", "contexts", "concepts", "business_objects", "rules",
                             "calculations", "prompts", "reports") for x in d[k]]
    assert len(ids) == len(set(ids))
    rev = next(c for c in d["concepts"] if c["name"] == "Revenue" and "universe:mini_sales" in c["universes"])
    assert rev["synonyms"] == ["Sales Amount"] and len(rev["objects"]) == 2
    assert any(f["code"] == "conflict" and "'Revenue'" in f["message"] for f in d["findings"])
    share = next(c for c in d["calculations"] if c["name"] == "Share %")
    assert share["synonyms"] == ["Revenue Share"] and len(share["used_in"]) == 2
    where = [r for r in d["rules"] if "ORDERS.STATUS" in r["logic"]]
    assert len(where) == 1 and where[0].get("also_used_as") == ["predefined_filter"]


def test_rules_joins_missing_layers_native(tmp_path):
    d = _run(tmp_path)
    kinds = {r["type"] for r in d["rules"]}
    assert {"join_condition", "outer_join", "shortcut_join", "context", "object_restriction", "predefined_filter",
            "prompt", "row_security", "report_calculation"} <= kinds
    j = next(j for j in d["joins"] if "BETWEEN" in j["expression"])
    assert j["kind"] == "theta" and j["operator"] == "BETWEEN"
    st = {(r["area"], r["layer"].split(" (")[0]): r["status"] for r in d["completeness"]}
    assert st[("Universe Marketing", "Data Foundation")] == "missing"
    assert st[("Universe Mini Sales", "Data Foundation")] == "captured"
    assert [n["extension"] for n in d["inputs"]["native_sap_files"]] == [".unv"]
    p = d["prompts"][0]
    assert p["multi"] is True and p["bound_object"] == "object:mini_sales/customer/region"


def test_same_report_in_two_inputs_is_merged(tmp_path):
    import zipfile
    make_sample.main(str(tmp_path))
    r2 = json.loads(json.dumps(make_sample.REPORTS[1]))
    r2["variables"].append({"id": "V7", "name": "Extra", "qualification": "Measure", "formula": "=[Revenue]*2"})
    r2["dataProviders"][0]["queryPlan"]["statements"] = ["SELECT 1 FROM ORDERS"]
    with zipfile.ZipFile(tmp_path / "later_copy.zip", "w") as z:
        z.writestr("reports/R2.json", json.dumps(r2))
    d = bo_extract.run(str(tmp_path), quiet=True)
    rep = next(r for r in d["reports"] if r["bo_id"] == "R2")
    assert len(rep["sources"]) == 2 and "calc:extra" in rep["variables"]
    assert any(f["code"] == "source_disagreement" and "R2" in f["message"] for f in d["findings"])
````

### 5.6 `build_exe.bat`

````bat
@echo off
rem Builds dist\bo-extract.exe (one file, no Python needed on the target PC).
rem Run once on any Windows PC with Python 3.9+ installed.
setlocal
cd /d "%~dp0"
python -m venv .venv || goto :err
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip >nul
python -m pip install -r requirements.txt pyinstaller || goto :err
pyinstaller --onefile --console --name bo-extract --hidden-import bo_pdf --collect-submodules pypdf bo_extract.py || goto :err
echo.
echo Built dist\bo-extract.exe
echo Copy it into the folder that holds your SAP BO zip and PDFs, then double-click it or run: bo-extract
goto :eof
:err
echo Build failed.
exit /b 1
````

### 5.7 `build_exe.sh`

````sh
#!/usr/bin/env sh
# Builds dist/bo-extract for macOS/Linux (PyInstaller can't cross-compile: build the Windows exe on Windows).
set -e
cd "$(dirname "$0")"
python3 -m venv .venv
. .venv/bin/activate
pip install -q -r requirements.txt pyinstaller
pyinstaller --onefile --console --name bo-extract --hidden-import bo_pdf --collect-submodules pypdf bo_extract.py
echo "Built dist/bo-extract"
````

### 5.8 `README.md`

````markdown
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
````

## 6. Check the rebuild

```text
pip install pypdf pytest
python make_sample.py sample_folder
python bo_extract.py sample_folder
python -m pytest -q test_sample.py
```

Expected: `pytest` reports **5 passed**, and the run on `sample_folder` prints 2 universes, 1 connection,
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
