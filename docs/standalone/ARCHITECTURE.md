# Architecture

Every surface goes through the API or the core; only connectors touch source databases and only compilers
touch targets.

```
 browser (React + React Flow) ──► FastAPI api ──► Postgres  (connections, roles, jobs, plans, deployments, audit)
 CLI / CI ──────────────────────┐     │  ▲
                                │     ▼  │ claim jobs (SKIP LOCKED)
                                │   worker(s) ─────────────────────────────┐
                                ▼     │                                    │
                         ontostudio.core (engine)                    model store (git)
                                ▲     │
               connectors ──────┘     └────── compilers
          (read: Unity Catalog, files)    (write: Databricks metric views, comments, tags, keys, volume file)
```

## Layers

| Package | Role | May import |
|---|---|---|
| `ontostudio.core` | schema, discovery, model build, Ossie validate and convert, metric views, loss report, diff | `modules/` engine only (checked by `tests/standalone/test_boundary.py`) |
| `ontostudio.connectors` | read a source into `DatabaseSchema`; declare capabilities | core; vendor SDKs inside functions |
| `ontostudio.compilers` | compile (pure), read live state, plan, apply | core; vendor SDKs inside functions |
| `ontostudio.store` | git or folder model store; volume import | core |
| `ontostudio.service` | REST API, jobs, worker, auth, audit | everything above, FastAPI, SQLAlchemy |
| `ontostudio.cli` | the command line | everything above |
| `web/` | React app; calls only `/api/*` | — |
| `modules/`, `app.py` | the engine, plus the Streamlit app that still uses it | unchanged |

## How a request flows

**Scan.** `POST /api/scans` → a `scan` job → the worker builds the connector for the connection's *scan*
identity → `connector.scan()` (with progress, cancel and the table cap) → `core.build_model()` → the job result
holds the draft model and its validation report. Nothing is saved yet.

**Edit.** The web app keeps the model in memory. Structural edits (add, repoint or delete a join, accept a
suggestion, rename a class, change roles, metrics) go through `POST /api/edit`, which runs the engine's edit
functions so relationship pairs and indexes stay consistent. Moving cards only changes the layout.

**Save.** `POST /api/models/{model}` converts to Ossie, validates (errors block `main`, not draft branches),
and commits with the editor as author. The version the editor opened is sent as `parent`; a newer save by
someone else makes this one a conflict.

**Deploy.** `POST /api/models/{model}/compile` previews artifacts, pre-flight problems and the loss report
without a connection. `POST /api/plans` → a `plan` job → compile the saved version → read the target's live
state as the connection's *deploy* identity → plan (create, replace, set, drop, unchanged, each with its SQL) →
stored with its fingerprint. A deployer approves (`/approve`; four-eyes optional). `/apply` → an `apply` job →
plan again, refuse if the fingerprint changed, run, write the deployment log in Postgres and `deployments.json`
in the volume.

## Folder layout

```
ontostudio/
  core/          __init__.py (public engine API), pipeline.py (scan → model), model.py (Ossie save format)
  connectors/    base.py, files.py, unity_catalog.py, databricks_sql.py (runner, volume files, secret refs)
  compilers/     base.py (Artifact, Plan, Compiler), databricks_metric_views.py
  store/         base.py, git_store.py, folder_store.py, importer.py
  service/       api.py, handlers.py (scan/plan/apply + worker), jobs.py, auth.py, db.py, config.py
  cli.py
web/src/         App.tsx, api.ts, auth.ts, graph.ts (+ test), views/*.tsx
docker/          Dockerfile        docker-compose.yml, .env.example at the root
tests/standalone/  boundary, parity (+ golden/), databricks (fake warehouse), store, api, cli
docs/standalone/   this folder
```

## Hosting

Three containers: `api` (FastAPI, serves the web app, also runs jobs that hold a user's token), `worker`
(service-identity jobs), `postgres`. Models live in a git repository on a volume, optionally pushed to a remote
so changes can be reviewed as pull requests. The api is the only exposed port; outbound traffic goes to the
configured warehouses, the identity provider and the git remote. The web app loads no CDN assets.
