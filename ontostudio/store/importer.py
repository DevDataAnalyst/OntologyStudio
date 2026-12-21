"""
One-time import from the Streamlit app's Unity Catalog volume store (FR-25).

The Streamlit store keeps <model>/versions/<stamp>.ossie.yaml (and older <stamp>.ontology.yaml
studio files) with a history.jsonl of who saved what and why. This replays every version, oldest
first, as a commit in the new store with the original author, time and note, so the history
carries over. Studio ontology versions are converted to Ossie on the way.

Read the volume through any reader with listdir(path) -> [(path, is_dir)] and read(path) -> str:
LocalReader for a downloaded copy (databricks fs cp -r dbfs:/Volumes/... ./store-copy), or
VolumeReader for the volume itself through the Files API.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

import yaml

from ontostudio.core.model import to_ossie

from .base import ModelStore, slug

_VERSION = re.compile(r".*/(\d{8}T\d+Z)\.(ossie|ontology)\.yaml$")
_LEGACY = re.compile(r".*/(\d{8}T\d{6}Z)\.yaml$")


class LocalReader:
    def __init__(self, root: str):
        self.root = os.path.abspath(root)

    def listdir(self, path: str) -> list[tuple[str, bool]]:
        full = os.path.join(self.root, path) if path else self.root
        if not os.path.isdir(full):
            return []
        return [(f"{path}/{n}" if path else n, os.path.isdir(os.path.join(full, n))) for n in sorted(os.listdir(full))]

    def read(self, path: str) -> str:
        with open(os.path.join(self.root, path), encoding="utf-8") as fh:
            return fh.read()


class VolumeReader:
    """Reads /Volumes/<catalog>/<schema>/<volume>/<folder> with the Databricks SDK (imported lazily)."""

    def __init__(self, root: str, client=None):
        if not root.startswith("/Volumes/"):
            raise ValueError("The volume store path starts with /Volumes/.")
        self.root, self._client = root.rstrip("/"), client

    def _ws(self):
        if self._client is None:
            from databricks.sdk import WorkspaceClient  # noqa: PLC0415
            self._client = WorkspaceClient()
        return self._client

    def listdir(self, path: str) -> list[tuple[str, bool]]:
        full = f"{self.root}/{path}" if path else self.root
        try:
            items = list(self._ws().files.list_directory_contents(full))
        except Exception:  # noqa: BLE001
            return []
        return [(f"{path}/{i.name}" if path else i.name, bool(i.is_directory)) for i in items]

    def read(self, path: str) -> str:
        return self._ws().files.download(f"{self.root}/{path}").contents.read().decode("utf-8")


@dataclass
class ImportReport:
    models: dict = field(default_factory=dict)        # model -> versions imported
    skipped: list = field(default_factory=list)


def import_volume_store(reader, store: ModelStore, branch: str | None = None,
                        only: list[str] | None = None) -> ImportReport:
    rep = ImportReport()
    for mpath, is_dir in reader.listdir(""):
        if not is_dir:
            continue
        model = slug(os.path.basename(mpath))
        if only and model not in {slug(m) for m in only}:
            continue
        meta = {}
        try:
            for ln in reader.read(f"{mpath}/history.jsonl").splitlines():
                try:
                    d = json.loads(ln)
                    meta[d.get("path", "").rsplit("/", 1)[-1]] = d
                except ValueError:
                    continue
        except Exception:  # noqa: BLE001
            pass
        files = []
        for p, d in reader.listdir(f"{mpath}/versions"):
            if not d and (m := _VERSION.match("/" + p)):
                files.append((m[1], m[2], p))
        for p, d in reader.listdir(mpath):
            if not d and (m := _LEGACY.match("/" + p)):
                files.append((m[1], "ontology", p))
        files.sort()
        count = 0
        for stamp, kind, path in files:
            info = meta.get(path.rsplit("/", 1)[-1], {})
            try:
                text = reader.read(path)
                if kind == "ontology":
                    onto = yaml.safe_load(text)
                    _, text, _ = to_ossie(onto)
                    note = f"{info.get('note') or 'Imported'} (converted from a studio ontology)"
                else:
                    note = info.get("note") or "Imported from the Unity Catalog volume store"
            except Exception as e:  # noqa: BLE001
                rep.skipped.append(f"{path}: {str(e)[:200]}")
                continue
            author = info.get("saved_by") or "imported"
            when = info.get("saved_at") or _iso(stamp)
            store.save(model, text, author=author, email=author if "@" in author else f"{slug(author)}@imported",
                       message=f"{note}\n\nImported from volume version {stamp}.", branch=branch, when=when)
            count += 1
        if count:
            rep.models[model] = count
    return rep


def _iso(stamp: str) -> str:
    m = re.match(r"(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)", stamp)
    return f"{m[1]}-{m[2]}-{m[3]}T{m[4]}:{m[5]}:{m[6]}+00:00" if m else ""
