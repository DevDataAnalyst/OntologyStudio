"""
A job queue in Postgres (ADR-005: no Redis, so a client install runs one fewer service).

Workers claim the oldest queued job with SELECT ... FOR UPDATE SKIP LOCKED, so several workers can
run side by side and each job runs once. SQLite (laptop, tests) has no SKIP LOCKED, so there the
claim is a conditional UPDATE on status, which is enough for one process.

Jobs that run as the signed-in user (ADR-003) carry that user's Databricks token, which is never
written to the database. They are marked runs_in_api and run in the api process's own worker,
where the token sits in memory until the job ends.
"""
from __future__ import annotations

import threading
from datetime import timedelta

from sqlalchemy import and_, func, select, update
from sqlalchemy.engine import Engine

from .db import jobs, now

QUEUED, RUNNING, SUCCEEDED, FAILED, CANCELLED = "queued", "running", "succeeded", "failed", "cancelled"
FINAL = (SUCCEEDED, FAILED, CANCELLED)


class TokenVault:
    """In-memory only: job id -> user token, for jobs that run as the signed-in user."""

    def __init__(self):
        self._d: dict[int, str] = {}
        self._lock = threading.Lock()

    def put(self, job_id: int, token: str) -> None:
        with self._lock:
            self._d[job_id] = token

    def pop(self, job_id: int) -> str | None:
        with self._lock:
            return self._d.pop(job_id, None)

    def has(self, job_id: int) -> bool:
        with self._lock:
            return job_id in self._d


def enqueue(eng: Engine, kind: str, payload: dict, user: str, runs_in_api: bool = False) -> int:
    with eng.begin() as c:
        r = c.execute(jobs.insert().values(kind=kind, status=QUEUED, payload=payload, created_by=user,
                                           created_at=now(), runs_in_api=runs_in_api, progress=0.0,
                                           message="Waiting for a worker", cancel_requested=False))
        return int(r.inserted_primary_key[0])


def claim(eng: Engine, worker: str, api_worker: bool = False) -> dict | None:
    cond = jobs.c.status == QUEUED
    if not api_worker:
        cond = and_(cond, jobs.c.runs_in_api.is_(False))
    with eng.begin() as c:
        q = select(jobs.c.id).where(cond).order_by(jobs.c.created_at, jobs.c.id).limit(1)
        if eng.dialect.name == "postgresql":
            q = q.with_for_update(skip_locked=True)
        row = c.execute(q).first()
        if not row:
            return None
        r = c.execute(update(jobs).where(and_(jobs.c.id == row.id, jobs.c.status == QUEUED))
                      .values(status=RUNNING, worker=worker, started_at=now(), message="Started"))
        if r.rowcount != 1:
            return None
        return dict(c.execute(select(jobs).where(jobs.c.id == row.id)).mappings().one())


def get(eng: Engine, job_id: int) -> dict | None:
    with eng.connect() as c:
        row = c.execute(select(jobs).where(jobs.c.id == job_id)).mappings().first()
        return dict(row) if row else None


def progress(eng: Engine, job_id: int, fraction: float, message: str) -> bool:
    """Record progress; returns True when someone asked to cancel."""
    with eng.begin() as c:
        c.execute(update(jobs).where(jobs.c.id == job_id).values(progress=float(fraction), message=message[:300]))
        return bool(c.execute(select(jobs.c.cancel_requested).where(jobs.c.id == job_id)).scalar())


def finish(eng: Engine, job_id: int, status: str, result: dict | None = None, error: str | None = None) -> None:
    with eng.begin() as c:
        c.execute(update(jobs).where(jobs.c.id == job_id).values(
            status=status, result=result, error=error, finished_at=now(),
            progress=1.0 if status == SUCCEEDED else jobs.c.progress,
            message={SUCCEEDED: "Done", FAILED: "Failed", CANCELLED: "Cancelled"}[status]))


def cancel(eng: Engine, job_id: int) -> dict | None:
    with eng.begin() as c:
        c.execute(update(jobs).where(and_(jobs.c.id == job_id, jobs.c.status == QUEUED))
                  .values(status=CANCELLED, finished_at=now(), message="Cancelled"))
        c.execute(update(jobs).where(and_(jobs.c.id == job_id, jobs.c.status == RUNNING))
                  .values(cancel_requested=True, message="Cancelling"))
    return get(eng, job_id)


def fail_orphans(eng: Engine, vault: TokenVault, older_than_minutes: int = 0) -> int:
    """At api start: user-token jobs whose token was lost with a restart can't run any more."""
    cutoff = now() - timedelta(minutes=older_than_minutes)
    with eng.begin() as c:
        rows = c.execute(select(jobs.c.id).where(and_(jobs.c.runs_in_api.is_(True),
                                                      jobs.c.status.in_((QUEUED, RUNNING)),
                                                      jobs.c.created_at <= cutoff))).all()
        n = 0
        for r in rows:
            if not vault.has(r.id):
                c.execute(update(jobs).where(jobs.c.id == r.id).values(
                    status=FAILED, finished_at=now(), message="Failed",
                    error="The studio restarted while this job waited, and it runs as you: start it again."))
                n += 1
        return n


def counts(eng: Engine) -> list[dict]:
    with eng.connect() as c:
        rows = c.execute(select(jobs.c.kind, jobs.c.status, func.count()).group_by(jobs.c.kind, jobs.c.status)).all()
    return [{"kind": k, "status": s, "n": int(n)} for k, s, n in rows]
