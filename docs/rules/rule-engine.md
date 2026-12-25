# ⚙️ Rule Engine: YAML rules from metadata to Apache Ossie

The Rule Engine turns input metadata into an Apache Ossie `0.3.0.dev0` model with a rule set written in YAML. The
rules are data, not code: you can read them, switch them on and off, edit them, add your own, download the set and
use it again on the next source. The built-in set is
[`modules/rules/default.rules.yaml`](../../modules/rules/default.rules.yaml).

It has its own **Rule Engine** page (under **Build** in the sidebar), which works with or without an open model, and a
**⚙️ Rule Engine** tab in the SAP BusinessObjects workspace.

## Inputs

Every input is first normalized into one shape (tables, columns, joins and, for SAP BO, business objects), so the same
rules work on all of them.

| Input | Where it comes from | Holds |
|---|---|---|
| SAP BO universe | an extract bundle `.zip`, universe documents (`.zip` / `.pdf`), or the SAP BO workspace's upload | tables, joins (with cardinality), dimensions, details, measures, filters, `@functions`, the BO → Unity Catalog mapping |
| Catalog model | the model open in the studio (built from Unity Catalog, SQLite / `.sql`, or an Ossie upload), or a studio ontology `.yaml` | tables, columns with types and comments, primary keys, many-to-one joins |
| Columns CSV | an export of `information_schema.columns` (`table_catalog, table_schema, table_name, column_name, data_type, comment`; `is_primary_key` optional) | tables and columns |
| Metadata JSON | any tool's export in the engine's shape (below) | whatever it lists |

Two samples are always in the picker: the *CNR Finance* SAP BO universe and the *Retail* star schema.

Metadata JSON shape (only `tables` is required):

```json
{"name": "shop",
 "tables": [{"name": "orders", "source": "main.shop.orders", "description": "...",
             "columns": [{"name": "id", "type": "BIGINT", "pk": true}, {"name": "total", "type": "DECIMAL(10,2)"}]}],
 "joins": [{"from_table": "orders", "from_columns": ["cust_id"], "to_table": "customers", "to_columns": ["id"]}]}
```

## How the rules adapt to the input

1. **`auto` variables** are detected from the metadata every time it changes, each with a reason you can read in
   **Variables & types**: `table_prefixes` (prefixes a quarter or more of the tables share, such as `DIM_`),
   `key_suffixes` (`_ID`, `_KEY`, `_CODE` …), `audit_columns` (columns on 60% or more of the tables that are never
   joined), `catalog` and `source_dialect`. Type a value to pin one; **Pin what was detected** freezes them all.
2. **Rule status** per input: 🟢 active (matched *n* of *m*), ⚪ no match, ➖ not applicable (the input has none of the
   elements the rule is for, or `applies_to` leaves this input out), ⏸️ disabled, ⛔ error. SAP BO measure rules
   step aside on a catalog input; the catalog-only "row count" and "SUM" rules step aside on SAP BO.
3. **Suggestions** for patterns the set misses: raw types no `type_map` row knows, flag columns stored as numbers,
   date-named columns stored as text, SAP BO tables with no Unity Catalog table, objects with `@Prompt`, hidden
   objects, tables that end up with no primary key, catalog inputs with no metrics. **Add** puts the suggestion in
   the rule set.

## The page

| View | What you do there |
|---|---|
| Rules | every rule with its status for this input; tick **on** to switch one on or off |
| Rule editor | edit one rule as YAML (checked before it is saved), move it up or down, copy, delete, add one from a template; see every element it touched and every finding it raised |
| Variables & types | `auto` / pinned variables with what was detected and why; the editable type map; the raw types in this input and what they map to |
| Suggestions | suggested rules with the evidence; add one or all |
| Ossie preview | the generated model, the Ossie check (schema + semantic checks), rule findings; download it or **Open in Ontology Studio** |
| Trace | every input element, what it became and which rules shaped it |
| Rule set YAML | the whole file: edit and apply, download, upload a saved set, reset to the built-in one |

## Rule set format

```yaml
rule_engine: 1
name: My rules
settings:
  model_name: "{{ meta.name | snake }}"
  model_description: "{{ meta.description }}"
  trace: true                 # record in each element which rules made it (RULE_ENGINE extension)
vars:
  table_prefixes: auto        # detected; or pin: [DIM_, FACT_]
type_map:                     # raw type -> Ossie DataType; regex, case-insensitive, first match wins
  - {match: '^NUMBER\(\s*1\s*\)$', datatype: Boolean}
rules:
  - id: dataset-per-table
    title: Each table becomes a dataset
    for: table                # table | column | join | object | model
    applies_to: [sap_bo]      # optional: sap_bo, catalog, columns_csv, json
    enabled: true
    when: {}                  # conditions; all must hold
    then:
      dataset:
        name: "{{ table.name | strip_prefix(vars.table_prefixes) | snake }}"
```

