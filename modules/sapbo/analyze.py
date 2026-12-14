"""
Analyze Metadata: everything an SAP BusinessObjects extract bundle (or a set of universe documents) holds, read
into one inventory and checked for design issues, before any conversion happens.

    a = analyze(bundle)                 # bundle dict from bundle.load / pdf_import
    a["counts"], a["health"], a["findings"], a["tables"], a["objects"], a["reports"], a["lineage"], ...
    lineage_graph(a, focus=("report", "R01"))   # diagram data for components/lineage_graph
    to_markdown(a), to_csv_zip(a), to_json(a)   # downloads

It reuses the pipeline's parser (parse.to_sir) for SQL, @functions and Webi formulas, and adds what the
conversion steps don't need but a BO developer or data steward wants to see: the class tree, LOVs, prompts,
which reports use which objects, column-level lineage from Unity Catalog to report blocks, join-graph loops,
chasm and fan trap candidates, duplicate definitions and unused content.
"""
from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from collections import Counter, defaultdict

from . import bo_sql
from . import parse
from . import provenance as pv

KIND_LABEL = {"dimension": "Dimension", "attribute": "Detail / attribute", "detail": "Detail / attribute",
              "measure": "Measure", "filter": "Filter", "condition": "Filter"}
TABLE_KIND = {"table": "Table", "alias": "Alias", "derived": "Derived table"}
PLACEHOLDER = "sap_bo."


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _kind(o: dict) -> str:
    return KIND_LABEL.get(o["kind"], o["kind"].title())


def _norm_sql(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().upper())


def _n(k: int, word: str) -> str:
    return f"{k} {word}" if k == 1 else f"{k} {word}s"


def _pct(n: int, d: int) -> int | None:
    return round(100 * n / d) if d else None


def _finding(severity: str, area: str, item: str, message: str, action: str = "") -> dict:
    return {"severity": severity, "area": area, "item": item, "message": message, "action": action}


def _sql_tables(sql: str | None, dialect: str) -> tuple[list[str], list[str]]:
    """Tables and table.column pairs in a BO SQL snippet, every @Aggregate_Aware candidate included."""
    if not sql:
        return [], []
    texts = [sql]
    m = re.search(r"@Aggregate_Aware\s*\(", sql, re.I)
    if m:
        _, notes = bo_sql.resolve(sql, prompt_mode="param")
        for n in notes:
            if n["function"].lower() == "@aggregate_aware":
                texts = n["detail"].get("candidates") or texts
    tabs, cols = [], []
    for t in texts:
        resolved, _ = bo_sql.resolve(t, prompt_mode="param")
        tree, err = bo_sql.parse((resolved or t).replace(":", "__p_"), dialect)
        if err or tree is None:
            continue
        tabs += bo_sql.tables(tree)
        cols += [f"{a}.{b}" for a, b in bo_sql.columns(tree)]
    return list(dict.fromkeys(tabs)), list(dict.fromkeys(cols))


