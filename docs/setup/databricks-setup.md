# Set up Ontology Studio in your own Databricks workspace

This guide gets Ontology Studio running as a **Streamlit app on Databricks Apps** in your workspace, step by step. It works on paid workspaces and on **Databricks Free Edition**. Allow about 20 minutes.

Two ways to get the code:

- **Path A: deploy this repository** (or your fork) straight from GitHub. This is the quickest way, and the rest of this guide follows it.
- **Path B: rebuild it from scratch with an AI coding tool.** Give [`docs/rebuild/ontology-studio-rebuild-prompt.md`](../rebuild/ontology-studio-rebuild-prompt.md) to Claude Code, Cursor, Copilot, Codex or a similar tool. It describes the whole app as of PR #31, and its §27 gives the build order. Once the tool has built the code into a repository, come back here and deploy that repository.

---

## 1. What you need

| Need | Notes |
|---|---|
| A Databricks workspace with **Unity Catalog** | Free Edition works. |
| **Databricks Apps** enabled, with **User authorization** (on-behalf-of-user) | If editing an app shows no **User authorization** section, ask a workspace admin to enable it. |
| A **SQL warehouse** | A serverless warehouse is best. On Free Edition use the *Serverless Starter Warehouse*. Metric views need a recent warehouse version. |
| A **Foundation Model serving endpoint** (optional) | For example the pay-per-token `databricks-meta-llama-3-3-70b-instruct`. Without one, everything except LLM enrichment and the Ask tab still works. |
| The **Databricks CLI** (optional) | Only for the CLI steps. Sign in with `databricks auth login --profile <name>` and run it again when the login expires. |
| A catalog and schema where you can create a **volume** | For the versioned model store (step 3). |

---

## 2. Create the app

### In the UI

1. Go to **Compute → Apps → Create app → Custom** and name it `ontology-studio` (any name works).
2. Under **App resources**, add the resources below. The **key must match** `app.yaml` exactly.

   | Resource | Key | Permission | Why |
   |---|---|---|---|
   | SQL warehouse | `sql-warehouse` | Can use | **Required.** Runs every SQL statement. The app reads its ID as `SQL_WAREHOUSE_ID`. |
   | Serving endpoint | `serving-endpoint` | Can query | Optional. LLM enrichment and the Ask tab. |

3. Under **User authorization**, add the scopes **`sql`**, **`files`** and **`dashboards.genie`** (for the ✨ Genie pop-up). `files.files` is the old name of `files`, so use `files`. Each user is asked to consent the first time they open the app, and again whenever the scopes change.
4. Create the app.

### Or with the CLI

Save this as `app.json`, put in your warehouse ID, and run `databricks apps create --json @app.json`:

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
  "user_api_scopes": ["sql", "files", "dashboards.genie"]
}
```

To change the scopes later, run `databricks apps update ontology-studio --json '{"user_api_scopes": ["sql", "files", "dashboards.genie"]}'`. Don't send `compute_size` in the same call, because that API refuses it.

---

## 3. Create the model store and grant the app access

Ontology Studio saves every version of a model as a file in a Unity Catalog volume. Find the app's service principal: it is the **application ID** (`service_principal_client_id` in `databricks apps get ontology-studio -o json`), also shown on the app's page. Then run the following in a SQL editor, changing `main.ontology.store` if you like:

```sql
CREATE SCHEMA IF NOT EXISTS main.ontology;
CREATE VOLUME IF NOT EXISTS main.ontology.store;
GRANT USE CATALOG ON CATALOG main TO `<app service principal application id>`;
GRANT USE SCHEMA ON SCHEMA main.ontology TO `<app service principal application id>`;
GRANT READ VOLUME, WRITE VOLUME ON VOLUME main.ontology.store TO `<app service principal application id>`;
```

Users who should save and open versions as themselves also need `READ VOLUME` and `WRITE VOLUME` on it.

---

## 4. Check `app.yaml`

`app.yaml` sits at the repository root and holds **no workspace IDs**. Change only the values marked below. If you fork, commit the changes to your fork.

```yaml
command: ["streamlit", "run", "app.py"]
env:
  - name: SQL_WAREHOUSE_ID
    valueFrom: sql-warehouse          # keep as is: comes from the app resource
  - name: FM_ENDPOINT_NAME
    value: "databricks-meta-llama-3-3-70b-instruct"   # your endpoint, or use: valueFrom: serving-endpoint
  - name: TARGET_CATALOG
    value: "main"                     # catalog pre-selected in the picker (optional)
  - name: TARGET_SCHEMA
    value: "default"                  # schema pre-selected in the picker (optional)
  - name: ONTOLOGY_STORE
    value: "/Volumes/main/ontology/store"   # the volume from step 3; empty turns versioning off
  - name: NETWORK_DIAGRAM
    value: "unity"                    # or "svelvet" / "d3" (the earlier diagrams)
  - name: STREAMLIT_SERVER_MAX_UPLOAD_SIZE
    value: "500"
  - name: TELEMETRY_TABLE
    value: ""                         # optional catalog.schema.table for Ask traces
