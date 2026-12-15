"""
Input metadata -> one normalized shape the rule engine works on, whatever the source:

    {"kind": "sap_bo" | "catalog" | "columns_csv" | "json", "name", "description", "dialect",
     "tables":  [{"id", "name", "schema", "source", "qualified", "description", "kind", "alias_of",
                  "row_count", "mapped", "role", "primary_key": [COL, ...],
                  "columns": [{"name", "type", "uc_type", "description", "pk", "nullable"}]}],
     "joins":   [{"id", "from_table", "from_columns", "to_table", "to_columns", "cardinality",
                  "expression", "shortcut", "outer", "extra"}],
     "objects": [{"id", "kind", "name", "folder", "description", "select", "where", "projection",
                  "datatype", "hidden", "parent", "tables", "columns", "table", "column", "bare_column",
                  "bo_functions", "format"}]}

Tables and joins come from every source; business objects (dimensions, details, measures, filters) only from SAP
BusinessObjects. Joins are always written many -> one (from = many side).
"""
from __future__ import annotations

import csv
import io
import json
import re
from collections import Counter

KINDS = {"sap_bo": "SAP BusinessObjects universe", "catalog": "Catalog model (Unity Catalog / database)",
         "columns_csv": "information_schema columns (CSV)", "json": "Metadata JSON"}
OBJECT_KINDS = ("dimension", "attribute", "measure", "filter")


def _blank(kind: str, name: str, description: str = "", dialect: str = "") -> dict:
    return {"kind": kind, "name": name or "model", "description": description or "", "dialect": dialect or "",
            "tables": [], "joins": [], "objects": []}


def _roles(meta: dict) -> None:
    """fact = only ever on the many side of a join; dimension = on the one side; entity = neither."""
    many = Counter(j["from_table"] for j in meta["joins"])
    one = Counter(j["to_table"] for j in meta["joins"])
    for t in meta["tables"]:
        if t.get("role"):
            continue
        t["role"] = "fact" if many[t["name"]] and not one[t["name"]] else "dimension" if one[t["name"]] else "entity"


def finish(meta: dict) -> dict:
    """Fill the derived bits every adapter shares (roles, counts, pk flags)."""
    for t in meta["tables"]:
        t.setdefault("primary_key", [])
        pk = {c.upper() for c in t["primary_key"]}
        for c in t["columns"]:
            c["pk"] = bool(c.get("pk")) or c["name"].upper() in pk
        if not t["primary_key"]:
            t["primary_key"] = [c["name"] for c in t["columns"] if c["pk"]]
        t["column_count"] = len(t["columns"])
    _roles(meta)
    by = {t["name"]: t for t in meta["tables"]}
    for t in meta["tables"]:
        t["joins_out"] = sum(j["from_table"] == t["name"] for j in meta["joins"])
        t["joins_in"] = sum(j["to_table"] == t["name"] for j in meta["joins"])
    for j in meta["joins"]:
        j["known_tables"] = j["from_table"] in by and j["to_table"] in by
    return meta


