"""
Lineage explorer for the 🧬 Lineage tab: tables and views upstream and downstream of one table, with
their columns, owners, tags and column-level lineage.

Two sources, same output shape (see build_graph):
  explore_uc()   — live Unity Catalog: system.access.table_lineage / column_lineage + information_schema
  from_model()   — the lineage saved in the model at build time (onto["lineage"]), for SQLite / local runs

Graph shape sent to components/lineage_graph:
  nodes     : [{id, name, schema, kind, owner, tags:[{k, v}], comment, columns:[{name, type}],
                root, in_model, cls, expanded:{up, down}}]
  edges     : [{id, source, target, events, last}]
  col_edges : [{source, scol, target, tcol, events}]
"""
from __future__ import annotations

from collections import defaultdict

from . import field_logic as fl

TIME_RANGES = {"Last 30 days": 30, "Last 90 days": 90, "Last 6 months": 180, "Last year": 365}
DIRECTIONS = ("Both", "Upstream", "Downstream")
MAX_NODES = 60

# information_schema.tables.table_type -> the label shown above a card
KIND = {"MANAGED": "Table", "EXTERNAL": "Table", "TABLE": "Table", "FOREIGN": "Foreign table",
        "VIEW": "View", "MATERIALIZED_VIEW": "Materialized view", "STREAMING_TABLE": "Streaming table",
        "METRIC_VIEW": "Metric view"}


def _in(values, prefix="p"):
    params = {f"{prefix}{i}": v for i, v in enumerate(values)}
    return ", ".join(f":{k}" for k in params), params


def _bq(name: str) -> str:
    return "`" + str(name).replace("`", "``") + "`"


def _norm(fq: str) -> str:
    return str(fq or "").strip().lower()


# --------------------------------------------------------------------------- #
# Live Unity Catalog
# --------------------------------------------------------------------------- #
def _hop(run, tables: list[str], days: int, direction: str) -> list[dict]:
    """One hop of table lineage around `tables`. direction: up | down | both."""
    if not tables:
        return []
    marks, params = _in(tables)
    params["d"] = int(days)
    conds = []
    if direction in ("up", "both"):
        conds.append(f"lower(target_table_full_name) IN ({marks})")
    if direction in ("down", "both"):
        conds.append(f"lower(source_table_full_name) IN ({marks})")
    df = run(
        "SELECT lower(source_table_full_name) AS src, lower(target_table_full_name) AS tgt, "
        "first(source_type) AS src_type, first(target_type) AS tgt_type, "
        "COUNT(*) AS events, CAST(MAX(event_time) AS STRING) AS last_seen "
        "FROM system.access.table_lineage "
        "WHERE event_date >= date_sub(current_date(), :d) "
        "AND source_table_full_name IS NOT NULL AND target_table_full_name IS NOT NULL "
        "AND source_table_full_name <> target_table_full_name "
        f"AND ({' OR '.join(conds)}) GROUP BY 1, 2", params)
    return df.to_dict("records")


def _walk(run, root: str, direction: str, depth: int, days: int, expanded: dict) -> tuple[dict, list[str]]:
    """Breadth-first walk. Returns ({(src, tgt): edge}, warnings)."""
    edges: dict[tuple, dict] = {}
    warnings: list[str] = []
    seen = {root}

    def add(rows):
        for r in rows:
            edges[(r["src"], r["tgt"])] = r

    for d in (["up"] if direction == "Upstream" else ["down"] if direction == "Downstream" else ["up", "down"]):
        frontier = [root]
        for _ in range(max(1, int(depth))):
            rows = _hop(run, frontier, days, d)
            add(rows)
            nxt = {r["src"] if d == "up" else r["tgt"] for r in rows} - seen
            seen |= nxt
            frontier = sorted(nxt)
            if not frontier or len(seen) >= MAX_NODES:
                if len(seen) >= MAX_NODES:
                    warnings.append(f"Stopped at {MAX_NODES} tables. Lower the depth or start from another table.")
                break
    # one extra hop for every card the user expanded with its ⊕ buttons
    for d in ("up", "down"):
        more = sorted(t for t, dirs in expanded.items() if d in dirs)
        if more:
            add(_hop(run, more, days, d))
    return edges, warnings