# --------------------------------------------------------------------------- #
# main entry
# --------------------------------------------------------------------------- #
def analyze(b: dict, sir: dict | None = None) -> dict:
    sir = sir or parse.to_sir(b)
    u = b["universe"]
    man = b.get("manifest") or {}
    dialect = sir["universe"]["dialect"] or "oracle"
    raw_items = {i["id"]: i for i in (u.get("businessLayer") or {}).get("items", [])}
    ext = man.get("document_import") or {}

    # ---------- physical layer
    phys = sir["physical"]
    mapping = sir["mapping"]
    tables = {t["name"]: t for t in phys["tables"]}
    raw_tables = {t["name"].upper(): t for t in (u.get("dataFoundation") or {}).get("tables", [])}
    joins = phys["joins"]
    contexts = phys["contexts"]

    # ---------- semantic layer
    objs = sir["semantic"]["objects"]
    by_id = {o["bo_id"]: o for o in objs}
    by_name = defaultdict(list)
    for o in objs:
        by_name[o["name"].lower()].append(o)
    obj_tables, obj_cols = {}, {}
    for o in objs:
        t1, c1 = _sql_tables(o.get("select"), dialect)
        t2, c2 = _sql_tables(o.get("where"), dialect)
        obj_tables[o["bo_id"]] = list(dict.fromkeys(x.upper() for x in t1 + t2))
        obj_cols[o["bo_id"]] = list(dict.fromkeys(x.upper() for x in c1 + c2))

    # ---------- report usage
    usage = defaultdict(set)          # object id -> report ids
    rep_rows, dp_rows, cond_rows, var_rows, block_rows, stmt_rows = [], [], [], [], [], []
    for r in sir["reports"]:
        rid = r["bo_id"]
        used = set()
        for dp in r["data_providers"]:
            ids = [x.split(":", 1)[1] for x in dp["objects"]]
            filt = [x.split(":", 1)[1] for x in dp["predefined_filters"]]
            cobj = [c["object"] for c in dp["conditions"]]
            for oid in ids + filt + cobj:
                usage[oid].add(rid)
                used.add(oid)
            dp_rows.append({"report": rid, "data provider": dp["id"], "name": dp.get("name") or "",
                            "universe": dp.get("universe") or "", "result objects": len(ids),
                            "objects": ", ".join(by_id[i]["name"] if i in by_id else f"{i} (unknown)" for i in ids),
                            "query filters": len(dp["conditions"]) + len(dp["predefined_filters"]),
                            "prompts": ", ".join(p.split(":", 1)[1] for p in dp["prompts"]),
                            "custom SQL": bool(dp["custom_sql"]), "SQL statements": len(dp["statements"]),
                            "SQL parses": all(not s.get("parse_error") for s in dp["statements"])})
            for c in dp["conditions"]:
                vals = c.get("values") if c.get("values") is not None else c.get("value")
                cond_rows.append({"report": rid, "data provider": dp["id"], "kind": "Condition",
                                  "object": by_id.get(c["object"], {}).get("name", c["object"]),
                                  "operator": c.get("operator", ""),
                                  "operand": f"prompt {c['prompt']}" if c.get("prompt") else json.dumps(vals)
                                  if vals is not None else ""})
            for f in filt:
                cond_rows.append({"report": rid, "data provider": dp["id"], "kind": "Predefined filter",
                                  "object": by_id.get(f, {}).get("name", f), "operator": "",
                                  "operand": by_id.get(f, {}).get("where") or ""})
            for i, s in enumerate(dp["statements"]):
                stmt_rows.append({"report": rid, "data provider": dp["id"], "statement": i + 1,
                                  "tables": ", ".join(dict.fromkeys(s.get("tables") or [])),
                                  "parses": not s.get("parse_error"), "sql": s["sql"]})
        for v in r["variables"]:
            cl = v["classification"]
            refs = cl.get("references") or []
            var_rows.append({"report": rid, "variable": v["name"], "qualification": v["qualification"],
                             "formula": v["formula"], "kind": cl.get("kind", ""), "functions": ", ".join(
                                 cl.get("functions") or []), "references": ", ".join(refs),
                             "convertible": cl.get("status", ""), "note": cl.get("reason", "")})
        for blk in r["blocks"]:
            block_rows.append({"report": rid, "report tab": blk.get("report_tab") or "", "block": blk.get("id"),
                               "type": blk.get("type", ""), "axes": ", ".join(blk.get("axes") or []),
                               "measures": ", ".join(blk.get("measures") or [])})
        u90 = r.get("usage") or {}
        rep_rows.append({"report": rid, "name": r["name"], "folder": r.get("folder") or "",
                         "refreshes (90d)": u90.get("refreshes_90d"), "users (90d)": u90.get("users_90d"),
                         "data providers": len(r["data_providers"]),
                         "objects used": len(used), "variables": len(r["variables"]), "blocks": len(r["blocks"]),
                         "custom SQL": any(dp["custom_sql"] for dp in r["data_providers"]),
                         "prompts": len({p for dp in r["data_providers"] for p in dp["prompts"]})})

    # ---------- tables
    table_obj = defaultdict(list)
    for oid, ts in obj_tables.items():
        for t in ts:
            table_obj[t].append(oid)
    table_joins = defaultdict(list)
    for j in joins:
        for t in _join_tables(j):
            table_joins[t].append(j["bo_id"])
    table_reports = defaultdict(set)
    for t, oids in table_obj.items():
        for oid in oids:
            table_reports[t] |= usage.get(oid, set())
    for s in stmt_rows:
        for t in s["tables"].split(", "):
            if t:
                table_reports[t.upper()].add(s["report"])
    table_rows, col_rows = [], []
    all_tables = list(tables) + [t for t in table_obj if t not in tables]
    for name in all_tables:
        t = tables.get(name)
        m = mapping.get(name, {})
        uc = m.get("uc_table") or ""
        raw = raw_tables.get(name, {})
        table_rows.append({
            "table": name, "type": TABLE_KIND.get((t or {}).get("kind"), (t or {}).get("kind") or "Not in Data Foundation"),
            "alias of": (t or {}).get("alias_of") or "", "columns": len((t or {}).get("columns") or []),
            "joins": len(set(table_joins.get(name, []))), "objects": len(table_obj.get(name, [])),
            "reports": len(table_reports.get(name, set())),
            "Unity Catalog table": uc if uc and not uc.startswith(PLACEHOLDER) else "",
            "primary key": ", ".join(m.get("uc_primary_key") or []),
            "captured from": raw.get("extraction") or ("Data Foundation" if t else "object SQL only"),
            "derived SQL": (t or {}).get("sql") or ""})
        for c in (t or {}).get("columns") or []:
            ref = f"{name}.{c['name']}"
            col_rows.append({"table": name, "column": c["name"], "type": c.get("source_type") or "",
                             "objects": ", ".join(by_id[o]["name"] for o in table_obj.get(name, [])
                                                  if ref in obj_cols.get(o, [])),
                             "Unity Catalog column": c["name"].lower()
                             if uc and not uc.startswith(PLACEHOLDER) and c["name"].lower() in
                             {k.lower() for k in (m.get("uc_columns") or {})} else ""})

    # ---------- joins / contexts
    join_rows = []
    for j in joins:
        ts = _join_tables(j)
        left, right = (ts + ["", ""])[0], (ts + ["", ""])[1]
        join_rows.append({"join": j["bo_id"], "left": left, "right": right, "expression": j["expression"],
                          "cardinality": (j["cardinality"] or {}).get("value") or "", "outer": bool(j["outer"]),
                          "shortcut": bool(j["shortcut"]), "contexts": ", ".join(j["contexts"]),
                          "parses": not j.get("parse_error")})
    ctx_rows = []
    for c in contexts:
        jids = [x.split(":", 1)[1] for x in c["joins"]]
        ts = sorted({t for j in joins if j["bo_id"] in jids for t in _join_tables(j)})
        ctx_rows.append({"context": c["name"], "joins": len(jids), "tables": ", ".join(ts),
                         "description": c.get("description") or ""})

    # ---------- business layer
    obj_rows, measure_rows, filter_rows, lov_rows, fn_rows = [], [], [], [], []
    for o in objs:
        raw = raw_items.get(o["bo_id"], {})
        desc = pv.approved_value(o["description"]) or ""
        reports = sorted(usage.get(o["bo_id"], set()))
        row = {"id": o["bo_id"], "class": o["folder"], "object": o["name"], "type": _kind(o),
               "data type": o.get("source_datatype") or "", "select": o.get("select") or "",
               "where": o.get("where") or "", "aggregation": o.get("projection") or "",
               "tables": ", ".join(obj_tables[o["bo_id"]]), "LOV": o.get("lov") or "",
               "hidden": bool(o.get("hidden")), "state": o.get("state") or "", "description": desc,
               "reports": ", ".join(reports), "used by reports": len(reports),
               "parent": by_id[o["parent"].split(":", 1)[1]]["name"] if o.get("parent") and
               o["parent"].split(":", 1)[1] in by_id else ""}
        obj_rows.append(row)
        if o["kind"] == "measure":
            measure_rows.append({"class": o["folder"], "measure": o["name"], "select": row["select"],
                                 "where": row["where"], "SQL aggregation": ", ".join(o.get("aggregations") or []),
                                 "projection": row["aggregation"], "format": o.get("format") or "",
                                 "aggregate aware": "@aggregate_aware" in (o.get("select") or "").lower(),
                                 "reports": row["reports"]})
        if o["kind"] in ("filter", "condition"):
            filter_rows.append({"class": o["folder"], "filter": o["name"], "where": row["where"],
                                "tables": row["tables"],
                                "prompt": "@prompt" in (o.get("where") or "").lower(), "reports": row["reports"]})
        lov = raw.get("lov") or {}
        if lov or o.get("lov"):
            extra = {k: v for k, v in lov.items() if k != "name"}
            lov_rows.append({"LOV": lov.get("name") or o.get("lov"), "object": o["name"], "class": o["folder"],
                             "settings": ", ".join(f"{k}={v}" for k, v in extra.items())})
        for n in o.get("bo_functions") or []:
            d = n.get("detail") or {}
            fn_rows.append({"object": o["name"], "function": n["function"],
                            "detail": d.get("label") or " | ".join(d.get("candidates") or []) or
                            json.dumps(d)[:200], "rule": n.get("rule_id") or ""})

    classes = defaultdict(Counter)
    for o in objs:
        classes[o["folder"] or "(root)"][_kind(o)] += 1
    class_rows = [{"class": k, "depth": k.count("\\") + 1, **dict(v), "total": sum(v.values())}
                  for k, v in sorted(classes.items())]

    prompt_rows = [{"prompt": p["name"], "source": "Business Layer parameter", "data type": p.get("datatype") or "",
                    "multi": p.get("multi"), "optional": p.get("optional"),
                    "default": json.dumps(p.get("default")) if p.get("default") is not None else "",
                    "bound object": by_id.get((p.get("bound_object") or ":").split(":", 1)[1], {}).get("name", "")}
                   for p in sir["semantic"]["prompts"]]
    seen_prompts = {p["prompt"].lower() for p in prompt_rows}
    for f in fn_rows:
        if f["function"].lower() == "@prompt" and f["detail"].lower() not in seen_prompts:
            seen_prompts.add(f["detail"].lower())
            prompt_rows.append({"prompt": f["detail"], "source": f"@Prompt in object {f['object']}",
                                "data type": "", "multi": None, "optional": None, "default": "",
                                "bound object": f["object"]})
    hier_rows = [{"hierarchy": h["name"], "levels": " › ".join(by_id.get(x.split(":", 1)[1], {}).get("name", x)
                                                              for x in h["levels"])}
                 for h in sir["semantic"]["hierarchies"]]
    sec_rows = [{"profile": s["name"], "type": s.get("kind") or "", "table": s.get("target") or "",
                 "restriction": s.get("expression") or "", "groups": s.get("groups")}
                for s in sir["semantic"]["security"]]

    # ---------- lineage (column level)
    lineage_rows = []
    for o in objs:
        reps = sorted(usage.get(o["bo_id"], set())) or [""]
        for col in obj_cols[o["bo_id"]] or [""]:
            t, _, c = col.partition(".")
            uc = (mapping.get(t) or {}).get("uc_table") or ""
            for r in reps:
                lineage_rows.append({"report": r, "object": o["name"], "type": _kind(o), "class": o["folder"],
                                     "BO table": t, "BO column": c,
                                     "Unity Catalog": f"{uc}.{c.lower()}" if uc and c else uc})
    for v in var_rows:
        for ref in [x.strip() for x in v["references"].split(",") if x.strip()]:
            lineage_rows.append({"report": v["report"], "object": f"{v['variable']} (variable)",
                                 "type": "Report variable", "class": "", "BO table": "", "BO column": "",
                                 "Unity Catalog": f"uses [{ref}]"})

    counts = {
        "tables": sum(1 for t in tables.values() if t["kind"] == "table"),
        "aliases": sum(1 for t in tables.values() if t["kind"] == "alias"),
        "derived tables": sum(1 for t in tables.values() if t["kind"] == "derived"),
        "columns": len(col_rows), "joins": len(joins), "contexts": len(contexts),
        "classes": len(class_rows),
        "dimensions": sum(o["kind"] == "dimension" for o in objs),
        "details": sum(o["kind"] in ("attribute", "detail") for o in objs),
        "measures": sum(o["kind"] == "measure" for o in objs),
        "filters": sum(o["kind"] in ("filter", "condition") for o in objs),
        "LOVs": len(lov_rows), "prompts": len(prompt_rows), "hierarchies": len(hier_rows),
        "security profiles": len(sec_rows), "reports": len(rep_rows), "data providers": len(dp_rows),
        "SQL statements": len(stmt_rows), "report variables": len(var_rows), "report blocks": len(block_rows),
        "@functions": len(fn_rows),
    }

    a = {
        "universe": {"name": u.get("name") or "", "id": u.get("id") or "", "cuid": u.get("cuid") or "",
                     "type": (u.get("type") or "").upper(), "description": u.get("description") or "",
                     "connection": (u.get("connection") or {}).get("name") or "",
                     "engine": (u.get("connection") or {}).get("engine") or "",
                     "dialect": sir["universe"]["dialect"] or "", "qualifier": sir["universe"]["qualifier"] or ""},
        "source": {"system": (man.get("source_system") or {}).get("version") or "",
                   "extractor": man.get("extractor") or "", "extracted_at": man.get("extracted_at") or "",
                   "methods": man.get("extraction_methods") or {}, "tool": ext.get("tool") or "",
                   "files": ext.get("files") or [], "layers_found": ext.get("layers_found"),
                   "layers_missing": ext.get("layers_missing") or [], "import_warnings": ext.get("warnings") or []},
        "counts": counts,
        "tables": table_rows, "columns": col_rows, "joins": join_rows, "contexts": ctx_rows,
        "classes": class_rows, "objects": obj_rows, "measures": measure_rows, "filters": filter_rows,
        "lovs": lov_rows, "prompts": prompt_rows, "hierarchies": hier_rows, "security": sec_rows,
        "functions": fn_rows, "reports": rep_rows, "data_providers": dp_rows, "conditions": cond_rows,
        "statements": stmt_rows, "variables": var_rows, "blocks": block_rows, "lineage": lineage_rows,
        "usage_matrix": _usage_matrix(objs, sir["reports"], usage),
        "_graph": _graph_parts(sir, objs, obj_cols, obj_tables, usage, mapping, var_rows),
    }
    a["findings"] = _findings(a, sir, objs, by_name, obj_tables, usage, tables, joins, contexts, mapping)
    a["health"] = _health(a, objs, joins, contexts, usage, sir)
    a["insights"] = _insights(a)
    return a


