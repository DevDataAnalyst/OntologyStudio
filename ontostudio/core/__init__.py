"""
ontostudio.core: the headless engine.

During the parallel-run period (ADR-002 in docs/standalone/DECISIONS.md) the engine code stays in
modules/, where the Streamlit app also imports it, and this package is its public, UI-free face.
tests/standalone/test_boundary.py walks every module this package can reach, including imports
inside functions, and fails if any of them imports Streamlit, FastAPI or a vendor SDK.

Use the names below rather than reaching into modules/ directly, so the files can move into this
package later without breaking callers.
"""
from modules import discovery, loss_report, metric_views, ontology_edit, profiling, semantics  # noqa: F401
from modules.ontology_builder import (BuildOptions, attach_lineage, attach_suggestions,  # noqa: F401
                                      build_ontology, refresh_index, to_yaml)
from modules.ontology_builder import validate as validate_ontology  # noqa: F401
from modules.schema_model import Column, DatabaseSchema, ForeignKey, Table  # noqa: F401

from .model import (OSSIE_VERSION, ModelError, diff_text, from_ossie, load_ossie_text,  # noqa: F401
                    to_ossie, validate_ossie_text)
from .pipeline import ScanOptions, build_model  # noqa: F401

__all__ = [
    "BuildOptions", "Column", "DatabaseSchema", "ForeignKey", "ModelError", "OSSIE_VERSION",
    "ScanOptions", "Table", "attach_lineage", "attach_suggestions", "build_model", "build_ontology",
    "diff_text", "discovery", "from_ossie", "loss_report", "load_ossie_text", "metric_views", "ontology_edit",
    "profiling", "refresh_index", "semantics", "to_ossie", "to_yaml", "validate_ontology",
    "validate_ossie_text",
]
