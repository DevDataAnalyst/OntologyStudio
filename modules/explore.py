"""Plain-language exploration of an ontology, for business users.

Two pages use this module (the Streamlit side is modules/explore_ui.py):

  Business glossary : every concept (class) in plain words, what it connects to, the numbers about it and
                      live data-health checks (unique ids, broken links, records nothing refers to, empty fields)
  Quick Insights    : pick a number (metric) and how to split it (any field reachable over to-one links), see a
                      chart, the definition in plain words and automatic checks of the result (does the split add
                      up to the total, rows with no group, part periods, gaps, negatives, one value dominating)

Everything here is pure Python on the ontology dict and query results, so it is testable without Streamlit.
Splits only follow many-to-one / one-to-one links, so a split can never double count by design: when the total
still does not add up, the data breaks the model (for example duplicate keys on the "one" side).
"""
from __future__ import annotations

import datetime as dt
import math
import re
from collections import deque

from . import answering as an
from .ontology_builder import label as _words, plural as _plural

GRAINS = ("month", "year")
MAX_GROUPS = 1000
TIME_TYPES = ("xsd:date", "xsd:dateTime", "xsd:datetime")
STRINGY = ("xsd:string",)


# --------------------------------------------------------------------------- #
# Names in plain words
# --------------------------------------------------------------------------- #
def cap(text: str) -> str:
    return text[:1].upper() + text[1:] if text else text


def words(name: str) -> str:
    """customer_name / customerName -> 'customer name'."""
    return _words(str(name)) or str(name)


def plural(text: str) -> str:
    parts = text.split(" ")
    return " ".join(parts[:-1] + [_plural(parts[-1])]) if parts and parts[-1] else text


def class_label(onto: dict, cid: str) -> str:
    c = onto.get("classes", {}).get(cid) or {}
    return cap(str(c.get("label") or words(cid)))


def prop_label(onto: dict, cid: str, pid: str) -> str:
    p = ((onto.get("classes", {}).get(cid) or {}).get("data_properties") or {}).get(pid) or {}
    return str(p.get("label") or words(pid))


def column_words(onto: dict, cid: str, column: str) -> str:
    """The plain name of a column of a class's table (its property label when it has one)."""
    for pid, p in ((onto.get("classes", {}).get(cid) or {}).get("data_properties") or {}).items():
        if str(p.get("source_column") or pid).lower() == str(column).lower():
            return str(p.get("label") or words(pid))
    return words(column)


_AGG = re.compile(r"^\s*(SUM|COUNT|AVG|MIN|MAX)\s*\(\s*(DISTINCT\s+)?([^()]*?)\s*\)\s*$", re.I | re.S)


def agg_kind(sql: str) -> tuple[str, str | None]:
    """('sum' | 'count' | 'count_distinct' | 'avg' | 'min' | 'max' | 'other', the column or None)."""
    m = _AGG.match(str(sql or ""))
    if not m:
        return "other", None
    fn, distinct, arg = m.group(1).lower(), bool(m.group(2)), m.group(3)
    col = None if arg in ("1", "*") or not re.fullmatch(r"[\w.\"`\[\]]+", arg) else \
        re.sub(r"[\"`\[\]]", "", arg).rpartition(".")[2]
    if fn == "count" and distinct:
        return "count_distinct", col
    return fn, col


def additive(m: dict) -> bool:
    """True when the groups of a split add up to the total (sums and counts)."""
    return agg_kind(m.get("sql", ""))[0] in ("sum", "count")


def metric_label(m: dict, onto: dict | None = None) -> str:
    """A metric's business name: its label, else words from its formula ('Average unit price') or its name."""
    if m.get("label"):
        return cap(str(m["label"]))
    kind, col = agg_kind(m.get("sql", ""))
    if onto and col and m.get("base_class") and kind != "count":
        w = column_words(onto, m["base_class"], col)
        return cap({"sum": "{}", "avg": "average {}", "min": "lowest {}", "max": "highest {}",
                    "count_distinct": "number of different {}"}.get(kind, "{}").format(
            plural(w) if kind == "count_distinct" else w))
    n = str(m.get("name") or "")
    for pat, fmt in ((r"^(?:sum|total)_(.+)$", "{}"), (r"^avg_(.+)$", "average {}"), (r"^min_(.+)$", "lowest {}"),
                     (r"^max_(.+)$", "highest {}"), (r"^(?:count_distinct|distinct)_(.+)$", "number of different {}"),
                     (r"^(.+)_count$", "number of {}")):
        hit = re.match(pat, n, re.I)
        if hit:
            inner = words(hit.group(1))
            return cap(fmt.format(plural(inner) if fmt.startswith("number") else inner))
    return cap(words(n))