# --------------------------------------------------------------------------- SAP BusinessObjects
def from_bundle(b: dict) -> dict:
    """An extract bundle (or one universe of a universe-document import, which is a bundle too)."""
    from modules.sapbo import bo_sql

    u = b["universe"]
    dialect = (u.get("connection") or {}).get("dialect") or "oracle"
    df, bl = u.get("dataFoundation") or {}, u.get("businessLayer") or {}
    meta = _blank("sap_bo", u.get("name") or "universe", u.get("description") or "", dialect)
    mapping = {r["bo_table"].upper(): r for r in (b.get("mapping") or {}).get("tables", []) if r.get("bo_table")}
    for t in df.get("tables", []):
        name = t["name"].upper()
        m = mapping.get(name) or {}
        uc_cols = {k.upper(): v for k, v in (m.get("uc_columns") or {}).items()}
        qual = t.get("qualifier") or t.get("owner") or ""
        meta["tables"].append({
            "id": t.get("id") or name, "name": name, "schema": qual, "source": m.get("uc_table") or None,
            "qualified": f"{qual}.{name}" if qual else name, "description": t.get("description") or "",
            "kind": t.get("type") or "table", "alias_of": (t.get("aliasOf") or "").upper() or None,
            "row_count": t.get("rowCount"), "mapped": bool(m.get("uc_table")), "sql": t.get("sql"),
            "primary_key": [c.upper() for c in m.get("uc_primary_key") or []],
            "columns": [{"name": c["name"].upper(), "type": c.get("dataType") or "",
                         "uc_type": uc_cols.get(c["name"].upper()), "description": c.get("description") or "",
                         "nullable": c.get("nullable")} for c in t.get("columns", [])]})
    for j in df.get("joins", []):
        pairs, extra, err = bo_sql.join_pairs(j.get("expression") or "", dialect)
        if not pairs:
            continue
        lt, rt = pairs[0][0][0], pairs[0][1][0]
        lcols = [a[1] for a, c in pairs if a[0] == lt and c[0] == rt]
        rcols = [c[1] for a, c in pairs if a[0] == lt and c[0] == rt]
        card = (j.get("cardinality") or "").upper().replace(":", "-")
        frm, fc, to, tc = (rt, rcols, lt, lcols) if card in ("1-N", "1-M") else (lt, lcols, rt, rcols)
        meta["joins"].append({"id": j.get("id"), "from_table": frm, "from_columns": fc, "to_table": to,
                              "to_columns": tc, "cardinality": "1-1" if card == "1-1" else "N-1" if card else "",
                              "expression": j.get("expression"), "shortcut": bool(j.get("shortcut")),
                              "outer": bool(j.get("outer")), "extra": extra, "parse_error": err})
    for it in bl.get("items", []):
        kind = (it.get("type") or "").lower()
        if kind not in OBJECT_KINDS:
            continue
        path = it.get("path") or ""
        o = {"id": it.get("id"), "kind": kind, "name": it.get("name") or it.get("id"),
             "folder": path.split("\\", 1)[-1] if "\\" in path else path, "description": it.get("description") or "",
             "select": it.get("select") or "", "where": it.get("where") or "", "projection": it.get("projection") or "",
             "datatype": it.get("dataType") or "", "hidden": bool(it.get("hidden")), "parent": it.get("parent"),
             "format": (it.get("format") or {}).get("numberFormat"), "tables": [], "columns": [],
             "bare_column": False, "table": None, "column": None, "bo_functions": []}
        resolved, notes = bo_sql.resolve(o["select"] or o["where"], prompt_mode="param")
        o["bo_functions"] = sorted({n["function"] for n in notes})
        tree, _err = bo_sql.parse(resolved.replace(":", "__p_"), dialect) if resolved else (None, None)
        if tree is not None:
            cols = bo_sql.columns(tree)
            o["tables"] = list(dict.fromkeys(t for t, _ in cols))
            o["columns"] = [f"{t}.{c}" for t, c in cols]
            o["bare_column"] = bool(o["select"]) and bo_sql.is_bare_column(tree)
            o["aggregations"] = bo_sql.aggregations(tree)
        o["table"] = o["tables"][0] if len(o["tables"]) == 1 else None
        o["column"] = o["columns"][0].split(".", 1)[1] if o["bare_column"] and o["columns"] else None
        o["table_count"] = len(o["tables"])
        meta["objects"].append(o)
    return finish(meta)


