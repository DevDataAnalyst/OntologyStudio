"""
The model store (FR-24): one folder per model holding model.ossie.yaml, every save a version.
"""
from __future__ import annotations

import abc
import re
from dataclasses import asdict, dataclass

MODEL_FILE = "model.ossie.yaml"
_BRANCH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/\-]{0,120}$")


def slug(name: str) -> str:
    """Same rule as the Streamlit store, so a model keeps its folder name across editions."""
    return re.sub(r"[^A-Za-z0-9_\-]+", "-", str(name or "")).strip("-").lower() or "model"


def check_branch(name: str) -> str:
    if not _BRANCH.match(name or "") or ".." in name or name.endswith((".lock", "/")) or "//" in name:
        raise ValueError(f"Not a valid branch name: {name!r}")
    return name


class StoreError(RuntimeError):
    pass


class Conflict(StoreError):
    """Someone saved the same model on the same branch since you opened it."""


@dataclass
class Version:
    model: str
    id: str                    # commit id (git) or stamp (folder)
    author: str
    email: str
    at: str                    # ISO 8601, UTC
    message: str
    branch: str = "main"

    def to_dict(self) -> dict:
        return asdict(self)


class ModelStore(abc.ABC):
    default_branch = "main"

    @abc.abstractmethod
    def list_models(self, branch: str | None = None) -> list[str]: ...

    @abc.abstractmethod
    def history(self, model: str, branch: str | None = None, limit: int = 200) -> list[Version]: ...

    @abc.abstractmethod
    def load(self, model: str, version: str | None = None, branch: str | None = None) -> str: ...

    @abc.abstractmethod
    def save(self, model: str, text: str, *, author: str, email: str, message: str, branch: str | None = None,
             parent: str | None = None, when: str | None = None) -> Version:
        """parent: the version the editor opened. If the branch moved since, raise Conflict."""

    @abc.abstractmethod
    def diff(self, model: str, old: str, new: str) -> str: ...

    def branches(self) -> list[str]:
        return [self.default_branch]

    def describe(self) -> dict:
        return {"kind": type(self).__name__, "default_branch": self.default_branch}