def metric_formula(onto: dict, m: dict) -> str:
    """One sentence on how a metric is worked out, in plain words."""
    base = m.get("base_class")
    things = plural(class_label(onto, base).lower()) if base else "records"
    one = class_label(onto, base).lower() if base else "record"
    kind, col = agg_kind(m.get("sql", ""))
    what = column_words(onto, base, col) if col and base else (words(col) if col else "")
    return {
        "count": f"Counts {things}." if not col else f"Counts {things} that have {a(what)}.",
        "count_distinct": f"Counts the different {what} values across {things}.",
        "sum": f"Adds up {what} over every {one}.",
        "avg": f"The average {what} per {one}.",
        "min": f"The lowest {what} across {things}.",
        "max": f"The highest {what} across {things}.",
    }.get(kind, f"Worked out from {things} with the formula below.")


def measures(onto: dict) -> list[dict]:
    """Metrics a business user can explore: a known base class and SQL; certified first, deprecated left out."""
    classes = onto.get("classes", {})
    ms = [m for m in onto.get("metrics", []) if m.get("base_class") in classes and m.get("sql")
          and m.get("status") != "deprecated" and not other_tables(onto, m)]
    rank = {"sum": 0, "count": 1, "count_distinct": 2, "avg": 3, "min": 4, "max": 4}
    return sorted(ms, key=lambda m: (m.get("status") != "certified", not MONEY.search(str(m.get("name"))),
                                     rank.get(agg_kind(m["sql"])[0], 5)))


def other_tables(onto: dict, m: dict) -> set[str]:
    """Tables other than its own that a metric's SQL names (customer.c_customer_sk). Quick Insights runs a metric
    over its base table only, so such model-level metrics are left out."""
    c = onto.get("classes", {}).get(m.get("base_class")) or {}
    own = {str(x).lower() for x in (m.get("base_class"), c.get("source_table"),
                                    str(c.get("source_fqn") or "").rpartition(".")[2]) if x}
    sql = re.sub(r"'[^']*'", "''", str(m.get("sql") or ""))
    quals = {q.lower() for q in re.findall(r"[`\"]?([A-Za-z_]\w*)[`\"]?\s*\.\s*[`\"]?[A-Za-z_]", sql)}
    return quals - own


MONEY = re.compile(r"amount|revenue|sales|price|value|cost|total|freight", re.I)
NOISE = re.compile(r"address|postal|zip|phone|fax|url|photo|picture|notes|email|descr|path|home_?page", re.I)


def find_metric(onto: dict, name: str | None) -> dict | None:
    return next((m for m in onto.get("metrics", []) if m.get("name") == name), None)


# --------------------------------------------------------------------------- #
# What a number can be split by (to-one links only, so nothing is double counted)
# --------------------------------------------------------------------------- #
def to_one_paths(onto: dict, start: str) -> dict[str, list[dict]]:
    """Every class reachable from start over many-to-one / one-to-one links, with the hops to it."""
    g, paths, queue = an._graph(onto), {start: []}, deque([start])
    while queue:
        u = queue.popleft()
        for e in g.get(u, []):
            if e["kind"] == "to-one" and e["to"] not in paths:
                paths[e["to"]] = paths[u] + [e]
                queue.append(e["to"])
    return paths


def rel_role(onto: dict, pid: str, src: str) -> str:
    """The role a link names, without its verb: 'has order date' -> 'order date',
    'store visit has customer' -> 'customer'."""
    rel = onto.get("object_properties", {}).get(pid) or {}
    lab = str(rel.get("label") or words(pid)).strip()
    lab = re.sub(rf"^{re.escape(class_label(onto, src))}\s+", "", lab, flags=re.I)
    return re.sub(r"^(has|is|belongs to|in)\s+", "", lab, flags=re.I).lower()


def _context(onto: dict, cid: str, hops: list[dict]) -> str:
    """What the class means on this path: 'order date' for Sale -[has order date]-> Date, else its label."""
    if hops:
        lab = rel_role(onto, hops[-1]["pid"], hops[-1]["from"])
        if lab:
            return lab
    return class_label(onto, cid).lower()


def is_time(p: dict) -> bool:
    return p.get("semantic_role") == "time" or p.get("range") in TIME_TYPES


