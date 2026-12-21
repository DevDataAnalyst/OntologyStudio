"""
Parity (PRD success metric): the standalone pipeline builds the same model as the Streamlit app.

reference_build() is app.build() for file sources with the Streamlit calls removed, line for line,
so a change to either path that alters the output fails here. The golden files pin today's output
for the bundled samples, so moving engine files into ontostudio.core later can't change it silently.
"""
from __future__ import annotations

import os
import pathlib
import re
import sqlite3
import tempfile

import pandas as pd
import pytest

from modules import discovery, governance as gv, ossie, semantics
from modules.extractors import from_sql_script, from_sqlite_file, is_sqlite_bytes
from modules.ontology_builder import BuildOptions, attach_suggestions, build_ontology, refresh_index
from ontostudio.connectors import FileConnector, ScanContext
from ontostudio.core import ScanOptions, build_model, to_ossie

ROOT = pathlib.Path(__file__).resolve().parents[2]
GOLDEN = pathlib.Path(__file__).parent / "golden"
SAMPLES = [("retail_star.db", "auto"), ("hr.db", "auto"), ("shop_mysql.sql", "mysql")]


def reference_build(path: pathlib.Path, dialect: str, onto_name: str) -> dict:
    """app.py build() for a file upload, Streamlit defaults (profile, verify, threshold 0.75 ...)."""
    threshold, enum_max, base_iri, prefix = 0.75, 12, "http://example.org/ontology/", "ex"
    naming, strip, collapse, include_views, profile, verify = "semantic", True, True, True, True, True
    data = path.read_bytes()
    name = re.sub(r"\.[^.]+$", "", path.name)
    fd, tmp = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    run_sql = table_ref = quote = None
    if is_sqlite_bytes(data):
        open(tmp, "wb").write(data)
        ds = from_sqlite_file(data, name, profile=profile, enum_max=enum_max)
        sqlite_ok = True
    else:
        text = data.decode("utf-8-sig", errors="replace")
        ds = from_sql_script(text, name, dialect=dialect, profile=profile, enum_max=enum_max)
        sqlite_ok = ds.dialect == "sqlite"
        if sqlite_ok:
            os.remove(tmp)
            c = sqlite3.connect(tmp)
            c.executescript(text)
            c.close()
    if sqlite_ok:
        conn = sqlite3.connect(tmp)
        run_sql = lambda q, params=None: pd.read_sql_query(q, conn, params=params)  # noqa: E731
        table_ref = lambda t: '"' + t.name.replace('"', '""') + '"'  # noqa: E731
        quote = lambda c: '"' + c.replace('"', '""') + '"'  # noqa: E731
    suggestions, notes = discovery.discover(ds, run_sql=run_sql, table_ref=table_ref, quote=quote, joins=None,
                                            verify=verify and run_sql is not None, threshold=threshold)
    ds.warnings += [n for n in notes if "failed" in n]
    opts = BuildOptions(ontology_name=onto_name, base_iri=base_iri, prefix=prefix, naming=naming,
                        strip_prefixes=strip, collapse_junction_tables=collapse,
                        include_views=include_views, enum_detection=profile, enum_max=enum_max)
    onto = build_ontology(ds, opts)
    attach_suggestions(onto, suggestions)
    semantics.classify(onto)
    onto.setdefault("ontology", {})["discovery_notes"] = notes or None
    gv.ensure(onto)
    refresh_index(onto)
    return onto


def standalone_build(path: pathlib.Path, dialect: str, onto_name: str) -> dict:
    opts = ScanOptions(name=onto_name)
    res = FileConnector().scan({"path": str(path), "dialect": dialect}, opts, ScanContext())
    return build_model(res.schema, opts, run_sql=res.run_sql, table_ref=res.table_ref, quote=res.quote,
                       lineage=res.lineage, joins=res.joins)


def normal(text: str) -> str:
    """Drop the build timestamps, the only thing allowed to differ between two runs."""
    return re.sub(r"(generated_at['\"]?:\s*)['\"]?[0-9T:\-Z]+['\"]?", r"\1X", text)


@pytest.mark.parametrize("sample,dialect", SAMPLES)
def test_standalone_matches_the_streamlit_build(sample, dialect):
    path = ROOT / "samples" / sample
    ref = normal(ossie.dump_yaml(ossie.from_ontology(reference_build(path, dialect, "MyOntology"),
                                                     include_studio=True, include_layout=True)[0]))
    new = normal(to_ossie(standalone_build(path, dialect, "MyOntology"))[1])
    assert new == ref


@pytest.mark.parametrize("sample,dialect", SAMPLES)
def test_output_matches_the_golden_file(sample, dialect):
    path = ROOT / "samples" / sample
    text = normal(to_ossie(standalone_build(path, dialect, "MyOntology"))[1])
    golden = GOLDEN / f"{path.stem}.ossie.yaml"
    if os.environ.get("ONTOSTUDIO_UPDATE_GOLDEN"):
        golden.parent.mkdir(exist_ok=True)
        golden.write_text(text, encoding="utf-8")
    assert golden.exists(), f"Missing {golden.name}: run with ONTOSTUDIO_UPDATE_GOLDEN=1 once"
    assert text == golden.read_text(encoding="utf-8")


@pytest.mark.parametrize("sample,dialect", SAMPLES)
def test_saved_model_round_trips(sample, dialect):
    """Open, save, open, save: once a model has been opened from Ossie, saving it again changes nothing,
    so the git history shows only real edits. (The first open relabels a few provenance values, which
    is why a scan result is handed to the editor already reloaded: see service.handlers.scan.)"""
    onto = standalone_build(ROOT / "samples" / sample, dialect, "MyOntology")
    first = to_ossie(onto)[1]
    rep = ossie.validate_text(first)
    assert rep.ok, rep.headline()
    second = to_ossie(ossie.to_ontology(rep.document))[1]
    third = to_ossie(ossie.to_ontology(ossie.validate_text(second).document))[1]
    assert normal(third) == normal(second)
