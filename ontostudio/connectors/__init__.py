"""
Connectors: one class per source type (FR-1).

Built-in connectors are registered here; others can be added as Python entry points in the
"ontostudio.connectors" group (name -> "package.module:ConnectorClass").
"""
from __future__ import annotations

from importlib.metadata import entry_points

from .base import (BROWSE, CAPABILITIES, JOIN_OVERLAP, LINEAGE, PROFILE, QUERY_HISTORY,  # noqa: F401
                   Cancelled, Connector, ScanContext, ScanResult)
from .files import FileConnector
from .unity_catalog import UnityCatalogConnector

BUILTIN = {FileConnector.kind: FileConnector, UnityCatalogConnector.kind: UnityCatalogConnector}


def registry() -> dict[str, type[Connector]]:
    out = dict(BUILTIN)
    try:
        for ep in entry_points(group="ontostudio.connectors"):
            out.setdefault(ep.name, ep.load())
    except Exception:  # noqa: BLE001  (a broken plug-in must not stop the built-ins)
        pass
    return out


def describe_all() -> list[dict]:
    return [{"kind": k, "label": c.label, "capabilities": sorted(c.capabilities)} for k, c in registry().items()]