def splits(onto: dict, base: str) -> list[dict]:
    """Ways to split a number of class base: time fields (by month and year) first, then descriptive fields of
    the base class, then of the classes it links to, nearest first."""
    classes, out = onto.get("classes", {}), []
    paths = to_one_paths(onto, base)
    for cid, hops in sorted(paths.items(), key=lambda kv: len(kv[1])):
        ctx = _context(onto, cid, hops)
        for pid, p in (classes[cid].get("data_properties") or {}).items():
            role = p.get("semantic_role")
            if role in ("key", "measure") or p.get("identifier"):
                continue
            col = str(p.get("source_column") or pid)
            pl = prop_label(onto, cid, pid)
            if is_time(p):
                own = class_label(onto, cid).lower() in pl.lower()          # Date.full date -> 'order date'
                where = pl if not hops else ctx if own or pl.lower().startswith(ctx.lower()) else f"{ctx} {pl}"
                for g in GRAINS:
                    out.append({"id": f"{cid}.{pid}.{g}", "class": cid, "prop": pid, "column": col, "grain": g,
                                "time": True, "hops": hops, "label": cap(f"{g} of {where}")})
                continue
            if role not in (None, "dimension"):
                continue
            name = pl if pl.lower().startswith(ctx.lower()) else f"{ctx} {pl}"
            out.append({"id": f"{cid}.{pid}", "class": cid, "prop": pid, "column": col, "grain": None,
                        "time": False, "hops": hops, "label": cap(name),
                        "noise": bool(NOISE.search(pid) or NOISE.search(col))})
    seen, uniq = set(), []
    for s in sorted(out, key=lambda s: (not s["time"], s.get("noise", False), not NAME_LIKE.search(s["prop"]),
                                        len(s["hops"]), s["grain"] == "year")):
        if s["label"].lower() not in seen:
            seen.add(s["label"].lower())
            uniq.append(s)
    return uniq


def find_split(onto: dict, base: str, sid: str | None) -> dict | None:
    return next((s for s in splits(onto, base) if s["id"] == sid), None)


# --------------------------------------------------------------------------- #
# SQL
# --------------------------------------------------------------------------- #
def grain_expr(col: str, grain: str | None, dialect: str | None) -> str:
    if not grain:
        return col
    if dialect == "sqlite":
        return f"strftime('{'%Y-%m' if grain == 'month' else '%Y'}', {col})"
    if dialect in ("databricks", "spark", "spark2"):
        return f"date_format({col}, '{'yyyy-MM' if grain == 'month' else 'yyyy'}')"
    return f"SUBSTR(CAST({col} AS VARCHAR(30)), 1, {7 if grain == 'month' else 4})"


def _left(sql: str) -> str:
    """Keep every row of the base table: groups that match nothing show up as a blank group."""
    return re.sub(r"(?m)^JOIN ", "LEFT JOIN ", sql)


def _union(*paths: list[dict]) -> list[dict]:
    seen, hops = set(), []
    for p in paths:
        for e in p:
            k = (e["pid"], e["from"], e["to"])
            if k not in seen:
                seen.add(k)
                hops.append(e)
    return hops


def _from(onto: dict, base: str, hops: list[dict], dialect: str | None) -> tuple[str, dict]:
    aliases: dict = {}
    return _left(an.join_sql(onto, base, hops, dialect, aliases=aliases)), aliases


def _col(aliases: dict, cid: str, column: str, dialect: str | None) -> str:
    d = None if dialect in (None, "auto") else dialect
    return f"{aliases[cid]}.{an._ident(column, d)}"


def _quote(v, dialect: str | None) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return repr(v)
    return "'" + str(v).replace("'", "''") + "'"


def _where(aliases: dict, filt: dict | None, dialect: str | None) -> str:
    if not filt or not filt.get("values"):
        return ""
    s = filt["split"]
    expr = grain_expr(_col(aliases, s["class"], s["column"], dialect), s.get("grain"), dialect)
    vals = [v for v in filt["values"] if v is not None]
    parts = [f"{expr} IN ({', '.join(_quote(v, dialect) for v in vals)})"] if vals else []
    if any(v is None for v in filt["values"]):
        parts.append(f"{expr} IS NULL")
    return "\nWHERE " + " OR ".join(parts)


