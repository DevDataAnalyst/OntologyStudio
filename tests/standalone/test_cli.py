"""The ontostudio command line: scan a file, validate, compile; exit codes CI can gate on."""
from __future__ import annotations

import json
import pathlib

from ontostudio.cli import main

ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_scan_validate_compile(tmp_path, capsys):
    out = tmp_path / "retail.ossie.yaml"
    assert main(["scan", str(ROOT / "samples" / "retail_star.db"), "-o", str(out), "--name", "Retail"]) == 0
    assert out.read_text().startswith("version:")
    assert main(["validate", str(out)]) == 0
    assert "Valid Apache Ossie" in capsys.readouterr().out
    build = tmp_path / "build"
    assert main(["compile", str(out), "--catalog", "shop", "--schema", "sales", "--out", str(build)]) == 0
    assert (build / "deploy.sql").exists()
    assert json.loads((build / "loss_report.json").read_text())["targets"]


def test_validate_fails_on_errors(tmp_path):
    assert main(["validate", str(ROOT / "samples" / "ossie" / "broken_example.ossie.yaml")]) == 1


def test_compile_exit_code_on_preflight_problem(tmp_path):
    out = tmp_path / "r.ossie.yaml"
    main(["scan", str(ROOT / "samples" / "retail_star.db"), "-o", str(out)])
    assert main(["compile", str(out), "--catalog", "bad name", "--schema", "x"]) == 2