# --------------------------------------------------------------------------- #
# usage matrix
# --------------------------------------------------------------------------- #
def _usage_matrix(objs, reports, usage) -> list[dict]:
    if not reports:
        return []
    rids = [r["bo_id"] for r in reports]
    rows = []
    for o in objs:
        row = {"object": o["name"], "type": _kind(o)}
        for rid in rids:
            row[rid] = "●" if rid in usage.get(o["bo_id"], set()) else ""
        row["reports"] = len(usage.get(o["bo_id"], set()))
        rows.append(row)
    return sorted(rows, key=lambda r: -r["reports"])


# --------------------------------------------------------------------------- #
# design checks
# --------------------------------------------------------------------------- #
def _graph_components(nodes: set, edges: list[tuple[str, str]]) -> int:
    parent = {n: n for n in nodes}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for a, b in edges:
        parent[find(a)] = find(b)
    return len({find(n) for n in nodes})


def _join_tables(j: dict) -> list[str]:
    """The tables a join connects: from its column pairs, else (complex joins) from TABLE.COLUMN references."""
    if j["pairs"]:
        return list(dict.fromkeys([j["pairs"][0][0][0].upper(), j["pairs"][0][1][0].upper()]))
    return list(dict.fromkeys(m.upper() for m in re.findall(r"\b([A-Za-z_][\w$#]*)\.[A-Za-z_][\w$#]*",
                                                                j["expression"] or "")))[:2]