```

> **Never** replace `valueFrom: sql-warehouse` with a literal or placeholder warehouse ID. The warehouse always comes from the app resource.

Optional extra variables: `ASK_DAILY_TOKEN_BUDGET` sets a per-user daily token cap for Ask (`0` means no cap). `FM_PRICE_PER_M_INPUT` and `FM_PRICE_PER_M_OUTPUT` set the USD price per million tokens used in cost estimates.

---

## 5. Deploy

### From GitHub (recommended)

1. Open the app, click the arrow next to **Deploy** and choose **From Git**. You can also set the repository under **App settings**.
2. Fill in the form:
   - **Repository**: `https://github.com/DevDataAnalyst/OntologyStudio`, or your fork
   - **Provider**: GitHub
   - **Git reference**: `main`
   - **Reference type**: Branch
3. **Leave *Source code path* empty.** `app.yaml` is at the repository root, and that field only takes a folder inside the repository.
   - A file path such as `main/app.py` fails with *"No command to run and no Python file found"*.
   - A URL fails with *"Sparse checkout pattern must a valid folder path"*.
4. Click **Deploy**.

With the CLI, once the app's Git repository is set: `databricks apps deploy ontology-studio --json '{"git_source": {"branch": "main"}}'`.

To pick up new commits, deploy again. Databricks' *Auto deploy on push* only works with private repositories that have the Databricks GitHub app installed.

### From a workspace folder

```bash
git clone https://github.com/DevDataAnalyst/OntologyStudio.git
cd OntologyStudio
databricks sync . /Workspace/Users/<you>/ontology-studio
databricks apps start ontology-studio          # only if the app is stopped
databricks apps deploy ontology-studio --source-code-path /Workspace/Users/<you>/ontology-studio
```

The repository already contains the built diagram components (`components/`), so the app needs no Node.js. You only need Node if you change the diagram sources in `frontend/`. In that case run `npm ci && npm run build` in that folder and commit the output.

---

## 6. Open the app and try it

1. Open the app from **Compute → Apps**, or get its URL with `databricks apps get ontology-studio`. Allow it to act on your behalf when asked.
2. Under **✨ Create New Model**, choose **Databricks → Unity Catalog**, then pick a catalog, schemas and up to 100 tables, and click **Analyze & build**.
3. Check the joins on the **🕸️ Network** tab, add meaning in **🧠 Semantic layer**, save a version in **🕘 Versions**, and publish with **🚀 Deploy to Databricks**.

No tables handy? Under **Non-Databricks → Upload file**, upload `samples/retail_star.db` from this repository.

---

## 7. Permissions users need

Every SQL statement runs **as the signed-in user**. A missing grant only switches off that one feature, and the app shows a warning.

