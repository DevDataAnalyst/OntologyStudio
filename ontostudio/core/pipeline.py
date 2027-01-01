"""
The scan-to-model pipeline, without a screen.

This is app.build() from the Streamlit app with the Streamlit calls taken out: discover joins,
build the ontology, attach suggestions and lineage, classify facts and dimensions, add the
governance keys. LLM enrichment (FR-10) and Unity Catalog domain tags are phase 2.

A connector produces the DatabaseSchema (and, when it can, lineage, query-history joins and a SQL
runner for value-overlap checks); this function turns it into the studio ontology dict.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from modules import discovery, governance, semantics
from modules.ontology_builder import (BuildOptions, attach_lineage, attach_suggestions, build_ontology,
                                      refresh_index)
from modules.schema_model import DatabaseSchema

Progress = Callable[[float, str], None]


@dataclass
class ScanOptions:
    """What the user picks in the Analyze step. Defaults match the Streamlit app's defaults."""
    name: str = ""
    base_iri: str = "http://example.org/ontology/"
    prefix: str = "ex"
    naming: str = "semantic"                 # semantic | raw
    strip_prefixes: bool = True
    collapse_junction_tables: bool = True
    include_views: bool = True
    profile: bool = True
    enum_max: int = 12
    verify_joins: bool = True                # value-overlap checks when a SQL runner is available
    threshold: float = 0.75                  # auto-accept discovered joins at or above this confidence
    lineage: bool = True
    lineage_days: int = 180
    query_history: bool = True
    history_days: int = 90
    max_tables: int = 100
    extra: dict = field(default_factory=dict)

    def build_options(self, fallback_name: str) -> BuildOptions:
        return BuildOptions(ontology_name=self.name or fallback_name, base_iri=self.base_iri,
                            prefix=self.prefix, naming=self.naming, strip_prefixes=self.strip_prefixes,
                            collapse_junction_tables=self.collapse_junction_tables,
                            include_views=self.include_views, enum_detection=self.profile,
                            enum_max=self.enum_max)


def default_name(ds: DatabaseSchema) -> str:
    base = (ds.name or "Model").split(",")[0].split(".")[-1]
    return "".join(w.title() for w in base.replace("-", "_").split("_") if w) or "Model"


def build_model(ds: DatabaseSchema, opts: ScanOptions | None = None, *, run_sql=None, table_ref=None,
                quote=None, lineage: dict | None = None, joins=None,
                progress: Progress | None = None) -> dict:
    """DatabaseSchema (+ optional evidence) -> studio ontology dict."""
    opts = opts or ScanOptions()
    tick = progress or (lambda f, m: None)
    tick(0.65, "Discovering relationships")
    suggestions, notes = discovery.discover(ds, run_sql=run_sql, table_ref=table_ref, quote=quote, joins=joins,
                                            verify=opts.verify_joins and run_sql is not None,
                                            threshold=opts.threshold)
    ds.warnings += [n for n in notes if "failed" in n]
    tick(0.8, "Building the model")
    onto = build_ontology(ds, opts.build_options(default_name(ds)))
    attach_suggestions(onto, suggestions)
    if lineage:
        attach_lineage(onto, lineage)
    semantics.classify(onto)
    onto.setdefault("ontology", {})["discovery_notes"] = notes or None
    governance.ensure(onto)
    refresh_index(onto)
    tick(1.0, "Model ready")
    return onto
