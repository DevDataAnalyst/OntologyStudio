"""
Entry point of the Ontology Studio MCP server as a Databricks App (or locally).

  ONTOLOGY_STORE   Volume (or local folder) with the studio's versioned models   /Volumes/main/ontology/store
  ONTOLOGY_MODEL   model folder name in the store                                 northwind
  READ_ONLY        "true" disables ontology_create_page / ontology_submit_feedback
  ALLOWED_AGENTS   comma-separated agent names allowed to connect (empty = any)
  CHECK_ACCESS     "true" (default) filters results by what the caller's token can read
  MODEL_REFRESH_SECONDS   how often the newest saved version is picked up (default 300)

The MCP endpoint is served at /mcp (streamable HTTP).
Local run:  ONTOLOGY_STORE=./store ONTOLOGY_MODEL=northwind python mcp_server/app.py
"""
from __future__ import annotations

import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from server import build  # noqa: E402  (sys.path set up in server.py)

from modules import store  # noqa: E402
from modules.ossie import to_ontology  # noqa: E402

logging.basicConfig(level=logging.INFO)
MODEL = os.getenv("ONTOLOGY_MODEL", "").strip()


def load() -> dict:
    if not store.enabled() or not MODEL:
        raise RuntimeError("Set ONTOLOGY_STORE and ONTOLOGY_MODEL for the MCP server.")
    text = store.read_text(f"{store.model_dir(MODEL)}/latest.ossie.yaml", None)
    from modules.ossie import CURRENT_VERSION, load_text, upgrade
    doc, problems = load_text(text, "latest.ossie.yaml")
    if doc is None:
        raise RuntimeError("; ".join(p.message for p in problems) or "The model could not be read.")
    if str(doc.get("version", "")) != CURRENT_VERSION:
        doc = upgrade(doc)[0][0]
    return to_ontology(doc, "latest.ossie.yaml")


def sink(record: dict) -> None:
    try:
        store.inbox_write(MODEL, record, None)       # as the app's service principal
    except Exception as e:  # noqa: BLE001
        logging.getLogger("ontology-mcp").warning("Could not write to the agent inbox: %s", e)


def flag(name: str, default: str = "false") -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


mcp = build(load, sink, read_only=flag("READ_ONLY"),
            allowed_agents=[a for a in os.getenv("ALLOWED_AGENTS", "").split(",") if a.strip()],
            check_access=flag("CHECK_ACCESS", "true"), ttl=int(os.getenv("MODEL_REFRESH_SECONDS", "300")))
app = mcp.streamable_http_app()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("DATABRICKS_APP_PORT", os.getenv("PORT", "8000"))))
