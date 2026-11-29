"""
Plain-language explanations of how derived (gold) columns are calculated, for the ⓘ buttons in the
🧬 Lineage tab.

explain_sql() reads the SQL that builds a table (CREATE TABLE … AS SELECT, CREATE VIEW …, INSERT … SELECT),
follows each output column back through CTEs and subqueries to the physical source columns, and writes
what it does in business words, for example:

  ar_current_balance  →  "Total open amount (ar_invoices) where aging bucket is 'Current', or 0 when there is none."
                         Rows: ar_invoices joined with customers · Only rows where open amount is more than 0 ·
                         One row per customer id, customer name, …

Explanation shape: {summary, steps: [str], sources: [catalog.schema.table.column], formula, origin}
"""
from __future__ import annotations

import logging
import re

import sqlglot
from sqlglot import exp

logging.getLogger("sqlglot").setLevel(logging.CRITICAL)

MAX_DEPTH = 6


# --------------------------------------------------------------------------- #
# Scopes: which name in FROM / JOIN means which table or CTE
# --------------------------------------------------------------------------- #
def _arg(node, name):
    """sqlglot renamed some args (from -> from_, with -> with_); accept both."""
    v = node.args.get(name)
    return v if v is not None else node.args.get(name + "_")


class Scope:
    def __init__(self, select: exp.Select, ctes: dict):
        self.select = select
        self.ctes = ctes                      # name -> Scope (or UnionScope)
        self.aliases: dict[str, tuple] = {}   # alias -> ("table", fq) | ("cte", Scope) | ("sub", Scope)
        self.order: list[str] = []
        sources = []
        frm = _arg(select, "from")
        if frm is not None:
            sources.append(frm.this)
        for j in select.args.get("joins") or []:
            sources.append(j.this)
        for s in sources:
            self._add(s)

    def _add(self, s):
        if isinstance(s, exp.Table):
            name = s.name.lower()
            alias = (s.alias or s.name).lower()
            if not s.args.get("db") and name in self.ctes:
                self.aliases[alias] = ("cte", self.ctes[name])
            else:
                fq = ".".join(p for p in (s.catalog, s.db, s.name) if p).lower()
                self.aliases[alias] = ("table", fq)
            self.order.append(alias)
        elif isinstance(s, exp.Subquery):
            alias = (s.alias or f"sub{len(self.order)}").lower()
            self.aliases[alias] = ("sub", make_scope(s.this, self.ctes))
            self.order.append(alias)

    def projection(self, name: str):
        for p in self.select.expressions:
            if p.alias_or_name.lower() == name.lower():
                return p.this if isinstance(p, exp.Alias) else p
        if any(isinstance(p, exp.Star) for p in self.select.expressions) and len(self.order) == 1:
            kind, target = self.aliases[self.order[0]]
            if kind == "table":
                return exp.column(name, table=self.order[0])
            return target.projection(name)
        return None

    def tables(self) -> list[str]:
        out = []
        for a in self.order:
            kind, target = self.aliases[a]
            out += [target] if kind == "table" else target.tables()
        return out


class UnionScope:
    def __init__(self, parts: list):
        self.parts = parts

    def projection(self, name):
        p = self.parts[0].projection(name)
        return p

    def tables(self):
        out = []
        for p in self.parts:
            out += p.tables()
        return out


def make_scope(node, ctes: dict):
    if isinstance(node, exp.Subquery):
        node = node.this
    with_ = _arg(node, "with") if isinstance(node, (exp.Select, exp.Union)) else None
    if with_:
        ctes = dict(ctes)
        for cte in with_.expressions:
            ctes[cte.alias.lower()] = make_scope(cte.this, ctes)
    if isinstance(node, exp.Union):
        parts = []
        stack = [node]
        while stack:
            n = stack.pop(0)
            if isinstance(n, exp.Union):
                stack = [n.this, n.expression] + stack
            else:
                parts.append(make_scope(n, ctes))
        return UnionScope(parts)
    return Scope(node, ctes)