def _join_edges(joins) -> list[tuple[str, str, dict]]:
    out = []
    for j in joins:
        ts = _join_tables(j)
        if len(ts) == 2:
            out.append((ts[0], ts[1], j))
    return out


def _many_one(a: str, b: str, card: str) -> tuple[str, str] | None:
    """(many side, one side) for a join a—b with BO cardinality like N-1, 1-N, 1-1, N-N."""
    c = (card or "").upper().replace(" ", "").replace("M", "N").replace(":", "-")
    if c in ("N-1", "N-0..1"):
        return a, b
    if c in ("1-N", "0..1-N"):
        return b, a
    return None


def _findings(a, sir, objs, by_name, obj_tables, usage, tables, joins, contexts, mapping) -> list[dict]:
    f = []
    # extraction completeness (universe documents)
    for w in a["source"]["import_warnings"]:
        f.append(_finding(w["severity"], "Extraction", w.get("code", ""), w["message"]))
    # parser findings
    for x in sir["findings"]:
        f.append(_finding(x["severity"], "SQL", ", ".join(x["subject_refs"]), x["message"],
                          "Check the SQL in BusinessObjects; it is kept as written."))

    # descriptions
    nodesc = [o["name"] for o in objs if not pv.approved_value(o["description"])]
    if nodesc:
        f.append(_finding("warning", "Business Layer", f"{len(nodesc)} objects",
                          f"No description: {', '.join(nodesc[:12])}{' …' if len(nodesc) > 12 else ''}",
                          "Write descriptions in the universe or approve LLM proposals in 3 · Enrich."))
    hidden = [o["name"] for o in objs if o.get("hidden")]
    if hidden:
        f.append(_finding("info", "Business Layer", f"{len(hidden)} hidden objects", ", ".join(hidden[:15]),
                          "Hidden objects are still exported; decide whether they belong in the model."))
    inactive = [o["name"] for o in objs if (o.get("state") or "Active").lower() not in ("active", "")]
    if inactive:
        f.append(_finding("warning", "Business Layer", f"{len(inactive)} deprecated or inactive objects",
                          ", ".join(inactive[:15]), "Leave them out of the governed model."))
    # duplicate names / definitions
    for name, group in by_name.items():
        if len(group) > 1:
            f.append(_finding("warning", "Business Layer", group[0]["name"],
                              f"Same name in {len(group)} places: " + ", ".join(o["folder"] for o in group),
                              "Rename or merge; agents and Ossie need one meaning per name."))
    defs = defaultdict(list)
    for o in objs:
        if o["kind"] not in ("filter", "condition") and o.get("select"):
            defs[(_norm_sql(o.get("select")), _norm_sql(o.get("where")))].append(o["name"])
    for (sel, _), names in defs.items():
        if len(set(names)) > 1:
            f.append(_finding("info", "Business Layer", " = ".join(names),
                              f"Identical definition ({sel[:80]}).", "Keep one governed object; make the others synonyms."))
    # measures
    for o in objs:
        if o["kind"] == "measure" and not o.get("aggregations") and (o.get("projection") or "None") == "None":
            f.append(_finding("warning", "Business Layer", o["name"], "Measure has neither a SQL aggregate nor a "
                              "projection function, so its aggregation is undefined.", "Set the projection."))
        if o["kind"] == "measure" and o.get("where"):
            f.append(_finding("info", "Business Layer", o["name"], "Measure carries its own WHERE clause "
                              f"({o['where'][:70]}); it becomes a filtered metric.", ""))
    # objects on tables the Data Foundation doesn't list
    if tables and any(t["kind"] for t in tables.values()) and sir["physical"]["joins"]:
        for o in objs:
            unknown = [t for t in obj_tables[o["bo_id"]] if t not in tables]
            if unknown:
                f.append(_finding("warning", "Business Layer", o["name"],
                                  f"Reads {', '.join(unknown)}, which the Data Foundation doesn't list.",
                                  "Check the object SQL or the Data Foundation export."))
    # tables
    if joins:
        joined = {t for x, y, _ in _join_edges(joins) for t in (x, y)}
        for name, t in tables.items():
            if name not in joined and t["kind"] != "derived":
                f.append(_finding("warning", "Data Foundation", name, "Not joined to any other table.",
                                  "Add the join, or confirm it is a stand-alone lookup."))
    used_tables = {t for ts in obj_tables.values() for t in ts}
    for name in tables:
        if name not in used_tables and not any(x.get("alias_of") == name for x in tables.values()):
            f.append(_finding("info", "Data Foundation", name, "No business object reads this table.",
                              "Candidate to leave out of the model."))
    unmapped = [r["table"] for r in a["tables"] if not r["Unity Catalog table"]]
    if unmapped:
        f.append(_finding("warning", "Mapping", f"{len(unmapped)} tables",
                          "Not mapped to Unity Catalog: " + ", ".join(unmapped[:12]),
                          "Add bo_table,uc_table rows to the mapping."))
    # joins
    nocard = [j["bo_id"] for j in joins if not (j["cardinality"] or {}).get("value")]
    if nocard:
        f.append(_finding("warning", "Data Foundation", ", ".join(nocard), "Join without cardinality.",
                          "Set the cardinality in the universe; the relationship direction is guessed otherwise."))
    if contexts:
        free = [j["bo_id"] for j in joins if not j["contexts"] and not j["shortcut"]]
        if free:
            f.append(_finding("warning", "Data Foundation", ", ".join(free), "Join is in no context.",
                              "Queries crossing contexts may not use it; add it to the right contexts."))
    for j in joins:
        if j.get("extra_predicates"):
            f.append(_finding("info", "Data Foundation", j["bo_id"], "Complex join: " + j["expression"][:90],
                              "Kept as a relationship with an extra condition."))
    # loops: independent cycles in the undirected join graph (shortcut joins excluded)
    e = [(x, y) for x, y, j in _join_edges(joins) if not j["shortcut"]]
    nodes = {t for p in e for t in p}
    loops = len(set(map(frozenset, e))) - len(nodes) + _graph_components(nodes, e) if nodes else 0
    if loops > 0:
        f.append(_finding("info" if contexts else "error", "Data Foundation", f"{loops} loop(s)",
                          f"The join graph has {loops} independent loop(s)" +
                          (f"; {len(contexts)} contexts resolve them." if contexts else " and no contexts."),
                          "" if contexts else "Add contexts or aliases, or queries return wrong rows."))
    # chasm and fan trap candidates
    measured = {t for o in objs if o["kind"] == "measure" for t in obj_tables[o["bo_id"]]}
    many_of = defaultdict(set)     # one-side table -> many-side tables
    for x, y, j in _join_edges(joins):
        mo = _many_one(x, y, (j["cardinality"] or {}).get("value"))
        if mo:
            many_of[mo[1]].add(mo[0])
    ctx_tables = [set(r["tables"].split(", ")) for r in a["contexts"]]
    # tables that are alternatives in one @Aggregate_Aware measure are aggregate navigation, not a trap
    aa_groups = [set(obj_tables[o["bo_id"]]) for o in objs
                 if "@aggregate_aware" in (o.get("select") or "").lower()]
    for one, manys in many_of.items():
        facts = sorted(t for t in manys if t in measured)
        pairs = [] if len(facts) < 2 else [(p, q) for i, p in enumerate(facts) for q in facts[i + 1:]
                                            if not any({p, q} <= g for g in aa_groups)]
        if pairs:
            open_ = [f"{p} + {q}" for p, q in pairs if any({p, q} <= c for c in ctx_tables) or not ctx_tables]
            f.append(_finding("warning" if open_ else "info", "Data Foundation", one,
                              f"Chasm trap candidate: {', '.join(facts)} each join to {one} (N-1) and have measures."
                              + (" Contexts separate them." if not open_ else f" Not separated: {', '.join(open_)}."),
                              "" if not open_ else "Put each fact in its own context."))
        if one in measured and manys:
            f.append(_finding("info", "Data Foundation", one,
                              f"Fan trap candidate: measures on {one} repeat when a query also uses "
                              f"{', '.join(sorted(manys))} (1-N).", "Aggregate before joining, or use a context."))
    # reports
    if sir["reports"]:
        unused = [o["name"] for o in objs if o["bo_id"] not in usage]
        if unused:
            f.append(_finding("info", "Reports", f"{len(unused)} objects",
                              "Not used by any report in this bundle: " + ", ".join(unused[:15]) +
                              (" …" if len(unused) > 15 else ""), "Lower priority for migration."))
        for r in a["reports"]:
            if r["custom SQL"]:
                f.append(_finding("warning", "Reports", r["report"], "A data provider uses custom SQL, so it "
                                  "bypasses the universe.", "Review its SQL; it won't follow the governed model."))
            if r["refreshes (90d)"] == 0:
                f.append(_finding("info", "Reports", r["report"], "Not refreshed in 90 days.",
                                  "Candidate to retire instead of migrate."))
        for v in a["variables"]:
            if v["convertible"] in ("Unsupported", "Manual"):
                f.append(_finding("warning", "Reports", f"{v['report']} · {v['variable']}",
                                  f"Variable {v['formula'][:70]} is {v['convertible'].lower()}: {v['note']}", ""))
    order = {"error": 0, "warning": 1, "info": 2}
    return sorted(f, key=lambda x: (order.get(x["severity"], 3), x["area"]))


