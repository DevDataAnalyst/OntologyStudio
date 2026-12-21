"""
Git-backed model store (FR-24).

Each save is a commit that changes models/<model>/model.ossie.yaml, with the editor as the commit
author. Commits are written with git plumbing (hash-object, a private index, write-tree,
commit-tree, update-ref), so:

  - no working tree is needed (the repository can be bare) and nothing is checked out,
  - saving to a draft branch never touches the default branch,
  - update-ref takes the old commit id, so two people saving the same branch at once can't
    overwrite each other: the second one gets Conflict and reloads.

If ONTOSTUDIO_GIT_REMOTE is set, each save is pushed to that remote (GitHub, GitLab, Azure DevOps),
so changes can be reviewed as pull requests with the client's own tools. Credentials for the
remote come from the git credential setup of the container, never from the model or Postgres.
"""
from __future__ import annotations

import os
import subprocess
import tempfile
from datetime import datetime, timezone

from .base import MODEL_FILE, Conflict, ModelStore, StoreError, Version, check_branch, slug

_SEP = "\x1f"


class GitStore(ModelStore):
    def __init__(self, path: str, default_branch: str = "main", remote: str | None = None):
        self.path = os.path.abspath(path)
        self.default_branch = check_branch(default_branch)
        self.remote = remote
        self.push_errors: list[str] = []
        if not os.path.exists(os.path.join(self.path, "HEAD")) and not os.path.isdir(os.path.join(self.path, ".git")):
            os.makedirs(self.path, exist_ok=True)
            self._git("init", "--bare", "--quiet", f"--initial-branch={self.default_branch}")

    # ------------------------------------------------------------------------------------------ #
    def _git(self, *args, input_text: str | None = None, env: dict | None = None, check: bool = True) -> str:
        e = {**os.environ, "GIT_TERMINAL_PROMPT": "0", **(env or {})}
        r = subprocess.run(["git", f"--git-dir={self._gitdir()}", *args], input=input_text, capture_output=True,
                           text=True, env=e)
        if check and r.returncode != 0:
            raise StoreError(f"git {args[0]} failed: {r.stderr.strip()[:400]}")
        return r.stdout

    def _gitdir(self) -> str:
        inner = os.path.join(self.path, ".git")
        return inner if os.path.isdir(inner) else self.path

    def _ref(self, branch: str | None) -> str:
        return f"refs/heads/{check_branch(branch or self.default_branch)}"

    def _head(self, branch: str | None) -> str | None:
        out = self._git("rev-parse", "--verify", "--quiet", self._ref(branch), check=False).strip()
        return out or None

    @staticmethod
    def _path(model: str) -> str:
        return f"models/{slug(model)}/{MODEL_FILE}"

    # ------------------------------------------------------------------------------------------ #
    def branches(self) -> list[str]:
        out = self._git("for-each-ref", "--format=%(refname:short)", "refs/heads/")
        return sorted(b for b in out.split() if b) or [self.default_branch]

    def list_models(self, branch: str | None = None) -> list[str]:
        head = self._head(branch)
        if not head:
            return []
        out = self._git("ls-tree", "--name-only", f"{head}:models", check=False)
        return sorted(x for x in out.split("\n") if x)

    def history(self, model: str, branch: str | None = None, limit: int = 200) -> list[Version]:
        head = self._head(branch)
        if not head:
            return []
        fmt = _SEP.join(["%H", "%an", "%ae", "%aI", "%B"]) + "\x1e"
        out = self._git("log", f"--max-count={int(limit)}", f"--format={fmt}", head, "--", self._path(model))
        versions = []
        for rec in out.split("\x1e"):
            rec = rec.strip("\n")
            if not rec:
                continue
            h, an, ae, at, msg = rec.split(_SEP, 4)
            versions.append(Version(model=slug(model), id=h, author=an, email=ae, at=at, message=msg.strip(),
                                    branch=branch or self.default_branch))
        return versions

    def load(self, model: str, version: str | None = None, branch: str | None = None) -> str:
        rev = version or self._head(branch)
        if not rev:
            raise StoreError(f"No branch {branch or self.default_branch!r} yet.")
        if not all(c in "0123456789abcdef" for c in rev.lower()):
            raise StoreError("A version is a commit id.")
        r = subprocess.run(["git", f"--git-dir={self._gitdir()}", "show", f"{rev}:{self._path(model)}"],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise StoreError(f"Model {model!r} not found at {rev[:12]}.")
        return r.stdout

    def save(self, model: str, text: str, *, author: str, email: str, message: str, branch: str | None = None,
             parent: str | None = None, when: str | None = None) -> Version:
        branch = branch or self.default_branch
        ref = self._ref(branch)
        head = self._head(branch)
        if head is None and branch != self.default_branch:        # a new draft starts from the default branch
            head_base = self._head(self.default_branch)
        else:
            head_base = head
        if parent and head and parent != head:
            older = [v.id for v in self.history(model, branch)]
            if older and older[0] != parent:
                raise Conflict(f"{model} changed on {branch} since you opened it (now {older[0][:12]}). "
                               "Reload it, then save again.")
        blob = self._git("hash-object", "-w", "--stdin", input_text=text).strip()
        fd, index = tempfile.mkstemp(prefix="ontostudio-index-")
        os.close(fd)
        os.remove(index)
        try:
            env = {"GIT_INDEX_FILE": index}
            if head_base:
                self._git("read-tree", head_base, env=env)
            self._git("update-index", "--add", "--cacheinfo", f"100644,{blob},{self._path(model)}", env=env)
            tree = self._git("write-tree", env=env).strip()
        finally:
            if os.path.exists(index):
                os.remove(index)
        when = when or datetime.now(timezone.utc).isoformat(timespec="seconds")
        who = {"GIT_AUTHOR_NAME": author or "unknown", "GIT_AUTHOR_EMAIL": email or "unknown@localhost",
               "GIT_COMMITTER_NAME": "Ontology Studio", "GIT_COMMITTER_EMAIL": "ontostudio@localhost",
               "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
        args = ["commit-tree", tree, "-m", message or f"Update {model}"]
        if head_base:
            args[2:2] = ["-p", head_base]
        commit = self._git(*args, env=who).strip()
        old = head or "0" * 40                  # CAS: fails if the branch moved since we read it
        r = subprocess.run(["git", f"--git-dir={self._gitdir()}", "update-ref", ref, commit, old],
                           capture_output=True, text=True)
        if r.returncode != 0:
            raise Conflict(f"{branch} moved while saving {model}. Reload it, then save again.")
        if self.remote:
            p = subprocess.run(["git", f"--git-dir={self._gitdir()}", "push", "--quiet", self.remote,
                                f"{ref}:{ref}"], capture_output=True, text=True,
                               env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
            if p.returncode != 0:
                self.push_errors.append(p.stderr.strip()[:300])
        return Version(model=slug(model), id=commit, author=author, email=email, at=when, message=message,
                       branch=branch)

    def diff(self, model: str, old: str, new: str) -> str:
        for rev in (old, new):
            if not rev or not all(c in "0123456789abcdef" for c in rev.lower()):
                raise StoreError("Compare two commit ids.")
        return self._git("diff", old, new, "--", self._path(model))

    def describe(self) -> dict:
        return {"kind": "git", "path": self.path, "default_branch": self.default_branch,
                "remote": bool(self.remote), "branches": self.branches()}
