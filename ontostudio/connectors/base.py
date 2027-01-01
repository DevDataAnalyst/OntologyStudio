"""
The connector interface (FR-1).

A connector reads one kind of source into the engine's source-neutral DatabaseSchema. Everything
beyond tables, columns and keys is an optional capability: the API reports which ones a connector
has, and the web app hides the options a source can't offer.
"""
from __future__ import annotations

import abc
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

import pandas as pd

from modules.schema_model import DatabaseSchema

PROFILE = "profile"                 # row counts, distinct counts, samples, enum values
LINEAGE = "lineage"                 # platform-recorded table and column lineage
QUERY_HISTORY = "query_history"     # joins mined from the queries people ran
JOIN_OVERLAP = "join_overlap"       # value-overlap checks to verify candidate joins
BROWSE = "browse"                   # list catalogs, schemas and tables
CAPABILITIES = (PROFILE, LINEAGE, QUERY_HISTORY, JOIN_OVERLAP, BROWSE)


class SqlRunner(Protocol):
    """run(sql, params=None) -> DataFrame. Values go in params (named :markers), never in the SQL."""

    def __call__(self, query: str, params: dict | None = None) -> pd.DataFrame: ...


class Cancelled(RuntimeError):
    """Raised inside a scan when the job was cancelled."""


@dataclass
class ScanContext:
    """What a running scan can report back to: progress and cancellation."""
    progress: Callable[[float, str], None] = lambda f, m: None
    cancel_event: threading.Event = field(default_factory=threading.Event)

    def check(self) -> None:
        if self.cancel_event.is_set():
            raise Cancelled("The scan was cancelled.")

    def tick(self, fraction: float, message: str) -> None:
        self.check()
        self.progress(max(0.0, min(1.0, fraction)), message)


@dataclass
class ScanResult:
    """A connector's output: the schema plus whatever evidence its capabilities produced."""
    schema: DatabaseSchema
    lineage: dict | None = None
    joins: Any = None                       # Counter{(fqA, colA, fqB, colB): n}
    run_sql: SqlRunner | None = None        # for value-overlap checks in discovery
    table_ref: Callable | None = None
    quote: Callable | None = None
    notes: list[str] = field(default_factory=list)


class Connector(abc.ABC):
    """One source type. Subclasses are registered in ontostudio.connectors.registry."""

    kind: str = ""
    label: str = ""
    capabilities: frozenset[str] = frozenset()

    def has(self, capability: str) -> bool:
        return capability in self.capabilities

    @abc.abstractmethod
    def scan(self, request: dict, options, ctx: ScanContext) -> ScanResult:
        """Read the request's selection into a ScanResult. options is a core.ScanOptions."""

    # optional: browsing
    def list_catalogs(self) -> list[str]:
        raise NotImplementedError(f"{self.kind} can't list catalogs")

    def list_schemas(self, catalog: str) -> list[str]:
        raise NotImplementedError(f"{self.kind} can't list schemas")

    def list_tables(self, catalog: str, schema: str) -> list[dict]:
        raise NotImplementedError(f"{self.kind} can't list tables")

    def describe(self) -> dict:
        return {"kind": self.kind, "label": self.label, "capabilities": sorted(self.capabilities)}