def _health(a, objs, joins, contexts, usage, sir) -> dict:
    checks = []

    def add(name, n, d, why):
        if d:
            checks.append({"check": name, "passed": n, "total": d, "pct": _pct(n, d), "why": why})
    add("Objects with a description", sum(1 for o in objs if pv.approved_value(o["description"])), len(objs),
        "Business meaning carried into Ossie and agents.")
    add("Objects whose SQL parses", sum(1 for o in objs if not o.get("parse_errors")), len(objs),
        "Needed to convert to Databricks SQL.")
    add("Tables mapped to Unity Catalog", sum(1 for r in a["tables"] if r["Unity Catalog table"]), len(a["tables"]),
        "Ossie sources point at real tables.")
    add("Joins with a cardinality", sum(1 for j in joins if (j["cardinality"] or {}).get("value")), len(joins),
        "Relationship direction is known.")
    if contexts:
        add("Joins in a context", sum(1 for j in joins if j["contexts"] or j["shortcut"]), len(joins),
            "Loops are resolved explicitly.")
    if sir["reports"]:
        add("Objects used by reports", sum(1 for o in objs if o["bo_id"] in usage), len(objs),
            "Content that is actually consumed.")
        sts = a["statements"]
        add("Report SQL that parses", sum(1 for s in sts if s["parses"]), len(sts), "Needed for reconciliation.")
    missing = a["source"]["layers_missing"]
    if a["source"]["layers_found"] is not None:
        add("Universe layers supplied", 2 - len(missing), 2, "Business Layer and Data Foundation.")
    score = round(sum(c["pct"] for c in checks) / len(checks)) if checks else 0
    return {"score": score, "grade": "Good" if score >= 85 else "Fair" if score >= 65 else "Needs work",
            "checks": checks}


