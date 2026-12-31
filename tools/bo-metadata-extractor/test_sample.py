"""Self-contained checks for the standalone extractor: python -m pytest test_sample.py (needs pytest + pypdf)."""
import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bo_extract  # noqa: E402
import make_sample  # noqa: E402


def _run(tmp_path):
    make_sample.main(str(tmp_path))
    return bo_extract.run(str(tmp_path), quiet=True)


def test_single_command_writes_the_json(tmp_path):
    make_sample.main(str(tmp_path))
    r = subprocess.run([sys.executable, str(HERE / "bo_extract.py"), str(tmp_path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    d = json.loads((tmp_path / "bo_metadata.json").read_text(encoding="utf-8"))
    assert d["schema"] == "bo-metadata/1.0"


def test_counts_and_merge(tmp_path):
    d = _run(tmp_path)
    s = d["summary"]
    assert (s["universes"], s["connections"], s["joins"], s["contexts"], s["reports"], s["calculations"]) == \
        (2, 1, 4, 2, 2, 2)
    mini = next(u for u in d["universes"] if u["name"] == "Mini Sales")
    assert len(mini["sources"]) == 2                       # zip + UDT text merged into one universe
    assert mini["counts"]["tables"] == 4 and mini["counts"]["objects"] == 10


def test_no_duplicate_meanings(tmp_path):
    d = _run(tmp_path)
    ids = [x["id"] for k in ("tables", "columns", "joins", "contexts", "concepts", "business_objects", "rules",
                             "calculations", "prompts", "reports") for x in d[k]]
    assert len(ids) == len(set(ids))
    rev = next(c for c in d["concepts"] if c["name"] == "Revenue" and "universe:mini_sales" in c["universes"])
    assert rev["synonyms"] == ["Sales Amount"] and len(rev["objects"]) == 2
    assert any(f["code"] == "conflict" and "'Revenue'" in f["message"] for f in d["findings"])
    share = next(c for c in d["calculations"] if c["name"] == "Share %")
    assert share["synonyms"] == ["Revenue Share"] and len(share["used_in"]) == 2
    where = [r for r in d["rules"] if "ORDERS.STATUS" in r["logic"]]
    assert len(where) == 1 and where[0].get("also_used_as") == ["predefined_filter"]


def test_rules_joins_missing_layers_native(tmp_path):
    d = _run(tmp_path)
    kinds = {r["type"] for r in d["rules"]}
    assert {"join_condition", "outer_join", "shortcut_join", "context", "object_restriction", "predefined_filter",
            "prompt", "row_security", "report_calculation"} <= kinds
    j = next(j for j in d["joins"] if "BETWEEN" in j["expression"])
    assert j["kind"] == "theta" and j["operator"] == "BETWEEN"
    st = {(r["area"], r["layer"].split(" (")[0]): r["status"] for r in d["completeness"]}
    assert st[("Universe Marketing", "Data Foundation")] == "missing"
    assert st[("Universe Mini Sales", "Data Foundation")] == "captured"
    assert [n["extension"] for n in d["inputs"]["native_sap_files"]] == [".unv"]
    p = d["prompts"][0]
    assert p["multi"] is True and p["bound_object"] == "object:mini_sales/customer/region"


def test_same_report_in_two_inputs_is_merged(tmp_path):
    import zipfile
    make_sample.main(str(tmp_path))
    r2 = json.loads(json.dumps(make_sample.REPORTS[1]))
    r2["variables"].append({"id": "V7", "name": "Extra", "qualification": "Measure", "formula": "=[Revenue]*2"})
    r2["dataProviders"][0]["queryPlan"]["statements"] = ["SELECT 1 FROM ORDERS"]
    with zipfile.ZipFile(tmp_path / "later_copy.zip", "w") as z:
        z.writestr("reports/R2.json", json.dumps(r2))
    d = bo_extract.run(str(tmp_path), quiet=True)
    rep = next(r for r in d["reports"] if r["bo_id"] == "R2")
    assert len(rep["sources"]) == 2 and "calc:extra" in rep["variables"]
    assert any(f["code"] == "source_disagreement" and "R2" in f["message"] for f in d["findings"])
