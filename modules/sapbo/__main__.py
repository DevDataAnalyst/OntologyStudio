"""
CLI for the SAP BO POC pipeline (no Databricks needed for the deterministic stages).

  python -m modules.sapbo run   [BUNDLE] -o runs/cnr       # bundle folder or .zip; default: synthetic sample
  python -m modules.sapbo fixture samples/sapbo/cnr_finance # regenerate the synthetic bundle
  python -m modules.sapbo docs a_BL.pdf a_DF.pdf b.pdf -o runs/docs [--mapping map.csv]
                                                           # UDT/IDT universe PDFs -> one Ossie model per universe
  python -m modules.sapbo live --url https://bo:6405/biprws --user svc_ossie --universe "CNR Finance" -o runs/live
                                                           # pull straight from the BO server (BO_PASSWORD env);
                                                           # --list shows universes, --sdk adds the SL SDK extract
  python -m modules.sapbo recon [BUNDLE] --profile <databricks-cli-profile> --warehouse <id>
"""
from __future__ import annotations

import argparse
import json
import os
import sys

from . import bundle, fixture, live, pdf_import, pipeline, recon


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
    a = ap.parse_args(argv)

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


if __name__ == "__main__":
    sys.exit(main())
