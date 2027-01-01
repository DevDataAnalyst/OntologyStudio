"""
The REST API (FR-30). The web app uses nothing else; the OpenAPI description is at /api/openapi.json.

Run: uvicorn ontostudio.service.api:create_app --factory   (or: ontostudio serve)
"""
from __future__ import annotations

import os
import threading
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import desc, select, update

from modules import lineage as lineage_mod
from modules import ontology_edit as oe
from modules import ossie
from ontostudio import __version__, compilers, connectors
from ontostudio.connectors import UnityCatalogConnector
from ontostudio.core import ModelError, load_ossie_text, refresh_index, to_ossie, validate_ossie_text
from ontostudio.store import Conflict, StoreError, from_env as store_from_env

from . import jobs as jq
from .auth import ROLES, Authenticator, AuthError, Principal
from .config import Settings
from .db import audit, connections, deployments, make_engine, now, plans, role_grants, write_audit
from .handlers import Services, Worker, compile_version

TOKEN_HEADER = "X-Databricks-Token"


# ---------------------------------------------------------------------------------------------- #
# request bodies
# ---------------------------------------------------------------------------------------------- #
class AuthSpec(BaseModel):
    mode: str = Field("service", pattern="^(user|service)$")
    secret_ref: str | None = Field(None, pattern=r"^(env|file):.+$")


class ConnectionIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    kind: str = "unity_catalog"
    host: str
    warehouse_id: str | None = None
    http_path: str | None = None
    scan_auth: AuthSpec = AuthSpec(mode="user")
    deploy_auth: AuthSpec = AuthSpec(mode="user")


class FileSource(BaseModel):
    name: str
    content_base64: str
    dialect: str = "auto"


class ScanIn(BaseModel):
    connection_id: int | None = None
    file: FileSource | None = None
    tables: list[str] = []
    schemas: list[str] = []
    options: dict[str, Any] = {}


class SaveIn(BaseModel):
    onto: dict | None = None
    text: str | None = None
    message: str = Field(..., min_length=1, max_length=2000)
    branch: str | None = None
    parent: str | None = None
    allow_errors_on_draft: bool = True


class EditIn(BaseModel):
    onto: dict
    op: str
    args: dict[str, Any] = {}


class OntoIn(BaseModel):
    onto: dict


class TextIn(BaseModel):
    text: str
    file_name: str = "model.ossie.yaml"


class CompileIn(BaseModel):
    version: str
    branch: str | None = None
    compiler: str = "databricks_metric_views"
    target: dict[str, Any] = {}


class PlanIn(CompileIn):
    model: str
    connection_id: int


class GrantIn(BaseModel):
    subject: str = Field(..., min_length=1, max_length=200)
    role: str


EDIT_OPS = {
    "add_relationship": lambda o, a: oe.add_relationship(o, a["domain"], a["range"], a.get("from_cols"), a.get("to_cols")),
    "delete_relationship": lambda o, a: oe.delete_relationship(o, a["pid"]),
    "repoint": lambda o, a: oe.repoint(o, a["pid"], a["end"], a["new_class"]),
    "accept_suggestion": lambda o, a: oe.accept_suggestion(o, a["sid"]),
    "reject_suggestion": lambda o, a: oe.reject_suggestion(o, a["sid"]),
    "rename_class": lambda o, a: oe.rename_class(o, a["old"], a["new"]),
    "update_class": lambda o, a: oe.update_class(o, a["cid"], role=a.get("role"), description=a.get("description"),
                                                 synonyms=a.get("synonyms")),
    "update_property": lambda o, a: oe.update_property(o, a["cid"], a["pid"], **{k: a[k] for k in a if k not in ("cid", "pid")}),
    "upsert_metric": lambda o, a: oe.upsert_metric(o, a["name"], a["base_class"], a["sql"], a.get("description", ""),
                                                   a.get("synonyms")),
    "delete_metric": lambda o, a: oe.delete_metric(o, a["name"]),
    "set_layout": lambda o, a: o.__setitem__("layout", {k: {"x": float(v["x"]), "y": float(v["y"])}
                                                        for k, v in (a.get("positions") or {}).items()}),
}


