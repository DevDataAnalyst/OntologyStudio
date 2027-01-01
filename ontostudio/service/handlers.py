"""
What the worker does for each kind of job: scan, plan, apply.

Every job records who asked, which identity ran the SQL, and what came out, in the audit table.
"""
from __future__ import annotations

import socket
import threading
import time
import traceback
from dataclasses import dataclass, field
from typing import Callable

from sqlalchemy import desc, select, update

from modules import ossie
from ontostudio import compilers
from ontostudio.connectors import Cancelled, FileConnector, ScanContext, UnityCatalogConnector
from ontostudio.connectors.databricks_sql import DatabricksRunner, VolumeFiles, WarehouseRef
from ontostudio.core import ScanOptions, build_model, load_ossie_text, to_ossie, validate_ossie_text
from ontostudio.store import ModelStore

from . import jobs as jq
from .config import Settings
from .db import connections, deployments, now, plans, write_audit


def default_factory(conn: dict, purpose: str, token: str | None):
    """(runner, files) for a connection, as its scan or deploy identity (ADR-003)."""
    auth = conn["scan_auth"] if purpose == "scan" else conn["deploy_auth"]
    ref = WarehouseRef.from_config(conn["config"])
    runner = DatabricksRunner(ref, auth.get("mode", "service"), token=token, secret_ref=auth.get("secret_ref"))
    return runner, VolumeFiles(ref, runner._token)


@dataclass
class Services:
    settings: Settings
    engine: object
    store: ModelStore
    vault: jq.TokenVault = field(default_factory=jq.TokenVault)
    factory: Callable = default_factory

    def connection(self, cid: int) -> dict:
        with self.engine.connect() as c:
            row = c.execute(select(connections).where(connections.c.id == cid)).mappings().first()
        if not row:
            raise LookupError(f"No connection {cid}.")
        return dict(row)


def version_label(version: str) -> str:
    return version[:12] if len(version) == 40 else version


def target_key(compiled) -> str:
    t = compiled.target
    return f"{compiled.compiler}:{t['catalog']}.{t['schema']}.{t['volume']}/{t['model']}"


def previous_deployments(svc: Services, key: str) -> dict:
    with svc.engine.connect() as c:
        rows = c.execute(select(deployments.c.fingerprints).where(deployments.c.target_key == key)
                         .order_by(desc(deployments.c.id))).all()
    if not rows:
        return {}
    views: list[str] = []
    for (fp,) in rows:
        views += [v for v in (fp or {}) if v not in views]
    return {"fingerprints": rows[0][0] or {}, "metric_views": views}


def compile_version(svc: Services, model: str, version: str, branch: str | None, compiler_kind: str, target: dict):
    text = svc.store.load(model, version, branch)
    doc, _ = load_ossie_text(text, f"{model}.ossie.yaml")
    onto = ossie.to_ontology(doc, f"{model}.ossie.yaml")
    comp = compilers.get(compiler_kind)
    return comp, comp.compile(doc, onto, {**target, "model": target.get("model") or model}, version_label(version))


# ---------------------------------------------------------------------------------------------- #
def scan(svc: Services, job: dict, ctx: ScanContext, token: str | None) -> dict:
    p = job["payload"]
    opts = ScanOptions(**{k: v for k, v in (p.get("options") or {}).items() if k in ScanOptions.__dataclass_fields__})
    opts.max_tables = min(opts.max_tables or svc.settings.max_tables, svc.settings.max_tables)
    identity = "file"
    if p.get("source") == "file":
        result = FileConnector().scan(p.get("file") or {}, opts, ctx)
    else:
        conn = svc.connection(int(p["connection_id"]))
        run, _ = svc.factory(conn, "scan", token)
        identity = getattr(run, "identity", "service")
        result = UnityCatalogConnector(run).scan(p.get("request") or {}, opts, ctx)
    onto = build_model(result.schema, opts, run_sql=result.run_sql, table_ref=result.table_ref, quote=result.quote,
                       lineage=result.lineage, joins=result.joins, progress=ctx.tick)
    _, text, notes = to_ossie(onto)
    # hand the editor the model as it will read back from the store, so its first save is not a churn diff
    onto = ossie.to_ontology(ossie.validate_text(text).document, f"{onto['ontology'].get('name', 'model')}.ossie.yaml")
    _, text, _ = to_ossie(onto)
    with svc.engine.begin() as c:
        write_audit(c, job["created_by"], "scan", onto["ontology"].get("name", ""),
                    {"tables": len(result.schema.tables), "source": p.get("source", "connection")}, identity)
    return {"onto": onto, "ossie_text": text, "report": validate_ossie_text(text),
            "warnings": list(result.schema.warnings) + list(onto.get("warnings") or []),
            "notes": result.notes + notes, "identity": identity}


