# Rules for changing the standalone edition

For people and AI coding tools alike. Read the PRD, ARCHITECTURE.md and DECISIONS.md before a large change.

1. **The core stays headless.** Nothing under `ontostudio/core` (or the `modules/` it reaches) imports Streamlit,
   FastAPI, SQLAlchemy or a vendor SDK, not even inside a function. `test_boundary.py` enforces it.
2. **Vendor SDKs are imported inside functions** in connectors and compilers, so the rest runs without them.
3. **Parity is a test, not a hope.** A change that alters the model built from the samples must update the golden
   files on purpose (`ONTOSTUDIO_UPDATE_GOLDEN=1 pytest tests/standalone/test_parity.py`) and say why.
4. **Don't break the Streamlit app.** `app.py` and `modules/` keep working until the PRD retires them. Run the whole
   suite, not just `tests/standalone`.
5. **Reads are free; writes go through a plan.** Only compilers write to targets, only in `execute()`, only from a
   plan a deployer approved, and `apply()` re-plans first. Never add a write path around this.
6. **No secrets in Postgres, git, logs or the model.** Store references (`env:NAME`, `file:/path`). A user's
   Databricks token is held in memory for one job only.
7. **SQL safety.** Identifiers are checked against a pattern and quoted; values are named parameters.
   Uploaded YAML is parsed with safe loaders and never executed.
8. **Every scan, save, plan, approval and apply writes an audit row** with who, what and which identity.
9. **The web app talks only to `/api/*`.** No direct calls to warehouses or other services from the browser,
   apart from the identity provider during sign-in.
10. **Small, tested changes.** One task from TASKS.md at a time: implement, test, review, commit with a clear
    message, update TASKS.md and DECISIONS.md.
