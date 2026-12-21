# Ontology Studio, standalone edition

Ontology Studio outside Streamlit and Databricks Apps: a self-hosted service that scans Unity Catalog, lets a
modeller fix the model on a graph in the browser, saves it as Apache Ossie YAML in git, and deploys it as
Databricks metric views after a reviewed dry run.

This is phase 1 of the [standalone PRD](https://claude.ai/artifact/QHuhyyXr9Fy6DJJxUeJCTV). The Streamlit app
in the repository root keeps working unchanged on the same engine.

| Doc | What it holds |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | layers, how a scan, save and deploy flow, folder layout |
| [DECISIONS.md](DECISIONS.md) | every design choice, including provisional answers to the PRD's six open questions |
| [TASKS.md](TASKS.md) | what phase 1 built, what is partial, what phase 2 holds |
| [SETUP.md](SETUP.md) | install with Docker Compose, connect Databricks, set up sign-in, go to production |
| [RULES.md](RULES.md) | rules for changing this code, for people and AI tools |
| [TEST_PLAN.md](TEST_PLAN.md) | what "working" means and how it is tested |

## Run it

### With Docker Compose (api, worker, postgres)

```bash
cp .env.example .env        # set POSTGRES_PASSWORD and ONTOSTUDIO_LOCAL_ADMIN_TOKEN at least
docker compose up -d --build
```

Open http://localhost:8000, sign in with the local admin token, add a Databricks connection under **Admin**,
then **New model**. [SETUP.md](SETUP.md) has the full guide.

### On a laptop without Docker

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[service,databricks,dev]"
(cd web && npm ci && npm run build)
export ONTOSTUDIO_LOCAL_ADMIN_TOKEN=$(python -c "import secrets; print(secrets.token_urlsafe(32))")
echo "Sign in with: $ONTOSTUDIO_LOCAL_ADMIN_TOKEN"
ontostudio serve            # SQLite in ./data, models in a git repository in ./data/models
```

### The command line (no server)

```bash
ontostudio scan samples/retail_star.db -o retail.ossie.yaml
ontostudio validate retail.ossie.yaml                                   # exit 1 on errors
ontostudio scan --host $DATABRICKS_HOST --warehouse-id $WH --schema shop.sales -o sales.ossie.yaml
ontostudio compile sales.ossie.yaml --catalog shop --schema sales --out build/   # exit 2 on pre-flight problems
ontostudio plan sales.ossie.yaml --warehouse-id $WH --catalog shop --schema sales -o plan.json --detailed-exitcode
ontostudio apply plan.json sales.ossie.yaml --warehouse-id $WH --state deploy-state.json
ontostudio import-volume ./store-copy          # bring over the Streamlit app's versions, with authors and notes
```

`plan --detailed-exitcode` exits 2 when there is something to change, so CI can gate on it. `apply` builds the
plan again and refuses to run if it differs from the saved one.

## Tests

```bash
pytest -q                     # 242 tests: the 196 existing ones plus the standalone suite
(cd web && npm run typecheck && npm test)
```
