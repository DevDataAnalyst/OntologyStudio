"""
Versioned semantic models in a Unity Catalog Volume (ONTOLOGY_STORE in app.yaml).

Layout (one folder per model):

    <ONTOLOGY_STORE>/<model>/versions/<UTC stamp>.ossie.yaml      Apache Ossie model
    <ONTOLOGY_STORE>/<model>/versions/<UTC stamp>.ontology.yaml   studio ontology (Ontology YAML tab)
    <ONTOLOGY_STORE>/<model>/latest.ossie.yaml                    newest saved Ossie version (a draft)
    <ONTOLOGY_STORE>/<model>/published.ossie.yaml                 the version agents read (MCP server); changes
                                                                  only when someone publishes a version
    <ONTOLOGY_STORE>/<model>/published.json                       which version is published, by whom, when
    <ONTOLOGY_STORE>/<model>/history.jsonl                        one JSON line per save:
        {"version", "path", "kind", "saved_at", "saved_by", "note", "sha256", "bytes",
         "spec_version", "errors", "warnings", "restored_from"?}

Saves from before this layout (<model>/<stamp>.yaml, studio ontologies) still appear in
the history, marked "legacy".

Files are read and written as the viewer first (their forwarded token, so Volume permissions
are respected): through the Files API when the token has the `files.files` scope, else
through the SQL warehouse (PUT / GET / LIST, needs only the `sql` scope). The app's service
principal is the last fallback; grant it READ VOLUME / WRITE VOLUME on the Volume for that.

For local development, ONTOLOGY_STORE may also be a plain directory (e.g. ./store).
"""
from __future__ import annotations

import difflib
import hashlib
import io
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

STORE = os.getenv("ONTOLOGY_STORE", "").strip().rstrip("/")
OSSIE, ONTOLOGY = "ossie", "ontology"


def root() -> str:
    return STORE


def enabled() -> bool:
    r = root()
    return r.startswith("/Volumes/") or (bool(r) and os.path.isdir(r))


def slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_\-]+", "-", str(name or "")).strip("-").lower() or "model"


_LAST_STAMP = ""


def stamp() -> str:
    """UTC version stamp to the microsecond, strictly increasing within a process: a coarse clock (Windows on
    Python < 3.12) repeats the same microsecond, and two versions must never share a file name."""
    global _LAST_STAMP
    fmt = "%Y%m%dT%H%M%S%fZ"
    s = datetime.now(timezone.utc).strftime(fmt)
    if s <= _LAST_STAMP:
        s = (datetime.strptime(_LAST_STAMP, fmt) + timedelta(microseconds=1)).strftime(fmt)
    _LAST_STAMP = s
    return s


def pretty_stamp(s: str) -> str:
    m = re.match(r"(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)", s or "")
    return f"{m[1]}-{m[2]}-{m[3]} {m[4]}:{m[5]}:{m[6]} UTC" if m else (s or "")


# --------------------------------------------------------------------------- #
# File backends
# --------------------------------------------------------------------------- #
class _Local:
    who = "local folder"

    def read(self, path: str) -> bytes:
        with open(path, "rb") as f:
            return f.read()

    def write(self, path: str, data: bytes) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)

    def listdir(self, path: str) -> list[tuple[str, bool]]:
        if not os.path.isdir(path):
            return []
        base = path.rstrip("/\\")            # "/" keeps paths the same on Windows and in Volumes
        return [(f"{base}/{n}", os.path.isdir(os.path.join(path, n))) for n in sorted(os.listdir(path))]

    def exists(self, path: str) -> bool:
        return os.path.exists(path)


class _Volume:
    def __init__(self, who: str, client):
        self.who, self.w = who, client

    def read(self, path: str) -> bytes:
        return self.w.files.download(path).contents.read()

    def write(self, path: str, data: bytes) -> None:
        self.w.files.upload(path, io.BytesIO(data), overwrite=True)

    def listdir(self, path: str) -> list[tuple[str, bool]]:
        try:
            return [(d.path.rstrip("/"), bool(d.is_directory)) for d in self.w.files.list_directory_contents(path)]
        except Exception as e:  # noqa: BLE001
            if "NOT_FOUND" in str(e).upper() or "does not exist" in str(e).lower() or "404" in str(e):
                return []
            raise

    def exists(self, path: str) -> bool:
        try:
            self.w.files.get_metadata(path)
            return True
        except Exception:  # noqa: BLE001
            return False


