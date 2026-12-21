# Setup guide

Goal from the PRD: under 30 minutes from clone to first scan on a clean VM.

## 1. Install

```bash
git clone https://github.com/DevDataAnalyst/OntologyStudio && cd OntologyStudio
cp .env.example .env
```

In `.env`, set at least:

- `POSTGRES_PASSWORD`: any long random string.
- `ONTOSTUDIO_LOCAL_ADMIN_TOKEN`: a long random string, used once to sign in and set things up
  (`python -c "import secrets; print(secrets.token_urlsafe(32))"`).

```bash
docker compose up -d --build
curl http://localhost:8000/api/health
```

## 2. Sign in and connect Databricks

Open http://localhost:8000 and sign in with the admin token. Under **Admin → Connections** add the workspace
host and a SQL warehouse ID, and choose who each step runs as:

| Step | As the signed-in user | As a service identity |
|---|---|---|
| Scan (read-only) | each person pastes a Databricks token in the header bar; their grants, row filters and masks apply | a service principal with `USE CATALOG`, `USE SCHEMA`, `SELECT` on the scanned schemas, and `SELECT` on `system.access.table_lineage`, `system.access.column_lineage`, `system.query.history` for lineage and join mining |
| Deploy | the person applying needs the rights below | a **separate** service principal limited to the target schemas: `USE CATALOG`, `USE SCHEMA`, `CREATE TABLE` (metric views), `MODIFY` (comments, tags, keys), `CREATE VOLUME`, `READ VOLUME`, `WRITE VOLUME` |

For a service identity, either put `DATABRICKS_CLIENT_ID` / `DATABRICKS_CLIENT_SECRET` in `.env` (the SDK's
service principal OAuth) or give the connection a secret reference such as `env:DEPLOY_SP_TOKEN` or
`file:/run/secrets/deploy_token`. The studio stores only the reference.

Keep the scan and deploy identities different, so the scan role can never write.

## 3. Sign-in through your identity provider

Register a single-page application (Entra ID, Okta, Google) with redirect URI `https://<your-host>/` and the
scopes `openid profile email`. Set:

```
ONTOSTUDIO_OIDC_ISSUER=https://login.microsoftonline.com/<tenant>/v2.0
ONTOSTUDIO_OIDC_CLIENT_ID=<application id>
ONTOSTUDIO_OIDC_ROLES_CLAIM=roles
ONTOSTUDIO_OIDC_ROLE_MAP={"Studio.Modellers": "modeller", "Studio.Deployers": "deployer", "Studio.Admins": "admin"}
```

Anyone the identity provider signs in gets `viewer`; roles come from the claim, plus grants under
**Admin → Roles**. Once you can sign in this way as an admin, set `ONTOSTUDIO_LOCAL_ADMIN=false` and restart.
Turn on `ONTOSTUDIO_FOUR_EYES=true` if authors must not approve their own deploys.

## 4. Bring over models from the Streamlit app (optional)

```bash
databricks fs cp -r dbfs:/Volumes/main/ontology/store ./store-copy
docker compose run --rm -v "$PWD/store-copy:/import" api ontostudio import-volume /import
```

Each saved version becomes a commit with its original author, time and note.

## 5. Preview, then production

Run a preview install against a sandbox workspace (Databricks Free Edition works) before production. For
production: managed Postgres (`ONTOSTUDIO_DATABASE_URL`), a git remote for the model store
(`ONTOSTUDIO_GIT_REMOTE`, credentials through the container's git configuration), TLS in front of port 8000,
scheduled Postgres backups (the models are already in git).