def _insights(a) -> list[str]:
    c, out = a["counts"], []
    if a["source"]["layers_missing"]:
        out.append(f"Only part of the universe was supplied: {', '.join(a['source']['layers_missing'])} missing, "
                   "so joins and contexts below are empty or inferred.")
    if c["measures"]:
        aa = sum(1 for m in a["measures"] if m["aggregate aware"])
        filt = sum(1 for m in a["measures"] if m["where"])
        out.append(f"{_n(c['measures'], 'measure')}: {filt} with their own filter, {aa} with @Aggregate_Aware "
                   "(aggregate tables).")
    if a["reports"]:
        top = sorted(a["usage_matrix"], key=lambda r: -r["reports"])[:3]
        out.append("Most used objects: " + ", ".join(f"{r['object']} ({r['reports']} reports)" for r in top) + ".")
        busiest = sorted(a["reports"], key=lambda r: -(r["refreshes (90d)"] or 0))[:1]
        if busiest and busiest[0]["refreshes (90d)"]:
            out.append(f"Busiest report: {busiest[0]['name']} ({busiest[0]['refreshes (90d)']} refreshes, "
                       f"{busiest[0]['users (90d)']} users in 90 days).")
        conv = Counter(v["convertible"] for v in a["variables"])
        if conv:
            out.append(f"{c['report variables']} report variables: " +
                       ", ".join(f"{n} {k.lower()}" for k, n in conv.most_common()) + ".")
    else:
        out.append("No Web Intelligence reports in this upload: usage, report lineage and calculations come from "
                   "an extract bundle.")
    if c["aliases"] or c["derived tables"]:
        aliases = f"{c['aliases']} alias" + ("" if c["aliases"] == 1 else "es")
        out.append(f"Data Foundation has {aliases} and {_n(c['derived tables'], 'derived table')} "
                   "(loop resolution and SQL-defined tables).")
    sev = Counter(x["severity"] for x in a["findings"])
    out.append(f"{_n(sev.get('error', 0), 'error')}, {_n(sev.get('warning', 0), 'warning')} and "
               f"{_n(sev.get('info', 0), 'note')} in the design checks.")
    return out