class _SqlVolume:
    """Volume files through the SQL warehouse (PUT / GET / LIST), as the viewer.

    Needs only the `sql` user scope, so it works when the forwarded token lacks `files.files`."""
    who = "you (via the SQL warehouse)"

    def __init__(self, token: str):
        self.token = token

    @staticmethod
    def _lit(path: str) -> str:
        return "'" + path.replace("\\", "\\\\").replace("'", "\\'") + "'"

    def _run(self, statement: str, staging_dir: str):
        from databricks import sql
        from databricks.sdk.core import Config
        wh = os.getenv("SQL_WAREHOUSE_ID", "")
        if not wh or wh.startswith("REPLACE"):
            raise RuntimeError("SQL_WAREHOUSE_ID is not set")
        with sql.connect(server_hostname=Config().host, http_path=f"/sql/1.0/warehouses/{wh}",
                         access_token=self.token, staging_allowed_local_path=staging_dir) as conn:
            with conn.cursor() as cur:
                cur.execute(statement)
                return cur.fetchall() if cur.description else []

    def write(self, path: str, data: bytes) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            local = os.path.join(d, "upload.bin")
            with open(local, "wb") as f:
                f.write(data)
            self._run(f"PUT {self._lit(local)} INTO {self._lit(path)} OVERWRITE", d)

    def read(self, path: str) -> bytes:
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            local = os.path.join(d, "download.bin")
            self._run(f"GET {self._lit(path)} TO {self._lit(local)}", d)
            with open(local, "rb") as f:
                return f.read()

    def listdir(self, path: str) -> list[tuple[str, bool]]:
        import tempfile
        try:
            with tempfile.TemporaryDirectory() as d:
                rows = self._run(f"LIST {self._lit(path.rstrip('/') + '/')}", d)
        except Exception as e:  # noqa: BLE001
            if "NOT_FOUND" in str(e).upper() or "does not exist" in str(e).lower():
                return []
            raise
        out = []
        for r in rows:
            p = str(r[0])
            out.append((p.rstrip("/"), p.endswith("/")))
        return out

    def exists(self, path: str) -> bool:
        parent, name = path.rstrip("/").rsplit("/", 1)
        try:
            return any(p.rsplit("/", 1)[-1] == name for p, _ in self.listdir(parent))
        except Exception:  # noqa: BLE001
            return False


def backends(token: str | None, path: str | None = None) -> list:
    """Clients to try in order, for a path under /Volumes (viewer first) or a local folder."""
    path = path or root()
    if not path.startswith("/Volumes/"):
        return [_Local()]
    from databricks.sdk import WorkspaceClient
    from databricks.sdk.core import Config
    out = []
    if token:
        try:
            out.append(_Volume("you", WorkspaceClient(host=Config().host, token=token, auth_type="pat")))
        except Exception:  # noqa: BLE001
            pass
        out.append(_SqlVolume(token))          # works with the `sql` scope alone
    try:
        out.append(_Volume("app service principal", WorkspaceClient()))
    except Exception:  # noqa: BLE001
        pass
    return out


def _try(token, fn, what: str, path: str | None = None):
    errors = []
    for b in backends(token, path):
        try:
            return fn(b)
        except Exception as e:  # noqa: BLE001
            msg = " ".join(str(e).split())
            errors.append(f"{b.who}: {msg[:400]}")
    hint = ""
    if any("scope" in e.lower() for e in errors):
        hint = (" — Fix: add the `files.files` scope under the app's User authorization (then reopen the app "
                "and accept), or make sure you can use the SQL warehouse; the app's service principal also "
                "needs READ VOLUME / WRITE VOLUME on the volume to act as the last fallback.")
    raise RuntimeError(f"Could not {what} — " + (" | ".join(errors) or "no Databricks client available") + hint)


def write_text(path: str, text: str, token: str | None) -> str:
    """Write one file (any /Volumes path or local path); returns who wrote it."""
    def go(b):
        b.write(path, text.encode("utf-8"))
        return b.who
    return _try(token, go, f"write {path}", path)


def read_text(path: str, token: str | None) -> str:
    return _try(token, lambda b: b.read(path).decode("utf-8"), f"read {path}", path)


def read_or_none(path: str, token: str | None) -> str | None:
    for b in backends(token, path):
        try:
            return b.read(path).decode("utf-8")
        except Exception:  # noqa: BLE001
            continue
    return None


