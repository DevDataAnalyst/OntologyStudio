# Decisions (standalone edition)

Permanent record of choices made while building phase 1 from the
[Ontology Studio Standalone PRD](https://claude.ai/artifact/QHuhyyXr9Fy6DJJxUeJCTV). Each one says what was
chosen, why, and how to change it. Entries marked **open question** answer one of the PRD's six open
questions provisionally: each picks the option that is cheapest to change later, and the code accepts the
other answer without a rewrite. Dev decides these; until then the defaults below hold.

## ADR-001: Extract the engine, don't rewrite it
The engine in `modules/` already reads every source into one `DatabaseSchema` and has 196 tests. The
standalone edition builds on it. A rewrite would leave two half-working tools (PRD risk table).

## ADR-002: `ontostudio.core` is the engine's public face; the files stay in `modules/` for now
The Streamlit app imports `modules.*` from 40 places. Moving files now would touch all of them while that
app is still the production tool. So `ontostudio.core` re-exports the engine and adds the pieces the app kept
in `app.py` (`build_model`, the Ossie save format). Two tests hold the line:

- `tests/standalone/test_boundary.py` walks every module `ontostudio.core` can reach, including imports
  inside functions, and fails on Streamlit, FastAPI, SQLAlchemy or any vendor SDK. It also checks that the
  core never reaches the outer layers (`service`, `connectors`, `compilers`, `store`, `cli`).
- `tests/standalone/test_parity.py` checks the new pipeline builds the same Ossie output as the Streamlit
  build path, and pins today's output in golden files.

**To change:** move a module into `ontostudio/core/` and leave a one-line re-export in `modules/`; the
golden files prove nothing changed. Do this when the Streamlit app retires or moves onto the core.

## ADR-003 (open question 2): SQL runs as the signed-in user *or* a service identity, per connection
Both are built, behind one runner (`ontostudio/connectors/databricks_sql.py`), and each connection sets them
**separately for scans and for deploys** (the PRD's two identities).

- **As the user** (default in the Admin form, because it keeps the Streamlit app's guarantee that nobody reads
  more than their grants allow): the browser sends the user's Databricks token in `X-Databricks-Token`. The
  token is never written to Postgres, git or logs. Jobs that use it run in the api process, which holds the
  token in memory until the job ends; the separate worker never sees them. If the api restarts, those jobs fail
  with "start it again".
- **As a service identity**: the Databricks SDK's unified auth (`DATABRICKS_CLIENT_ID`/`SECRET` for a
  service principal, or `DATABRICKS_TOKEN`), or a secret reference (`env:NAME` or `file:/run/secrets/name`).
  Postgres keeps only the reference.

Phase 1 asks the user to paste a Databricks personal access token or OAuth token in the header bar for "as the
user" connections. Phase 2 replaces that with an OAuth login to Databricks (U2M) from the studio.
**To change:** pick the mode per connection in Admin. No code change either way.

## ADR-004 (open question 1): Built as a product a client installs; licence unchanged (MIT)
The things that serve all three audiences (your own tool, client installs, open source) are the same: Docker
images, OIDC sign-in, roles, an admin page, secrets outside the database. So phase 1 builds those and changes
nothing about the licence. NOTICE files travel with the package (Ossie schemas are Apache-2.0).
**To change:** a licence decision is a file change; a SaaS edition would add tenancy (a non-goal today).

## ADR-005: The job queue lives in Postgres (no Redis)
`SELECT … FOR UPDATE SKIP LOCKED` lets several workers share one queue; a client install runs three
containers instead of four. On SQLite (laptop, tests) the claim is a conditional update, fine for one process.

## ADR-006 (open question 6): Ossie 0.3.0.dev0 is pinned for this release
It matches what the Streamlit app saves, and the round trip through the studio extension is lossless. Older
files (0.1.1, 0.2.0.dev0) are upgraded on load by the existing upgrade path. Snowflake's importer takes 0.1.1
only, so its compiler (phase 2) will down-convert on the way out instead of the store pinning the older spec.
**To change:** `modules/ossie/validator.py: CURRENT_VERSION`, plus a golden-file refresh.

## ADR-007: React + TypeScript + Vite + React Flow, not Next.js
The app needs no server rendering; the API serves the built files. This departs from the Vibe Coding default
of Next.js on purpose (PRD architecture review). The old Svelvet graph and React lineage component stay with
the Streamlit app.

## ADR-008: Git store written with plumbing, not a working tree
Each save is a commit made with `hash-object`, a private index, `write-tree`, `commit-tree` and
`update-ref <branch> <new> <old>`. No checkout is needed (the repository is bare), saving a draft branch never
touches `main`, and `update-ref` with the old commit id means two people saving at once can't overwrite each
other: the second gets a conflict and reloads. The editor also sends the version it opened (`parent`), so a
save on top of someone else's newer version is refused. One folder per model: `models/<model>/model.ossie.yaml`.
The graph layout is saved in the model's studio extension (FR-8), so it is versioned with the model.

## ADR-009: Tables are created on api start; Alembic arrives with the first schema change
Phase 1 has no released schema to migrate from. The first change to `ontostudio/service/db.py` after a client
install adds Alembic and a baseline migration.

## ADR-010 (open question 5): The Streamlit app keeps running
Nothing in the Streamlit app changed. Its deploy page and the standalone compiler write the same Unity Catalog
objects and the same `deployments.json` in the volume, so both list each other's deployments.
**To change:** retire it at parity (the PRD's rule) by deleting `app.py` and the `*_ui.py` modules.

## ADR-011 (open question 3): The second platform is not chosen in phase 1
Connectors and compilers are plug-ins (Python entry points `ontostudio.connectors` and `ontostudio.compilers`),
so Snowflake, Postgres or SQL Server is one connector class and one compiler class. The PRD proposes Snowflake
because it imports Ossie natively; that stays the plan unless Dev picks Postgres or SQL Server for client work.

## ADR-012 (open question 4): Power BI stays files-first
Untouched in phase 1 (phase 3 in the PRD). `modules/powerbi.py` already writes TMDL.

## ADR-013: Apply re-plans and refuses a plan that changed
A deployer approves a plan's fingerprint (a hash of every action, statement and file). Apply reads the live
target again, builds the plan again, and runs it only if the fingerprint is the same; otherwise the plan is
marked stale and nothing runs. This is how "zero applies that differ from their plan" is enforced.

## ADR-014: Drops are limited to what this model deployed
A plan drops a metric view only if the deployment log shows this model deployed it to this target before and
the new version no longer defines it. Objects the studio didn't create are never dropped; one with the same
name as a new metric view is flagged "replaces an existing … this model did not deploy before".

## ADR-015: Two deployment logs
Postgres holds the full log (who, when, which identity, every statement and its outcome, and the fingerprints
that are live). The volume keeps `deployments.json` as the Streamlit app does, for compatibility.

## ADR-016: Sign-in is OIDC with PKCE in the browser; the API checks the ID token
The web app runs the authorization code flow with PKCE and sends the ID token; the API checks its signature
against the issuer's published keys, the issuer, the audience (the client id, or `ONTOSTUDIO_OIDC_AUDIENCE`) and
expiry. Roles come from a claim mapped through `ONTOSTUDIO_OIDC_ROLE_MAP`, plus grants an admin adds in the
studio; anyone the identity provider signs in gets `viewer`. A local admin token (from a secret reference)
exists for first setup and is switched off with `ONTOSTUDIO_LOCAL_ADMIN=false`.

## ADR-017: A scan result is handed to the editor already reloaded from Ossie
The first time a studio ontology goes through Ossie, a few provenance labels change. Handing the editor the
reloaded model means the first save is the baseline and later saves show only real edits in git.
