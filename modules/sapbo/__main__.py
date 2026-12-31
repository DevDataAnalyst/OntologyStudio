"""
CLI for the SAP BO POC pipeline (no Databricks needed for the deterministic stages).

  python -m modules.sapbo run   [BUNDLE] -o runs/cnr       # bundle folder or .zip; default: synthetic sample
  python -m modules.sapbo fixture samples/sapbo/cnr_finance # regenerate the synthetic bundle
  python -m modules.sapbo docs a_BL.pdf a_DF.pdf b.pdf -o runs/docs [--mapping map.csv]
                                                           # UDT/IDT universe PDFs -> one Ossie model per universe
  python -m modules.sapbo live --url https://bo:6405/biprws --user svc_ossie --universe "CNR Finance" -o runs/live
                                                           # pull straight from the BO server (BO_PASSWORD env);
                                                           # --list shows universes, --sdk adds the SL SDK extract
  python -m modules.sapbo repo --url https://bo:6405/biprws --user svc_ossie --deep -o runs/repo
                                                           # complete metadata: whole-repository CMS inventory
                                                           # (batched, resumable), every universe + its Webi
                                                           # documents, supplements (--add audit.csv security.csv
                                                           # universe.json crystal.json) and a completeness report
  python -m modules.sapbo repo --audit-sql [--audit-prefix bo_audit.dbo]   # the Audit DB usage query
  python -m modules.sapbo recon [BUNDLE] --profile <databricks-cli-profile> --warehouse <id>
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import bundle, fixture, live, pdf_import, pipeline, recon, repository


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m modules.sapbo")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="extract bundle -> SIR -> Ossie -> metric views (+ reports)")
    r.add_argument("bundle", nargs="?")
    r.add_argument("-o", "--out", default="runs/sapbo")
    r.add_argument("--catalog", default="cnfinance")
    r.add_argument("--schema", default="semantic")
    r.add_argument("--no-report-metrics", action="store_true")
    f = sub.add_parser("fixture", help="write the synthetic CNR Finance bundle")
    f.add_argument("dir", nargs="?", default="samples/sapbo/cnr_finance")
    c = sub.add_parser("recon", help="run the reconciliation queries on a SQL warehouse")
    c.add_argument("bundle", nargs="?")
    c.add_argument("--profile", required=True, help="Databricks CLI / SDK profile")
    c.add_argument("--warehouse", required=True)
    c.add_argument("--catalog", default="cnfinance")
    c.add_argument("--schema", default="semantic")
    d = sub.add_parser("docs", help="UDT / IDT universe documents (PDF/TXT) -> one Ossie model per universe")
    d.add_argument("files", nargs="+")
    d.add_argument("-o", "--out", default="runs/universe_docs")
    d.add_argument("--mapping", help="CSV bo_table,uc_table")
    d.add_argument("--catalog", default="cnfinance")
    d.add_argument("--schema", default="semantic")
    lv = sub.add_parser("live", help="extract a universe (+ Webi documents) from a BO server, no zip needed")
    lv.add_argument("--url", default=os.getenv("BO_REST_URL"), help="BO RESTful web services URL")
    lv.add_argument("--user", default=os.getenv("BO_USER"))
    lv.add_argument("--auth", default=os.getenv("BO_AUTH", "secEnterprise"), choices=live.AUTH_TYPES)
    lv.add_argument("--insecure", action="store_true", help="don't verify the server's TLS certificate")
    lv.add_argument("--list", action="store_true", help="list the universes and stop")
    lv.add_argument("--universe", help="name, id or CUID")
    lv.add_argument("--sdk", help="universe.json from tools/sapbo-sl-extractor (or the Starschema JSON)")
    lv.add_argument("--no-reports", action="store_true")
    lv.add_argument("--max-reports", type=int, default=25)
    lv.add_argument("--report-filter", default="")
    lv.add_argument("--dialect", default="")
    lv.add_argument("--target-schema", help="map BO tables to <catalog.schema>.<table>")
    lv.add_argument("-o", "--out", default="runs/live")
    lv.add_argument("--run", action="store_true", help="also run the pipeline into <out>/run")
    lv.add_argument("--catalog", default="cnfinance")
    lv.add_argument("--schema", default="semantic")
    rp = sub.add_parser("repo", help="complete metadata: scan the whole BO repository, layer by layer")
    rp.add_argument("--url", default=os.getenv("BO_REST_URL"), help="BO RESTful web services URL")
    rp.add_argument("--user", default=os.getenv("BO_USER"))
    rp.add_argument("--auth", default=os.getenv("BO_AUTH", "secEnterprise"), choices=live.AUTH_TYPES)
    rp.add_argument("--insecure", action="store_true", help="don't verify the server's TLS certificate")
    rp.add_argument("-o", "--out", default="runs/repo", help="staging folder (checkpoint, raw rows, outputs)")
    rp.add_argument("--partitions", default=",".join(repository.DEFAULT_PARTITIONS),
                    help="comma list of: " + ", ".join(repository.PARTITIONS))
    rp.add_argument("--instances", action="store_true", help="also read instances (run history), capped")
    rp.add_argument("--batch", type=int, default=repository.BATCH, help="rows per CMS query")
    rp.add_argument("--cap", type=int, default=repository.CAP, help="max rows per partition in this run")
    rp.add_argument("--instance-cap", type=int, default=repository.INSTANCE_CAP)
    rp.add_argument("--pause", type=float, default=0.0, help="seconds between CMS calls (go easy on the server)")
    rp.add_argument("--fresh", action="store_true", help="ignore the checkpoint in --out and start again")
    rp.add_argument("--deep", action="store_true", help="also extract every universe and its Webi documents")
    rp.add_argument("--universe", action="append", help="limit --deep to these universes (name, id or CUID)")
    rp.add_argument("--max-universes", type=int, default=50)
    rp.add_argument("--max-docs", type=int, default=200, help="Webi documents per universe in --deep")
    rp.add_argument("--sdk-dir", help="folder of SDK extracts: <dir>/<universe>/universe.json")
    rp.add_argument("--target-schema", help="map BO tables to <catalog.schema>.<table>")
    rp.add_argument("--add", nargs="*", default=[], help="Audit CSV, security CSV, universe.json, crystal.json, "
                                                         "or a zip of them")
    rp.add_argument("--offline", action="store_true", help="don't connect: rebuild outputs from --out + --add")
    rp.add_argument("--audit-sql", action="store_true", help="print the Audit DB usage query and stop")
    rp.add_argument("--audit-prefix", default="", help="schema prefix of the ADS_* tables")
    rp.add_argument("--days", type=int, default=90, help="audit window in days")
    a = ap.parse_args(argv)

    if a.cmd == "repo":
        return _repo(a)
    if a.cmd == "live":
        return _live(a)

    if a.cmd == "docs":
        import pathlib
        mapping = pdf_import.read_mapping_csv(pathlib.Path(a.mapping).read_text(encoding="utf-8-sig")) \
            if a.mapping else None
        imp = pdf_import.from_files([(pathlib.Path(f).name, pathlib.Path(f).read_bytes()) for f in a.files],
                                    mapping=mapping)
        out = pathlib.Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "import_report.md").write_text(pdf_import.report_md(imp), encoding="utf-8")
        summary = {"out": str(out), "errors": imp["errors"], "universes": []}
        for u in imp["universes"]:
            if not u["layers"]:
                continue
            res = pipeline.run(u["bundle"], a.catalog, a.schema)
            folder = pipeline.write_run(res, out / res["ossie"]["name"])
            (folder / "bundle.zip").write_bytes(bundle.to_zip(u["bundle"]))
            summary["universes"].append({"name": u["name"], "tool": u["tool"], "complete": u["complete"],
                                         "missing": u["missing"], "ossie": res["ossie_validation"]["headline"],
                                         "folder": str(folder),
                                         "warnings": [f"{w['severity']}: {w['code']}" for w in u["warnings"]]})
        print(json.dumps(summary, indent=2))
        return 0

    if a.cmd == "fixture":
        print(fixture.write(a.dir))
        return 0
    b = bundle.load(a.bundle) if a.bundle else bundle.sample()
    res = pipeline.run(b, a.catalog, a.schema, report_metrics=not getattr(a, "no_report_metrics", False))
    if a.cmd == "run":
        out = pipeline.write_run(res, a.out)
        print(json.dumps({"out": str(out), "coverage_pct": res["coverage"]["pct"],
                          "ossie": res["ossie_validation"]["headline"], "metric_views": list(res["mv"]["views"]),
                          "provenance": res["provenance"]}, indent=2))
        return 0
    from databricks.sdk import WorkspaceClient
    import pandas as pd
    w = WorkspaceClient(profile=a.profile)

    def run_sql(q):
        resp = w.statement_execution.execute_statement(statement=q, warehouse_id=a.warehouse, wait_timeout="50s")
        if resp.status.state.value != "SUCCEEDED":
            raise RuntimeError(resp.status.error.message if resp.status.error else resp.status.state.value)
        cols = [x.name for x in resp.manifest.schema.columns]
        return pd.DataFrame(resp.result.data_array or [], columns=cols)
    rows = recon.run(res["recon_plan"], run_sql)
    for row in rows:
        print(json.dumps(row, default=str))
    print(json.dumps(recon.summary(rows)))
    return 0


def _live(a) -> int:
    import getpass
    import pathlib
    pwd = os.getenv("BO_PASSWORD") or getpass.getpass("BO password: ")
    c = live.Client(a.url, verify=not a.insecure)
    c.logon(a.user, pwd, a.auth)
    try:
        unis = c.universes()
        if a.list or not a.universe:
            for u in unis:
                print(f"{u['id']}\t{u['type']}\t{u['name']}\t{u.get('cuid') or ''}")
            return 0
        sdk = live.read_sdk(pathlib.Path(a.sdk).read_text(encoding="utf-8-sig")) if a.sdk else None
        b = live.extract(c, live.pick_universe(unis, a.universe), include_reports=not a.no_reports,
                         max_reports=a.max_reports, report_filter=a.report_filter, sdk=sdk, dialect=a.dialect,
                         target_schema=a.target_schema, progress=lambda m: print(m, file=sys.stderr))
    finally:
        c.logoff()
    out = pathlib.Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for key in ("manifest", "universe", "mapping"):
        (out / f"{key}.json").write_text(json.dumps(b[key], indent=2), encoding="utf-8")
    (out / "reports").mkdir(exist_ok=True)
    for r in b["reports"]:
        (out / "reports" / f"{r['id']}.json").write_text(json.dumps(r, indent=2), encoding="utf-8")
    summary = {"out": str(out), **b["manifest"]["counts"],
               "warnings": [f"{w['severity']}: {w['code']}" for w in b["manifest"]["document_import"]["warnings"]]}
    if a.run:
        res = pipeline.run(b, a.catalog, a.schema)
        summary["run"] = str(pipeline.write_run(res, out / "run"))
        summary["ossie"] = res["ossie_validation"]["headline"]
    print(json.dumps(summary, indent=2))
    return 0


def _repo(a) -> int:
    import pathlib
    if a.audit_sql:
        print(repository.audit_sql(a.days, a.audit_prefix))
        return 0
    stg = repository.Staging(a.out)
    if a.fresh:
        stg.reset()
    inv = stg.load(a.url or "")
    parts = [p.strip() for p in a.partitions.split(",") if p.strip()]
    if a.instances and "instances" not in parts:
        parts.append("instances")
    bad = [p for p in parts if p not in repository.PARTITIONS]
    if bad:
        print(f"Unknown partition(s): {', '.join(bad)}", file=sys.stderr)
        return 2
    say = lambda m: print(m, file=sys.stderr)  # noqa: E731
    if not a.offline:
        import getpass
        pwd = os.getenv("BO_PASSWORD") or getpass.getpass("BO password: ")
        c = live.Client(a.url, verify=not a.insecure)
        c.logon(a.user, pwd, a.auth)
        try:
            inv["server"] = c.base
            repository.scan(c, parts, inv=inv, batch=a.batch, cap=a.cap, instance_cap=a.instance_cap,
                            pause=a.pause, sink=stg.sink, progress=say)
            if a.deep:
                def sdk_for(u):
                    if not a.sdk_dir:
                        return None
                    f = pathlib.Path(a.sdk_dir) / live._display_name(u["name"]) / "universe.json"
                    return live.read_sdk(f.read_text(encoding="utf-8-sig")) if f.exists() else None
                repository.deep(c, inv, universes=a.universe, max_universes=a.max_universes, max_docs=a.max_docs,
                                sdk_for=sdk_for, target_schema=a.target_schema, progress=say)
                stg.save_deep(inv)
        finally:
            c.logoff()
    files = []
    for f in a.add:
        p = pathlib.Path(f)
        for x in ([p] if p.is_file() else sorted(q for q in p.rglob("*") if q.is_file())):
            files.append((str(x.relative_to(p.parent)), x.read_bytes()))
    stg.save_supplements(files)
    notes = stg.reload_supplements(inv)
    repository.attach_usage_to_bundles(inv)
    repository.finish(inv)
    import io
    import zipfile
    data = repository.staging_zip(inv)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        z.extractall(stg.dir)
    (stg.dir / "repository_scan.zip").write_bytes(data)
    s = inv["summary"]
    print(json.dumps({"out": str(stg.dir), "score": s["score"], "complete": s["complete"], "counts": s["counts"],
                      "not_complete": s["missing"], "supplements": notes,
                      "errors": inv["errors"]}, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