def build(onto: dict, m: dict, split: dict, dialect: str | None = "databricks", filt: dict | None = None,
          max_groups: int = MAX_GROUPS) -> dict:
    """SQL for a metric split by a field, the metric's total straight from its own table (no joins), and the
    values a filter can take. The metric's SQL runs over the base table's own columns, so it is wrapped around a
    subquery that adds the group as one more column."""
    base = m["base_class"]
    hops = _union(split["hops"], (filt or {}).get("split", {}).get("hops") or [])
    frm, aliases = _from(onto, base, hops, dialect)
    grp = grain_expr(_col(aliases, split["class"], split["column"], dialect), split.get("grain"), dialect)
    inner = f"SELECT {aliases[base]}.*, {grp} AS os_group\n{frm}{_where(aliases, filt, dialect)}"
    order = "os_group" if split.get("time") else "value DESC"
    sql = (f"SELECT os_group AS grp, {m['sql']} AS value\nFROM (\n{inner}\n) q\nGROUP BY os_group\n"
           f"ORDER BY {order}\nLIMIT {int(max_groups)}")
    return {"sql": sql, "total_sql": None if filt and filt.get("values") else total_sql(onto, m, dialect),
            "hops": hops}


def total_sql(onto: dict, m: dict, dialect: str | None = "databricks") -> str:
    """The metric over its own table, with no joins."""
    return f"SELECT {m['sql']} AS value\n{an.join_sql(onto, m['base_class'], [], dialect)}"


def values_sql(onto: dict, base: str, split: dict, dialect: str | None = "databricks", limit: int = 200) -> str:
    frm, aliases = _from(onto, base, split["hops"], dialect)
    expr = grain_expr(_col(aliases, split["class"], split["column"], dialect), split.get("grain"), dialect)
    return f"SELECT DISTINCT {expr} AS v\n{frm}\nORDER BY 1\nLIMIT {int(limit)}"


def path_words(onto: dict, base: str, hops: list[dict]) -> list[str]:
    """['Sale', 'has customer', 'Customer', 'has region', 'Region'] for the path a split follows."""
    out = [class_label(onto, base)]
    for e in hops:
        rel = onto.get("object_properties", {}).get(e["pid"]) or {}
        out += [str(rel.get("label") or words(e["pid"])), class_label(onto, e["to"])]
    return out


# --------------------------------------------------------------------------- #
# Checks of a result
# --------------------------------------------------------------------------- #
def fmt(v) -> str:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "–"
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    if f.is_integer():
        return f"{int(f):,}"
    return f"{f:,.2f}" if abs(f) < 1000 else f"{f:,.0f}"


def _pct(part: float, whole: float) -> str:
    return f"{100 * part / whole:.0f}%" if whole else "–"


def _months(a: str, b: str) -> list[str]:
    y, mth = int(a[:4]), int(a[5:7])
    out = []
    while f"{y:04d}-{mth:02d}" <= b and len(out) < 1200:
        out.append(f"{y:04d}-{mth:02d}")
        y, mth = (y + 1, 1) if mth == 12 else (y, mth + 1)
    return out


