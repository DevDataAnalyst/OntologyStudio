# Ontology Studio MCP server

The governed ontology as MCP tools for any agent: `ontology_search`, `ontology_get_asset_info`,
`ontology_list_domains`, `ontology_list_actions`, `ontology_create_page`, `ontology_submit_feedback`.

- Reads the **published** Apache Ossie version of `ONTOLOGY_MODEL` from the Volume store (`ONTOLOGY_STORE`):
  `<model>/published.ossie.yaml`, set with **📣 Publish to agents** in the studio's Versions tab. Saving a version
  does not change what agents see. With nothing published the server refuses to start serving, unless
  `ALLOW_UNPUBLISHED=true` (local testing) lets it fall back to the newest saved draft.
- Answers as the calling user. Results are filtered to the tables their forwarded token can read.
- Agents can only draft pages and send feedback. Those, plus an audit record per call, go to
  `<store>/<model>/agent_inbox/`. Ontology Studio merges them in **🧭 Ontology Manager › 🤖 Agents**.

Run locally:

```bash
pip install -r mcp_server/requirements.txt
ONTOLOGY_STORE=./store ONTOLOGY_MODEL=northwind CHECK_ACCESS=false ALLOW_UNPUBLISHED=true python mcp_server/app.py
# MCP endpoint: http://localhost:8000/mcp
```

Deploy as a Databricks App: `python scripts/build_mcp_app.py`, then follow
[docs/unity/deploy-plan.md](../docs/unity/deploy-plan.md) (Phase 2).
