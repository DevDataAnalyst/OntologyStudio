"""
Databricks compiler: Ossie model -> Unity Catalog objects (phase 1 target).

What it can create, each one optional except the files:

  volume       CREATE VOLUME IF NOT EXISTS <catalog>.<schema>.<volume>
  comment      table and column comments from the model's descriptions
  tag          semantic_model / semantic_model_version tags on each table
  constraint   informational PRIMARY KEY / FOREIGN KEY ... NOT ENFORCED
  metric_view  CREATE OR REPLACE VIEW ... WITH METRICS LANGUAGE YAML (spec 1.1), one per fact
  file         /Volumes/<catalog>/<schema>/<volume>/<model>/<version>.ossie.yaml and latest.ossie.yaml

The statements are the same ones the Streamlit app's deploy page runs (modules/deploy.py), so a
model deployed from either edition looks the same in Unity Catalog. The volume layout and its
deployments.json log are shared too, so the Streamlit app still lists deployments made here.

plan() reads the live schema first, so unchanged comments, tags, keys and metric views are not
rewritten, and metric views this model deployed before but no longer has are dropped (only those).
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import datetime, timezone

from modules import deploy
from modules import loss_report as lr
from modules import metric_views as mv
from modules import ossie

from .base import (CREATE, DROP, REPLACE, SET, UNCHANGED, Action, ApplyResult, Artifact, CompileResult,
                   Compiler, Plan, StepResult)

_IDENT = re.compile(r"^[A-Za-z0-9_\-]+$")
DEFAULT_OPTIONS = {"create_volume": True, "comments": True, "tags": True, "metric_views": True,
                   "constraints": False}
ORDER = {"volume": 0, "grant": 1, "comment": 2, "tag": 3, "constraint": 4, "metric_view": 5, "file": 7}


def _bq(name: str) -> str:
    return "`" + name.replace("`", "``") + "`"


def _in(values, prefix="p"):
    params = {f"{prefix}{i}": v for i, v in enumerate(values)}
    return ", ".join(f":{k}" for k in params), params


def _norm(name: str) -> str:
    return ".".join(p.strip("`").lower() for p in str(name).split("."))


class DatabricksMetricViewCompiler(Compiler):
    kind = "databricks_metric_views"
    label = "Databricks Unity Catalog (metric views, comments, tags, keys, Ossie file)"

    # ------------------------------------------------------------------------------------------ #
    # compile (pure)
    # ------------------------------------------------------------------------------------------ #
    def compile(self, doc: dict, onto: dict, target: dict, version: str) -> CompileResult:
        cat, sch = target.get("catalog") or "", target.get("schema") or ""
        if not (cat and sch):
            cat, sch = deploy.default_target(doc)
        volume = target.get("volume") or "semantic_models"
        model = deploy.store.slug(target.get("model") or doc.get("name") or "model")
        opts = {**DEFAULT_OPTIONS, **(target.get("options") or {})}
        tgt = {"catalog": cat, "schema": sch, "volume": volume, "model": model, "options": opts}
        res = CompileResult(compiler=self.kind, target=tgt)

        for part, value in (("catalog", cat), ("schema", sch), ("volume", volume)):
            if not _IDENT.match(value or ""):
                res.preflight.append(f"The target {part} {value!r} is not a valid Unity Catalog name.")
        rep = ossie.validate_document(doc, f"{model}.ossie.yaml")
        if rep.errors:
            res.preflight += [f"Ossie: {f.path or '(root)'}: {f.message}" for f in rep.errors[:20]]
        if res.preflight:
            return res

        text = ossie.dump_yaml(doc)
        p = deploy.plan(doc, onto, cat, sch, volume, version, create_volume=opts["create_volume"],
                        comments=False, tags=opts["tags"], metric_views=opts["metric_views"],
                        constraints=opts["constraints"], model_name=model, yaml_text=text)
        res.notes += p.notes
        for s in p.steps:
            res.artifacts.append(Artifact(kind=s.kind, target=s.target, sql=s.sql, fallback=s.fallback,
                                          body=self._mv_body(s.sql) if s.kind == "metric_view" else None))
        if opts["comments"]:
            res.artifacts += self._comments(doc)
        for path, body in p.files.items():
            res.artifacts.append(Artifact(kind="file", target=path, body=body))
        res.artifacts.sort(key=lambda a: ORDER.get(a.kind, 6))

        if opts["metric_views"]:
            for fact in mv.fact_classes(onto):
                if not deploy.three_part(onto["classes"][fact].get("source_fqn")):
                    continue
                try:
                    problems = mv.check(mv.build_metric_view(onto, fact))
                except Exception as e:  # noqa: BLE001
                    problems = [str(e)]
                res.preflight += [f"Metric view {mv.view_name(onto, fact)}: {x}" for x in problems]
            if not any(a.kind == "metric_view" for a in res.artifacts):
                res.notes.append("No metric views: the model has no fact dataset whose source is a "
                                 "catalog.schema.table name.")
        res.loss = lr.report(onto, ["ossie_ext", "metric_views"])
        return res

    @staticmethod
    def _mv_body(sql: str) -> str:
        m = re.search(r"AS \$\$\n(.*)\$\$\s*$", sql, re.S)
        return m.group(1) if m else sql

    @staticmethod
    def _comments(doc: dict) -> list[Artifact]:
        out = []
        for d in deploy.uc_datasets(doc):
            fq = deploy.three_part(d["source"])
            if d.get("description"):
                out.append(Artifact("comment", fq, sql=f"COMMENT ON TABLE {deploy.qn(fq)} IS {deploy.lit(d['description'])}",
                                    fallback=f"ALTER VIEW {deploy.qn(fq)} SET TBLPROPERTIES "
                                             f"('comment' = {deploy.lit(d['description'])})",
                                    body=d["description"]))
            for f in d.get("fields") or []:
                col = deploy._column_of(f) if isinstance(f, dict) else None
                if col and f.get("description"):
                    out.append(Artifact(
                        "comment", f"{fq}.{col}",
                        sql=f"ALTER TABLE {deploy.qn(fq)} ALTER COLUMN {deploy.q(col)} COMMENT {deploy.lit(f['description'])}",
                        fallback=f"COMMENT ON COLUMN {deploy.qn(fq)}.{deploy.q(col)} IS {deploy.lit(f['description'])}",
                        body=f["description"]))
        return out

    # ------------------------------------------------------------------------------------------ #
    # live state (read-only SQL)
    # ------------------------------------------------------------------------------------------ #
    def read_live(self, run, compiled: CompileResult, files=None) -> dict:
        live = {"files": {}, "objects": {}, "table_comments": {}, "column_comments": {}, "tags": defaultdict(dict),
                "constraints": defaultdict(set), "volumes": set(), "errors": []}
        tables_by_schema: dict[tuple, set] = defaultdict(set)
        for a in compiled.artifacts:
            if a.kind in ("comment", "tag", "constraint", "metric_view"):
                parts = a.target.split(".")
                if len(parts) >= 3:
                    tables_by_schema[(parts[0], parts[1])].add(parts[2])
        t = compiled.target
        tables_by_schema.setdefault((t["catalog"], t["schema"]), set())

        def attempt(what, fn):
            try:
                fn()
            except Exception as e:  # noqa: BLE001
                live["errors"].append(f"{what}: {str(e).splitlines()[0][:200]}")

        for (cat, sch), names in tables_by_schema.items():
            if not (_IDENT.match(cat) and _IDENT.match(sch)):
                continue
            isc = f"{_bq(cat)}.information_schema"

            def objects(cat=cat, sch=sch, isc=isc):
                df = run(f"SELECT table_name, table_type, comment FROM {isc}.tables WHERE table_schema = :s",
                         {"s": sch})
                for r in df.itertuples(index=False):
                    fq = f"{cat}.{sch}.{r.table_name}".lower()
                    live["objects"][fq] = str(r.table_type)
                    live["table_comments"][fq] = r.comment or ""
            attempt(f"tables in {cat}.{sch}", objects)
            if names:
                marks, params = _in(sorted(names))
                params["s"] = sch

                def columns(cat=cat, sch=sch, isc=isc, marks=marks, params=params):
                    df = run(f"SELECT table_name, column_name, comment FROM {isc}.columns "
                             f"WHERE table_schema = :s AND table_name IN ({marks})", params)
                    for r in df.itertuples(index=False):
                        live["column_comments"][f"{cat}.{sch}.{r.table_name}.{r.column_name}".lower()] = r.comment or ""

                def tags(cat=cat, sch=sch, isc=isc, marks=marks, params=params):
                    df = run(f"SELECT table_name, tag_name, tag_value FROM {isc}.table_tags "
                             f"WHERE schema_name = :s AND table_name IN ({marks})", params)
                    for r in df.itertuples(index=False):
                        live["tags"][f"{cat}.{sch}.{r.table_name}".lower()][r.tag_name] = r.tag_value

                def keys(cat=cat, sch=sch, isc=isc, marks=marks, params=params):
                    df = run(f"SELECT table_name, constraint_name FROM {isc}.table_constraints "
                             f"WHERE table_schema = :s AND table_name IN ({marks})", params)
                    for r in df.itertuples(index=False):
                        live["constraints"][f"{cat}.{sch}.{r.table_name}".lower()].add(str(r.constraint_name).lower())
                attempt(f"column comments in {cat}.{sch}", columns)
                if compiled.target["options"].get("tags"):
                    attempt(f"tags in {cat}.{sch}", tags)
                if compiled.target["options"].get("constraints"):
                    attempt(f"constraints in {cat}.{sch}", keys)

        def volumes():
            df = run(f"SELECT volume_name FROM {_bq(t['catalog'])}.information_schema.volumes "
                     f"WHERE volume_schema = :s", {"s": t["schema"]})
            live["volumes"] = {str(v).lower() for v in df["volume_name"]}
        if _IDENT.match(t["catalog"]) and _IDENT.match(t["schema"]):
            attempt("volumes", volumes)
        if files is not None:
            for a in compiled.artifacts:
                if a.kind == "file":
                    attempt(f"file {a.target}", lambda a=a: live["files"].__setitem__(a.target, files.read(a.target)))
        live["tags"], live["constraints"] = dict(live["tags"]), {k: sorted(v) for k, v in live["constraints"].items()}
        live["volumes"] = sorted(live["volumes"])
        return live

    # ------------------------------------------------------------------------------------------ #
    # plan (pure, given the live state)
    # ------------------------------------------------------------------------------------------ #
    def plan(self, compiled: CompileResult, live: dict, previous: dict | None = None) -> Plan:
        t = compiled.target
        previous = previous or {}
        prev_fp = previous.get("fingerprints") or {}
        version = next((a.target.rsplit("/", 1)[-1].removesuffix(".ossie.yaml") for a in compiled.artifacts
                        if a.kind == "file" and not a.target.endswith("latest.ossie.yaml")), "")
        p = Plan(compiler=self.kind, target=t, model=t["model"], version=version, loss=compiled.loss,
                 notes=list(compiled.notes))
        if live.get("errors"):
            p.notes += [f"Could not read the live state ({e}); those objects are planned as if new."
                        for e in live["errors"]]
        objects = live.get("objects") or {}
        tags = live.get("tags") or {}
        keys = {k: set(v) for k, v in (live.get("constraints") or {}).items()}
        missing_tables: set[str] = set()

        def act(op, a: Artifact, reason=""):
            p.actions.append(Action(op=op, kind=a.kind, target=a.target, sql=a.sql, fallback=a.fallback, body=a.body,
                                    reason=reason, fingerprint=a.fingerprint))

        desired_views = set()
        for a in compiled.artifacts:
            if a.kind == "volume":
                exists = t["volume"].lower() in (live.get("volumes") or [])
                act(UNCHANGED if exists else CREATE, a, "already exists" if exists else "")
            elif a.kind == "comment":
                parts = a.target.split(".")
                fq = ".".join(parts[:3]).lower()
                if objects and fq not in objects:
                    missing_tables.add(".".join(parts[:3]))
                    continue
                have = (live.get("table_comments") if len(parts) == 3 else live.get("column_comments")) or {}
                same = have.get(a.target.lower()) == (a.body or "")
                act(UNCHANGED if same else SET, a, "same comment" if same else "")
            elif a.kind == "tag":
                fq = a.target.lower()
                if objects and fq not in objects:
                    missing_tables.add(a.target)
                    continue
                cur = tags.get(fq) or {}
                same = (cur.get(deploy.TAG_MODEL) == t["model"] and cur.get(deploy.TAG_VERSION) == version)
                act(UNCHANGED if same else SET, a, "already tagged with this version" if same else "")
            elif a.kind == "constraint":
                name = re.search(r"ADD CONSTRAINT `([^`]+)`", a.sql or "")
                exists = bool(name) and name.group(1).lower() in keys.get(a.target.lower(), set())
                act(UNCHANGED if exists else CREATE, a, "constraint already exists" if exists else "")
            elif a.kind == "metric_view":
                desired_views.add(_norm(a.target))
                fq = _norm(a.target)
                if fq not in objects:
                    act(CREATE, a)
                elif prev_fp.get(a.target) == a.fingerprint:
                    act(UNCHANGED, a, "same definition as the last deployment")
                elif a.target in prev_fp:
                    act(REPLACE, a, "definition changed since the last deployment")
                else:
                    act(REPLACE, a, f"replaces an existing {objects[fq].lower().replace('_', ' ')} this model "
                                    "did not deploy before: check it is yours")
            elif a.kind == "file":
                have = (live.get("files") or {}).get(a.target)
                if have is not None and have == a.body:
                    act(UNCHANGED, a, "same file is already there")
                else:
                    act(CREATE if have is None else REPLACE, a)
            else:
                act(CREATE, a)

        for name in previous.get("metric_views") or []:
            fq = _norm(name)
            if fq not in desired_views and fq in objects:
                p.actions.append(Action(op=DROP, kind="metric_view", target=name,
                                        sql=f"DROP VIEW IF EXISTS {deploy.qn(name)}",
                                        reason="this model deployed it before and no longer defines it"))
        if missing_tables:
            p.notes.append("Not found in the target, so no comments or tags for: "
                           + ", ".join(sorted(missing_tables)))
        p.actions.sort(key=lambda a: (ORDER.get(a.kind, 6) + (0.5 if a.op == DROP else 0)))
        return p

    # ------------------------------------------------------------------------------------------ #
    # execute (writes)
    # ------------------------------------------------------------------------------------------ #
    def execute(self, plan: Plan, run, files) -> ApplyResult:
        res = ApplyResult(plan_fingerprint=plan.fingerprint, ok=True)
        fingerprints: dict[str, str] = {}
        volume_failed = False
        for a in plan.changing():
            if a.kind == "file":
                continue
            try:
                run(a.sql)
                res.steps.append(StepResult(a.op, a.kind, a.target, "ok"))
            except Exception as e:  # noqa: BLE001
                msg = str(e).splitlines()[0][:600]
                if a.fallback:
                    try:
                        run(a.fallback)
                        res.steps.append(StepResult(a.op, a.kind, a.target, "ok", "ran the fallback statement"))
                    except Exception as e2:  # noqa: BLE001
                        res.steps.append(StepResult(a.op, a.kind, a.target, "failed", str(e2).splitlines()[0][:600]))
                else:
                    res.steps.append(StepResult(a.op, a.kind, a.target, "failed", msg))
            if res.steps[-1].status == "ok" and a.kind == "metric_view" and a.op != DROP:
                fingerprints[a.target] = a.fingerprint
            if a.kind == "volume" and res.steps[-1].status == "failed":
                volume_failed = True
                res.notes.append("Could not create the volume; files are written only if it already exists.")
        for a in plan.actions:                          # unchanged views keep their fingerprint
            if a.op == UNCHANGED and a.kind == "metric_view":
                fingerprints[a.target] = a.fingerprint
        written = []
        for a in plan.changing():
            if a.kind != "file":
                continue
            try:
                files.write(a.target, a.body or "")
                written.append(a.target)
                res.steps.append(StepResult(a.op, "file", a.target, "ok"))
            except Exception as e:  # noqa: BLE001
                res.steps.append(StepResult(a.op, "file", a.target, "failed", str(e)[:600]))
        res.ok = all(s.status == "ok" for s in res.steps)
        if written and not volume_failed:
            self._append_volume_log(plan, res, files, written)
        res.fingerprints = fingerprints
        return res

    def _append_volume_log(self, plan: Plan, res: ApplyResult, files, written: list[str]) -> None:
        """Keep deployments.json in the volume, as the Streamlit app does, so both editions list it."""
        t = plan.target
        path = f"/Volumes/{t['catalog']}/{t['schema']}/{t['volume']}/{t['model']}/deployments.json"
        entry = {"version": plan.version, "deployed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "deployed_by": getattr(self, "actor", ""), "model": t["model"],
                 "target": f"{t['catalog']}.{t['schema']}", "files": written,
                 "file_errors": [f"{s.target}: {s.message}" for s in res.steps if s.kind == "file" and s.status != "ok"],
                 "steps": [{"kind": s.kind, "target": s.target, "status": s.status, "message": s.message}
                           for s in res.steps if s.kind != "file"],
                 "plan_fingerprint": plan.fingerprint, "deployed_with": "ontostudio standalone"}
        try:
            prev = files.read(path)
            log = json.loads(prev) if prev else []
            if not isinstance(log, list):
                log = []
        except Exception:  # noqa: BLE001
            log = []
        log.append(entry)
        try:
            files.write(path, json.dumps(log, indent=2))
        except Exception as e:  # noqa: BLE001
            res.notes.append(f"Could not update {path}: {str(e)[:200]}")