def check(onto: dict, m: dict, split: dict, rows: list[tuple], total=None, expected=None,
          today: dt.date | None = None, truncated: bool = False) -> list[dict]:
    """Automatic checks of a split result. rows = [(group, value), ...]. Each check is
    {"level": "ok" | "warn" | "info", "text": ..., "tag": ...}. truncated: the query hit its group limit, so the
    groups can't be compared with the total."""
    out: list[dict] = []
    if truncated:
        out.append({"level": "info", "text": f"Only the first {len(rows):,} groups came back, so they aren't "
                                             "compared with the total. Filter or pick a split with fewer values.",
                    "tag": "Capped"})
        total = None
    base = m["base_class"]
    things = plural(class_label(onto, base).lower())
    what = split["label"].lower()
    vals = [(g, float(v)) for g, v in rows if v is not None and not (isinstance(v, float) and math.isnan(v))]
    summed = sum(v for _, v in vals)
    add = additive(m)
    name = metric_label(m)

    if not vals:
        return [{"level": "warn", "text": f"No data came back for {name}. The table may be empty, or the filter "
                                          "leaves nothing.", "tag": "Empty"}]

    # 1. groups add up to the total computed straight from the metric's own table
    if total is not None and add:
        t = float(total or 0)
        if abs(summed - t) <= max(0.005 * abs(t), 1e-9):
            out.append({"level": "ok", "text": f"The groups add up to the {name.lower()} total ({fmt(t)}) worked out "
                                               f"straight from {things}.", "tag": "Match"})
        elif summed > t:
            out.append({"level": "warn", "text": f"The groups add up to {fmt(summed)}, more than the total of "
                        f"{fmt(t)}. Some {things} are counted twice, so the link to "
                        f"{class_label(onto, split['class']).lower()} probably has duplicate keys on its “one” side.",
                        "tag": "Double counted"})
        else:
            out.append({"level": "warn", "text": f"The groups add up to {fmt(summed)}, less than the total of "
                        f"{fmt(t)} ({_pct(t - summed, t)} missing).", "tag": "Mismatch"})
    elif total is not None:
        out.append({"level": "info", "text": f"{name} is not a sum or a count, so the groups don't add up to the "
                                             f"total. The overall value is {fmt(total)}.", "tag": "Not additive"})

    # 2. an expected value from the user (for example from a report they trust)
    if expected not in (None, ""):
        ref = float(total) if total is not None else summed
        e = float(expected)
        if abs(ref - e) <= max(0.005 * abs(e), 1e-9):
            out.append({"level": "ok", "text": f"The total matches the {fmt(e)} you expected.", "tag": "As expected"})
        else:
            out.append({"level": "warn", "text": f"The total is {fmt(ref)}, but you expected {fmt(e)} "
                        f"({'+' if ref > e else '−'}{_pct(abs(ref - e), abs(e) or 1)}).", "tag": "Differs"})

    # 3. rows with no group: a broken link or an empty field
    blank = [(g, v) for g, v in vals if g is None or (isinstance(g, str) and not g.strip())]
    if blank:
        bv = sum(v for _, v in blank)
        share = f" ({_pct(bv, summed)} of it)" if add and summed else ""
        link = f"don't link to {a(class_label(onto, split['class']).lower())}, or " if split["hops"] else ""
        out.append({"level": "warn", "text": f"{fmt(bv)}{share} has no {what}: some {things} {link}their "
                                             f"{prop_label(onto, split['class'], split['prop'])} is empty.",
                    "tag": "Gaps"})
    elif split["hops"]:
        out.append({"level": "ok", "text": f"Every {class_label(onto, base).lower()} links to "
                                           f"{a(class_label(onto, split['class']).lower())} with "
                                           f"{a(prop_label(onto, split['class'], split['prop']))}.", "tag": "No gaps"})

    named = [(g, v) for g, v in vals if (g, v) not in blank]
    # 4. time: part periods, missing months, future dates
    if split.get("time") and named:
        series = sorted((str(g), v) for g, v in named)
        if len(series) >= 4:
            prev = sorted(v for _, v in series[-4:-1])[1]
            last_g, last_v = series[-1]
            if prev > 0 and last_v < 0.5 * prev:
                out.append({"level": "warn", "text": f"{last_g} is {_pct(prev - last_v, prev)} below the "
                            f"{split['grain']}s before it. The data may stop part-way through that "
                            f"{split['grain']}.", "tag": "Part period", "group": last_g})
        if split["grain"] == "month" and all(re.fullmatch(r"\d{4}-\d{2}", g) for g, _ in series):
            gaps = sorted(set(_months(series[0][0], series[-1][0])) - {g for g, _ in series})
            if gaps:
                out.append({"level": "warn", "text": f"No data for {len(gaps)} month(s) in the range: "
                            + ", ".join(gaps[:4]) + (" …" if len(gaps) > 4 else "") + ".", "tag": "Gaps"})
        today = today or dt.date.today()
        now = today.strftime("%Y-%m" if split["grain"] == "month" else "%Y")
        future = [g for g, _ in series if g > now]
        if future:
            out.append({"level": "warn", "text": f"{len(future)} {split['grain']}(s) are in the future "
                                                 f"(latest {future[-1]}).", "tag": "Future dates"})

    # 5. negative values in a sum
    if agg_kind(m.get("sql", ""))[0] == "sum":
        neg = [(g, v) for g, v in named if v < 0]
        if neg:
            low = min(neg, key=lambda x: x[1])
            out.append({"level": "warn", "text": f"{len(neg)} group(s) are negative (lowest: {low[0]}, "
                                                 f"{fmt(low[1])}). Check that refunds or credits belong in "
                                                 f"{name.lower()}.", "tag": "Negative"})

    # 6. one value dominating a descriptive split
    if not split.get("time") and add and len(named) >= 3 and summed > 0:
        top = max(named, key=lambda x: x[1])
        if top[1] / summed >= 0.6:
            out.append({"level": "info", "text": f"“{top[0]}” alone is {_pct(top[1], summed)} of the total. If it "
                                                 "looks like a default or placeholder value, check the data.",
                        "tag": "Check"})
    if len(named) == 1 and not split.get("time"):
        out.append({"level": "info", "text": f"Every {class_label(onto, base).lower()} has the same {what} "
                                             f"(“{named[0][0]}”).", "tag": "One value"})
    return out


