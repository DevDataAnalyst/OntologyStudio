"""
Stage the MCP server as a deployable Databricks App folder (it reuses the studio's modules/).

  python scripts/build_mcp_app.py            -> dist/mcp-ontology-studio/
  databricks sync dist/mcp-ontology-studio /Workspace/Users/<you>/apps/mcp-ontology-studio
  databricks apps deploy mcp-ontology-studio --source-code-path /Workspace/Users/<you>/apps/mcp-ontology-studio
"""
import pathlib
import shutil
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]


def main(out: str = "dist/mcp-ontology-studio") -> pathlib.Path:
    dst = ROOT / out
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True)
    for f in ("app.py", "server.py", "app.yaml", "requirements.txt"):
        shutil.copy2(ROOT / "mcp_server" / f, dst / f)
    shutil.copytree(ROOT / "modules", dst / "modules",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*_ui.py", "graph_component.py", "theme.py"))
    print(f"Staged {dst}")
    return dst


if __name__ == "__main__":
    main(*sys.argv[1:])
