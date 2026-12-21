"""
ontostudio: the command line (FR-29). Same engine, connectors and compilers as the service.

  ontostudio scan samples/retail_star.db -o retail.ossie.yaml
  ontostudio scan --host HOST --warehouse-id ID --schema shop.sales -o sales.ossie.yaml
  ontostudio validate sales.ossie.yaml
  ontostudio compile sales.ossie.yaml --catalog shop --schema sales --out build/
  ontostudio plan sales.ossie.yaml --host HOST --warehouse-id ID --catalog shop --schema sales -o plan.json
  ontostudio apply plan.json sales.ossie.yaml --host HOST --warehouse-id ID --state deploy-state.json
  ontostudio import-volume ./store-copy --store git:./data/models
  ontostudio serve            ontostudio worker

Exit codes CI can gate on:
  validate  0 valid, 1 errors
  compile   0 deployable, 2 pre-flight problems
  plan      0 nothing to change, 2 changes to apply (with --detailed-exitcode), 1 error
  apply     0 every step ok, 1 a step failed or the plan is stale
SQL against Databricks runs as the identity in the environment (DATABRICKS_CLIENT_ID/SECRET or
DATABRICKS_TOKEN, through the SDK's unified auth), or as the token in --token-env.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys

from ontostudio.connectors import FileConnector, ScanContext


def _out(text: str, path: str | None) -> None:
    if path:
        pathlib.Path(path).write_text(text, encoding="utf-8")
        print(f"Wrote {path}", file=sys.stderr)
    else:
        sys.stdout.write(text)


def _runner(a, purpose: str = "deploy"):
    from ontostudio.connectors.databricks_sql import SERVICE, USER, DatabricksRunner, VolumeFiles, WarehouseRef
    ref = WarehouseRef.from_config({"host": a.host, "warehouse_id": a.warehouse_id, "http_path": a.http_path})
    token = os.environ.get(a.token_env) if a.token_env else None
    run = DatabricksRunner(ref, USER if token else SERVICE, token=token)
    return run, VolumeFiles(ref, token)


def _add_warehouse(p, required=True):
    p.add_argument("--host", default=os.environ.get("DATABRICKS_HOST"), required=required and not os.environ.get("DATABRICKS_HOST"))
    p.add_argument("--warehouse-id", default=os.environ.get("DATABRICKS_WAREHOUSE_ID"))
    p.add_argument("--http-path")
    p.add_argument("--token-env", help="name of an environment variable holding a Databricks token to run as")


def _load(path: str):
    from modules import ossie
    from ontostudio.core import load_ossie_text
    text = pathlib.Path(path).read_text(encoding="utf-8")
    doc, report = load_ossie_text(text, os.path.basename(path))
    return doc, ossie.to_ontology(doc, os.path.basename(path)), report


def _target(a) -> dict:
    return {"catalog": a.catalog, "schema": a.schema, "volume": a.volume, "model": a.model,
            "options": {"comments": not a.no_comments, "tags": not a.no_tags, "constraints": a.constraints,
                        "metric_views": not a.no_metric_views, "create_volume": not a.no_create_volume}}


def _add_target(p):
    p.add_argument("--catalog", default="")
    p.add_argument("--schema", default="")
    p.add_argument("--volume", default="semantic_models")
    p.add_argument("--model", default="")
    p.add_argument("--version", default="", help="version label for the volume file (default: a UTC stamp)")
    p.add_argument("--no-comments", action="store_true")
    p.add_argument("--no-tags", action="store_true")
    p.add_argument("--no-metric-views", action="store_true")
    p.add_argument("--no-create-volume", action="store_true")
    p.add_argument("--constraints", action="store_true", help="add informational PK/FK constraints")


def cmd_scan(a) -> int:
    from ontostudio.core import ScanOptions, build_model, to_ossie
    opts = ScanOptions(name=a.name or "", profile=not a.no_profile, threshold=a.threshold, lineage=not a.no_lineage,
                       query_history=not a.no_history)
    ctx = ScanContext(progress=lambda f, m: print(f"[{int(f * 100):3d}%] {m}", file=sys.stderr))
    if a.input:
        res = FileConnector().scan({"path": a.input, "dialect": a.dialect}, opts, ctx)
    else:
        from ontostudio.connectors import UnityCatalogConnector
        run, _ = _runner(a, "scan")
        res = UnityCatalogConnector(run).scan({"tables": a.table or [], "schemas": a.schema or []}, opts, ctx)
    onto = build_model(res.schema, opts, run_sql=res.run_sql, table_ref=res.table_ref, quote=res.quote,
                       lineage=res.lineage, joins=res.joins, progress=ctx.tick)
    _, text, notes = to_ossie(onto)
    for w in list(res.schema.warnings) + res.notes + notes:
        print("note:", w, file=sys.stderr)
    _out(text, a.output)
    return 0


def cmd_validate(a) -> int:
    from ontostudio.core import validate_ossie_text
    rep = validate_ossie_text(pathlib.Path(a.file).read_text(encoding="utf-8"), os.path.basename(a.file))
    if a.json:
        print(json.dumps(rep, indent=2, default=str))
    else:
        print(rep["headline"])
        for f in rep["findings"]:
            if f["severity"] != "info":
                print(f"  {f['severity'].upper()} [{f['check']}] {f['path'] or '(root)'}"
                      f"{' line ' + str(f['line']) if f['line'] else ''}: {f['message']}")
    return 0 if rep["ok"] else 1


def _version(a) -> str:
    from modules.store import stamp
    return a.version or stamp()


def cmd_compile(a) -> int:
    from ontostudio import compilers
    doc, onto, _ = _load(a.file)
    res = compilers.get(a.compiler).compile(doc, onto, _target(a), _version(a))
    if a.out:
        out = pathlib.Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        for art in res.artifacts:
            if art.kind == "metric_view":
                (out / f"{art.target.split('.')[-1]}.yaml").write_text(art.body or "", encoding="utf-8")
        script = "\n\n".join(f"-- {x.kind}: {x.target}\n{x.sql};" for x in res.artifacts if x.sql)
        (out / "deploy.sql").write_text(script + "\n", encoding="utf-8")
        (out / "loss_report.json").write_text(json.dumps(res.loss, indent=2), encoding="utf-8")
        print(f"Wrote {len(res.artifacts)} artifacts to {out}", file=sys.stderr)
    else:
        print(json.dumps(res.to_dict(), indent=2, default=str))
    for n in res.notes:
        print("note:", n, file=sys.stderr)
    for p in res.preflight:
        print("problem:", p, file=sys.stderr)
    return 0 if res.deployable else 2


def _state(path: str | None) -> dict:
    if path and os.path.exists(path):
        return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    return {}


def cmd_plan(a) -> int:
    from ontostudio import compilers
    doc, onto, _ = _load(a.file)
    comp = compilers.get(a.compiler)
    compiled = comp.compile(doc, onto, _target(a), _version(a))
    if not compiled.deployable:
        for p in compiled.preflight:
            print("problem:", p, file=sys.stderr)
        return 1
    run, files = _runner(a)
    plan = comp.plan(compiled, comp.read_live(run, compiled, files), _state(a.state))
    for x in plan.actions:
        print(f"{x.op:9s} {x.kind:12s} {x.target}{'  (' + x.reason + ')' if x.reason else ''}")
    print(f"\nfingerprint {plan.fingerprint}\n{json.dumps(plan.counts())}")
    if a.output:
        pathlib.Path(a.output).write_text(json.dumps(plan.to_dict(), indent=2), encoding="utf-8")
        print(f"Wrote {a.output}", file=sys.stderr)
    return 2 if (a.detailed_exitcode and plan.changing()) else 0


def cmd_apply(a) -> int:
    from ontostudio import compilers
    saved = json.loads(pathlib.Path(a.plan).read_text(encoding="utf-8"))
    doc, onto, _ = _load(a.file)
    comp = compilers.get(saved["compiler"])
    t = saved["target"]
    compiled = comp.compile(doc, onto, t, saved["version"])
    run, files = _runner(a)
    state = _state(a.state)
    try:
        _, res = comp.apply(saved["fingerprint"], compiled, run, files, state)
    except compilers.StalePlan as e:
        print("stale:", e, file=sys.stderr)
        return 1
    for s in res.steps:
        print(f"{s.status:7s} {s.op:9s} {s.kind:12s} {s.target}{'  ' + s.message if s.message else ''}")
    if a.state:
        views = list(dict.fromkeys(list(state.get("metric_views") or []) + list(res.fingerprints)))
        pathlib.Path(a.state).write_text(json.dumps({"fingerprints": res.fingerprints, "metric_views": views},
                                                    indent=2), encoding="utf-8")
    return 0 if res.ok else 1


def cmd_import_volume(a) -> int:
    from ontostudio.store import from_env
    from ontostudio.store.importer import LocalReader, VolumeReader, import_volume_store
    if a.store:
        os.environ["ONTOSTUDIO_STORE"] = a.store
    reader = VolumeReader(a.source) if a.source.startswith("/Volumes/") else LocalReader(a.source)
    rep = import_volume_store(reader, from_env(), branch=a.branch, only=a.model)
    for m, n in rep.models.items():
        print(f"{m}: {n} version(s)")
    for s in rep.skipped:
        print("skipped:", s, file=sys.stderr)
    return 0


def cmd_serve(a) -> int:
    import uvicorn
    uvicorn.run("ontostudio.service.api:create_app", factory=True, host=a.bind, port=a.port, proxy_headers=True)
    return 0


def cmd_worker(a) -> int:
    import threading
    from ontostudio.service.config import Settings
    from ontostudio.service.db import make_engine
    from ontostudio.service.handlers import Services, Worker
    from ontostudio.store import from_env
    s = Settings.from_env()
    svc = Services(settings=s, engine=make_engine(s.database_url), store=from_env())
    print("worker started", file=sys.stderr)
    Worker(svc).run_forever(threading.Event(), poll=a.poll)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ontostudio", description="Ontology Studio command line")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("scan", help="read a file or Unity Catalog into an Ossie model")
    p.add_argument("input", nargs="?", help=".db/.sqlite file or .sql script (omit for Unity Catalog)")
    p.add_argument("-o", "--output")
    p.add_argument("--dialect", default="auto")
    p.add_argument("--name")
    p.add_argument("--table", action="append", help="catalog.schema.table (repeatable)")
    p.add_argument("--schema", action="append", help="catalog.schema: every table in it (repeatable)")
    p.add_argument("--threshold", type=float, default=0.75)
    p.add_argument("--no-profile", action="store_true")
    p.add_argument("--no-lineage", action="store_true")
    p.add_argument("--no-history", action="store_true")
    _add_warehouse(p, required=False)
    p.set_defaults(fn=cmd_scan)

    p = sub.add_parser("validate", help="check an Ossie file against the pinned spec")
    p.add_argument("file")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_validate)

    p = sub.add_parser("compile", help="model -> target artifacts and loss report (no connection)")
    p.add_argument("file")
    p.add_argument("--compiler", default="databricks_metric_views")
    p.add_argument("--out")
    _add_target(p)
    p.set_defaults(fn=cmd_compile)

    p = sub.add_parser("plan", help="compare the artifacts with the live target")
    p.add_argument("file")
    p.add_argument("--compiler", default="databricks_metric_views")
    p.add_argument("-o", "--output")
    p.add_argument("--state", help="JSON file the apply command keeps (what is live from earlier deploys)")
    p.add_argument("--detailed-exitcode", action="store_true")
    _add_target(p)
    _add_warehouse(p)
    p.set_defaults(fn=cmd_plan)

    p = sub.add_parser("apply", help="run a saved plan, only if it is still the same plan")
    p.add_argument("plan")
    p.add_argument("file")
    p.add_argument("--state")
    _add_warehouse(p)
    p.set_defaults(fn=cmd_apply)

    p = sub.add_parser("import-volume", help="copy the Streamlit app's volume store into the model store")
    p.add_argument("source", help="a local copy of the store folder, or /Volumes/<catalog>/<schema>/<volume>/<folder>")
    p.add_argument("--store", help="git:PATH or folder:PATH (default: ONTOSTUDIO_STORE)")
    p.add_argument("--branch")
    p.add_argument("--model", action="append")
    p.set_defaults(fn=cmd_import_volume)

    p = sub.add_parser("serve", help="run the API and web app")
    p.add_argument("--bind", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(fn=cmd_serve)

    p = sub.add_parser("worker", help="run a job worker")
    p.add_argument("--poll", type=float, default=1.0)
    p.set_defaults(fn=cmd_worker)

    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