# --------------------------------------------------------------------------- #
# Resolve a column expression down to physical columns
# --------------------------------------------------------------------------- #
def resolve(expr: exp.Expression, scope: Scope, depth: int = 0, seen: list | None = None) -> exp.Expression:
    """Copy of expr where every column that points at a CTE / subquery is replaced by that column's own
    expression, and every physical column carries meta['fq'] = its table. `seen` collects
    (scope, aggregates?, reads tables?) for every SELECT the column passes through."""
    expr = expr.copy()
    if seen is not None:
        seen.append((scope, bool(expr.find(exp.AggFunc)), False))

    def sub(node):
        if not isinstance(node, exp.Column) or not node.name:
            return node
        target = None
        if node.table:
            target = scope.aliases.get(node.table.lower())
        elif len(scope.order) == 1:
            target = scope.aliases[scope.order[0]]
        if not target:
            return node
        kind, t = target
        if kind == "table":
            node.meta["fq"] = t
            if seen is not None:
                seen.append((scope, False, True))
            return node
        if depth >= MAX_DEPTH:
            return node
        inner_scope = t.parts[0] if isinstance(t, UnionScope) else t
        inner = inner_scope.projection(node.name)
        if inner is None:
            return node
        r = resolve(inner, inner_scope, depth + 1, seen)
        return r if isinstance(r, exp.Column) else exp.Paren(this=r)

    return expr.transform(sub)


def sources(expr: exp.Expression) -> list[str]:
    out = []
    for c in expr.find_all(exp.Column):
        fq = c.meta.get("fq")
        if fq:
            k = f"{fq}.{c.name}"
            if k not in out:
                out.append(k)
    return out


# --------------------------------------------------------------------------- #
# SQL -> words
# --------------------------------------------------------------------------- #
def words(name: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"([a-z])([A-Z])", r"\1 \2", str(name)).replace("_", " ")).strip().lower()


AGG = {exp.Sum: "total", exp.Avg: "average", exp.Min: "smallest", exp.Max: "largest"}
CMP = {exp.EQ: "is", exp.NEQ: "is not", exp.GT: "is more than", exp.GTE: "is at least",
       exp.LT: "is less than", exp.LTE: "is at most"}
ARITH = {exp.Div: "divided by", exp.Mul: "×", exp.Add: "plus", exp.Sub: "minus"}