# --------------------------------------------------------------------------- #
# Versions
# --------------------------------------------------------------------------- #
@dataclass
class Version:
    model: str
    version: str
    path: str
    kind: str = OSSIE
    saved_at: str = ""
    saved_by: str = ""
    note: str = ""
    sha256: str = ""
    spec_version: str = ""
    errors: int | None = None
    warnings: int | None = None
    legacy: bool = False
    restored_from: str = ""
    written_as: str = ""

    def label(self) -> str:
        bits = [pretty_stamp(self.version), "Ossie" if self.kind == OSSIE else "studio ontology"]
        if self.legacy:
            bits.append("legacy")
        if self.saved_by:
            bits.append(self.saved_by)
        if self.note:
            bits.append(f"“{self.note[:60]}”")
        return " · ".join(bits)

    def as_row(self) -> dict:
        return {"version": pretty_stamp(self.version), "kind": self.kind + (" (legacy)" if self.legacy else ""),
                "saved by": self.saved_by, "note": self.note, "spec": self.spec_version,
                "errors": self.errors, "warnings": self.warnings, "sha256": self.sha256[:12], "path": self.path}


def model_dir(model: str) -> str:
    return f"{root()}/{slug(model)}"


def save(text: str, model: str, token: str | None, kind: str = OSSIE, note: str = "", author: str = "",
         report=None, restored_from: str = "") -> Version:
    """Save a new version, update latest.ossie.yaml (Ossie only) and append to history.jsonl.
    Saving never changes what agents read: that takes `publish`."""
    m = slug(model)
    folder = model_dir(m)
    st_ = stamp()
    path = f"{folder}/versions/{st_}.{kind}.yaml"
    data = text.encode("utf-8")
    v = Version(model=m, version=st_, path=path, kind=kind,
                saved_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), saved_by=author or "",
                note=note.strip(), sha256=hashlib.sha256(data).hexdigest(), restored_from=restored_from)
    if report is not None:
        v.spec_version = str(report.version or "")
        v.errors, v.warnings = len(report.errors), len(report.warnings)
    entry = {k: val for k, val in v.__dict__.items() if k not in ("legacy", "written_as") and val not in ("", None)}
    entry["bytes"] = len(data)

    def go(b):
        b.write(path, data)
        if kind == OSSIE:
            b.write(f"{folder}/latest.ossie.yaml", data)
        try:
            prev = b.read(f"{folder}/history.jsonl").decode("utf-8")
        except Exception:  # noqa: BLE001
            prev = ""
        if prev and not prev.endswith("\n"):
            prev += "\n"
        b.write(f"{folder}/history.jsonl", (prev + json.dumps(entry) + "\n").encode("utf-8"))
        return b.who
    v.written_as = _try(token, go, "save the version")
    return v


def list_models(token: str | None) -> list[str]:
    def go(b):
        return sorted(os.path.basename(p) for p, is_dir in b.listdir(root()) if is_dir)
    try:
        return _try(token, go, "list models")
    except RuntimeError:
        return []


def history(model: str, token: str | None) -> list[Version]:
    """All versions of a model, newest first (history.jsonl + files it does not list)."""
    folder = model_dir(model)

    def go(b):
        out: dict[str, Version] = {}
        try:
            lines = b.read(f"{folder}/history.jsonl").decode("utf-8").splitlines()
        except Exception:  # noqa: BLE001
            lines = []
        for ln in lines:
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            known = {k: d[k] for k in Version.__dataclass_fields__ if k in d}
            known.setdefault("model", slug(model))
            if "path" in known and "version" in known:
                out[known["path"]] = Version(**known)
        for p, is_dir in b.listdir(f"{folder}/versions"):
            mt = re.match(r".*/(\d{8}T\d+Z)\.(ossie|ontology)\.yaml$", p)
            if not is_dir and mt and p not in out:
                out[p] = Version(model=slug(model), version=mt[1], path=p, kind=mt[2])
        for p, is_dir in b.listdir(folder):          # legacy layout: <model>/<stamp>.yaml
            mt = re.match(r".*/(\d{8}T\d{6}Z)\.yaml$", p)
            if not is_dir and mt and p not in out:
                out[p] = Version(model=slug(model), version=mt[1], path=p, kind=ONTOLOGY, legacy=True)
        return sorted(out.values(), key=lambda v: v.version, reverse=True)
    try:
        return _try(token, go, "read the history")
    except RuntimeError:
        return []