# --------------------------------------------------------------------------- #
# lineage diagram (components/lineage_graph)
# --------------------------------------------------------------------------- #
def _graph_parts(sir, objs, obj_cols, obj_tables, usage, mapping, var_rows) -> dict:
    """Nodes and column edges for the whole universe; lineage_graph() cuts out a focus."""
    nodes, cedges = {}, []
    phys = {t["name"]: t for t in sir["physical"]["tables"]}

    def node(nid, name, schema, kind, columns, comment=""):
        nodes.setdefault(nid, {"id": nid, "name": name, "schema": schema, "kind": kind, "owner": "",
                               "comment": comment[:300], "tags": [], "columns": columns, "root": False,
                               "in_model": False, "cls": None, "expanded": {"up": True, "down": True}})
        return nodes[nid]

    used_tables = {t for ts in obj_tables.values() for t in ts}
    for name in sorted(set(phys) | used_tables):
        t = phys.get(name) or {"kind": "table", "columns": []}
        cols = {c["name"]: c.get("source_type") or "" for c in t["columns"]}
        for oid, cs in obj_cols.items():
            for c in cs:
                tb, _, cn = c.partition(".")
                if tb == name and cn not in cols:
                    cols[cn] = ""
        kind = {"alias": "BO alias", "derived": "BO derived table"}.get(t["kind"], "BO table")
        logic = None
        comment = f"Alias of {t['alias_of']}" if t.get("alias_of") else (t.get("sql") or "")
        node(f"df:{name}", name, "Data Foundation", kind,
             [{"name": c, "type": ty, **({"logic": logic} if logic else {})} for c, ty in cols.items()], comment)
        uc = (mapping.get(name) or {}).get("uc_table")
        if uc:
            ucc = (mapping.get(name) or {}).get("uc_columns") or {}
            parts = uc.split(".")
            node(f"uc:{uc}", parts[-1], ".".join(parts[:-1]),
                 "Placeholder source" if uc.startswith(PLACEHOLDER) else "Unity Catalog table",
                 [{"name": k, "type": v} for k, v in ucc.items()])
            for c in cols:
                if c.lower() in {k.lower() for k in ucc}:
                    cedges.append({"source": f"uc:{uc}", "scol": c.lower(), "target": f"df:{name}", "tcol": c})
        if t.get("alias_of"):
            base = t["alias_of"]
            for c in cols:
                cedges.append({"source": f"df:{base}", "scol": c, "target": f"df:{name}", "tcol": c})
        for dep in t.get("depends_on") or []:
            if dep in phys:
                for c in cols:
                    if c in {x["name"] for x in phys[dep]["columns"]}:
                        cedges.append({"source": f"df:{dep}", "scol": c, "target": f"df:{name}", "tcol": c})
    by_folder = defaultdict(list)
    for o in objs:
        by_folder[o["folder"] or "(root)"].append(o)
    for folder, group in by_folder.items():
        cols = []
        for o in group:
            steps = [f"Select: {o['select']}"] if o.get("select") else []
            if o.get("where"):
                steps.append(f"Where: {o['where']}")
            if o.get("projection") and o["projection"] != "None":
                steps.append(f"Projection: {o['projection']}")
            cols.append({"name": o["name"], "type": o.get("source_datatype") or "",
                         "logic": {"summary": f"{_kind(o)} in class {folder}.",
                                   "comment": pv.approved_value(o["description"]) or "", "steps": steps,
                                   "sources": obj_cols[o["bo_id"]], "formula": "\n".join(
                                       x for x in (o.get("select"), o.get("where") and f"WHERE {o['where']}") if x),
                                   "origin": "SAP BO Business Layer"}})
            for c in obj_cols[o["bo_id"]]:
                tb, _, cn = c.partition(".")
                cedges.append({"source": f"df:{tb}", "scol": cn, "target": f"bl:{folder}", "tcol": o["name"]})
        node(f"bl:{folder}", folder.split("\\")[-1], "Business Layer · " + folder, "BO class", cols)
    folder_of = {o["bo_id"]: o["folder"] or "(root)" for o in objs}
    name_of = {o["name"].lower(): o for o in objs}
    vars_by_report = defaultdict(list)
    for v in var_rows:
        vars_by_report[v["report"]].append(v)
    for r in sir["reports"]:
        rid = r["bo_id"]
        cols = [{"name": o["name"], "type": o.get("source_datatype") or ""} for o in objs
                if rid in usage.get(o["bo_id"], set())]
        for oid in [o["bo_id"] for o in objs if rid in usage.get(o["bo_id"], set())]:
            o = next(x for x in objs if x["bo_id"] == oid)
            cedges.append({"source": f"bl:{folder_of[oid]}", "scol": o["name"], "target": f"rpt:{rid}",
                           "tcol": o["name"]})
        for v in vars_by_report.get(rid, []):
            cols.append({"name": v["variable"], "type": "decimal" if v["qualification"] == "Measure" else "string",
                         "logic": {"summary": f"Report variable ({v['qualification']}, {v['kind'] or 'formula'}).",
                                   "steps": [v["note"]] if v["note"] else [], "formula": v["formula"],
                                   "sources": [], "origin": f"Web Intelligence report {rid}"}})
            for ref in [x.strip() for x in v["references"].split(",") if x.strip()]:
                o = name_of.get(ref.lower())
                if o:
                    cedges.append({"source": f"bl:{folder_of[o['bo_id']]}", "scol": o["name"],
                                   "target": f"rpt:{rid}", "tcol": v["variable"]})
        node(f"rpt:{rid}", r["name"], r.get("folder") or "Web Intelligence", "Webi report", cols)
    cedges = [e for e in cedges if e["source"] in nodes and e["target"] in nodes]
    uniq = {(e["source"], e["scol"].lower(), e["target"], e["tcol"].lower()): e for e in cedges}
    return {"nodes": nodes, "col_edges": list(uniq.values())}