def say(e, tables: bool = True) -> str:  # noqa: C901  (one branch per SQL construct)
    if e is None:
        return ""
    if isinstance(e, (exp.Paren, exp.Alias)):
        return say(e.this, tables)
    if isinstance(e, exp.Column):
        fq = e.meta.get("fq")
        return words(e.name) + (f" ({fq.split('.')[-1]})" if tables and fq else "")
    if isinstance(e, exp.Literal):
        return f"'{e.this}'" if e.is_string else str(e.this)
    if isinstance(e, exp.Boolean):
        return "true" if e.this else "false"
    if isinstance(e, exp.Null):
        return "empty"
    if isinstance(e, (exp.Cast, exp.TryCast)):
        return say(e.this, tables)
    if isinstance(e, exp.Nullif):
        return say(e.this, tables)
    if isinstance(e, exp.Coalesce):
        alts = [e.this] + list(e.expressions)
        tail = alts[-1]
        if isinstance(tail, exp.Literal) and len(alts) == 2:
            return f"{say(alts[0], tables)}, or {say(tail, tables)} when there is none"
        return " or else ".join(say(a, tables) for a in alts)
    if isinstance(e, exp.Filter):
        return f"{say(e.this, tables)} where {say(e.expression.this, tables)}"
    if isinstance(e, exp.Count):
        inner = e.this
        if isinstance(inner, exp.Distinct):
            return "number of different " + ", ".join(say(x, tables) for x in inner.expressions)
        if inner is None or isinstance(inner, exp.Star):
            return "number of rows"
        return f"number of rows with a {say(inner, tables)}"
    for cls, w in AGG.items():
        if isinstance(e, cls):
            return f"{w} {say(e.this, tables)}"
    if isinstance(e, exp.Window):
        part = [say(p, False) for p in e.args.get("partition_by") or []]
        order = e.args.get("order")
        ords = [say(o.this, False) for o in (order.expressions if order else [])]
        fn = e.this
        if isinstance(fn, (exp.Lag, exp.Lead)):
            which = "previous" if isinstance(fn, exp.Lag) else "next"
            txt = f"the {which} {say(fn.this, tables)}"
            if ords:
                txt += f" (by {', '.join(ords)})"
            if part:
                txt += f" for the same {', '.join(part)}"
            return txt
        if isinstance(fn, (exp.RowNumber,)):
            return f"position by {', '.join(ords)}" + (f" within each {', '.join(part)}" if part else "")
        txt = say(fn, tables)
        if part:
            txt += f" across the same {', '.join(part)}"
        elif not ords:
            txt += " across all rows"
        if ords:
            txt += f", running by {', '.join(ords)}"
        return txt
    if isinstance(e, exp.Case):
        subject = f"{say(e.this, tables)} is " if e.this is not None else ""  # simple CASE x WHEN v ...
        parts = [f"if {subject}{say(i.this, tables)} then {say(i.args.get('true'), tables)}"
                 for i in e.args.get("ifs") or []]
        if e.args.get("default") is not None:
            parts.append(f"otherwise {say(e.args['default'], tables)}")
        return "; ".join(parts)
    if isinstance(e, exp.If):
        txt = f"if {say(e.this, tables)} then {say(e.args.get('true'), tables)}"
        if e.args.get("false") is not None:
            txt += f", otherwise {say(e.args['false'], tables)}"
        return txt
    for cls, w in CMP.items():
        if isinstance(e, cls):
            return f"{say(e.this, tables)} {w} {say(e.expression, tables)}"
    if isinstance(e, exp.Div):
        g = _growth(e)
        if g is not None:
            return g(tables)
    for cls, w in ARITH.items():
        if isinstance(e, cls):
            a, b = say(e.this, tables), say(e.expression, tables)
            if "," in a or ";" in a:
                a = f"({a})"
            if "," in b or ";" in b:
                b = f"({b})"
            return f"{a} {w} {b}"
    if isinstance(e, exp.And):
        return f"{say(e.this, tables)} and {say(e.expression, tables)}"
    if isinstance(e, exp.Or):
        return f"{say(e.this, tables)} or {say(e.expression, tables)}"
    if isinstance(e, exp.Not):
        inner = e.this
        if isinstance(inner, exp.Is):
            return f"{say(inner.this, tables)} is filled in"
        return f"not ({say(inner, tables)})"
    if isinstance(e, exp.Is):
        return f"{say(e.this, tables)} is empty"
    if isinstance(e, exp.In):
        vals = ", ".join(say(x, tables) for x in e.expressions)
        return f"{say(e.this, tables)} is one of {vals}"
    if isinstance(e, exp.Between):
        return f"{say(e.this, tables)} is between {say(e.args['low'], tables)} and {say(e.args['high'], tables)}"
    if isinstance(e, exp.Neg):
        return f"minus {say(e.this, tables)}"
    if isinstance(e, (exp.DateDiff, exp.DatetimeDiff)):
        return f"days from {say(e.expression, tables)} to {say(e.this, tables)}"
    if isinstance(e, exp.Round):
        return say(e.this, tables)
    if isinstance(e, exp.Abs):
        return f"absolute value of {say(e.this, tables)}"
    if isinstance(e, exp.Concat):
        return " followed by ".join(say(x, tables) for x in e.expressions)
    if isinstance(e, (exp.CurrentDate, exp.CurrentTimestamp)):
        return "today"
    if isinstance(e, exp.Anonymous):
        args = ", ".join(say(x, tables) for x in e.expressions)
        return f"{words(e.name)} of {args}" if args else words(e.name)
    if isinstance(e, exp.Func):
        args = [say(a, tables) for a in e.iter_expressions()]
        return f"{words(e.key)} of {', '.join(a for a in args if a)}"
    return e.sql(dialect="databricks")