# --------------------------------------------------------------------------- studio catalog model
def from_ontology(onto: dict) -> dict:
    """The studio's open model (built from Unity Catalog, a database file or an Ossie upload)."""
    o = onto.get("ontology", {})
    src = o.get("source") or {}
    meta = _blank("catalog", o.get("name") or "model", o.get("description") or "", src.get("dialect") or "")
    table_of = {}
    for cid, c in onto.get("classes", {}).items():
        tname = c.get("source_table") or cid
        table_of[cid] = tname
        fqn = c.get("source_fqn") or ""
        props = c.get("data_properties", {})
        ident = set(c.get("identifier") or [])
        cols = [{"name": p.get("source_column") or pid, "type": p.get("sql_type") or "",
                 "uc_type": None, "description": p.get("description") or "",
                 "pk": pid in ident or bool(p.get("identifier")), "nullable": not p.get("required", False)}
                for pid, p in props.items()]
        meta["tables"].append({
            "id": cid, "name": tname, "schema": ".".join(fqn.split(".")[:-1]) if fqn.count(".") else "",
            "source": fqn or tname, "qualified": fqn or tname, "description": c.get("description") or "",
            "kind": "table", "alias_of": None, "row_count": c.get("instance_count"), "mapped": True,
            "role": c.get("role") if c.get("role") in ("fact", "dimension") else None,
            "primary_key": [props[p].get("source_column", p) for p in c.get("identifier") or [] if p in props],
            "columns": cols, "class": cid})
    for pid, p in onto.get("object_properties", {}).items():
        j = p.get("join") or {}
        if not j.get("from") or p.get("cardinality") not in ("many-to-one", "one-to-one"):
            continue
        fr = [x.rsplit(".", 1) for x in j["from"]]
        to = [x.rsplit(".", 1) for x in j.get("to", [])]
        if not to or any(len(x) != 2 for x in fr + to):
            continue
        meta["joins"].append({"id": pid, "from_table": table_of.get(p.get("domain"), fr[0][0]),
                              "from_columns": [x[1] for x in fr], "to_table": table_of.get(p.get("range"), to[0][0]),
                              "to_columns": [x[1] for x in to],
                              "cardinality": "1-1" if p["cardinality"] == "one-to-one" else "N-1",
                              "expression": " AND ".join(f"{a}={b}" for a, b in zip(j["from"], j["to"])),
                              "shortcut": False, "outer": False, "extra": []})
    return finish(meta)


# --------------------------------------------------------------------------- information_schema CSV
_COLS = {"table_catalog": "catalog", "catalog": "catalog", "table_schema": "schema", "schema": "schema",
         "table_name": "table", "table": "table", "column_name": "column", "column": "column", "data_type": "type",
         "type": "type", "full_data_type": "type", "comment": "comment", "column_comment": "comment",
         "description": "comment", "is_nullable": "nullable", "nullable": "nullable", "is_primary_key": "pk",
         "primary_key": "pk", "ordinal_position": "pos"}


def from_columns_csv(text: str, name: str = "catalog") -> dict:
    """An export of information_schema.columns (Databricks, Snowflake, PostgreSQL ...): one row per column."""
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    if not rows:
        raise ValueError("the CSV has no rows")
    keys = {k: _COLS.get(k.strip().lower()) for k in rows[0]}
    if "table" not in keys.values() or "column" not in keys.values():
        raise ValueError("the CSV needs table_name and column_name columns (an information_schema.columns export)")
    tables: dict[str, dict] = {}
    for r in rows:
        v = {keys[k]: (r[k] or "").strip() for k in r if keys.get(k)}
        if not v.get("table") or not v.get("column"):
            continue
        fqn = ".".join(x for x in (v.get("catalog"), v.get("schema"), v["table"]) if x)
        t = tables.setdefault(fqn, {"id": fqn, "name": v["table"], "schema": v.get("schema") or "", "source": fqn,
                                    "qualified": fqn, "description": "", "kind": "table", "alias_of": None,
                                    "row_count": None, "mapped": True, "columns": []})
        t["columns"].append({"name": v["column"], "type": v.get("type") or "", "uc_type": None,
                             "description": v.get("comment") or "",
                             "pk": (v.get("pk") or "").lower() in ("true", "yes", "1", "y"),
                             "nullable": (v.get("nullable") or "yes").lower() not in ("no", "false", "0")})
    cats = Counter(fqn.split(".")[0] for fqn in tables if fqn.count(".") == 2)
    meta = _blank("columns_csv", cats.most_common(1)[0][0] if cats else name, "", "databricks")
    meta["tables"] = list(tables.values())
    return finish(meta)


