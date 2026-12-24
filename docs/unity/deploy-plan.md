# Deploy plan: Ontology Studio with Unity Ontology features on Databricks Apps

Two Databricks Apps share one Unity Catalog Volume:

```
             people                                    agents (Claude, ChatGPT, Cursor, Genie, custom)
               │ browser (SSO)                                  │ MCP over HTTPS + OAuth
               ▼                                                ▼
   ┌───────────────────────────┐                 ┌─────────────────────────────────┐
   │ ontology-studio (Streamlit)│                │ mcp-ontology-studio (FastMCP)    │
   │ build, govern, 🧭 Manager  │                │ ontology_search … create_page    │
   └──────┬───────────┬────────┘                 └───────┬───────────────┬─────────┘
          │ save       │ merge inbox                       │ read published │ write drafts / feedback / audit
          ▼            ▼                                   ▼                ▼
   /Volumes/<cat>/ontology/store/<model>/versions/…   published.ossie.yaml   agent_inbox/*.json
          │
          ├─ SQL warehouse (profiling, Ask, benchmarks, query history)   ├─ Foundation Model endpoint
          └─ Databricks Pages API /api/2.0/knowledge/pages (optional ☁️ Unity sync)
```

- **ontology-studio** is the existing app, updated in place. It gains the 🧭 Ontology Manager tab. No new resources
  are required; `rdflib` is added to `requirements.txt`.
