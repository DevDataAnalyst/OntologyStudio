# Live extraction from a BO server (no zip upload)

This pulls **one universe** and its Web Intelligence documents. For **complete metadata across the whole
repository** (folders, every universe and document, connections, users, groups, schedules, security, Audit usage,
`.unv` and Crystal Reports internals, with a completeness report), see [complete-metadata.md](complete-metadata.md).

On the **New model** page: **Non-Databricks → SAP BusinessObjects → BO server (live, no upload)**.

1. Enter the BO RESTful web services URL (e.g. `https://bo.example.com:6405/biprws`), user, password and
   authentication type (Enterprise, LDAP, Windows AD, SAP). **Connect and list universes** logs on
   (`/biprws/logon/long`), lists the universes (`/sl/v1/universes`, or a CMS query on `CI_APPOBJECTS` when the
   Semantic Layer service doesn't answer) and logs off.
2. Pick the universe. Under *Extraction options*: include the Webi documents built on it (cap and name filter),
   the optional **Semantic Layer SDK extract**, the source SQL dialect, and a schema to map BO tables onto
   (`cnfinance.silver` maps `FREIGHT_REVENUE` to `cnfinance.silver.freight_revenue`; aliases map to their base table).
3. **Extract from BO** builds the extract bundle in memory: 🔎 Analyze Metadata and ⚙️ Rule Engine show it straight
   away, and **Run SAP BO pipeline** converts it like any bundle. *Download this extract as a bundle* keeps a copy
   for audit; it isn't needed to continue.

The same from the command line (password in `BO_PASSWORD`):

```bash
python -m modules.sapbo live --url https://bo:6405/biprws --user svc_ossie --list
python -m modules.sapbo live --url https://bo:6405/biprws --user svc_ossie --universe "CNR Finance" \
    --sdk extracts/CNR\ Finance/universe.json --target-schema cnfinance.silver -o runs/live --run
```

## What each route captures

| Part of the bundle | REST (in the app) | Semantic Layer SDK extract (`tools/sapbo-sl-extractor`) |
|---|---|---|
| Business Layer folders, dimensions, attributes, measures, filters, descriptions, data types, LOV flag | `/sl/v1/universes/{id}` outline | yes |
| Object SQL (`select` / `where`), projection function | only if the server returns it | yes |
| Prompts (parameters) | when listed in the outline | yes |
| Data Foundation: tables, aliases, derived tables, columns, joins, cardinality, contexts | **no** | yes |
| Webi documents: data providers, result objects, query filters and prompts, generated SQL, variables, blocks | `/raylight/v1/documents/...` | no |

REST alone is enough for 🔎 Analyze Metadata and report coverage, but without the Data Foundation there are no
relationships: the app shows a *missing Data Foundation* warning, the Ossie model gets a note in `ai_context`, and
tables are inferred from object SQL when there is any. Add the SDK extract to close that gap. Without object SQL,
fields and metrics can't be generated for those objects and they show up in the gap report.

The SDK extract is read from a `/Volumes/...` path (through the viewer's token, then the app's service principal)
or a local path. A folder is read as `<folder>/<universe name>/universe.json`, the layout the tool writes.

## Setup in Databricks Apps

- The app must reach the BO host: check the workspace's network egress / firewall rules for the BO port.
- Keep the service account's password in a secret and pass it as an env var in `app.yaml`:

```yaml
  - name: BO_REST_URL
    value: "https://bo.example.com:6405/biprws"
  - name: BO_USER
    value: "svc_ossie"
  - name: BO_PASSWORD
    valueFrom: bo-password          # secret resource
  - name: BO_SDK_EXTRACT
    value: "/Volumes/main/sapbo/extracts"
```

`BO_AUTH` (default `secEnterprise`) and `BO_VERIFY_TLS` (`false` for a self-signed test server) are optional.

## Tested so far

Against a fake BO server that answers with REST-shaped JSON built from the synthetic CNR Finance bundle
(`tests/test_sapbo_live.py`): REST + SDK extract reproduces the sample bundle (same datasets, relationships, metrics,
100% coverage). Not yet run against a real BI 4.2/4.3 server; response shapes vary by release, so check the first
run's 🔎 Analyze Metadata counts against the universe in IDT.
