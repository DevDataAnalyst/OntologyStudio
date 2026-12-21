"""
File sources (FR-4): a SQLite database file, a SQL script in one of ten dialects, or an Ossie file.

Ossie files don't go through scan(): they are already a model, so the API loads them with
ontostudio.core.load_ossie_text. They are listed here so the web app can offer them.
"""
from __future__ import annotations

import base64
import os
import re
import sqlite3
import tempfile

import pandas as pd

from modules.extractors import from_sql_script, from_sqlite_file, is_sqlite_bytes

from .base import JOIN_OVERLAP, PROFILE, Connector, ScanContext, ScanResult

DIALECTS = ("auto", "mysql", "postgres", "tsql", "oracle", "snowflake", "databricks", "bigquery", "redshift",
            "duckdb", "teradata", "sqlite")


def _data(request: dict) -> bytes:
    if request.get("path"):
        with open(request["path"], "rb") as fh:
            return fh.read()
    if request.get("content_base64"):
        return base64.b64decode(request["content_base64"])
    if request.get("text") is not None:
        return str(request["text"]).encode("utf-8")
    raise ValueError("A file source needs path, content_base64 or text.")


def sqlite_runner(path: str):
    conn = sqlite3.connect(path, check_same_thread=False)

    def run(query: str, params=None) -> pd.DataFrame:
        return pd.read_sql_query(query, conn, params=params)

    return run


class FileConnector(Connector):
    kind = "file"
    label = "SQLite file or SQL script"
    capabilities = frozenset({PROFILE, JOIN_OVERLAP})

    def scan(self, request: dict, options, ctx: ScanContext) -> ScanResult:
        data = _data(request)
        name = re.sub(r"\.[^.]+$", "", os.path.basename(request.get("name") or request.get("path") or "model"))
        ctx.tick(0.1, f"Reading {name}")
        run_sql = table_ref = quote = None
        if is_sqlite_bytes(data):
            ds = from_sqlite_file(data, name, profile=options.profile, enum_max=options.enum_max)
            fd, path = tempfile.mkstemp(suffix=".db", prefix="ontostudio_")
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            sqlite_ok = True
        else:
            text = data.decode("utf-8-sig", errors="replace")
            ds = from_sql_script(text, name, dialect=request.get("dialect") or "auto",
                                 profile=options.profile, enum_max=options.enum_max)
            sqlite_ok = ds.dialect == "sqlite"
            path = None
            if sqlite_ok:
                fd, path = tempfile.mkstemp(suffix=".db", prefix="ontostudio_")
                os.close(fd)
                conn = sqlite3.connect(path)
                conn.executescript(text)
                conn.close()
        if sqlite_ok and path:
            run_sql = sqlite_runner(path)
            table_ref = lambda t: '"' + t.name.replace('"', '""') + '"'  # noqa: E731
            quote = lambda c: '"' + c.replace('"', '""') + '"'  # noqa: E731
        ds.tables = ds.tables[: options.max_tables]
        ctx.tick(0.6, f"Read {len(ds.tables)} tables")
        return ScanResult(schema=ds, run_sql=run_sql, table_ref=table_ref, quote=quote)