# ---------------------------------------------------------------------------------------------- #
def create_app(settings: Settings | None = None, services: Services | None = None, authenticator=None) -> FastAPI:
    settings = settings or Settings.from_env()
    if services is None:
        engine = make_engine(settings.database_url)
        services = Services(settings=settings, engine=engine, store=store_from_env())
    svc = services
    auth = authenticator or Authenticator(settings, svc.engine)
    stop = threading.Event()

    @asynccontextmanager
    async def lifespan(app):
        jq.fail_orphans(svc.engine, svc.vault)
        threads = []
        if settings.inprocess_worker:
            w = Worker(svc, api_worker=True)
            t = threading.Thread(target=w.run_forever, args=(stop,), daemon=True, name="ontostudio-api-worker")
            t.start()
            threads.append(t)
        yield
        stop.set()

    app = FastAPI(title="Ontology Studio", version=__version__, lifespan=lifespan,
                  openapi_url="/api/openapi.json", docs_url="/api/docs", redoc_url=None)
    app.state.services = svc
    if settings.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"],
                           allow_headers=["*"])

    @app.exception_handler(AuthError)
    async def _auth_error(_req, e: AuthError):
        return JSONResponse({"detail": str(e)}, status_code=e.status)

    def user(authorization: str | None = Header(None)) -> Principal:
        return auth.authenticate(authorization)

    def need(action: str):
        def dep(p: Principal = Depends(user)) -> Principal:
            if not p.can(action):
                raise HTTPException(403, f"Your role can't {action}. Ask an admin for access.")
            return p
        return dep

    def submit(kind: str, payload: dict, p: Principal, token: str | None, conn: dict | None, purpose: str) -> dict:
        auth_mode = (conn or {}).get("scan_auth" if purpose == "scan" else "deploy_auth", {}).get("mode")
        as_user = auth_mode == "user"
        if as_user and not token:
            raise HTTPException(400, f"This connection runs SQL as you: send your Databricks token in {TOKEN_HEADER}.")
        jid = jq.enqueue(svc.engine, kind, payload, p.label, runs_in_api=as_user)
        if as_user:
            svc.vault.put(jid, token)
        return {"job_id": jid, "runs_as": "user" if as_user else "service"}

    # -- health, metrics, auth ---------------------------------------------------------------- #
    @app.get("/api/health")
    def health():
        with svc.engine.connect() as c:
            c.execute(select(1))
        return {"status": "ok", "version": __version__, "ossie": ossie.CURRENT_VERSION}

    @app.get("/api/metrics", response_class=PlainTextResponse)
    def metrics():
        lines = ["# TYPE ontostudio_jobs gauge"]
        lines += [f'ontostudio_jobs{{kind="{r["kind"]}",status="{r["status"]}"}} {r["n"]}' for r in jq.counts(svc.engine)]
        return "\n".join(lines) + "\n"

    @app.get("/api/auth/config")
    def auth_config():
        return auth.config()

    @app.get("/api/me")
    def me(p: Principal = Depends(user)):
        return p.to_dict()

    @app.get("/api/catalog")
    def catalog(p: Principal = Depends(need("view"))):
        return {"connectors": connectors.describe_all(),
                "compilers": [{"kind": k, "label": c.label} for k, c in compilers.registry().items()],
                "store": svc.store.describe(), "roles": list(ROLES), "ossie_version": ossie.CURRENT_VERSION,
                "four_eyes": settings.four_eyes, "max_tables": settings.max_tables}

    # -- connections (references to secrets only) -------------------------------------------- #
    @app.get("/api/connections")
    def list_connections(p: Principal = Depends(need("view"))):
        with svc.engine.connect() as c:
            rows = c.execute(select(connections).order_by(connections.c.name)).mappings().all()
        return [{**dict(r), "created_at": str(r["created_at"])} for r in rows]

    @app.post("/api/connections", status_code=201)
    def add_connection(body: ConnectionIn, p: Principal = Depends(need("admin"))):
        if body.kind != "unity_catalog":
            raise HTTPException(400, "Phase 1 connects to Databricks Unity Catalog only.")
        cfg = {"host": body.host.removeprefix("https://").rstrip("/"), "warehouse_id": body.warehouse_id,
               "http_path": body.http_path}
        if not (body.warehouse_id or body.http_path):
            raise HTTPException(400, "Give warehouse_id or http_path.")
        for a in (body.scan_auth, body.deploy_auth):
            if a.mode == "service" and not a.secret_ref:
                a.secret_ref = None        # the SDK's default auth (service principal from the environment)
        with svc.engine.begin() as c:
            if c.execute(select(connections.c.id).where(connections.c.name == body.name)).first():
                raise HTTPException(409, "A connection with that name exists.")
            r = c.execute(connections.insert().values(
                name=body.name, kind=body.kind, config=cfg, scan_auth=body.scan_auth.model_dump(),
                deploy_auth=body.deploy_auth.model_dump(), created_by=p.label, created_at=now()))
            write_audit(c, p.label, "connection", body.name, {"scan": body.scan_auth.mode, "deploy": body.deploy_auth.mode})
        return {"id": int(r.inserted_primary_key[0])}

    def browse(cid: int, token: str | None):
        conn = svc.connection(cid)
        if conn["scan_auth"].get("mode") == "user" and not token:
            raise HTTPException(400, f"This connection runs SQL as you: send your Databricks token in {TOKEN_HEADER}.")
        run, _ = svc.factory(conn, "scan", token)
        return UnityCatalogConnector(run)

    @app.get("/api/connections/{cid}/catalogs")
    def catalogs(cid: int, p: Principal = Depends(need("edit")), x_databricks_token: str | None = Header(None)):
        return browse(cid, x_databricks_token).list_catalogs()

    @app.get("/api/connections/{cid}/catalogs/{cat}/schemas")
    def schemas(cid: int, cat: str, p: Principal = Depends(need("edit")), x_databricks_token: str | None = Header(None)):
        return browse(cid, x_databricks_token).list_schemas(cat)

    @app.get("/api/connections/{cid}/catalogs/{cat}/schemas/{sch}/tables")
    def tables(cid: int, cat: str, sch: str, p: Principal = Depends(need("edit")),
               x_databricks_token: str | None = Header(None)):
        return browse(cid, x_databricks_token).list_tables(cat, sch)

    # -- jobs ---------------------------------------------------------------------------------- #
    @app.post("/api/scans", status_code=202)
    def start_scan(body: ScanIn, p: Principal = Depends(need("edit")), x_databricks_token: str | None = Header(None)):
        if body.file:
            payload = {"source": "file", "file": body.file.model_dump(), "options": body.options}
            return submit("scan", payload, p, None, None, "scan")
        if body.connection_id is None:
            raise HTTPException(400, "Give a connection_id or a file.")
        conn = svc.connection(body.connection_id)
        payload = {"source": "connection", "connection_id": body.connection_id, "options": body.options,
                   "request": {"tables": body.tables, "schemas": body.schemas}}
        return submit("scan", payload, p, x_databricks_token, conn, "scan")

    @app.get("/api/jobs/{jid}")
    def job(jid: int, p: Principal = Depends(need("view"))):
        j = jq.get(svc.engine, jid)
        if not j:
            raise HTTPException(404, "No such job.")
        return {k: (str(v) if k.endswith("_at") and v else v) for k, v in j.items() if k != "payload"}

    @app.post("/api/jobs/{jid}/cancel")
    def cancel(jid: int, p: Principal = Depends(need("edit"))):
        j = jq.cancel(svc.engine, jid)
        if not j:
            raise HTTPException(404, "No such job.")
        return {"id": jid, "status": j["status"], "message": j["message"]}

    # -- models -------------------------------------------------------------------------------- #
    def load_model(model: str, version: str | None, branch: str | None) -> tuple[str, str]:
        try:
            hist = svc.store.history(model, branch, limit=1)
            text = svc.store.load(model, version, branch)
        except StoreError as e:
            raise HTTPException(404, str(e)) from e
        return text, version or (hist[0].id if hist else "")

    @app.get("/api/models")
    def models(branch: str | None = None, p: Principal = Depends(need("view"))):
        out = []
        for m in svc.store.list_models(branch):
            h = svc.store.history(m, branch, limit=1)
            out.append({"name": m, "latest": h[0].to_dict() if h else None})
        return out

    @app.get("/api/models/{model}")
    def get_model(model: str, version: str | None = None, branch: str | None = None,
                  p: Principal = Depends(need("view"))):
        text, ver = load_model(model, version, branch)
        doc, report = load_ossie_text(text, f"{model}.ossie.yaml", allow_errors=True)
        onto = ossie.to_ontology(doc, f"{model}.ossie.yaml")
        return {"model": model, "version": ver, "branch": branch or svc.store.default_branch, "text": text,
                "onto": onto, "report": report}

    @app.get("/api/models/{model}/history")
    def history(model: str, branch: str | None = None, p: Principal = Depends(need("view"))):
        return [v.to_dict() for v in svc.store.history(model, branch)]

    @app.get("/api/models/{model}/diff", response_class=PlainTextResponse)
    def diff(model: str, old: str, new: str, p: Principal = Depends(need("view"))):
        try:
            return svc.store.diff(model, old, new)
        except StoreError as e:
            raise HTTPException(400, str(e)) from e

    @app.post("/api/models/{model}")
    def save(model: str, body: SaveIn, p: Principal = Depends(need("edit"))):
        if body.onto is not None:
            refresh_index(body.onto)
            _, text, _ = to_ossie(body.onto)
        elif body.text is not None:
            text = body.text
        else:
            raise HTTPException(400, "Send onto or text.")
        report = validate_ossie_text(text, f"{model}.ossie.yaml")
        branch = body.branch or svc.store.default_branch
        is_draft = branch != svc.store.default_branch
        if not report["ok"] and not (is_draft and body.allow_errors_on_draft):
            raise HTTPException(422, {"message": "Fix the validation errors before saving to the main branch "
                                                 "(or save to a draft branch).", "report": report})
        try:
            v = svc.store.save(model, text, author=p.name or p.label, email=p.email or f"{p.subject}@ontostudio",
                               message=body.message, branch=branch, parent=body.parent)
        except Conflict as e:
            raise HTTPException(409, str(e)) from e
        with svc.engine.begin() as c:
            write_audit(c, p.label, "save", f"{v.model}@{v.id[:12]}", {"branch": branch, "ok": report["ok"]})
        return {"version": v.to_dict(), "report": report}

    @app.post("/api/validate")
    def validate(body: TextIn, p: Principal = Depends(need("view"))):
        return validate_ossie_text(body.text, body.file_name)

    @app.post("/api/preview")
    def preview(body: OntoIn, p: Principal = Depends(need("view"))):
        """The Ossie YAML and validation report for unsaved edits."""
        refresh_index(body.onto)
        _, text, notes = to_ossie(body.onto)
        return {"text": text, "report": validate_ossie_text(text), "notes": notes}

    @app.post("/api/import/ossie")
    def import_ossie(body: TextIn, p: Principal = Depends(need("edit"))):
        try:
            doc, report = load_ossie_text(body.text, body.file_name, allow_errors=True)
        except ModelError as e:
            raise HTTPException(422, {"message": str(e), "report": e.report}) from e
        return {"onto": ossie.to_ontology(doc, body.file_name), "report": report}

    @app.post("/api/edit")
    def edit(body: EditIn, p: Principal = Depends(need("edit"))):
        if body.op not in EDIT_OPS:
            raise HTTPException(400, f"Unknown edit {body.op!r}; known: {', '.join(sorted(EDIT_OPS))}")
        onto = body.onto
        try:
            out = EDIT_OPS[body.op](onto, body.args)
        except (KeyError, ValueError) as e:
            raise HTTPException(400, f"Can't {body.op}: {e}") from e
        refresh_index(onto)
        return {"onto": onto, "result": out if isinstance(out, (str, type(None))) else None}

    @app.get("/api/models/{model}/lineage")
    def model_lineage(model: str, root: str | None = None, version: str | None = None, branch: str | None = None,
                      direction: str = "Both", depth: int = 1, p: Principal = Depends(need("view"))):
        text, ver = load_model(model, version, branch)
        doc, _ = load_ossie_text(text, allow_errors=True)
        onto = ossie.to_ontology(doc, f"{model}.ossie.yaml")
        classes = onto.get("classes") or {}
        model_view = [{"class": cid, "source": c.get("source_fqn") or c.get("source_table"),
                       "provenance": c.get("provenance"),
                       "fields": [{"field": pid, "column": pr.get("source_column"), "provenance": pr.get("provenance")}
                                  for pid, pr in (c.get("data_properties") or {}).items()]}
                      for cid, c in classes.items()]
        metrics = [{"name": m.get("name"), "base_class": m.get("base_class"), "sql": m.get("sql"),
                    "provenance": m.get("provenance")} for m in (onto.get("metrics") or []) if isinstance(m, dict)]
        graph = None
        if root:
            graph = lineage_mod.from_model(onto, root, direction=direction, depth=max(1, min(depth, 5)))
        return {"model": model, "version": ver, "classes": model_view, "metrics": metrics,
                "platform": onto.get("lineage") or {"tables": [], "columns": []}, "graph": graph}

    # -- compile, plan, approve, apply ------------------------------------------------------- #
    @app.post("/api/models/{model}/compile")
    def compile_model(model: str, body: CompileIn, p: Principal = Depends(need("view"))):
        try:
            _, compiled = compile_version(svc, model, body.version, body.branch, body.compiler, body.target)
        except (StoreError, ModelError, KeyError) as e:
            raise HTTPException(400, str(e)) from e
        return compiled.to_dict()

    @app.post("/api/plans", status_code=202)
    def start_plan(body: PlanIn, p: Principal = Depends(need("plan")), x_databricks_token: str | None = Header(None)):
        conn = svc.connection(body.connection_id)
        return submit("plan", body.model_dump(), p, x_databricks_token, conn, "deploy")

    def plan_row(pid: int) -> dict:
        with svc.engine.connect() as c:
            row = c.execute(select(plans).where(plans.c.id == pid)).mappings().first()
        if not row:
            raise HTTPException(404, "No such plan.")
        return dict(row)

    @app.get("/api/plans")
    def list_plans(model: str | None = None, p: Principal = Depends(need("view"))):
        q = select(plans.c.id, plans.c.model, plans.c.version, plans.c.status, plans.c.created_by, plans.c.created_at,
                   plans.c.decided_by, plans.c.target, plans.c.fingerprint).order_by(desc(plans.c.id)).limit(200)
        if model:
            q = q.where(plans.c.model == model)
        with svc.engine.connect() as c:
            return [{**dict(r), "created_at": str(r.created_at)} for r in c.execute(q).mappings().all()]

    @app.get("/api/plans/{pid}")
    def get_plan(pid: int, p: Principal = Depends(need("view"))):
        row = plan_row(pid)
        return {**row, "created_at": str(row["created_at"]), "decided_at": str(row["decided_at"] or "")}

    def decide(pid: int, p: Principal, status: str):
        row = plan_row(pid)
        if row["status"] != "planned":
            raise HTTPException(409, f"This plan is {row['status']}; only a new plan can be decided.")
        if status == "approved" and settings.four_eyes and row["created_by"] == p.label:
            raise HTTPException(403, "Someone other than the plan's author has to approve it (four-eyes rule).")
        with svc.engine.begin() as c:
            c.execute(update(plans).where(plans.c.id == pid).values(status=status, decided_by=p.label, decided_at=now()))
            write_audit(c, p.label, "approve" if status == "approved" else "reject", f"plan {pid}",
                        {"fingerprint": row["fingerprint"]})
        return {"id": pid, "status": status}

    @app.post("/api/plans/{pid}/approve")
    def approve(pid: int, p: Principal = Depends(need("deploy"))):
        return decide(pid, p, "approved")

    @app.post("/api/plans/{pid}/reject")
    def reject(pid: int, p: Principal = Depends(need("deploy"))):
        return decide(pid, p, "rejected")

    @app.post("/api/plans/{pid}/apply", status_code=202)
    def apply_plan(pid: int, p: Principal = Depends(need("deploy")), x_databricks_token: str | None = Header(None)):
        row = plan_row(pid)
        if row["status"] != "approved":
            raise HTTPException(409, f"Only an approved plan can be applied; this one is {row['status']}.")
        conn = svc.connection(int(row["connection_id"]))
        out = submit("apply", {"plan_id": pid}, p, x_databricks_token, conn, "deploy")
        with svc.engine.begin() as c:
            c.execute(update(plans).where(plans.c.id == pid).values(status="applying", apply_job=out["job_id"]))
        return out

    @app.get("/api/deployments")
    def list_deployments(model: str | None = None, p: Principal = Depends(need("view"))):
        q = select(deployments).order_by(desc(deployments.c.id)).limit(200)
        if model:
            q = q.where(deployments.c.model == model)
        with svc.engine.connect() as c:
            rows = c.execute(q).mappings().all()
        return [{k: (str(v) if k.endswith("_at") and v else v) for k, v in r.items()} for r in rows]

    # -- admin --------------------------------------------------------------------------------- #
    @app.get("/api/audit")
    def audit_log(limit: int = 200, p: Principal = Depends(need("admin"))):
        with svc.engine.connect() as c:
            rows = c.execute(select(audit).order_by(desc(audit.c.id)).limit(min(limit, 1000))).mappings().all()
        return [{**dict(r), "at": str(r["at"])} for r in rows]

    @app.get("/api/roles")
    def roles(p: Principal = Depends(need("admin"))):
        with svc.engine.connect() as c:
            rows = c.execute(select(role_grants)).mappings().all()
        return [{**dict(r), "granted_at": str(r["granted_at"])} for r in rows]

    @app.post("/api/roles", status_code=201)
    def grant(body: GrantIn, p: Principal = Depends(need("admin"))):
        if body.role not in ROLES:
            raise HTTPException(400, f"Role must be one of {', '.join(ROLES)}.")
        with svc.engine.begin() as c:
            c.execute(role_grants.insert().values(subject=body.subject.lower(), role=body.role, granted_by=p.label,
                                                  granted_at=now()))
            write_audit(c, p.label, "role", body.subject.lower(), {"role": body.role})
        return {"subject": body.subject.lower(), "role": body.role}

    # -- the web app ----------------------------------------------------------------------- #
    dist = settings.web_dist or os.path.join(os.path.dirname(__file__), "..", "..", "web", "dist")
    dist = os.path.abspath(dist)
    if os.path.isdir(dist):
        app.mount("/assets", StaticFiles(directory=os.path.join(dist, "assets")), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str, request: Request):
            if path.startswith("api/"):
                raise HTTPException(404)
            f = os.path.join(dist, path)
            if path and os.path.isfile(f) and os.path.commonpath([dist, os.path.abspath(f)]) == dist:
                return FileResponse(f)
            return FileResponse(os.path.join(dist, "index.html"))

    return app