def plan(svc: Services, job: dict, ctx: ScanContext, token: str | None) -> dict:
    p = job["payload"]
    ctx.tick(0.1, "Compiling the model")
    comp, compiled = compile_version(svc, p["model"], p["version"], p.get("branch"), p["compiler"], p.get("target") or {})
    if not compiled.deployable:
        return {"plan_id": None, "compiled": compiled.to_dict(), "blocked": True}
    conn = svc.connection(int(p["connection_id"]))
    run, files = svc.factory(conn, "deploy", token)
    ctx.tick(0.4, "Reading the target's current state")
    live = comp.read_live(run, compiled, files)
    the_plan = comp.plan(compiled, live, previous_deployments(svc, target_key(compiled)))
    with svc.engine.begin() as c:
        r = c.execute(plans.insert().values(
            model=p["model"], version=p["version"], branch=p.get("branch"), connection_id=int(p["connection_id"]),
            compiler=p["compiler"], target=compiled.target, plan=the_plan.to_dict(), fingerprint=the_plan.fingerprint,
            status="planned", created_by=job["created_by"], created_at=now()))
        pid = int(r.inserted_primary_key[0])
        write_audit(c, job["created_by"], "plan", f"plan {pid}",
                    {"model": p["model"], "version": p["version"], "counts": the_plan.counts(),
                     "target": target_key(compiled)}, getattr(run, "identity", ""))
    return {"plan_id": pid, "plan": the_plan.to_dict(), "compiled": {"preflight": [], "notes": compiled.notes}}


def apply(svc: Services, job: dict, ctx: ScanContext, token: str | None) -> dict:
    pid = int(job["payload"]["plan_id"])
    with svc.engine.connect() as c:
        row = c.execute(select(plans).where(plans.c.id == pid)).mappings().first()
    if not row or row["status"] != "applying":
        raise RuntimeError(f"Plan {pid} is not approved for apply.")
    comp, compiled = compile_version(svc, row["model"], row["version"], row["branch"], row["compiler"],
                                     dict(row["target"]))
    conn = svc.connection(int(row["connection_id"]))
    run, files = svc.factory(conn, "deploy", token)
    comp.actor = job["created_by"]
    key = target_key(compiled)
    started = now()
    ctx.tick(0.2, "Checking the plan is still current")
    try:
        fresh, res = comp.apply(row["fingerprint"], compiled, run, files, previous_deployments(svc, key))
    except compilers.StalePlan as e:
        with svc.engine.begin() as c:
            c.execute(update(plans).where(plans.c.id == pid).values(status="stale"))
            write_audit(c, job["created_by"], "apply", f"plan {pid}", {"result": "stale"}, getattr(run, "identity", ""))
        raise RuntimeError(str(e)) from e
    with svc.engine.begin() as c:
        c.execute(deployments.insert().values(
            plan_id=pid, model=row["model"], version=row["version"], connection_id=row["connection_id"],
            target_key=key, compiler=row["compiler"], fingerprint=fresh.fingerprint, deployed_by=job["created_by"],
            identity=getattr(run, "identity", ""), started_at=started, finished_at=now(), ok=res.ok,
            steps=[s.__dict__ for s in res.steps], fingerprints=res.fingerprints))
        c.execute(update(plans).where(plans.c.id == pid).values(status="applied" if res.ok else "failed"))
        write_audit(c, job["created_by"], "apply", f"plan {pid}",
                    {"ok": res.ok, "failed": [s.target for s in res.steps if s.status != "ok"], "target": key},
                    getattr(run, "identity", ""))
    return {"plan_id": pid, "result": res.to_dict()}


HANDLERS = {"scan": scan, "plan": plan, "apply": apply}


# ---------------------------------------------------------------------------------------------- #
class Worker:
    def __init__(self, svc: Services, name: str | None = None, api_worker: bool = False):
        self.svc, self.api_worker = svc, api_worker
        self.name = name or f"{socket.gethostname()}:{'api' if api_worker else 'worker'}"

    def run_once(self) -> bool:
        job = jq.claim(self.svc.engine, self.name, api_worker=self.api_worker)
        if not job:
            return False
        token = self.svc.vault.pop(job["id"]) if job["runs_in_api"] else None
        if job["runs_in_api"] and not token:
            jq.finish(self.svc.engine, job["id"], jq.FAILED,
                      error="This job runs as you, and your sign-in for the warehouse is no longer held: start it again.")
            return True
        ctx = ScanContext()

        def report(f, m):
            if jq.progress(self.svc.engine, job["id"], f, m):
                ctx.cancel_event.set()
        ctx.progress = report
        try:
            ctx.check()
            result = HANDLERS[job["kind"]](self.svc, job, ctx, token)
            jq.finish(self.svc.engine, job["id"], jq.SUCCEEDED, result=result)
        except Cancelled:
            jq.finish(self.svc.engine, job["id"], jq.CANCELLED)
        except Exception as e:  # noqa: BLE001
            jq.finish(self.svc.engine, job["id"], jq.FAILED, error=f"{type(e).__name__}: {str(e)[:2000]}")
            traceback.print_exc()
        finally:
            token = None
        return True

    def run_forever(self, stop: threading.Event, poll: float = 1.0) -> None:
        while not stop.is_set():
            try:
                busy = self.run_once()
            except Exception:  # noqa: BLE001  (database down: wait and try again)
                traceback.print_exc()
                busy = False
            if not busy:
                stop.wait(poll)
            else:
                time.sleep(0)