| To | Grant |
|---|---|
| Use the app at all | `CAN USE` on the SQL warehouse |
| Analyze tables | `USE CATALOG`, `USE SCHEMA` and `SELECT` on them |
| See lineage | `SELECT` on `system.access.table_lineage` and `system.access.column_lineage` |
| Mine joins and learned snippets from query history | `SELECT` on `system.query.history` (the SQL text is redacted unless the user is an account admin or in `databricks_pii_access`) |
| Explain how gold fields are calculated | `SELECT` on `system.query.history` (for tables written by jobs) |
| Write domain and certification tags | `APPLY TAG` on the tables |
| Deploy metric views | `CREATE TABLE` on the target schema |
| Deploy a model | `CREATE VOLUME` on the schema (or `WRITE VOLUME` on an existing volume), `MODIFY` for comments, `APPLY TAG` for tags, `CREATE TABLE` for metric views |
| Keep Ask traces in a table | `CREATE TABLE` on the `TELEMETRY_TABLE` schema the first time, then `MODIFY` and `SELECT` |
| See warehouse cost | `SELECT` on `system.billing.usage` and `system.billing.list_prices` |

---

## 8. Databricks Free Edition notes

- An account can have up to **3 apps**. Ontology Studio uses one.
- An app **stops 24 hours** after it was started or deployed. Start it again from **Compute → Apps**. Your saved versions live in volumes, so nothing is lost.
- Use the **Serverless Starter Warehouse** as the `sql-warehouse` resource.
- Saving or deploying may fail with *"Provided OAuth token does not have required scopes: files"*. When it does, keep **Let the app write the files** ticked on the Deploy page, and make sure step 3's grants are in place.

---

## 9. Troubleshooting

| Symptom | Fix |
|---|---|
| Git deploy fails with *No command to run* or *Sparse checkout pattern* | Leave **Source code path** empty. |
| `SQL_WAREHOUSE_ID` looks like a placeholder, or nothing can query | Keep `valueFrom: sql-warehouse` in `app.yaml` and add the warehouse as the `sql-warehouse` resource. Then redeploy. |
| `Provided OAuth token does not have required scopes: files` | Add the `files` scope under **User authorization**, reload the app and consent again. Until then, tick **Let the app write the files**. |
| *Versioning is off* | `ONTOLOGY_STORE` is empty or its volume doesn't exist. Do step 3 and redeploy. |
| Deploy shows ✅ for SQL but ❌ for files | Tick **Let the app write the files** (you need ownership or `MANAGE` on the volume), or ask the volume owner for the grants. |
| `CREATE VOLUME` fails | You lack `CREATE VOLUME` on that schema. Choose another schema, or use an existing volume and untick **Create the volume**. |
| A metric view fails with a YAML error | The warehouse is too old for metric view YAML 1.1. Use a current serverless or Pro warehouse. |
| Ask or LLM enrichment fails | There is no serving endpoint, or `FM_ENDPOINT_NAME` doesn't name one the app can query. Add the `serving-endpoint` resource (Can query) and check the name. |
| Lineage tab is empty | You need `SELECT` on `system.access.table_lineage`, and the table must have lineage events in the chosen time range. |
| Old screens after a deploy | Hard-reload the browser tab (Ctrl+F5). |
| App is *Stopped* (Free Edition) | Start it again. Apps stop 24 hours after a start or deploy. |
| Locally the app asks for a forwarded token | Unset `DATABRICKS_HOST` in your shell. |

---

## 10. Run it locally (optional)

Locally the app works on uploaded files only, because Unity Catalog needs the Apps runtime. You need Python 3.10 or later:

```bash
python -m pip install -r requirements.txt
ONTOLOGY_STORE=./store python -m streamlit run app.py
```

Run the tests with `python -m pip install pytest && python -m pytest tests -q`. They need no workspace.