# --------------------------------------------------------------------------- #
# Glossary
# --------------------------------------------------------------------------- #
ROLE_ORDER = {"entity": 0, "dimension": 1, "fact": 2, "bridge": 3}


def a(word: str) -> str:
    """'a customer' / 'an invoice'."""
    return f"{'an' if word[:1].lower() in 'aeiou' else 'a'} {word}"


def is_view(onto: dict, cid: str) -> bool:
    return (onto.get("classes", {}).get(cid) or {}).get("source_kind") == "view"


def concepts(onto: dict) -> list[str]:
    """Concepts in the order a business user meets them: things, then events, then saved views."""
    cl = onto.get("classes", {})
    return sorted((c for c in cl if cl[c].get("role") != "bridge"),
                  key=lambda c: (is_view(onto, c), ROLE_ORDER.get(cl[c].get("role"), 1), class_label(onto, c)))


def central(onto: dict) -> str | None:
    """The concept to open first: the table that most other concepts link to (Customer, Product …)."""
    cs = [c for c in concepts(onto) if not is_view(onto, c)] or concepts(onto)
    return max(cs, key=lambda c: (len(links(onto, c)), onto["classes"][c].get("role") != "fact",
                                  onto["classes"][c].get("instance_count") or 0), default=None)


def short(onto: dict, cid: str) -> str:
    """A few words for a concept card."""
    c = onto.get("classes", {}).get(cid) or {}
    text = str(c.get("description") or c.get("comment") or "").strip()
    if text:
        first = re.split(r"(?<=[.!?])\s", text)[0]
        return first if len(first) <= 90 else first[:87].rstrip() + "…"
    if is_view(onto, cid):
        return "A saved view built from other data."
    return "Something that happens; one record each time." if c.get("role") == "fact" \
        else "Something the business keeps a list of."


def links(onto: dict, cid: str) -> list[dict]:
    """How a concept connects to others, as plain sentences: 'Each sale has one customer.'"""
    out, lab = [], class_label(onto, cid).lower()
    for pid, p in onto.get("object_properties", {}).items():
        j, d, r, card = p.get("join"), p.get("domain"), p.get("range"), p.get("cardinality")
        if not j or d not in onto.get("classes", {}) or r not in onto.get("classes", {}):
            continue
        rel = str(p.get("label") or words(pid))
        if card == "many-to-many":
            if d == cid:
                out.append({"other": r, "text": f"{cap(a(lab))} can be linked to many {plural(class_label(onto, r).lower())}"})
            continue
        if card not in ("many-to-one", "one-to-one"):
            continue
        if d == cid:
            role = rel_role(onto, pid, d) or rel
            rlab = class_label(onto, r).lower()
            extra = f" ({a(rlab)})" if role.lower() not in (rlab, plural(rlab)) and rlab not in role.lower() else ""
            out.append({"other": r, "text": f"Each {lab} has one {role}{extra}"})
        if r == cid and card == "many-to-one":
            out.append({"other": d, "text": f"{cap(a(lab))} can have many {plural(class_label(onto, d).lower())}"})
    return out


def describe(onto: dict, cid: str, with_links: bool = True) -> str:
    """The concept's description, or one written from its role (and links, unless with_links is False)."""
    c = onto.get("classes", {}).get(cid) or {}
    if c.get("description") or c.get("comment"):
        return str(c.get("description") or c.get("comment"))
    lab = class_label(onto, cid).lower()
    if is_view(onto, cid):
        first = f"A saved view that combines or summarises other data into {plural(lab)}."
    else:
        first = {"fact": f"Something that happens or is recorded: each record is one {lab}.",
                 "bridge": "Links records to each other."}.get(
            c.get("role"), f"{cap(a(lab))}: something the business keeps a list of and other records refer to.")
    ls = [x["text"] for x in links(onto, cid)]
    return first + (" " + ". ".join(ls) + "." if ls and with_links else "")


def related_metrics(onto: dict, cid: str) -> list[dict]:
    """Metrics of the concept itself first, then metrics that can be split by it."""
    own = [m for m in measures(onto) if m["base_class"] == cid]
    other = [m for m in measures(onto) if m["base_class"] != cid and cid in to_one_paths(onto, m["base_class"])]
    return own + other


