"""
Compilers: one class per deploy target (FR-14). Built-ins are registered here; others can be added
as Python entry points in the "ontostudio.compilers" group.
"""
from __future__ import annotations

from importlib.metadata import entry_points

from .base import (CHANGING, CREATE, DROP, REPLACE, SET, UNCHANGED, Action, ApplyResult, Artifact,  # noqa: F401
                   CompileResult, Compiler, Plan, StalePlan, StepResult)
from .databricks_metric_views import DatabricksMetricViewCompiler

BUILTIN = {DatabricksMetricViewCompiler.kind: DatabricksMetricViewCompiler}


def registry() -> dict[str, type[Compiler]]:
    out = dict(BUILTIN)
    try:
        for ep in entry_points(group="ontostudio.compilers"):
            out.setdefault(ep.name, ep.load())
    except Exception:  # noqa: BLE001
        pass
    return out


def get(kind: str) -> Compiler:
    reg = registry()
    if kind not in reg:
        raise KeyError(f"Unknown compiler {kind!r}; known: {', '.join(sorted(reg))}")
    return reg[kind]()
