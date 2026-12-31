# Complete SAP BO metadata (repository scan)

SAP BusinessObjects keeps its metadata in several places, and no single export holds all of it. A one-universe
extract (see [live-extraction.md](live-extraction.md)) is enough to convert that universe, but a migration audit,
an ongoing catalog or an impact analysis needs the whole repository. The **repository scan** captures every layer
from the best source available and then says, layer by layer, what is still missing and how to get it. It never
presents a partial extract as complete.

In the app: **New model → Non-Databricks → SAP BusinessObjects → BO server (live, no upload) → 📚 Complete
repository scan**. The **📚 Repository** tab shows the result; every universe the scan extracted also shows up in
🔎 Analyze Metadata, ⚙️ Rule Engine and *Convert a universe from the scan*.

From the command line (password in `BO_PASSWORD`):

```bash
python -m modules.sapbo repo --url https://bo:6405/biprws --user svc_ossie --deep -o runs/repo
python -m modules.sapbo repo -o runs/repo                          # resume a capped or failed scan
python -m modules.sapbo repo -o runs/repo --fresh                  # start again
python -m modules.sapbo repo --audit-sql --audit-prefix bo_audit.dbo > audit_usage.sql
python -m modules.sapbo repo -o runs/repo --offline --add audit.csv security.csv extracts/ crystal.json
```

`runs/repo` then holds `REPORT.md` (completeness), `staging/bo_*.csv` (and `.parquet` when pyarrow is installed),
`completeness.csv`, `inventory.json`, `load_to_unity_catalog.sql`, `bundles/<universe>_bundle.zip` and
`repository_scan.zip`, which the app opens under *…or open a saved scan*.

## Layers and where each comes from

| Layer | Source | In the app? |
|---|---|---|
| Folders (documents, universes, connections) | CMS query `CI_INFOOBJECTS` / `CI_APPOBJECTS` | yes |
| Universes (`.unv` and `.unx`), connections | CMS query `CI_APPOBJECTS` | yes |
| Documents: Web Intelligence, Crystal, Excel, PDF, publications… | CMS query `CI_INFOOBJECTS` (`SI_INSTANCE = 0`) | yes |
| Users, groups, group membership | CMS query `CI_SYSTEMOBJECTS` | yes |
| Recurring schedules | CMS query (`SI_RECURRING = 1`) | yes |
| Instances (run history) | CMS query (`SI_RECURRING = 0`), **off by default**, capped | yes, on request |
| Document → universe → connection lineage | CMS relations `SI_UNIVERSE`, `SI_DSL_UNIVERSE`, `SI_DATACONNECTION` | yes |
| `.unx` Business Layer | SL REST outline (deep extraction) | yes |
| `.unx` Data Foundation, object SQL | Semantic Layer Java SDK: `tools/sapbo-sl-extractor` → `universe.json` | add the file |
| `.unv` Business Layer and Data Foundation | SL REST where the server reads `.unv`; otherwise Designer COM SDK: `tools/sapbo-sl-extractor/unv_extract.ps1` → `universe.json`, or universe PDFs ([universe-documents.md](universe-documents.md)) | add the file |
| Web Intelligence internals (data providers, SQL, variables, blocks) | Raylight REST, for the documents the CMS links to each universe | yes |
| Crystal Reports internals (tables, links, formulas, parameters, SQL commands) | RAS SDK: `extract.bat --crystal` → `crystal.json` | add the file |
| Access rights (ACLs) | BI Platform Java SDK: `extract.bat --security` → `security.csv` | add the file |
| Usage (views, refreshes, users) | Audit DB (`ADS_EVENT`): run `audit_usage.sql`, add the CSV; or run it on a SQL warehouse over a Lakehouse Federation catalog of the Audit DB | add the CSV, or run in the app |

Without Audit data, the scan falls back to the CMS last-run time and instance counts and marks usage as *partial*.
With it, usage lands on each document and universe, and on each extracted report (`usage.refreshes_90d` /
`users_90d`), so 🔎 Analyze Metadata and the top-report pick use real activity.

## Large repositories

- **Partitions:** each object type is its own job (folders, universe folders, universes, connections, documents,
  users, groups, schedules, instances), so one slow or failing type doesn't block the rest.
- **Keyset paging:** `SELECT TOP n … WHERE SI_ID > last ORDER BY SI_ID`, batch size configurable (default 500).
  This works even when the server ignores `TOP`.
- **Checkpoint and resume:** the CLI appends each batch to `raw/<type>.jsonl` and saves the last `SI_ID` per type to
  `checkpoint.json`. A capped type (`--cap`, default 200,000 rows per run) or a failed one shows as *partial* and
  continues from where it stopped on the next run. In the app, *Resume scan* does the same in memory.
- **Gentle on the server:** retries with backoff on HTTP 5xx, 429 and 408 and on network errors, an optional pause
  between calls (`--pause`), and the CMS query format (JSON or XML) is detected once rather than per batch.
- **No N×M scan:** the deep extraction reads only the Web Intelligence documents the CMS links to each universe,
  instead of probing every document for every universe.
- **Staging tables keyed by BO's ids:** `SI_ID`, `SI_CUID` and parent ids in every table, plus `bo_edges` for the
  relations, so lineage is stitched downstream. `load_to_unity_catalog.sql` loads them from a Volume with
  `read_files`.

## Tested so far

Against a fake BO server (`tests/test_sapbo_repository.py`): partitions, paging, the XML answer format with raw `&`
in links, resume after a cap, retries, deep extraction, supplements, lineage edges, completeness, exports and
reopening a saved scan. The app flow was run against the same fake server over HTTP.

**Not yet run on a real BI 4.2, 4.3 or 2025 system.** In particular:

- CMS property names (`SI_DSL_UNIVERSE`, `SI_DATACONNECTION`, `SI_USERGROUPS`, `SI_PARENT_GROUPS`…) and the shape of
  property bags in the Atom XML answer vary between releases. Compare the first scan's counts with the CMC.
- The Audit query follows the BI 4.x `ADS_*` schema and is written for SQL Server; check the column names on your
  release (XI 3.x uses `AUDIT_EVENT`).
- `RepoExtractor.java` (security, Crystal) and `unv_extract.ps1` (Designer COM) were written against the documented
  SDKs. The Java code compiles against stand-in interfaces, and every SDK call goes through reflection and logs
  failures to `notes`. Neither has run against a real CMS yet.