NAME_LIKE = re.compile(r"name|title|category|type|status|segment|label|region|country|city|desc", re.I)


def auto_chart(onto: dict, cid: str) -> tuple[dict | None, dict | None]:
    """A sensible first chart for a concept: its own number over time, or a number about it split by its name."""
    own = [m for m in measures(onto) if m["base_class"] == cid]
    pick = lambda ms: next((m for m in ms if agg_kind(m["sql"])[0] == "sum" and MONEY.search(m["name"])),  # noqa: E731
                           next((m for m in ms if agg_kind(m["sql"])[0] == "sum"), ms[0] if ms else None))
    if own:
        m = pick(own)
        sp = splits(onto, cid)
        s = next((s for s in sp if s["time"] and s["grain"] == "month"), None) or (sp[0] if sp else None)
        return m, s
    for m in [pick(related_metrics(onto, cid))] + related_metrics(onto, cid):
        if not m:
            continue
        sp = [s for s in splits(onto, m["base_class"]) if s["class"] == cid and not s["time"]]
        if sp:
            return m, next((s for s in sp if NAME_LIKE.search(s["prop"])), sp[0])
    return None, None


def _table(onto: dict, cid: str, dialect: str | None) -> tuple[str, str]:
    aliases: dict = {}
    frm = an.join_sql(onto, cid, [], dialect, aliases=aliases)
    return frm, aliases[cid]


def _pk_cols(onto: dict, cid: str) -> list[str]:
    props = onto["classes"][cid].get("data_properties") or {}
    return [str((props.get(p) or {}).get("source_column") or p) for p in onto["classes"][cid].get("identifier") or []]


def health_queries(onto: dict, cid: str, dialect: str | None = "databricks") -> list[dict]:
    """Queries for a concept's data health. Each: {"kind", "sql", ...context to read the answer}."""
    d = None if dialect in (None, "auto") else dialect
    q = lambda c: an._ident(c, d)  # noqa: E731
    c = onto["classes"][cid]
    frm, a = _table(onto, cid, dialect)
    out = [{"kind": "rows", "sql": f"SELECT COUNT(*) AS n\n{frm}"}]
    pk = _pk_cols(onto, cid)
    if len(pk) == 1:
        out.append({"kind": "unique", "column": pk[0],
                    "sql": f"SELECT COUNT(*) AS n, COUNT(DISTINCT {a}.{q(pk[0])}) AS d,\n"
                           f"  SUM(CASE WHEN {a}.{q(pk[0])} IS NULL THEN 1 ELSE 0 END) AS nulls\n{frm}"})
    g = an._graph(onto)
    for e in g.get(cid, []):                          # links out: broken or empty
        if e["kind"] != "to-one" or e["reverse"] or e["to"] == cid:     # self links need two aliases
            continue
        aliases: dict = {}
        jf = _left(an.join_sql(onto, cid, [e], dialect, aliases=aliases))
        fk = e["join"]["from"][0].rpartition(".")[2]
        tk = e["join"]["to"][0].rpartition(".")[2]
        fa, ta = aliases[cid], aliases[e["to"]]
        out.append({"kind": "link", "to": e["to"], "pid": e["pid"],
                    "sql": f"SELECT SUM(CASE WHEN {fa}.{q(fk)} IS NULL THEN 1 ELSE 0 END) AS empty,\n"
                           f"  SUM(CASE WHEN {fa}.{q(fk)} IS NOT NULL AND {ta}.{q(tk)} IS NULL THEN 1 ELSE 0 END)"
                           f" AS broken\n{jf}"})
    if len(pk) == 1:                                   # links in: records nothing refers to
        props = c.get("data_properties") or {}
        name_col = next((str(p.get("source_column") or k) for k, p in props.items()
                         if p.get("semantic_role") == "dimension" and NAME_LIKE.search(k)), pk[0])
        for other, edges in g.items():
            for e in edges:
                if e["to"] != cid or e["kind"] != "to-one" or e["reverse"] or other == cid:
                    continue
                ofrm, oa = _table(onto, other, dialect)
                oa2 = oa if oa != a else f"{oa}_x"
                ofrm = ofrm.replace(f" AS {oa}", f" AS {oa2}") if oa2 != oa else ofrm
                fk = e["join"]["from"][0].rpartition(".")[2]
                tk = e["join"]["to"][0].rpartition(".")[2]
                cond = f"WHERE NOT EXISTS (SELECT 1 {ofrm} WHERE {oa2}.{q(fk)} = {a}.{q(tk)})"
                out.append({"kind": "unused", "by": other,
                            "sql": f"SELECT COUNT(*) AS n\n{frm}\n{cond}",
                            "examples_sql": f"SELECT {a}.{q(name_col)} AS v\n{frm}\n{cond}\nLIMIT 5"})
                break
    dims = [(k, p) for k, p in (c.get("data_properties") or {}).items()
            if p.get("semantic_role") in ("dimension", "time") and not p.get("identifier")][:10]
    if dims:
        parts = []
        for i, (k, p) in enumerate(dims):
            col = f"{a}.{q(str(p.get('source_column') or k))}"
            blank = f" OR {col} = ''" if p.get("range") in STRINGY else ""
            parts.append(f"SUM(CASE WHEN {col} IS NULL{blank} THEN 1 ELSE 0 END) AS e{i}")
        out.append({"kind": "empty", "props": [k for k, _ in dims],
                    "sql": "SELECT " + ",\n  ".join(parts) + f"\n{frm}"})
    return out