# --------------------------------------------------------------------------- normalized JSON
def from_json(doc: dict) -> dict:
    """Metadata already in the normalized shape (any tool can export it). `tables` is required."""
    if not isinstance(doc, dict) or not isinstance(doc.get("tables"), list):
        raise ValueError("a metadata JSON needs a `tables` list")
    meta = _blank("json", doc.get("name") or "model", doc.get("description") or "", doc.get("dialect") or "")
    for t in doc["tables"]:
        cols = [c if isinstance(c, dict) else {"name": str(c)} for c in t.get("columns", [])]
        meta["tables"].append({"id": t.get("id") or t["name"], "name": t["name"], "schema": t.get("schema", ""),
                               "source": t.get("source") or t["name"], "qualified": t.get("source") or t["name"],
                               "description": t.get("description", ""), "kind": t.get("kind", "table"),
                               "alias_of": None, "row_count": t.get("row_count"), "mapped": True,
                               "role": t.get("role"), "primary_key": list(t.get("primary_key") or []),
                               "columns": [{"name": c["name"], "type": c.get("type", ""), "uc_type": None,
                                            "description": c.get("description", ""), "pk": bool(c.get("pk")),
                                            "nullable": c.get("nullable", True)} for c in cols]})
    for i, j in enumerate(doc.get("joins") or []):
        meta["joins"].append({"id": j.get("id") or f"J{i + 1}", "from_table": j["from_table"],
                              "from_columns": list(j["from_columns"]), "to_table": j["to_table"],
                              "to_columns": list(j["to_columns"]), "cardinality": j.get("cardinality", "N-1"),
                              "expression": j.get("expression", ""), "shortcut": bool(j.get("shortcut")),
                              "outer": bool(j.get("outer")), "extra": []})
    meta["objects"] = [dict(o) for o in doc.get("objects") or []]
    for o in meta["objects"]:
        o.setdefault("kind", "dimension")
        o.setdefault("tables", [])
        o.setdefault("table_count", len(o["tables"]))
    return finish(meta)


# --------------------------------------------------------------------------- uploads
def load_upload(name: str, data: bytes) -> list[dict]:
    """Uploaded file -> list of metadata (a universe-document zip can hold several universes)."""
    low = name.lower()
    if low.endswith(".csv"):
        return [from_columns_csv(data.decode("utf-8-sig"), re.sub(r"\.csv$", "", name, flags=re.I))]
    if low.endswith(".json"):
        doc = json.loads(data.decode("utf-8-sig"))
        if isinstance(doc, dict) and "universe" in doc and "manifest" in doc:
            from modules.sapbo import bundle as bb
            return [from_bundle(bb._check(doc))]
        return [from_json(doc)]
    if low.endswith((".yaml", ".yml")):
        import yaml
        doc = yaml.safe_load(data.decode("utf-8-sig"))
        if isinstance(doc, dict) and "classes" in doc:
            return [from_ontology(doc)]
        return [from_json(doc)]
    if low.endswith((".zip", ".pdf", ".txt")):
        from modules.sapbo import bundle as bb
        from modules.sapbo import pdf_import
        if low.endswith(".zip"):
            try:
                return [from_bundle(bb.load_zip(data))]
            except (bb.BundleError, KeyError, ValueError):
                pass
        imp = pdf_import.from_files([(name, data)])
        out = [from_bundle(u["bundle"]) | {"name": u["name"]} for u in imp["universes"] if u.get("layers")]
        if not out:
            raise ValueError(f"{name}: no extract bundle or universe documents found in it")
        return out
    raise ValueError(f"{name}: upload a .zip (SAP BO bundle or universe documents), .csv (information_schema "
                     "columns), .json (metadata) or .yaml (studio ontology)")


def summary(meta: dict) -> dict:
    return {"source": KINDS.get(meta["kind"], meta["kind"]), "name": meta["name"], "tables": len(meta["tables"]),
            "columns": sum(len(t["columns"]) for t in meta["tables"]), "joins": len(meta["joins"]),
            **{f"{k}s": sum(o["kind"] == k for o in meta["objects"]) for k in OBJECT_KINDS}}
