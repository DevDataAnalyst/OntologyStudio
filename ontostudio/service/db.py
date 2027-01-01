"""
Postgres (or SQLite on a laptop) for everything that isn't a model: connections (references to
secrets, never the secrets), role grants, jobs, plans, the deployment log and the audit trail.

Tables are created on api start (ADR-009: Alembic migrations arrive with the first schema change).
"""
from __future__ import annotations

import os
from datetime import datetime, timezone

from sqlalchemy import (JSON, Boolean, Column, DateTime, Float, ForeignKey, Integer, MetaData, String, Table,
                        Text, create_engine)
from sqlalchemy.engine import Engine

metadata = MetaData()


def now() -> datetime:
    return datetime.now(timezone.utc)


connections = Table(
    "connections", metadata,
    Column("id", Integer, primary_key=True),
    Column("name", String(120), unique=True, nullable=False),
    Column("kind", String(40), nullable=False),              # unity_catalog
    Column("config", JSON, nullable=False),                  # host, warehouse_id or http_path
    Column("scan_auth", JSON, nullable=False),               # {"mode": "user"|"service", "secret_ref": "env:X"}
    Column("deploy_auth", JSON, nullable=False),
    Column("created_by", String(200)),
    Column("created_at", DateTime(timezone=True), default=now),
)

role_grants = Table(
    "role_grants", metadata,
    Column("id", Integer, primary_key=True),
    Column("subject", String(200), nullable=False, index=True),   # e-mail or OIDC subject
    Column("role", String(20), nullable=False),
    Column("granted_by", String(200)),
    Column("granted_at", DateTime(timezone=True), default=now),
)

jobs = Table(
    "jobs", metadata,
    Column("id", Integer, primary_key=True),
    Column("kind", String(20), nullable=False),               # scan | plan | apply
    Column("status", String(20), nullable=False, index=True),  # queued running succeeded failed cancelled
    Column("payload", JSON, nullable=False),
    Column("result", JSON),
    Column("error", Text),
    Column("progress", Float, default=0.0),
    Column("message", String(300), default=""),
    Column("cancel_requested", Boolean, default=False),
    Column("runs_in_api", Boolean, default=False),           # holds a user token in memory (ADR-003)
    Column("worker", String(120)),
    Column("created_by", String(200)),
    Column("created_at", DateTime(timezone=True), default=now, index=True),
    Column("started_at", DateTime(timezone=True)),
    Column("finished_at", DateTime(timezone=True)),
)

plans = Table(
    "plans", metadata,
    Column("id", Integer, primary_key=True),
    Column("model", String(200), nullable=False, index=True),
    Column("version", String(80), nullable=False),
    Column("branch", String(200)),
    Column("connection_id", Integer, ForeignKey("connections.id")),
    Column("compiler", String(60), nullable=False),
    Column("target", JSON, nullable=False),
    Column("plan", JSON, nullable=False),
    Column("fingerprint", String(64), nullable=False),
    Column("status", String(20), nullable=False),            # planned approved rejected applying applied failed stale
    Column("created_by", String(200)),
    Column("created_at", DateTime(timezone=True), default=now),
    Column("decided_by", String(200)),
    Column("decided_at", DateTime(timezone=True)),
    Column("apply_job", Integer),
)

deployments = Table(
    "deployments", metadata,
    Column("id", Integer, primary_key=True),
    Column("plan_id", Integer, ForeignKey("plans.id")),
    Column("model", String(200), nullable=False, index=True),
    Column("version", String(80), nullable=False),
    Column("connection_id", Integer),
    Column("target_key", String(300), nullable=False, index=True),   # compiler:catalog.schema.volume/model
    Column("compiler", String(60)),
    Column("fingerprint", String(64)),
    Column("deployed_by", String(200)),
    Column("identity", String(40)),                           # user | secret | sdk-default
    Column("started_at", DateTime(timezone=True)),
    Column("finished_at", DateTime(timezone=True)),
    Column("ok", Boolean),
    Column("steps", JSON),
    Column("fingerprints", JSON),                             # what is live now, for the next plan
)

audit = Table(
    "audit", metadata,
    Column("id", Integer, primary_key=True),
    Column("at", DateTime(timezone=True), default=now, index=True),
    Column("actor", String(200)),
    Column("action", String(60), nullable=False),            # scan save plan approve reject apply connection role
    Column("object", String(300)),
    Column("identity", String(40)),
    Column("detail", JSON),
)


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite:///"):
        path = url.removeprefix("sqlite:///")
        if path and path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        eng = create_engine(url, connect_args={"check_same_thread": False})
    else:
        eng = create_engine(url, pool_pre_ping=True)
    metadata.create_all(eng)
    return eng


def write_audit(conn, actor: str, action: str, obj: str = "", detail: dict | None = None, identity: str = "") -> None:
    conn.execute(audit.insert().values(at=now(), actor=actor, action=action, object=obj, detail=detail or {},
                                       identity=identity))
