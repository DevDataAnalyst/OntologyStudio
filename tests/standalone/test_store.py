"""Model store: git commits per save, drafts on branches, conflicts, diff; folder store; volume import."""
from __future__ import annotations

import json
import pathlib

import pytest
import yaml

from ontostudio.store import Conflict, FolderStore, GitStore, StoreError
from ontostudio.store.importer import LocalReader, import_volume_store

ROOT = pathlib.Path(__file__).resolve().parents[2]


@pytest.fixture(params=["git", "folder"])
def store(request, tmp_path):
    return GitStore(str(tmp_path / "repo")) if request.param == "git" else FolderStore(str(tmp_path / "dir"))


def test_save_history_load_diff(store):
    v1 = store.save("Retail Model", "a: 1\n", author="Dev", email="dev@example.com", message="first")
    v2 = store.save("Retail Model", "a: 2\n", author="Ana", email="ana@example.com", message="second", parent=v1.id)
    assert store.list_models() == ["retail-model"]
    hist = store.history("retail-model")
    assert [h.message for h in hist] == ["second", "first"] and hist[0].author == "Ana"
    assert store.load("retail-model") == "a: 2\n" and store.load("retail-model", v1.id) == "a: 1\n"
    d = store.diff("retail-model", v1.id, v2.id)
    assert "-a: 1" in d and "+a: 2" in d


def test_stale_parent_is_a_conflict(store):
    v1 = store.save("m", "a: 1\n", author="Dev", email="d@x", message="one")
    store.save("m", "a: 2\n", author="Dev", email="d@x", message="two", parent=v1.id)
    with pytest.raises(Conflict):
        store.save("m", "a: 3\n", author="Ana", email="a@x", message="late", parent=v1.id)


def test_draft_branch_leaves_main_alone(store):
    store.save("m", "a: 1\n", author="Dev", email="d@x", message="main")
    store.save("m", "a: draft\n", author="Ana", email="a@x", message="draft", branch="drafts/ana/m")
    assert store.load("m") == "a: 1\n"
    assert store.load("m", branch="drafts/ana/m") == "a: draft\n"
    assert "drafts/ana/m" in store.branches()


def test_bad_names_are_refused(store):
    with pytest.raises(ValueError):
        store.save("m", "a: 1\n", author="x", email="x@x", message="m", branch="../evil")
    with pytest.raises((StoreError, ValueError)):
        store.load("m", version="HEAD~1; rm -rf /")


def test_git_store_keeps_authors_as_commit_authors(tmp_path):
    s = GitStore(str(tmp_path / "repo"))
    v = s.save("m", "a: 1\n", author="Dev K", email="dev@example.com", message="hello",
               when="2026-12-01T10:00:00+00:00")
    h = s.history("m")[0]
    assert (h.id, h.author, h.email, h.at[:10]) == (v.id, "Dev K", "dev@example.com", "2026-12-01")


def test_import_from_a_copy_of_the_volume_store(tmp_path):
    src = tmp_path / "store"
    vdir = src / "retail" / "versions"
    vdir.mkdir(parents=True)
    ossie_text = (ROOT / "samples" / "ossie" / "retail_star.ossie.yaml").read_text(encoding="utf-8")
    (vdir / "20261101T100000000000Z.ossie.yaml").write_text(ossie_text, encoding="utf-8")
    onto_text = (ROOT / "samples" / "retail_star.ontology.yaml").read_text(encoding="utf-8")
    (vdir / "20261102T100000000000Z.ontology.yaml").write_text(onto_text, encoding="utf-8")
    hist = [{"version": "20261101T100000000000Z", "path": "/Volumes/c/s/v/store/retail/versions/20261101T100000000000Z.ossie.yaml",
             "saved_by": "dev@example.com", "saved_at": "2026-11-01T10:00:00+00:00", "note": "first cut"}]
    (src / "retail" / "history.jsonl").write_text("\n".join(json.dumps(h) for h in hist) + "\n", encoding="utf-8")
    store = GitStore(str(tmp_path / "repo"))
    rep = import_volume_store(LocalReader(str(src)), store)
    assert rep.models == {"retail": 2} and not rep.skipped
    h = store.history("retail")
    assert h[-1].author == "dev@example.com" and h[-1].message.startswith("first cut")
    assert "converted from a studio ontology" in h[0].message
    assert yaml.safe_load(store.load("retail"))["version"] == "0.3.0.dev0"