Rules run per element kind in a fixed order: tables, columns, joins, business objects, model. For each element every
enabled rule that matches is applied top to bottom; when two rules set the same property, the later one wins.
`skip: true` leaves the element out; `stop: true` ends the rules for that element.

### Conditions (`when`)

A key is a property of the element (`name`, `datatype`, `pk` …) or a path (`table.role`, `vars.catalog`). A test is a
value (equals, case-insensitive), a list (one of) or a mapping of `equals`, `not_equals`, `in`, `not_in`,
`matches`, `not_matches` (regex, case-insensitive), `starts_with`, `ends_with`, `contains`, `exists`, `empty`,
`gt`, `gte`, `lt`, `lte`. Combine with `any: [...]`, `all: [...]`, `not: {...}`. Test values can be templates:
`name: {in: "{{ vars.audit_columns }}"}`.

### Actions (`then`)

| For | Actions |
|---|---|
| table | `dataset {name, source, description, primary_key, synonyms, instructions}`, `metric {scope: dataset, name, expression, …}` |
| column | `field {name, expression, datatype, description, label, is_time, synonyms, instructions}`, `primary_key: true`, `metric {scope: dataset, …}` |
| join | `relationship {name, from, to, from_columns, to_columns, synonyms}` (dataset and field names are filled in) |
| object | `metric {name, expression, description, datatype, synonyms, scope}`, `field {mode: enrich, add or auto, …}`, `extension {key, value}` |
| model | `model {name, description, instructions, synonyms}` |
| any | `flag {severity, message}`, `skip: true`, `stop: true` |

`field` on a business object: `enrich` adds the object's description and name (as a synonym) to the field of the
column it reads; `add` makes a new field from its expression; `auto` enriches when it can, else adds.

### Element properties

| Element | Properties |
|---|---|
| table | `name schema source qualified description kind role (fact / dimension / entity) mapped primary_key columns column_count joins_in joins_out dataset` |
| column | `name type uc_type datatype description pk is_key in_join numeric position source_name field table` |
| join | `id from_table to_table from_columns to_columns from_dataset to_dataset cardinality shortcut outer expression` |
| object | `kind (dimension / attribute / measure / filter) name folder description select where projection aggregation datatype ossie_type hidden tables table column table_count bare_column bo_functions dataset` |
| everywhere | `meta.name meta.kind meta.description meta.dialect meta.source_label vars.* settings.*` |

### Templates and filters

`"{{ path | filter | filter(arg, arg) }}"`. A string that is only one template keeps the value's type (a list stays
a list). Arguments are quoted strings, numbers, `true`/`false`/`null` or paths. Nothing is evaluated as Python.

| Filter | Does |
|---|---|
| `lower upper title trim snake camel pascal words singular` | text case and shape (`words`: `CUSTOMER_ID` → `Customer Id`) |
| `strip_prefix(x) strip_suffix(x)` | remove one of the prefixes / suffixes (string or list) |
| `replace(a, b) regex_replace(pattern, repl)` | text replacement |
| `default(x) join(sep) first last length list` | values and lists |
| `agg` | SAP BO projection → SQL aggregate (`Sum` → `SUM`) |
| `datatype` | raw type → Ossie DataType through the type map |
| `dataset` | table name → its dataset name |
| `filtered(where)` | folds a SAP BO measure's WHERE into the aggregate: `SUM(x)` → `SUM(CASE WHEN … THEN x END)` |
| `sql` | resolves `@Aggregate_Aware` (most detailed), `@Select`, `@Where`, `@Prompt` (→ `:parameter`) and rewrites `TABLE.COLUMN` to `dataset.field` for model metrics |
| `local_sql` | the same, but writes bare field names (for a field on its own dataset) |

## Output

A validated Ossie `0.3.0.dev0` document. With `settings.trace: true` every dataset, field, relationship and metric
carries a `RULE_ENGINE` non-portable extension listing the rules that made it and the source table or column; the
model-level extension records the rule set, the input and anything rules stored with `extension` (the built-in set
keeps SAP BO predefined filters there). Elements a rule could not build (no expression, unresolved column, datatype
outside the Ossie enum) are left out with a finding instead of guessed.

## Command line

```bash
python -m modules.rules samples/sapbo/universe_docs/udt/CNR_Finance_universe.pdf -o out/ --report
python -m modules.rules columns.csv -r my.rules.yaml -o model.ossie.yaml
```

`--report` prints each rule's status, the findings and the suggestions. The exit code is 1 when the model does not
pass the Ossie check, 2 when the rule set has problems.
