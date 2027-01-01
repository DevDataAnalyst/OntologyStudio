"""Model stores: a git repository (default) or a plain folder."""
from __future__ import annotations

import os

from .base import MODEL_FILE, Conflict, ModelStore, StoreError, Version, slug  # noqa: F401
from .folder_store import FolderStore
from .git_store import GitStore


def from_env() -> ModelStore:
    """ONTOSTUDIO_STORE=git:/data/models (default) or folder:/data/models."""
    spec = os.environ.get("ONTOSTUDIO_STORE", "git:./data/models")
    kind, _, path = spec.partition(":")
    branch = os.environ.get("ONTOSTUDIO_STORE_BRANCH", "main")
    if kind == "folder":
        return FolderStore(path, branch)
    if kind == "git":
        return GitStore(path, branch, remote=os.environ.get("ONTOSTUDIO_GIT_REMOTE") or None)
    raise ValueError(f"ONTOSTUDIO_STORE must start with git: or folder:, not {spec!r}")
