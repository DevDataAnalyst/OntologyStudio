"""
SQL against a Databricks SQL warehouse, as the signed-in user or as a service identity (ADR-003).

Two ways to authenticate, behind one function:

  user     the caller's own Databricks OAuth access token, passed in per request and held in
           memory only. Unity Catalog grants, row filters and column masks apply to that user,
           as they do in the Streamlit app today.
  service  a service principal or token from the environment, read by the Databricks SDK's
           unified auth (DATABRICKS_CLIENT_ID / DATABRICKS_CLIENT_SECRET, or DATABRICKS_TOKEN),
           or from a secret reference (env:NAME or file:/run/secrets/name).

The Databricks packages are imported inside the functions, so the rest of the studio runs (and its
tests pass) without them installed.
"""
from __future__ import annotations

import os
import threading
from dataclasses import dataclass

import pandas as pd

USER, SERVICE = "user", "service"


class AuthError(RuntimeError):
    pass


def resolve_secret(ref: str | None) -> str | None:
    """env:NAME reads an environment variable; file:/path reads a mounted secret. Nothing else."""
    if not ref:
        return None
    kind, _, rest = ref.partition(":")
    if kind == "env":
        return os.environ.get(rest) or None
    if kind == "file":
        try:
            with open(rest, encoding="utf-8") as fh:
                return fh.read().strip() or None
        except OSError:
            return None
    raise AuthError(f"Unsupported secret reference {ref!r}: use env:NAME or file:/path.")


@dataclass(frozen=True)
class WarehouseRef:
    host: str
    http_path: str

    @classmethod
    def from_config(cls, cfg: dict) -> "WarehouseRef":
        host = (cfg.get("host") or os.environ.get("DATABRICKS_HOST") or "").strip()
        http_path = cfg.get("http_path") or (f"/sql/1.0/warehouses/{cfg['warehouse_id']}"
                                             if cfg.get("warehouse_id") else "")
        if not host or not http_path:
            raise AuthError("A Databricks connection needs host and warehouse_id (or http_path).")
        return cls(host=host.removeprefix("https://").rstrip("/"), http_path=http_path)


def _connect(ref: WarehouseRef, token: str | None):
    from databricks import sql  # noqa: PLC0415  (vendor SDK stays out of the core)
    if token:
        return sql.connect(server_hostname=ref.host, http_path=ref.http_path, access_token=token)
    from databricks.sdk.core import Config  # noqa: PLC0415
    cfg = Config(host=f"https://{ref.host}")
    return sql.connect(server_hostname=ref.host, http_path=ref.http_path,
                       credentials_provider=lambda: cfg.authenticate)


class DatabricksRunner:
    """Callable run(sql, params) -> DataFrame. Thread-safe: one connection per thread."""

    def __init__(self, ref: WarehouseRef, mode: str = SERVICE, token: str | None = None,
                 secret_ref: str | None = None, connect=_connect):
        if mode == USER and not token:
            raise AuthError("This connection runs SQL as the signed-in user, so the request needs the "
                            "user's Databricks access token (X-Databricks-Token header).")
        self.ref, self.mode = ref, mode
        self._token = token if mode == USER else resolve_secret(secret_ref)
        self._connect = connect
        self._local = threading.local()
        self.identity = "user" if mode == USER else ("secret" if self._token else "sdk-default")

    def _conn(self):
        c = getattr(self._local, "conn", None)
        if c is None:
            c = self._local.conn = self._connect(self.ref, self._token)
        return c

    def __call__(self, query: str, params: dict | None = None) -> pd.DataFrame:
        with self._conn().cursor() as cur:
            cur.execute(query, params or None)
            if not cur.description:
                return pd.DataFrame()
            cols = [c[0] for c in cur.description]
            return pd.DataFrame(cur.fetchall(), columns=cols)


class VolumeFiles:
    """Write and read files in a Unity Catalog volume through the Files API, as the same identity."""

    def __init__(self, ref: WarehouseRef, token: str | None, client=None):
        self.ref, self._token, self._client = ref, token, client

    def _ws(self):
        if self._client is None:
            from databricks.sdk import WorkspaceClient  # noqa: PLC0415
            kw = {"host": f"https://{self.ref.host}"}
            if self._token:
                kw.update(token=self._token, auth_type="pat")
            self._client = WorkspaceClient(**kw)
        return self._client

    def write(self, path: str, text: str) -> None:
        import io  # noqa: PLC0415
        self._ws().files.upload(path, io.BytesIO(text.encode("utf-8")), overwrite=True)

    def read(self, path: str) -> str | None:
        try:
            resp = self._ws().files.download(path)
        except Exception:  # noqa: BLE001  (missing file)
            return None
        return resp.contents.read().decode("utf-8")
