"""
Ontology Studio, standalone edition.

The package is split so each layer can only reach the one below it:

    ontostudio.core        the engine: schema, discovery, model, Ossie, metric views, loss report.
                           No UI, no web framework, no vendor SDK (tests/standalone/test_boundary.py).
    ontostudio.connectors  read a source into the engine's DatabaseSchema (Unity Catalog, files).
    ontostudio.compilers   turn a model into a target's own objects: compile, plan, apply.
    ontostudio.store       where models live: a git repository or a plain folder.
    ontostudio.service     FastAPI service, job queue, worker, auth, audit, deployment log.
    ontostudio.cli         the command line (scan, validate, compile, plan, apply, serve, worker).

The Streamlit app in app.py keeps running on the same engine modules (modules/).
"""

__version__ = "0.1.0"
