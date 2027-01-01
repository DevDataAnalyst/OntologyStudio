# Test plan

"Working" for phase 1 means: a modeller scans Unity Catalog, fixes the model in the browser, saves it to git,
and a deployer deploys it as metric views after approving a plan that is exactly what runs.

## Automated (run on every pull request by `.github/workflows/standalone.yml`)

| Suite | What it proves |
|---|---|
| `tests/standalone/test_boundary.py` | the core reaches no UI, web or vendor package, statically and at import |
| `tests/standalone/test_parity.py` | the new pipeline builds the same Ossie model as the Streamlit build path; golden files for three samples; open/save is stable |
| `tests/standalone/test_databricks.py` | Unity Catalog scan (keys, roles, cap, cancel), compile, pre-flight, plan, apply, idempotent re-plan, stale plan refused, replace and drop rules, fallbacks, runner auth modes and secret references; against an in-memory fake warehouse |
| `tests/standalone/test_store.py` | git and folder stores: history, diff, conflicts, drafts, name checks; import from a volume-store copy |
| `tests/standalone/test_api.py` | sign-in (local admin, OIDC with signed tokens, expiry, audience), roles and four-eyes, connections, scan jobs, save with conflicts, edits, plan → approve → apply, stale apply, run-as-user token never stored, cancel |
| `tests/standalone/test_cli.py` | scan, validate, compile and their exit codes |
| `web/src/graph.test.ts` | model → graph: one edge per relationship pair, saved layout kept, suggestions shown and hidden |
| the existing 196 tests | the Streamlit app's engine is unchanged |

## Manual, before a release

1. On a sandbox workspace: scan a schema of 20+ tables as a user and as a service identity.
2. In the graph: move cards, draw a join, repoint one, accept and reject a suggestion, change a role; save; reload.
3. Deploy: preview, plan, approve as a second user with four-eyes on, apply; check the metric view in Catalog
   Explorer and `deployments.json` in the volume; plan again and see nothing to change.
4. Remove a fact from the model, save, plan: the old metric view is listed as a drop.
5. Break a permission on the target, apply: the failed step shows its error and the rest continue.
6. Screens at 1440, 768 and 375 pixels wide; keyboard-only through sign-in and save.

## Not run in the build sandbox

- A live Databricks workspace (no credentials there): the connector and compiler were tested against the fake warehouse.
- `docker compose up` (no Docker daemon there): the Dockerfile and compose file are untested.
- A browser (no browser could be installed): the web app type-checks, its unit tests pass, it builds, and the
  API served the built files in a smoke test, but no one has clicked through it yet.