def _metadata(run, tables: list[str]) -> tuple[dict, list[str]]:
    """Type, owner, comment, columns and tags per table, read from each catalog's information_schema."""
    meta = {t: {"columns": [], "tags": []} for t in tables}
    warnings = []
    by_cat = defaultdict(list)
    for t in tables:
        parts = t.split(".")
        if len(parts) == 3:
            by_cat[parts[0]].append(parts)
    for cat, items in by_cat.items():
        pairs = sorted({(s, n) for _, s, n in items})
        conds = " OR ".join(f"(lower(table_schema) = :s{i} AND lower(table_name) = :n{i})"
                            for i in range(len(pairs)))
        params = {}
        for i, (s, n) in enumerate(pairs):
            params[f"s{i}"], params[f"n{i}"] = s, n
        key = lambda s, n: f"{cat}.{s}.{n}".lower()  # noqa: E731

        def query(view: str, cols: str, where: str, order: str = ""):
            """Read <catalog>.information_schema.<view>; when the catalog has none (dropped catalog, foreign or
            shared catalog, hive_metastore) fall back to system.information_schema, which spans every catalog."""
            try:
                return run(f"SELECT {cols} FROM {_bq(cat)}.information_schema.{view} WHERE {where} {order}", params)
            except Exception as first:  # noqa: BLE001
                try:
                    return run(f"SELECT {cols} FROM system.information_schema.{view} "
                               f"WHERE lower(table_catalog) = :cat AND ({where}) {order}", params | {"cat": cat.lower()})
                except Exception:  # noqa: BLE001
                    raise first from None

        found, failed = set(), []
        try:
            df = query("tables", "lower(table_schema) AS s, lower(table_name) AS n, table_type, table_owner, comment",
                       conds)
            for r in df.to_dict("records"):
                m = meta.get(key(r["s"], r["n"]))
                if m is not None:
                    found.add(key(r["s"], r["n"]))
                    m.update(kind=KIND.get(str(r.get("table_type") or "").upper(),
                                           str(r.get("table_type") or "Table").replace("_", " ").title()),
                             owner=r.get("table_owner") or "", comment=r.get("comment") or "")
        except Exception as e:  # noqa: BLE001
            failed.append(f"table details ({_short(e)})")
        try:
            df = query("columns", "lower(table_schema) AS s, lower(table_name) AS n, column_name, data_type, comment",
                       conds, "ORDER BY s, n, ordinal_position")
            for r in df.to_dict("records"):
                m = meta.get(key(r["s"], r["n"]))
                if m is not None:
                    found.add(key(r["s"], r["n"]))
                    m["columns"].append({"name": r["column_name"], "type": str(r.get("data_type") or ""),
                                         "comment": str(r.get("comment") or "")})
        except Exception as e:  # noqa: BLE001
            failed.append(f"columns ({_short(e)})")
        if failed:
            warnings.append(f"Catalog {cat}: couldn't read {' or '.join(failed)}. Its tables are shown without "
                            "columns.")
        else:
            gone = sorted(f"{cat}.{s}.{n}" for s, n in pairs if key(s, n) not in found)
            if gone:
                for t in gone:
                    meta[t.lower()]["missing"] = True
                warnings.append(f"Lineage history mentions {len(gone)} table(s) that no longer exist or that you "
                                f"can't see ({', '.join(gone[:4])}{'…' if len(gone) > 4 else ''}); they are shown "
                                "without columns.")
        try:
            df = run(f"SELECT lower(schema_name) AS s, lower(table_name) AS n, tag_name, tag_value "
                     f"FROM {_bq(cat)}.information_schema.table_tags WHERE "
                     + conds.replace("table_schema", "schema_name"), params)
            for r in df.to_dict("records"):
                m = meta.get(key(r["s"], r["n"]))
                if m is not None:
                    m["tags"].append({"k": r["tag_name"], "v": r.get("tag_value") or ""})
        except Exception:  # noqa: BLE001  (tags are optional)
            pass
    return meta, warnings


def _short(e: Exception) -> str:
    msg = str(e).splitlines()[0]
    if "TABLE_OR_VIEW_NOT_FOUND" in msg or "NO_SUCH_CATALOG" in msg:
        return "the catalog has no information_schema: it was dropped, or it is a foreign, shared or "\
               "hive_metastore catalog you can't read"
    return msg[:120]


