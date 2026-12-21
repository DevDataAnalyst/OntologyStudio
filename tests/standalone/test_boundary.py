"""
Engine independence (PRD success metric): ontostudio.core must not reach Streamlit, a web framework
or a vendor SDK, not even through an import inside a function.

The check walks the source of every module the core can reach (module-level and function-level
imports, relative and absolute) and fails on any forbidden top-level package. It also imports the
core in a fresh interpreter and checks sys.modules, to catch anything the static walk can't see.
"""
from __future__ import annotations

import ast
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
FORBIDDEN = {"streamlit", "fastapi", "starlette", "uvicorn", "databricks", "snowflake", "mcp", "openai",
             "anthropic", "sqlalchemy", "psycopg", "requests"}
LOCAL = ("modules", "ontostudio")
CORE_MAY_NOT_REACH = ("ontostudio.service", "ontostudio.connectors", "ontostudio.compilers", "ontostudio.store",
                      "ontostudio.cli")


def _file(mod: str) -> pathlib.Path | None:
    p = ROOT.joinpath(*mod.split("."))
    if p.with_suffix(".py").exists():
        return p.with_suffix(".py")
    if (p / "__init__.py").exists():
        return p / "__init__.py"
    return None


def _imports(mod: str, path: pathlib.Path) -> set[str]:
    pkg = mod if path.name == "__init__.py" else mod.rpartition(".")[0]
    out: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = pkg.split(".")
                base = base[: len(base) - (node.level - 1)] if node.level > 1 else base
                stem = ".".join(base + ([node.module] if node.module else []))
            else:
                stem = node.module or ""
            out.add(stem)
            for a in node.names:            # "from . import x" may name a submodule
                out.add(f"{stem}.{a.name}")
    return out


def closure(start: str) -> dict[str, set[str]]:
    seen: dict[str, set[str]] = {}
    todo = [start]
    while todo:
        mod = todo.pop()
        if mod in seen:
            continue
        path = _file(mod)
        if path is None:
            continue
        imps = _imports(mod, path)
        seen[mod] = imps
        # a package's __init__ runs before any submodule
        parts = mod.split(".")
        for i in range(1, len(parts)):
            todo.append(".".join(parts[:i]))
        todo += [i for i in imps if i.split(".")[0] in LOCAL]
    return seen


def test_core_reaches_no_ui_web_or_vendor_package():
    reach = closure("ontostudio.core")
    assert "modules.ontology_builder" in reach and "modules.ossie.validator" in reach
    bad = sorted(f"{m} imports {i}" for m, imps in reach.items() for i in imps
                 if i.split(".")[0] in FORBIDDEN)
    assert not bad, "The core must stay free of UI, web and vendor packages:\n" + "\n".join(bad)


def test_core_does_not_reach_the_outer_layers():
    reach = closure("ontostudio.core")
    bad = sorted(m for m in reach if m.startswith(CORE_MAY_NOT_REACH))
    assert not bad, f"The core reaches outer layers: {bad}"


def test_importing_the_core_loads_nothing_forbidden():
    code = ("import sys; import ontostudio.core; "
            "print(','.join(sorted({m.split('.')[0] for m in sys.modules})))")
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
    loaded = set(out.stdout.strip().split(","))
    assert not loaded & FORBIDDEN, loaded & FORBIDDEN