def health(onto: dict, cid: str, results: list[tuple[dict, dict | None, list | None]]) -> list[dict]:
    """Read the answers of health_queries: results = [(query, first row as dict or None, examples or None)]."""
    lab = class_label(onto, cid).lower()
    things = plural(lab)
    out, n = [], None
    for qd, row, ex in results:
        if row is None:
            continue
        k = qd["kind"]
        num = lambda key: int(row.get(key) or 0)  # noqa: E731
        if k == "rows":
            n = num("n")
        elif k == "unique":
            nulls = num("nulls")
            dup = max(0, num("n") - nulls - num("d"))
            if dup or nulls:
                out.append({"level": "warn", "text": f"{fmt(dup)} {things} share an id with another"
                            + (f" and {fmt(nulls)} have none" if nulls else "") + ".", "tag": "Duplicates"})
            else:
                out.append({"level": "ok", "text": f"Every {lab} has its own id.", "tag": "Unique"})
        elif k == "link":
            other = class_label(onto, qd["to"]).lower()
            broken, empty = num("broken"), num("empty")
            if broken:
                out.append({"level": "warn", "text": f"{fmt(broken)} {things} point to {a(other)} that doesn't "
                                                     "exist.", "tag": "Broken links"})
            if empty:
                out.append({"level": "warn", "text": f"{fmt(empty)} {things} have no {other}.", "tag": "Gaps"})
            if not broken and not empty:
                out.append({"level": "ok", "text": f"Every {lab} links to {a(other)} that exists.", "tag": "Linked"})
        elif k == "unused":
            cnt = num("n")
            by = plural(class_label(onto, qd["by"]).lower())
            if cnt:
                names = ", ".join(str(v) for v in (ex or [])[:5])
                out.append({"level": "warn", "text": f"{fmt(cnt)} {things} have no {by}"
                                                     + (f" ({names}{' …' if cnt > 5 else ''})" if names else "") + ".",
                            "tag": "Check"})
            else:
                out.append({"level": "ok", "text": f"Every {lab} has at least one "
                                                   f"{class_label(onto, qd['by']).lower()}.", "tag": "Used"})
        elif k == "empty":
            gaps = [(p, num(f"e{i}")) for i, p in enumerate(qd["props"]) if num(f"e{i}")]
            for p, cnt in sorted(gaps, key=lambda x: -x[1])[:3]:
                share = f" of {fmt(n)}" if n else ""
                out.append({"level": "warn", "text": f"{cap(prop_label(onto, cid, p))} is empty for {fmt(cnt)}{share}.",
                            "tag": "Gaps"})
            if not gaps:
                out.append({"level": "ok", "text": "No empty descriptive fields.", "tag": "Complete"})
    return out


def static_health(onto: dict, cid: str) -> list[dict]:
    """What the model itself says when there is no live data."""
    c, lab = onto["classes"][cid], class_label(onto, cid).lower()
    out = []
    if not c.get("identifier"):
        out.append({"level": "warn", "text": f"No id is defined for {a(lab)}, so records can't be told apart.",
                    "tag": "No key"})
    elif c.get("identifier_inferred"):
        out.append({"level": "info", "text": f"The id of {a(lab)} was inferred from the data, not declared.",
                    "tag": "Inferred"})
    else:
        out.append({"level": "ok", "text": f"{cap(a(lab))} has a declared id.", "tag": "Key"})
    if not links(onto, cid):
        out.append({"level": "warn", "text": f"{cap(a(lab))} isn't linked to anything else in the model.", "tag": "Island"})
    return out