def is_gold(table: str) -> bool:
    parts = table.split(".")
    return len(parts) == 3 and "gold" in parts[1]


def is_derived(table: str, edges) -> bool:
    """Tables whose fields get an ⓘ explanation: gold-layer tables (always) and anything built from other
    tables (when the app finds how)."""
    return is_gold(table) or any(e["tgt"] == table for e in edges)


def _definitions(run, tables: list[str], days: int) -> tuple[dict, list[str]]:
    """{table: (SQL that builds it, where it came from)}: view definitions from information_schema.views,
    else the last statement that wrote the table (table_lineage.statement_id -> system.query.history)."""
    out, warnings = {}, []
    by_cat = defaultdict(list)
    for t in tables:
        if len(t.split(".")) == 3:
            by_cat[t.split(".")[0]].append(t.split("."))
    for cat, items in by_cat.items():
        conds = " OR ".join(f"(lower(table_schema) = :s{i} AND lower(table_name) = :n{i})" for i in range(len(items)))
        params = {}
        for i, (_, sch, n) in enumerate(items):
            params[f"s{i}"], params[f"n{i}"] = sch, n
        try:
            df = run(f"SELECT lower(table_schema) AS s, lower(table_name) AS n, view_definition "
                     f"FROM {_bq(cat)}.information_schema.views WHERE {conds}", params)
            for r in df.to_dict("records"):
                if r.get("view_definition"):
                    out[f"{cat}.{r['s']}.{r['n']}".lower()] = (str(r["view_definition"]), "View definition")
        except Exception:  # noqa: BLE001  (no views in this catalog, or no access)
            pass
    rest = [t for t in tables if t not in out]
    if not rest:
        return out, warnings
    marks, params = _in(rest)
    params["d"] = int(days)
    try:
        df = run(
            "WITH w AS (SELECT lower(target_table_full_name) AS t, max_by(statement_id, event_time) AS sid "
            "FROM system.access.table_lineage WHERE event_date >= date_sub(current_date(), :d) "
            f"AND statement_id IS NOT NULL AND lower(target_table_full_name) IN ({marks}) GROUP BY 1) "
            "SELECT w.t, h.statement_text FROM w JOIN system.query.history h ON h.statement_id = w.sid", params)
        redacted = False
        for r in df.to_dict("records"):
            txt = str(r.get("statement_text") or "")
            if txt.strip().lower() == "<redacted>":
                redacted = True
            elif txt:
                out[r["t"]] = (txt, "The statement that last wrote this table")
        if redacted:
            warnings.append("Some table definitions are redacted in query history (only account admins and "
                            "members of databricks_pii_access can read query text), so their fields are explained "
                            "from column lineage only.")
    except Exception as e:  # noqa: BLE001
        warnings.append(f"Field explanations use column lineage only: the SQL that builds the tables could not be "
                        f"read ({str(e)[:120]}). Needs SELECT on system.query.history.")
    return out, warnings


def attach_logic(graph: dict, definitions: dict, derived: set, model_logic: dict | None = None) -> None:
    """Give every column of a derived table a `logic` explanation for the ⓘ button."""
    model_logic = model_logic or {}
    ups = defaultdict(list)
    for c in graph["col_edges"]:
        ups[(c["target"], c["tcol"].lower())].append(f"{c['source']}.{c['scol']}")
    for n in graph["nodes"]:
        if n["id"] not in derived:
            continue
        sql, origin = definitions.get(n["id"], (None, None))
        parsed = fl.explain_sql(sql) if sql else {}
        for col in n["columns"]:
            name = col["name"].lower()
            x = parsed.get(name) or model_logic.get((n["id"], name))
            if x:
                x = dict(x, origin=x.get("origin") or origin or "")
            else:
                x = fl.from_lineage(ups.get((n["id"], name), []))
                x["origin"] = "Column lineage" if x["sources"] else ""
            x["comment"] = col.get("comment") or x.get("comment") or ""
            if not x["summary"] and not x["comment"]:
                if not is_gold(n["id"]):
                    continue                      # outside gold, only fields with something to say get an ⓘ
                x["note"] = ("No calculation logic was found for this field: the table was not built by SQL that "
                             "the app can read, and Unity Catalog records no column lineage for it.")
            col["logic"] = x


