# Tasks: standalone edition

Phases follow the PRD. One task at a time: implement, test, review, mark complete. ✓ done · ◐ partly · ○ not started.

## Phase 0: engine extraction (precondition)
- ✓ `ontostudio.core`: UI-free public face of the engine (ADR-002)
- ✓ Boundary test: core reaches no UI, web or vendor package, not even inside functions
- ✓ Parity test with the Streamlit build path, plus golden files (retail_star, hr, shop_mysql)
- ✓ FR-1 connector interface with capabilities (profile, lineage, query history, join overlap, browse)
- ✓ FR-4 file sources: SQLite, SQL scripts in ten dialects, Ossie upload
- ✓ FR-6 personal-data rules run inside the connector (the ported profiler withholds values for PII columns)
- ✓ FR-7 relationship discovery: same five signals, 0.75 default threshold, the rest as suggestions
- ✓ FR-11 Ossie validation pinned to 0.3.0.dev0 (ADR-006)
- ✓ FR-14 compiler interface: compile, plan, apply
- ✓ FR-29 `ontostudio` CLI: scan, validate, compile, plan, apply, import-volume, serve, worker, with CI exit codes
- ○ Move the Streamlit-era `cli.py` and `mcp_server/` onto the core (the old `cli.py` still works; MCP is FR-27, phase 2)

## Phase 1: MVP (Databricks in, metric views out)
- ✓ FR-2 Unity Catalog connector, ported from `modules/uc.py` (information_schema, cross-catalog keys, comments, lineage, query history)
- ✓ FR-5 scans as background jobs: progress, cancel, the three-timeout circuit breaker, table cap (default 100)
- ✓ FR-8 graph editor (React Flow): move cards (layout saved in the model), draw joins, repoint an arrow's end, accept or reject suggestions, change roles
- ◐ FR-9 form editor: classes (role, description, synonyms, rename), column roles, metrics. Code meanings and business rules are not editable yet
- ✓ FR-12 pre-flight: target names, Ossie errors and metric view checks block a deploy
- ✓ FR-15 dry-run plan: every create, replace, set and drop with its SQL; apply needs a deployer's approval
- ✓ FR-16 deployment log: version, who, when, identity, statements and outcome
- ✓ FR-18 loss report (Ossie with extension, metric views) shown with the preview and the plan
- ✓ FR-19 platform lineage from Unity Catalog system tables (read at scan time)
- ✓ FR-20 model lineage: class sources, columns, provenance, metric base classes
- ◐ FR-21 lineage view: a new React Flow view of platform and model lineage; the Streamlit app's richer lineage explorer (expand on click, column edges) is not ported
- ✓ FR-24 git-backed store: commit per save, drafts on branches, diff any two versions, conflict detection
- ✓ FR-25 one-time import from the Streamlit volume store (local copy tested; reading the volume directly through the Files API is written but not run against a workspace)
- ✓ FR-26 roles: viewer, modeller, steward, deployer, admin; optional four-eyes rule
- ✓ FR-30 REST API with OpenAPI at `/api/openapi.json`; the web app uses nothing else
- ✓ Identity: OIDC sign-in, local admin for setup, run-as-user or service identity per connection (ADR-003)
- ✓ Docker Compose: api (serves the web app), worker, postgres
- ✓ CI workflow: Python tests (boundary, parity, everything), web type-check, unit tests, build

## Left for phase 2 (with what the PRD puts there)
- ○ Databricks OAuth (U2M) login from the studio, replacing the pasted token for run-as-user connections
- ○ FR-3 generic SQLAlchemy connector; FR-13 metric SQL checked in the target dialect (sqlglot, then EXPLAIN)
- ○ Second platform compiler (Snowflake semantic view with 0.1.1 down-convert, per ADR-011)
- ○ FR-10 LLM enrichment through a provider adapter, with the per-connection LLM boundary settings
- ○ FR-17 rollback by redeploying an earlier version (works today by planning an older version; needs a button and a test)
- ○ FR-22 SAP BO bundles and universe PDFs in the new UI; FR-27 MCP endpoint on the git store
- ○ Steward sign-off before a plan drops a certified metric (PRD risk table)
- ○ TypeScript client generated from the OpenAPI description (phase 1 uses a small hand-written client)
- ○ Playwright end-to-end tests (no browser could be downloaded in the build sandbox)
- ○ OpenTelemetry traces per job; SBOM and signed images in CI; HashiCorp Vault / cloud secret manager references
- ○ Alembic migrations (ADR-009)
- ○ Code meanings and rules in the form editor; port the Streamlit lineage explorer

## Known issues
- A Databricks token pasted for run-as-user connections lives in the browser tab's session storage until sign-out.
- The worker container and the api's own worker both poll Postgres every second; fine at this size.