def _bare(e):
    while isinstance(e, (exp.Paren, exp.Cast, exp.TryCast, exp.Nullif)):
        e = e.this
    return e


def _growth(e: exp.Div):
    """(x - LAG(x)) / LAG(x)  ->  'change in x compared with the previous …'"""
    num, den = _bare(e.this), _bare(e.expression)
    if not (isinstance(num, exp.Sub) and isinstance(den, exp.Window) and isinstance(den.this, exp.Lag)):
        return None
    lag = _bare(num.expression)
    if not (isinstance(lag, exp.Window) and lag.sql() == den.sql()):
        return None
    if _bare(num.this).sql() != _bare(den.this.this).sql():
        return None
    order = den.args.get("order")
    ords = [say(o.this, False) for o in (order.expressions if order else [])]
    part = [say(p, False) for p in den.args.get("partition_by") or []]

    def text(tables):
        t = f"change in {say(num.this, tables)} compared with the previous {', '.join(ords) or 'row'}, as a share of " \
            "the previous value"
        return t + (f", for the same {', '.join(part)}" if part else "")
    return text


def sentence(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return ""
    m = re.search(r"[A-Za-z]", text)
    if m:
        text = text[:m.start()] + text[m.start()].upper() + text[m.start() + 1:]
    return text + ("" if text.endswith(".") else ".")


def _rows(scope: Scope) -> list[str]:
    """How the rows of a SELECT are formed: sources, filters, grain."""
    steps = []
    names = []
    for a in scope.order:
        kind, t = scope.aliases[a]
        if kind == "table":
            names.append(t.split(".")[-1])
    if names:
        steps.append("Rows come from " + (names[0] if len(names) == 1 else
                                         f"{names[0]} joined with {', '.join(names[1:])}") + ".")
    where = _arg(scope.select, "where")
    if where is not None:
        steps.append(sentence("only rows where " + say(resolve(where.this, scope), False)))
    group = _arg(scope.select, "group")
    if group is not None and group.expressions:
        keys = [say(resolve(g, scope), False) for g in group.expressions]
        steps.append(sentence("one row per " + ", ".join(dict.fromkeys(keys))))
    return steps


def _inner_joins(scope: Scope) -> list[str]:
    """Parts of a SELECT that drop rows by inner-joining (names as written in the query)."""
    out = []
    for j in _arg(scope.select, "joins") or []:
        side, kind = (j.args.get("side") or "").upper(), (j.args.get("kind") or "").upper()
        if side or kind in ("CROSS", "ANTI"):
            continue
        out.append(_label(scope, j.this.alias_or_name.lower()))
    return list(dict.fromkeys(x for x in out if x))


def _label(scope, alias: str, depth: int = 0) -> str:
    """A readable name for a FROM/JOIN part: its table, or the tables a CTE or subquery reads."""
    kind, target = scope.aliases.get(alias, (None, None))
    if kind == "table":
        return target.split(".")[-1]
    if target is None or depth > MAX_DEPTH:
        return alias
    parts = target.parts if isinstance(target, UnionScope) else [target]
    names = [_label(p, a, depth + 1) for p in parts for a in p.order]
    return " + ".join(dict.fromkeys(names)) or alias


def _origin_scope(expr: exp.Expression, scope: Scope) -> Scope:
    """The scope whose aggregation actually builds this column (follows plain pass-through columns)."""
    for _ in range(MAX_DEPTH):
        if not isinstance(expr, exp.Column):
            return scope
        target = scope.aliases.get(expr.table.lower()) if expr.table else (
            scope.aliases[scope.order[0]] if len(scope.order) == 1 else None)
        if not target or target[0] == "table":
            return scope
        nxt = target[1].parts[0] if isinstance(target[1], UnionScope) else target[1]
        inner = nxt.projection(expr.name)
        if inner is None:
            return scope
        expr = inner.this if isinstance(inner, exp.Alias) else inner
        scope = nxt
    return scope


def _explain_in(scope: Scope, col: str) -> dict | None:
    proj = scope.projection(col)
    if proj is None:
        return None
    seen: list = []
    resolved = resolve(proj, scope, 0, seen)
    srcs = sources(resolved)
    many = len({x.rsplit(".", 1)[0] for x in srcs}) > 1
    plain = isinstance(resolved, exp.Column)
    if plain and resolved.meta.get("fq"):
        summary = f"Taken as is from {words(resolved.name)} in {resolved.meta['fq'].split('.')[-1]}."
    else:
        summary = sentence(say(resolved, many))
        if srcs and not many:
            summary = summary[:-1] + f", from {srcs[0].rsplit('.', 2)[-2]}."
    # the SELECTs that aggregate this column describe its rows best; else the ones that read the tables
    picked = [sc for sc, agg, _ in seen if agg] or [sc for sc, _, reads in seen if reads] or [scope]
    steps = list(dict.fromkeys(st for sc in dict.fromkeys(picked) for st in _rows(sc)))
    if scope not in picked:  # the final SELECT can still drop rows by joining the parts together
        joined = _inner_joins(scope)
        if joined:
            steps.append(f"Kept only where {', '.join(joined)} also {'has' if len(joined) == 1 else 'have'} "
                         "a matching row.")
    return {"summary": summary, "steps": steps, "sources": srcs,
            "formula": proj.sql(dialect="databricks", pretty=False)}


def explain_sql(sql: str, dialect: str = "databricks") -> dict:
    """{column name (lower): explanation} for every output column of the query that builds a table."""
    try:
        tree = sqlglot.parse_one(sql, read=dialect)
    except Exception:  # noqa: BLE001
        return {}
    node = tree
    if isinstance(node, (exp.Create, exp.Insert)):
        node = node.expression
    if isinstance(node, exp.Subquery):
        node = node.this
    if not isinstance(node, (exp.Select, exp.Union)):
        return {}
    try:
        scope = make_scope(node, {})
    except Exception:  # noqa: BLE001
        return {}
    parts = scope.parts if isinstance(scope, UnionScope) else [scope]
    out = {}
    for p in parts[0].select.expressions:
        name = p.alias_or_name
        if not name or name == "*":
            continue
        try:
            exps = [_explain_in(part, name) if i == 0 else _explain_by_position(part, parts[0], name)
                    for i, part in enumerate(parts)]
        except Exception:  # noqa: BLE001
            continue
        exps = [x for x in exps if x]
        if not exps:
            continue
        first = dict(exps[0])
        if len(exps) > 1:
            summaries = list(dict.fromkeys(x["summary"] for x in exps))
            first["summary"] = summaries[0] if len(summaries) == 1 else \
                " ".join(f"Part {i + 1}: {s}" for i, s in enumerate(summaries))
            first["steps"] = [f"Combines {len(exps)} query parts (UNION)."] + \
                list(dict.fromkeys(s for x in exps for s in x["steps"]))
            first["sources"] = list(dict.fromkeys(s for x in exps for s in x["sources"]))
        out[name.lower()] = first
    return out


def _explain_by_position(part: Scope, first: Scope, name: str) -> dict | None:
    """UNION branches match columns by position, not by name."""
    names = [p.alias_or_name.lower() for p in first.select.expressions]
    i = names.index(name.lower())
    if i >= len(part.select.expressions):
        return None
    proj = part.select.expressions[i]
    return _explain_in(part, proj.alias_or_name) if proj.alias_or_name else None


# --------------------------------------------------------------------------- #
# Fallbacks
# --------------------------------------------------------------------------- #
def from_lineage(upstream: list[str], comment: str = "") -> dict:
    """No SQL to read: say what the column is built from (column lineage) and its description."""
    if upstream:
        names = [f"{words(u.split('.')[-1])} ({u.split('.')[-2]})" for u in upstream]
        summary = "Built from " + ", ".join(names[:6]) + (f" and {len(names) - 6} more" if len(names) > 6 else "") + "."
    else:
        summary = ""
    return {"summary": summary, "steps": [], "sources": upstream, "formula": "", "comment": comment}