def _column_edges(run, tables: list[str], days: int) -> list[dict]:
    marks, params = _in(tables)
    params["d"] = int(days)
    df = run(
        "SELECT lower(source_table_full_name) AS src, source_column_name AS scol, "
        "lower(target_table_full_name) AS tgt, target_column_name AS tcol, COUNT(*) AS events "
        "FROM system.access.column_lineage "
        "WHERE event_date >= date_sub(current_date(), :d) "
        "AND source_column_name IS NOT NULL AND target_column_name IS NOT NULL "
        f"AND lower(source_table_full_name) IN ({marks}) AND lower(target_table_full_name) IN ({marks}) "
        "GROUP BY 1, 2, 3, 4", params)
    return df.to_dict("records")


def explore_uc(run, root: str, direction: str = "Both", depth: int = 1, days: int = 365,
               expanded: dict | None = None, model_tables: dict | None = None) -> dict:
    """Live lineage around `root` (catalog.schema.table). model_tables maps full name -> class id."""
    root = _norm(root)
    expanded = {_norm(k): set(v) for k, v in (expanded or {}).items()}
    out = {"root": root, "warnings": []}
    try:
        edges, warn = _walk(run, root, direction, depth, days, expanded)
        out["warnings"] += warn
    except Exception as e:  # noqa: BLE001
        out["warnings"].append(f"Table lineage unavailable ({str(e)[:160]}). "
                               "Needs SELECT on system.access.table_lineage.")
        edges = {}
    tables = sorted({root} | {t for k in edges for t in k})
    meta, warn = _metadata(run, tables)
    out["warnings"] += warn
    col_edges = []
    if len(tables) > 1:
        try:
            col_edges = _column_edges(run, tables, days)
        except Exception as e:  # noqa: BLE001
            out["warnings"].append(f"Column lineage unavailable ({str(e)[:120]}).")
    out["graph"] = build_graph(root, tables, meta, list(edges.values()), col_edges, expanded, model_tables or {})
    derived = {t for t in tables if is_derived(t, edges.values())}
    definitions = {}
    if derived:
        definitions, warn = _definitions(run, sorted(derived)[:30], days)
        out["warnings"] += warn
    attach_logic(out["graph"], definitions, derived)
    return out


# --------------------------------------------------------------------------- #
# Saved model lineage (works anywhere)
# --------------------------------------------------------------------------- #
def model_tables(onto: dict) -> dict:
    """{full table name (lower): class id} for the model's classes."""
    out = {}
    for cid, c in (onto.get("classes") or {}).items():
        fq = c.get("source_fqn") or c.get("source_table") or cid
        out[_norm(fq)] = cid
    return out


def from_model(onto: dict, root: str, direction: str = "Both", depth: int = 1,
               expanded: dict | None = None) -> dict:
    """Lineage around `root` from onto["lineage"] (saved when the model was built)."""
    classes = onto.get("classes") or {}
    to_fq = {cid: _norm(c.get("source_fqn") or c.get("source_table") or cid) for cid, c in classes.items()}
    name = lambda x: to_fq.get(x, _norm(x))  # noqa: E731
    lin = onto.get("lineage") or {}
    all_edges = [{"src": name(e["source"]), "tgt": name(e["target"]), "events": e.get("events", 0),
                  "last_seen": e.get("last_seen")} for e in lin.get("tables", [])]
    root = _norm(root)
    expanded = {_norm(k): set(v) for k, v in (expanded or {}).items()}
    picked: dict[tuple, dict] = {}
    dirs = ["up"] if direction == "Upstream" else ["down"] if direction == "Downstream" else ["up", "down"]
    for d in dirs:
        frontier, seen = {root}, {root}
        for _ in range(max(1, int(depth))):
            nxt = set()
            for e in all_edges:
                if d == "up" and e["tgt"] in frontier:
                    picked[(e["src"], e["tgt"])] = e
                    nxt.add(e["src"])
                if d == "down" and e["src"] in frontier:
                    picked[(e["src"], e["tgt"])] = e
                    nxt.add(e["tgt"])
            frontier = nxt - seen
            seen |= nxt
    for t, ds in expanded.items():
        for e in all_edges:
            if ("up" in ds and e["tgt"] == t) or ("down" in ds and e["src"] == t):
                picked[(e["src"], e["tgt"])] = e
    tables = sorted({root} | {t for k in picked for t in k})
    meta = {}
    by_fq = {v: k for k, v in to_fq.items()}
    for t in tables:
        cid = by_fq.get(t)
        c = classes.get(cid) or {}
        cols = [{"name": (p.get("source_column") or pid), "type": str(p.get("sql_type") or p.get("range") or "")
                 .replace("xsd:", "")} for pid, p in (c.get("data_properties") or {}).items()]
        owner = ((c.get("certification") or {}).get("owner")) or ""
        meta[t] = {"kind": "Table" if cid else "External table", "owner": owner,
                   "comment": c.get("description") or "", "columns": cols,
                   "tags": [{"k": "role", "v": c["role"]}] if c.get("role") else []}
    col_edges = []
    for e in lin.get("columns", []):
        s, t = str(e["source"]), str(e["target"])
        if "." not in s or "." not in t:
            continue
        sc, scol = s.rsplit(".", 1)
        tc, tcol = t.rsplit(".", 1)
        src, tgt = name(sc), name(tc)
        if src in tables and tgt in tables:
            col_edges.append({"src": src, "scol": scol, "tgt": tgt, "tcol": tcol, "events": e.get("events", 0)})
    graph = build_graph(root, tables, meta, list(picked.values()), col_edges, expanded, model_tables(onto))
    derived = {t for t in tables if is_derived(t, picked.values())}
    attach_logic(graph, {}, derived, model_logic(onto, to_fq))
    return {"root": root, "warnings": [], "graph": graph}