- **mcp-ontology-studio** is new. Databricks wants custom MCP server apps named with the `mcp-` prefix. It serves
  Streamable HTTP at `/mcp` on `DATABRICKS_APP_PORT`
  ([docs](https://docs.databricks.com/aws/en/agents/mcp-tools/custom-mcp)).

Placeholders: `<cat>` = catalog for the store (e.g. `main`), `<model>` = model folder (e.g. `northwind`),
`<profile>` = your Databricks CLI profile, `<you>` = your workspace user folder.

## Phase 0: prerequisites (30 minutes)

| Check | How |
|---|---|
| CLI logged in | `databricks auth login --profile <profile>`, then `databricks current-user me -p <profile>` |
| Volume store exists | `CREATE VOLUME IF NOT EXISTS <cat>.ontology.store` |
| A model is published | In the studio, save the model in **🕘 Versions**, then press **📣 Publish to agents** on that version. The MCP app reads only `<model>/published.ossie.yaml`; saved drafts never reach agents |
| SQL warehouse and Foundation Model endpoint | Same ones the current app uses (`sql-warehouse` resource, `FM_ENDPOINT_NAME`) |
| Pages API (optional) | Open Ontology Manager in Databricks (Discover page or Genie › Ontology). Note each domain's id for ☁️ Unity sync |

## Phase 1: update the studio app (1 hour)

1. Merge the pull request into `main`.
2. Redeploy. With Git deploy, leave **Source code path** empty (the app.yaml is at the repo root), then click **Deploy**.
   With the CLI:
   ```bash
   databricks sync . /Workspace/Users/<you>/apps/ontology-studio -p <profile>
   databricks apps deploy ontology-studio --source-code-path /Workspace/Users/<you>/apps/ontology-studio -p <profile>
   ```
3. Check `app.yaml` still reads the warehouse from the resource (`valueFrom: sql-warehouse`) and that `ONTOLOGY_STORE`
   points at the Volume. Earlier redeploys reverted the warehouse to a placeholder.
4. Smoke test: open a model › **🧭 Ontology Manager**. All 12 sub-tabs should load. Run one **💬 Ask** question and
   confirm **💓 Health** counts it.

Permissions: unchanged. The app service principal keeps READ VOLUME and WRITE VOLUME on the store. Users still need
USE CATALOG, USE SCHEMA and READ VOLUME to open saved models.

## Phase 2: deploy the MCP server app (1–2 hours)

1. Stage the folder (it bundles `mcp_server/` with the studio's `modules/`):
   ```bash
   python scripts/build_mcp_app.py                       # -> dist/mcp-ontology-studio/
   ```
2. Edit `dist/mcp-ontology-studio/app.yaml`: `ONTOLOGY_STORE`, `ONTOLOGY_MODEL`. Leave `READ_ONLY=false`,
   `CHECK_ACCESS=true`, and `ALLOWED_AGENTS` empty to start.
3. Create and deploy:
   ```bash
   databricks apps create mcp-ontology-studio -p <profile>
   databricks sync dist/mcp-ontology-studio /Workspace/Users/<you>/apps/mcp-ontology-studio -p <profile>
   databricks apps deploy mcp-ontology-studio --source-code-path /Workspace/Users/<you>/apps/mcp-ontology-studio -p <profile>
   ```
4. In the app's **Authorization** settings, add the **user authorization** scopes `sql` and `catalog.tables:read` (pick them in the scope list; names can differ slightly by cloud)
   so the server gets the caller's token in `x-forwarded-access-token`. Without them, `CHECK_ACCESS` has no token
   and results are not filtered per user; keep the app restricted until the scopes are on.
5. Grant the MCP app's service principal **READ VOLUME** and **WRITE VOLUME** on `<cat>.ontology.store`. It only writes
   under `<model>/agent_inbox/`.
6. Permissions on the app: give **CAN USE** to the groups whose agents may connect. Callers authenticate with OAuth;
   Databricks Apps do not accept personal access tokens.

## Phase 3: connect agents (30 minutes per client)

- **Claude Code, Codex, Cursor**: add the server by app name with the Databricks agent CLI, or register an OAuth client
  for the app and add `https://<mcp-app-url>/mcp` as an HTTP MCP server
  ([connect clients](https://learn.microsoft.com/azure/databricks/agents/mcp-tools/connect-clients)).
- **Agent Bricks / custom Python agents**: add the server URL to the agent's MCP servers; grant the agent app's service
  principal CAN USE on `mcp-ontology-studio`.
- **AI Playground**: the `mcp-` prefix makes it show up as a custom MCP server.
- Optional: send an `x-agent-name` header so the audit trail names the agent; otherwise the MCP client name is used.

Test: ask the agent "What is net revenue and how do I calculate it?". It should call `ontology_search`, cite
`page:…`, then `ontology_submit_feedback`. In the studio, **🤖 Agents › Merge agent inbox** should show the feedback
and an audit row per call.

## Phase 4: govern (ongoing)

1. **🛡️ Stewardship**: name stewards per domain and the curators, then turn on enforcement.
2. **🔌 Sources**: learn from query history (📚 Knowledge) and upload glossaries or documents.
3. **💡 Insights** weekly: accept or dismiss; route knowledge gaps to stewards.
4. **🤖 Agents** daily: merge the inbox; certify, keep or reject agent drafts.
5. **📏 Drift**: add 20–50 golden questions (start with **Add verified examples**), run a benchmark after every model
   version, and do not publish a version that regresses.
6. **☁️ Unity sync** (optional): map domains to Databricks domain ids and push certified pages, so Genie and other
   Databricks agents see the same definitions. The app identity needs MANAGE PAGES on those domains.

## Phase 5: ontology as code in CI (optional, half a day)

Keep the governed knowledge in git next to the app code:

```bash
python -m modules.unity export  model.ossie.yaml ontology/          # once, then edit files in PRs
python -m modules.unity validate model.ossie.yaml ontology/         # CI: fails the build on problems
python -m modules.unity apply   model.ossie.yaml ontology/ -o model.next.ossie.yaml
python -m modules.unity push-pages model.next.ossie.yaml            # needs DATABRICKS_HOST + OAuth in CI
```

A GitHub Actions job can run `validate` on every pull request, then on merge `apply` and upload the result to the Volume
store as a new version (`databricks fs cp model.next.ossie.yaml dbfs:/Volumes/<cat>/ontology/store/<model>/versions/…`).

## Validation checklist

- [ ] Studio redeployed; 🧭 Ontology Manager loads; Ask traces show `retrieved` / `cited`
- [ ] `mcp-ontology-studio` is running; `GET /mcp` from an MCP client lists 6 tools
- [ ] A user without SELECT on a table gets `withheld` results and no knowledge built on that table
- [ ] `ontology_create_page` drafts land in `agent_inbox/` and appear in 🤖 Agents after a merge
- [ ] `READ_ONLY=true` refuses the two write tools; `ALLOWED_AGENTS` refuses other agents
- [ ] OKF and RDF exports open in another tool (e.g. Protégé for OWL)
- [ ] Benchmark run stored; Drift shows accuracy

## Rollback

- Studio: redeploy the previous commit. The new keys in saved models are ignored by older versions.
- MCP app: stop it (`databricks apps stop mcp-ontology-studio`); agents lose the tools, nothing else changes.
- Pages pushed to Databricks: unpublish or delete them in Databricks Ontology Manager (the studio keeps their
  `databricks_name`).

## Cost

Both apps bill as Databricks Apps compute while running; stop the MCP app when no agents use it. `ontology_search`
does not call a model or the warehouse (ranking runs in memory), so agent traffic costs app compute only. Ask,
Authoring and Drift runs use the Foundation Model endpoint and the SQL warehouse, as Ask does today.

## Risks and open points

- The Databricks Pages API and Unity Ontology MCP tools are new (December 2026); payloads follow the published API
  reference and may change. Push and pull fail with a clear message and change nothing.
- `CHECK_ACCESS` relies on `tables.get` with the caller's token. If the user authorization scopes are missing, filtering
  is off; restrict CAN USE until they are on.
- Unity Search connectors (Drive, SharePoint, Confluence, Jira) and AI Gateway policies are Databricks platform
  features and are not reproduced in the app.