def all_versions(token: str | None) -> list[Version]:
    out = []
    for m in list_models(token):
        out += history(m, token)
    return sorted(out, key=lambda v: v.version, reverse=True)


def load(path: str, token: str | None) -> str:
    return read_text(path, token)


def diff(old_text: str, new_text: str, old_name: str = "older", new_name: str = "newer") -> str:
    return "".join(difflib.unified_diff(old_text.splitlines(keepends=True), new_text.splitlines(keepends=True),
                                        fromfile=old_name, tofile=new_name, n=3))


def restore(v: Version, token: str | None, author: str = "") -> Version:
    """Copy an old version forward as the newest one (nothing is overwritten)."""
    text = load(v.path, token)
    return save(text, v.model, token, kind=v.kind, author=author,
                note=f"Restored version {pretty_stamp(v.version)}", restored_from=v.path)


# --------------------------------------------------------------------------- #
# Publishing: the one version agents read
# --------------------------------------------------------------------------- #
PUBLISHED, PUBLISHED_INFO = "published.ossie.yaml", "published.json"


def published_path(model: str) -> str:
    return f"{model_dir(model)}/{PUBLISHED}"


def publish(v: Version, token: str | None, author: str = "") -> dict:
    """Make a saved Ossie version the one agents read (published.ossie.yaml + published.json).
    Refused for a studio ontology or a model with validation errors, so agents never get a broken model."""
    if v.kind != OSSIE:
        raise ValueError("Only an Apache Ossie version can be published; save the model as Ossie first.")
    text = load(v.path, token)
    from . import ossie
    rep = ossie.validate_text(text, PUBLISHED)
    if rep.errors:
        raise ValueError(f"Not published: the version has {len(rep.errors)} validation error(s). "
                         f"First: {rep.errors[0].message}")
    data = text.encode("utf-8")
    info = {"model": slug(v.model), "version": v.version, "path": v.path, "sha256": hashlib.sha256(data).hexdigest(),
            "published_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "published_by": author or "",
            "warnings": len(rep.warnings)}
    folder = model_dir(v.model)

    def go(b):
        b.write(f"{folder}/{PUBLISHED}", data)
        b.write(f"{folder}/{PUBLISHED_INFO}", json.dumps(info, indent=2).encode("utf-8"))
        return b.who
    info["written_as"] = _try(token, go, "publish the version")
    return info


def published_info(model: str, token: str | None) -> dict | None:
    """Which version agents read, or None when nothing has been published."""
    try:
        return json.loads(read_text(f"{model_dir(model)}/{PUBLISHED_INFO}", token))
    except Exception:  # noqa: BLE001
        return None


def kind_of_text(text: str) -> str:
    """'ossie' for an Apache Ossie model, 'ontology' for a studio ontology."""
    import yaml
    try:
        d = yaml.safe_load(text)
    except Exception:  # noqa: BLE001
        return OSSIE
    if isinstance(d, dict) and "classes" in d and "object_properties" in d:
        return ONTOLOGY
    return OSSIE


# --------------------------------------------------------------------------- #
# Agent inbox: what agents contribute over MCP (draft pages, feedback, audit)
# --------------------------------------------------------------------------- #
#   <ONTOLOGY_STORE>/<model>/agent_inbox/<UTC stamp>-<id>.json    one file per contribution
# One file per record keeps concurrent writers from overwriting each other (Volumes have no append).
def inbox_dir(model: str) -> str:
    return f"{model_dir(model)}/agent_inbox"


def inbox_write(model: str, record: dict, token: str | None = None) -> str:
    path = f"{inbox_dir(model)}/{stamp()}-{record.get('id') or 'x'}.json"
    return write_text(path, json.dumps(record, default=str), token)


def inbox_read(model: str, token: str | None, limit: int = 5000) -> list[dict]:
    """Every contribution in the model's inbox, oldest first (unreadable files are skipped)."""
    folder = inbox_dir(model)

    def go(b):
        out = []
        for p, is_dir in sorted(b.listdir(folder))[-limit:]:
            if is_dir or not p.endswith(".json"):
                continue
            try:
                out.append(json.loads(b.read(p).decode("utf-8")))
            except Exception:  # noqa: BLE001
                continue
        return out
    try:
        return _try(token, go, "read the agent inbox", folder)
    except RuntimeError:
        return []