def model_logic(onto: dict, to_fq: dict) -> dict:
    """{(table, column): explanation} from the model: field descriptions and Ossie field expressions."""
    out = {}
    for cid, c in (onto.get("classes") or {}).items():
        fq = to_fq.get(cid)
        for pid, p in (c.get("data_properties") or {}).items():
            col = str(p.get("source_column") or pid)
            sql = (((p.get("ossie") or {}).get("expression") or {}).get("sql") or "").strip()
            x = None
            if sql and sql.lower() != col.lower():
                x = fl.explain_sql(f"SELECT {sql} AS `{col}` FROM {fq}").get(col.lower())
                if x:
                    x["origin"] = "Field expression in the semantic model"
            desc = p.get("description") or ""
            if x or desc:
                x = x or {"summary": "", "steps": [], "sources": [], "formula": "", "origin": "Semantic model"}
                x["comment"] = desc
                out[(fq, col.lower())] = x
    return out


# --------------------------------------------------------------------------- #
# Shared
# --------------------------------------------------------------------------- #
def build_graph(root: str, tables: list[str], meta: dict, edges: list[dict], col_edges: list[dict],
                expanded: dict, model_tables: dict) -> dict:
    nodes = []
    for t in tables:
        m = meta.get(t) or {}
        parts = t.split(".")
        nodes.append({
            "id": t, "name": parts[-1], "schema": ".".join(parts[:-1]),
            "kind": m.get("kind") or "Table", "owner": m.get("owner") or "", "comment": (m.get("comment") or "")[:300],
            "tags": m.get("tags") or [], "columns": m.get("columns") or [],
            "root": t == root, "in_model": t in model_tables, "cls": model_tables.get(t),
            "expanded": {"up": "up" in expanded.get(t, set()), "down": "down" in expanded.get(t, set())},
        })
    es = [{"id": f"{e['src']}->{e['tgt']}", "source": e["src"], "target": e["tgt"],
           "events": int(e.get("events") or 0), "last": str(e.get("last_seen") or "")[:19]}
          for e in edges if e["src"] in tables and e["tgt"] in tables]
    ce = [{"source": c["src"], "scol": c["scol"], "target": c["tgt"], "tcol": c["tcol"],
           "events": int(c.get("events") or 0)} for c in col_edges]
    return {"nodes": nodes, "edges": es, "col_edges": ce}


def handle_event(state: dict, evt: dict) -> bool:
    """Apply a diagram event to the tab state. Returns True when the lineage must be read again."""
    t = evt.get("type")
    if t == "expand":
        dirs = state.setdefault("expanded", {}).setdefault(_norm(evt.get("table")), [])
        if evt.get("dir") in ("up", "down") and evt["dir"] not in dirs:
            dirs.append(evt["dir"])
            return True
    if t == "root" and evt.get("table"):
        state["root"] = _norm(evt["table"])
        state["expanded"] = {}
        return True
    return False
