"""
A plain folder store for laptops and tests: <root>/<branch>/<model>/versions/<stamp>.ossie.yaml plus
history.jsonl. No git needed; no branches beyond the ones you save to.
"""
from __future__ import annotations

import difflib
import json
import os
import re
from datetime import datetime, timedelta, timezone

from .base import Conflict, ModelStore, StoreError, Version, check_branch, slug

_STAMP = re.compile(r"^\d{8}T\d{12}Z$")
_last = ""


def _stamp() -> str:
    global _last
    fmt = "%Y%m%dT%H%M%S%fZ"
    s = datetime.now(timezone.utc).strftime(fmt)
    if s <= _last:
        s = (datetime.strptime(_last, fmt) + timedelta(microseconds=1)).strftime(fmt)
    _last = s
    return s


class FolderStore(ModelStore):
    def __init__(self, root: str, default_branch: str = "main"):
        self.root = os.path.abspath(root)
        self.default_branch = check_branch(default_branch)
        os.makedirs(self.root, exist_ok=True)

    def _dir(self, model: str, branch: str | None) -> str:
        return os.path.join(self.root, check_branch(branch or self.default_branch).replace("/", "__"), slug(model))

    def branches(self) -> list[str]:
        return sorted(d.replace("__", "/") for d in os.listdir(self.root)) or [self.default_branch]

    def list_models(self, branch: str | None = None) -> list[str]:
        d = os.path.join(self.root, check_branch(branch or self.default_branch).replace("/", "__"))
        return sorted(os.listdir(d)) if os.path.isdir(d) else []

    def history(self, model: str, branch: str | None = None, limit: int = 200) -> list[Version]:
        path = os.path.join(self._dir(model, branch), "history.jsonl")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as fh:
            rows = [json.loads(x) for x in fh if x.strip()]
        return [Version(**r) for r in reversed(rows)][:limit]

    def _file(self, model: str, version: str, branch: str | None) -> str:
        if not _STAMP.match(version or ""):
            raise StoreError("A version is a stamp like 20261221T101500123456Z.")
        return os.path.join(self._dir(model, branch), "versions", f"{version}.ossie.yaml")

    def load(self, model: str, version: str | None = None, branch: str | None = None) -> str:
        if version is None:
            h = self.history(model, branch, limit=1)
            if not h:
                raise StoreError(f"Model {model!r} not found.")
            version = h[0].id
        for b in (branch, self.default_branch):
            p = self._file(model, version, b)
            if os.path.exists(p):
                with open(p, encoding="utf-8") as fh:
                    return fh.read()
        raise StoreError(f"Model {model!r} has no version {version}.")

    def save(self, model: str, text: str, *, author: str, email: str, message: str, branch: str | None = None,
             parent: str | None = None, when: str | None = None) -> Version:
        h = self.history(model, branch, limit=1)
        if parent and h and h[0].id != parent:
            raise Conflict(f"{model} changed since you opened it. Reload it, then save again.")
        stamp = _stamp()
        d = self._dir(model, branch)
        os.makedirs(os.path.join(d, "versions"), exist_ok=True)
        with open(os.path.join(d, "versions", f"{stamp}.ossie.yaml"), "w", encoding="utf-8") as fh:
            fh.write(text)
        v = Version(model=slug(model), id=stamp, author=author, email=email,
                    at=when or datetime.now(timezone.utc).isoformat(timespec="seconds"), message=message,
                    branch=branch or self.default_branch)
        with open(os.path.join(d, "history.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(v.to_dict()) + "\n")
        return v

    def diff(self, model: str, old: str, new: str) -> str:
        a, b = self.load(model, old), self.load(model, new)
        return "".join(difflib.unified_diff(a.splitlines(True), b.splitlines(True), old, new))

    def describe(self) -> dict:
        return {"kind": "folder", "path": self.root, "default_branch": self.default_branch,
                "branches": self.branches()}
