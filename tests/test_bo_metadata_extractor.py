"""Standalone SAP BO metadata extractor (tools/bo-metadata-extractor): one folder in, one JSON out."""
import io
import json
import pathlib
import shutil
import subprocess
import sys
import zipfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "bo-metadata-extractor"
SAMPLES = ROOT / "samples" / "sapbo"
sys.path.insert(0, str(TOOL))
import bo_extract  # noqa: E402


def _zip_dir(src: pathlib.Path, dst: pathlib.Path) -> None:
    with zipfile.ZipFile(dst, "w") as z:
        for p in sorted(src.rglob("*")):
            if p.is_file():
                z.write(p, str(p.relative_to(src)))


@pytest.fixture()
def folder(tmp_path):
    _zip_dir(SAMPLES / "cnr_finance", tmp_path / "CNR_Finance_bundle.zip")
    for f in (SAMPLES / "universe_docs" / "idt").glob("*.pdf"):
        shutil.copy(f, tmp_path / f.name)
    return tmp_path


def test_one_command_writes_one_json(folder):
    r = subprocess.run([sys.executable, str(TOOL / "bo_extract.py"), str(folder)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    d = json.loads((folder / "bo_metadata.json").read_text(encoding="utf-8"))
    assert d["schema"] == "bo-metadata/1.0"
    s = d["summary"]
    # bundle + IDT PDFs describe the same universe: merged, not doubled
    assert (s["universes"], s["tables"], s["joins"], s["contexts"], s["business_objects"], s["reports"]) == \
        (1, 14, 15, 5, 51, 10)
    u = d["universes"][0]
    assert len(u["sources"]) == 2 and u["layers"] == {"data_foundation": True, "business_layer": True,
                                                      "tables_inferred_from_object_sql": 0,
                                                      "object_sql": True}
    assert len(d["connections"]) == 1


def test_meanings_are_unique_and_conflicts_reported(folder):
    d = bo_extract.run(str(folder), quiet=True)
    ids = [x["id"] for k in ("tables", "columns", "joins", "contexts", "concepts", "business_objects", "rules",
                             "calculations", "prompts", "reports") for x in d[k]]
    assert len(ids) == len(set(ids))
    # every object points at exactly one concept, and every concept lists its objects
    concepts = {c["id"]: c for c in d["concepts"]}
    for o in d["business_objects"]:
        assert o["id"] in concepts[o["concept"]]["objects"]
    # same name, different logic -> kept apart with a conflict finding
    rev = [c for c in d["concepts"] if c["name"] == "Revenue"]
    assert len(rev) == 2 and all(c.get("conflicts_with") for c in rev)
    assert any(f["code"] == "conflict" and "Revenue" in f["message"] for f in d["findings"])
    # one rule per logic: the fiscal-year report filter is shared by two reports
    fy = [r for r in d["rules"] if r["type"] == "report_filter"]
    assert len(fy) == 1 and len(fy[0]["applies_to"]) == 2


def test_rules_joins_and_lineage(folder):
    d = bo_extract.run(str(folder), quiet=True)
    kinds = {r["type"] for r in d["rules"]}
    assert {"predefined_filter", "object_restriction", "row_security", "aggregate_awareness", "context", "prompt",
            "join_condition", "derived_table", "report_filter", "report_calculation"} <= kinds
    theta = next(j for j in d["joins"] if "BETWEEN" in j["expression"])
    assert theta["kind"] == "theta" and theta["rules"]
    eq = next(j for j in d["joins"] if j["expression"].startswith("FREIGHT_REVENUE.CUSTOMER_ID"))
    assert eq["cardinality_label"] == "many_to_one" and eq["column_pairs"]
    rels = {e["rel"] for e in d["lineage"]}
    assert {"HAS_QUERY", "USES", "READS_COLUMN", "MEANS", "JOINS", "FILTERED_BY", "DEFINES"} <= rels
    r03 = next(r for r in d["reports"] if r["bo_id"] == "R03")
    assert r03["data_providers"][0]["sql_statements"][0]["tables"] == ["FISCAL_CALENDAR", "FREIGHT_REVENUE"]


def test_missing_layers_and_native_files_are_flagged(tmp_path):
    for f in (SAMPLES / "universe_docs" / "business_layer_only").glob("*.pdf"):
        shutil.copy(f, tmp_path / f.name)
    (tmp_path / "Sales.unv").write_bytes(b"\x00binary")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("BusinessObjects/doc.wid", b"bin")
    (tmp_path / "promo.lcmbiar").write_bytes(buf.getvalue())
    d = bo_extract.run(str(tmp_path), quiet=True)
    assert d["summary"]["universes"] == 2
    st = {(r["area"], r["layer"].split(" (")[0]): r["status"] for r in d["completeness"]}
    assert all(v == "missing" for k, v in st.items() if k[1] == "Data Foundation")
    assert {n["extension"] for n in d["inputs"]["native_sap_files"]} == {".unv", ".lcmbiar", ".wid"}
    assert any(r["status"] == "inventoried only" for r in d["completeness"])


def test_empty_folder_says_nothing_found(tmp_path):
    d = bo_extract.run(str(tmp_path), quiet=True)
    assert d["summary"]["universes"] == 0 and d["inputs"]["warnings"]