def focus_options(a: dict) -> list[tuple[str, str]]:
    """(node id, label) pairs to centre the lineage diagram on."""
    n = a["_graph"]["nodes"]
    order = {"Webi report": 0, "BO class": 1, "BO table": 2, "BO alias": 2, "BO derived table": 2}
    items = sorted(n.values(), key=lambda x: (order.get(x["kind"], 3), x["name"]))
    return [(x["id"], f"{x['kind']}: {x['name']}") for x in items]


def lineage_graph(a: dict, focus: str | None = None, max_nodes: int = 60) -> dict:
    parts = a["_graph"]
    nodes, ce = parts["nodes"], parts["col_edges"]
    keep = set(nodes)
    if focus and focus in nodes:
        up, down = defaultdict(set), defaultdict(set)
        for e in ce:
            down[e["source"]].add(e["target"])
            up[e["target"]].add(e["source"])
        keep = {focus}
        for adj in (up, down):
            todo = [focus]
            while todo:
                x = todo.pop()
                for y in adj[x]:
                    if y not in keep:
                        keep.add(y)
                        todo.append(y)
    truncated = len(keep) > max_nodes
    if truncated:
        rank = {"Webi report": 0, "BO class": 1}
        keep = set(sorted(keep, key=lambda i: (i != focus, rank.get(nodes[i]["kind"], 2), i))[:max_nodes])
    out_nodes = [dict(nodes[i], root=(i == focus)) for i in nodes if i in keep]
    out_ce = [e for e in ce if e["source"] in keep and e["target"] in keep]
    pair = Counter((e["source"], e["target"]) for e in out_ce)
    edges = [{"id": f"{s}->{t}", "source": s, "target": t, "events": n, "last": ""} for (s, t), n in pair.items()]
    return {"graph": {"nodes": out_nodes, "edges": edges, "col_edges": out_ce}, "truncated": truncated}


# --------------------------------------------------------------------------- #
# downloads
# --------------------------------------------------------------------------- #
SHEETS = ("tables", "columns", "joins", "contexts", "classes", "objects", "measures", "filters", "lovs", "prompts",
          "hierarchies", "security", "functions", "reports", "data_providers", "conditions", "statements",
          "variables", "blocks", "usage_matrix", "lineage", "findings")


def to_json(a: dict) -> str:
    return json.dumps({k: v for k, v in a.items() if not k.startswith("_")}, indent=2, default=str)


def to_csv_zip(a: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for s in SHEETS:
            rows = a.get(s) or []
            if not rows:
                continue
            cols = list(dict.fromkeys(k for r in rows for k in r))
            out = io.StringIO()
            w = csv.DictWriter(out, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
            z.writestr(f"{s}.csv", out.getvalue())
        z.writestr("summary.md", to_markdown(a))
    return buf.getvalue()


def to_markdown(a: dict) -> str:
    u, c, h = a["universe"], a["counts"], a["health"]
    lines = [f"# Metadata analysis: {u['name']}", "",
             f"Universe {u['type'] or ''} · connection {u['connection'] or 'n/a'} · dialect {u['dialect'] or 'n/a'}"
             + (f" · {u['engine']}" if u["engine"] else ""), ""]
    if u["description"]:
        lines += [u["description"], ""]
    lines += [f"**Metadata health: {h['score']}/100 ({h['grade']})**", "", "| Check | Passed | % |", "|---|---|---|"]
    lines += [f"| {x['check']} | {x['passed']}/{x['total']} | {x['pct']}% |" for x in h["checks"]]
    lines += ["", "## Inventory", "", "| Item | Count |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in c.items()]
    lines += ["", "## Highlights", ""] + [f"- {x}" for x in a["insights"]]
    lines += ["", "## Findings", "", "| Severity | Area | Item | Finding | Suggested action |", "|---|---|---|---|---|"]
    lines += [f"| {x['severity']} | {x['area']} | {x['item']} | {x['message'].replace('|', '/')} | "
              f"{x['action'].replace('|', '/')} |" for x in a["findings"]]
    return "\n".join(lines) + "\n"
