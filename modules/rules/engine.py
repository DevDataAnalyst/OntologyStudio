"""
The rule language and its runner.

A rule set is YAML:  rule_engine: 1 · name · settings · vars · type_map · rules[]
Each rule:           id · title · enabled · for · applies_to · when · then

Rules run per element kind in a fixed order (table -> column -> join -> object -> model). For each element every
enabled rule whose `for` matches, whose `applies_to` (if any) names the input kind and whose `when` holds is
applied top to bottom; later rules override what earlier ones set, `stop: true` ends the element, `skip: true`
leaves it out of the model.

Templates: "{{ path | filter | filter(arg, arg) }}". A string that is only one template keeps the value's type
(a list stays a list). Arguments are quoted strings, numbers, true/false/null or paths. No Python is evaluated.
"""
from __future__ import annotations

import copy
import pathlib
import re
from dataclasses import dataclass, field

import yaml

from . import metadata as md

OSSIE_VERSION = "0.3.0.dev0"
VENDOR = "RULE_ENGINE"
DATATYPES = ("String", "Integer", "Decimal", "Float", "Boolean", "Date", "Time", "DateTime", "DateTimeTz", "Opaque")
ELEMENTS = ("table", "column", "join", "object", "model")
ACTIONS = {
    "table": ("dataset", "metric", "flag", "skip", "stop"),
    "column": ("field", "primary_key", "metric", "flag", "skip", "stop"),
    "join": ("relationship", "flag", "skip", "stop"),
    "object": ("metric", "field", "extension", "flag", "skip", "stop"),
    "model": ("model", "flag"),
}
PROPS = {
    "dataset": ("name", "source", "description", "primary_key", "synonyms", "instructions"),
    "field": ("name", "expression", "datatype", "description", "label", "is_time", "synonyms", "instructions",
              "mode", "dataset"),
    "relationship": ("name", "from", "to", "from_columns", "to_columns", "synonyms"),
    "metric": ("name", "expression", "description", "datatype", "synonyms", "instructions", "scope", "dataset"),
    "model": ("name", "description", "instructions", "synonyms"),
    "extension": ("key", "value"),
    "flag": ("severity", "message"),
}
RULE_KEYS = ("id", "title", "description", "enabled", "for", "applies_to", "when", "then", "suggested")
DEFAULT_FILE = pathlib.Path(__file__).with_name("default.rules.yaml")
BO_AGG = {"sum": "SUM", "count": "COUNT", "average": "AVG", "avg": "AVG", "min": "MIN", "minimum": "MIN",
          "max": "MAX", "maximum": "MAX"}


class RuleSetError(ValueError):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


# =========================================================================== load / check
def default_text() -> str:
    return DEFAULT_FILE.read_text(encoding="utf-8")


def load_rules(text_or_doc) -> tuple[dict, list[str]]:
    """Parse and check a rule set. Returns (doc, warnings); raises RuleSetError listing every problem."""
    if isinstance(text_or_doc, str):
        try:
            doc = yaml.safe_load(text_or_doc)
        except yaml.YAMLError as e:
            raise RuleSetError([f"YAML does not parse: {str(e).splitlines()[0]}"]) from e
    else:
        doc = copy.deepcopy(text_or_doc)
    if not isinstance(doc, dict):
        raise RuleSetError(["the rule set must be a YAML mapping with a `rules` list"])
    problems, warnings = [], []
    doc.setdefault("name", "rule set")
    doc.setdefault("settings", {})
    doc.setdefault("vars", {})
    doc.setdefault("type_map", [])
    if not isinstance(doc.get("rules"), list):
        problems.append("`rules` must be a list")
        raise RuleSetError(problems)
    for k in doc:
        if k not in ("rule_engine", "name", "description", "settings", "vars", "type_map", "rules"):
            warnings.append(f"unknown top-level key `{k}` is ignored")
    for i, t in enumerate(doc["type_map"] or []):
        if not isinstance(t, dict) or "match" not in t or "datatype" not in t:
            problems.append(f"type_map[{i}] needs `match` and `datatype`")
            continue
        try:
            re.compile(str(t["match"]))
        except re.error as e:
            problems.append(f"type_map[{i}] match is not a regular expression: {e}")
        if t["datatype"] not in DATATYPES + ("same",):
            problems.append(f"type_map[{i}] datatype `{t['datatype']}` is not an Ossie DataType")
    seen = set()
    for i, r in enumerate(doc["rules"]):
        where = f"rules[{i}]"
        if not isinstance(r, dict):
            problems.append(f"{where} must be a mapping")
            continue
        rid = r.get("id")
        if not rid:
            problems.append(f"{where} has no `id`")
        elif rid in seen:
            problems.append(f"rule id `{rid}` is used twice")
        seen.add(rid)
        where = f"rule `{rid or i}`"
        r.setdefault("enabled", True)
        r.setdefault("when", {})
        r.setdefault("then", {})
        for k in r:
            if k not in RULE_KEYS:
                warnings.append(f"{where}: unknown key `{k}` is ignored")
        el = r.get("for")
        if el not in ELEMENTS:
            problems.append(f"{where}: `for` must be one of {', '.join(ELEMENTS)}")
            continue
        if r.get("applies_to") is not None:
            ap = r["applies_to"] if isinstance(r["applies_to"], list) else [r["applies_to"]]
            bad = [a for a in ap if a not in md.KINDS]
            if bad:
                problems.append(f"{where}: applies_to {bad} not in {', '.join(md.KINDS)}")
            r["applies_to"] = ap
        if not isinstance(r["when"], dict):
            problems.append(f"{where}: `when` must be a mapping of conditions")
        if not isinstance(r["then"], dict) or not r["then"]:
            problems.append(f"{where}: `then` must say what to emit")
            continue
        for a, v in r["then"].items():
            if a not in ACTIONS[el]:
                problems.append(f"{where}: `{a}` is not an action for {el} (use {', '.join(ACTIONS[el])})")
            elif a in PROPS:
                if not isinstance(v, dict):
                    problems.append(f"{where}: `{a}` must be a mapping")
                    continue
                for p in v:
                    if p not in PROPS[a]:
                        problems.append(f"{where}: `{a}.{p}` is not a property (use {', '.join(PROPS[a])})")
        for k, v in _walk_regex(r["when"]):
            try:
                re.compile(_strip_tpl(v))
            except re.error as e:
                problems.append(f"{where}: `{k}` regex does not compile: {e}")
    if problems:
        raise RuleSetError(problems)
    return doc, warnings


def _strip_tpl(s: str) -> str:
    return re.sub(r"\{\{.*?\}\}", "x", str(s))


def _walk_regex(cond, path=""):
    if isinstance(cond, dict):
        for k, v in cond.items():
            if k in ("matches", "not_matches") and isinstance(v, str):
                yield path, v
            else:
                yield from _walk_regex(v, f"{path}.{k}" if path else k)
    elif isinstance(cond, list):
        for x in cond:
            yield from _walk_regex(x, path)


def dump_rules(doc: dict) -> str:
    class _D(yaml.SafeDumper):
        pass

    def _str(dumper, s):
        style = "|" if "\n" in s else None
        return dumper.represent_scalar("tag:yaml.org,2002:str", s, style=style)
    _D.add_representer(str, _str)
    doc = dict(doc)
    if isinstance(doc.get("rules"), list):          # leave out what load_rules filled in
        doc["rules"] = [{k: v for k, v in r.items() if not (k == "enabled" and v is True)
                         and not (k == "when" and v == {})} if isinstance(r, dict) else r for r in doc["rules"]]
    return yaml.dump(doc, Dumper=_D, sort_keys=False, allow_unicode=True, width=120, default_flow_style=False)


# =========================================================================== templates
_TPL = re.compile(r"\{\{\s*((?:(?!\}\}|\{\{).)*?)\s*\}\}", re.S)
_FN = re.compile(r"^([a-z_]+)(?:\((.*)\))?$", re.S)


def snake(s) -> str:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(s or ""))
    return re.sub(r"[^0-9a-zA-Z]+", "_", s).strip("_").lower()


def _words(s) -> str:
    return " ".join(w.capitalize() for w in snake(s).split("_") if w)


def _camel(s) -> str:
    p = snake(s).split("_")
    return p[0] + "".join(w.capitalize() for w in p[1:]) if p and p[0] else ""


def _singular(s) -> str:
    s = str(s or "")
    if re.search(r"IES$", s, re.I):
        return s[:-3] + ("Y" if s[-1].isupper() else "y")
    if re.search(r"(SS|US|IS)$", s, re.I):
        return s
    if re.search(r"(XES|SES|CHES|SHES)$", s, re.I):
        return s[:-2]
    return s[:-1] if re.search(r"S$", s, re.I) else s


def _strip(s, items, prefix: bool):
    s = str(s or "")
    items = items if isinstance(items, list) else [items] if items else []
    for it in sorted((str(i) for i in items if i), key=len, reverse=True):
        if prefix and s.lower().startswith(it.lower()) and len(s) > len(it):
            return s[len(it):]
        if not prefix and s.lower().endswith(it.lower()) and len(s) > len(it):
            return s[:-len(it)]
    return s


def _split_top(s: str, sep: str) -> list[str]:
    out, depth, quote, cur = [], 0, None, ""
    for ch in s:
        if quote:
            cur += ch
            if ch == quote:
                quote = None
            continue
        if ch in "'\"":
            quote = ch
        elif ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        elif ch == sep and depth == 0:
            out.append(cur)
            cur = ""
            continue
        cur += ch
    out.append(cur)
    return [x.strip() for x in out]


class Renderer:
    """Evaluates templates against a context; filters that need the engine (sql, dataset ...) reach it here."""

    def __init__(self, engine: "Engine"):
        self.e = engine

    # ------------------------------------------------------------- values
    def atom(self, tok: str, ctx: dict):
        tok = tok.strip()
        if not tok:
            return None
        if tok[0] in "'\"" and tok[-1] == tok[0] and len(tok) >= 2:
            return tok[1:-1]
        if tok[0] == "[" and tok[-1] == "]":
            return [self.atom(x, ctx) for x in _split_top(tok[1:-1], ",") if x]
        low = tok.lower()
        if low in ("true", "false"):
            return low == "true"
        if low in ("null", "none"):
            return None
        if re.fullmatch(r"-?\d+(\.\d+)?", tok):
            return float(tok) if "." in tok else int(tok)
        return lookup(ctx, tok)

    def expr(self, text: str, ctx: dict):
        parts = _split_top(text, "|")
        val = self.atom(parts[0], ctx)
        for f in parts[1:]:
            m = _FN.match(f.strip())
            if not m:
                raise ValueError(f"bad filter `{f}`")
            name, args = m.group(1), m.group(2)
            fn = FILTERS.get(name)
            if fn is None:
                raise ValueError(f"unknown filter `{name}` (use {', '.join(sorted(FILTERS))})")
            argv = [self.atom(a, ctx) for a in _split_top(args, ",")] if args and args.strip() else []
            val = fn(self, val, ctx, *argv)
        return val

    def render(self, value, ctx: dict):
        if isinstance(value, dict):
            return {k: self.render(v, ctx) for k, v in value.items()}
        if isinstance(value, list):
            out = []
            for v in value:
                r = self.render(v, ctx)
                if r in (None, "", []):
                    continue
                out.extend(r) if isinstance(r, list) and isinstance(v, str) and _TPL.fullmatch(v.strip()) \
                    else out.append(r)
            return out
        if not isinstance(value, str) or "{{" not in value:
            return value
        whole = _TPL.fullmatch(value.strip())
        if whole:
            return self.expr(whole.group(1), ctx)
        return _TPL.sub(lambda m: _text(self.expr(m.group(1), ctx)), value)


def _text(v) -> str:
    if v is None:
        return ""
    if isinstance(v, list):
        return ", ".join(_text(x) for x in v)
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def lookup(ctx: dict, path: str):
    cur = ctx
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit():
            cur = cur[int(part)] if int(part) < len(cur) else None
        else:
            return None
        if cur is None:
            return None
    return cur


def _sql_filter(r: Renderer, v, ctx, local: bool):
    if not v:
        return v
    return r.e.rewrite_sql(str(v), ctx, local)


def _filtered(r: Renderer, v, ctx, cond=None):
    """Fold a SAP BO measure's WHERE into its aggregate: SUM(x) + c -> SUM(CASE WHEN c THEN x END)."""
    if not v or not cond:
        return v
    from modules.sapbo import bo_sql
    agg, _ = bo_sql.resolve(str(v), prompt_mode="param")
    cnd, _ = bo_sql.resolve(str(cond), prompt_mode="param")
    return bo_sql.filter_form(agg, cnd)[1]


FILTERS = {
    "lower": lambda r, v, c: _text(v).lower(),
    "upper": lambda r, v, c: _text(v).upper(),
    "title": lambda r, v, c: _text(v).title(),
    "trim": lambda r, v, c: _text(v).strip(),
    "snake": lambda r, v, c: snake(v),
    "camel": lambda r, v, c: _camel(v),
    "pascal": lambda r, v, c: _camel(v)[:1].upper() + _camel(v)[1:],
    "words": lambda r, v, c: _words(v),
    "singular": lambda r, v, c: _singular(v),
    "strip_prefix": lambda r, v, c, items=None: _strip(v, items, True),
    "strip_suffix": lambda r, v, c, items=None: _strip(v, items, False),
    "replace": lambda r, v, c, a="", b="": _text(v).replace(str(a), str(b or "")),
    "regex_replace": lambda r, v, c, p="", b="": re.sub(str(p), str(b or ""), _text(v), flags=re.I),
    "default": lambda r, v, c, d=None: d if v in (None, "", []) else v,
    "join": lambda r, v, c, sep=", ": str(sep).join(_text(x) for x in (v or [])) if isinstance(v, list) else _text(v),
    "first": lambda r, v, c: (v[0] if v else None) if isinstance(v, list) else v,
    "last": lambda r, v, c: (v[-1] if v else None) if isinstance(v, list) else v,
    "length": lambda r, v, c: len(v or []),
    "list": lambda r, v, c: v if isinstance(v, list) else ([] if v in (None, "") else [v]),
    "agg": lambda r, v, c: BO_AGG.get(_text(v).lower(), ""),
    "datatype": lambda r, v, c: r.e.map_type(v),
    "dataset": lambda r, v, c: r.e.dataset_name(v),
    "filtered": _filtered,
    "sql": lambda r, v, c: _sql_filter(r, v, c, False),
    "local_sql": lambda r, v, c: _sql_filter(r, v, c, True),
}


# =========================================================================== conditions
def _eq(a, b) -> bool:
    if isinstance(a, str) and isinstance(b, str):
        return a.lower() == b.lower()
    return a == b


def _as_list(v) -> list:
    return v if isinstance(v, list) else [] if v in (None, "") else [v]


def _test(r: Renderer, val, test, ctx) -> bool:
    if isinstance(test, list):
        test = {"in": test}
    if not isinstance(test, dict):
        return _eq(val, r.render(test, ctx))
    for op, arg in test.items():
        arg = r.render(arg, ctx)
        if op == "equals" and not _eq(val, arg):
            return False
        if op == "not_equals" and _eq(val, arg):
            return False
        if op == "in" and not any(_eq(val, x) for x in _as_list(arg)):
            return False
        if op == "not_in" and any(_eq(val, x) for x in _as_list(arg)):
            return False
        if op in ("matches", "not_matches"):
            hit = bool(re.search(str(arg), _text(val), re.I)) if arg not in (None, "") else False
            if hit != (op == "matches"):
                return False
        if op == "starts_with" and not any(_text(val).lower().startswith(str(x).lower()) for x in _as_list(arg)):
            return False
        if op == "ends_with" and not any(_text(val).lower().endswith(str(x).lower()) for x in _as_list(arg)):
            return False
        if op == "contains":
            hay = [_text(x).lower() for x in val] if isinstance(val, list) else _text(val).lower()
            if str(arg).lower() not in hay:
                return False
        if op in ("exists", "empty"):
            has = val not in (None, "", [], {})
            if (has if op == "exists" else not has) != bool(arg):
                return False
        if op in ("gt", "gte", "lt", "lte"):
            try:
                a, b = float(val if not isinstance(val, list) else len(val)), float(arg)
            except (TypeError, ValueError):
                return False
            if not {"gt": a > b, "gte": a >= b, "lt": a < b, "lte": a <= b}[op]:
                return False
        if op not in ("equals", "not_equals", "in", "not_in", "matches", "not_matches", "starts_with", "ends_with",
                      "contains", "exists", "empty", "gt", "gte", "lt", "lte"):
            raise ValueError(f"unknown condition `{op}`")
    return True


def holds(r: Renderer, when: dict, ctx: dict, el: str) -> bool:
    for k, test in (when or {}).items():
        if k == "all":
            if not all(holds(r, w, ctx, el) for w in _as_list(test)):
                return False
        elif k == "any":
            if not any(holds(r, w, ctx, el) for w in _as_list(test)):
                return False
        elif k == "not":
            if holds(r, test, ctx, el):
                return False
        else:
            path = k if k.split(".")[0] in ctx else f"{el}.{k}"
            if not _test(r, lookup(ctx, path), test, ctx):
                return False
    return True


# =========================================================================== runner
@dataclass
class Result:
    ossie: dict
    findings: list = field(default_factory=list)       # {severity, rule, element, message}
    stats: dict = field(default_factory=dict)          # rule id -> {matched, applied, errors}
    trace: list = field(default_factory=list)          # {element, kind, output, rules}
    vars: dict = field(default_factory=dict)
    vars_why: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)

    @property
    def yaml(self) -> str:
        from modules.ossie import dump_yaml
        return dump_yaml(self.ossie)


def _uniq(name: str, used: set) -> str:
    base, n = name, 2
    while name.lower() in used:
        name = f"{base}_{n}"
        n += 1
    used.add(name.lower())
    return name


class Engine:
    def __init__(self, rules: dict, meta: dict):
        from .adapt import resolve_vars
        self.rules, self.meta = rules, meta
        self.r = Renderer(self)
        self.vars, self.vars_why = resolve_vars(rules.get("vars") or {}, meta)
        self.types = [(re.compile(str(t["match"]), re.I), t["datatype"]) for t in rules.get("type_map") or []]
        self.findings, self.trace = [], []
        self.stats = {r["id"]: {"matched": 0, "applied": 0, "errors": 0} for r in rules["rules"]}
        self.ds: dict[str, dict] = {}            # table name -> dataset under construction
        self.fields: dict[tuple, dict] = {}       # (table, COLUMN) -> field
        self.rels, self.metrics, self.ext = [], [], {}
        self.model = {}
        self.used_ds, self.used_metrics = set(), set()
        key_sfx = [s.upper() for s in _as_list(self.vars.get("key_suffixes"))]
        joined = {(j["from_table"], c.upper()) for j in meta["joins"] for c in j["from_columns"]} | \
                 {(j["to_table"], c.upper()) for j in meta["joins"] for c in j["to_columns"]}
        self.base = {"meta": {**{k: meta[k] for k in ("kind", "name", "description", "dialect")},
                              "source_label": md.KINDS.get(meta["kind"], meta["kind"]),
                              "counts": md.summary(meta)},
                     "vars": self.vars, "settings": rules.get("settings") or {}}
        for t in meta["tables"]:
            for i, c in enumerate(t["columns"]):
                c["position"] = i
                c["datatype"] = self.map_type(c.get("uc_type")) or self.map_type(c.get("type"))
                c["source_name"] = self._source_name(t, c)
                c["in_join"] = (t["name"], c["name"].upper()) in joined
                c["is_key"] = bool(c.get("pk") or c["in_join"] or any(c["name"].upper().endswith(s) for s in key_sfx))
                c["numeric"] = c["datatype"] in ("Integer", "Decimal", "Float")
        for o in meta["objects"]:
            o["ossie_type"] = self.map_type(o.get("datatype"))
            if o.get("projection") and o.get("kind") == "measure":
                o["aggregation"] = BO_AGG.get(str(o["projection"]).lower(), "")

    # ------------------------------------------------------------- helpers the filters use
    def map_type(self, raw) -> str | None:
        if not raw:
            return None
        for rx, dt in self.types:
            if rx.search(str(raw).strip()):
                if dt == "same":
                    return next((d for d in DATATYPES if d.lower() == str(raw).strip().lower()), None)
                return dt
        return None

    def _source_name(self, t, c) -> str:
        # SAP BO column names are upper case; the Unity Catalog tables they map to use lower case
        return c["name"].lower() if self.meta["kind"] == "sap_bo" else c["name"]

    def dataset_name(self, table) -> str | None:
        d = self.ds.get(str(table or "")) or self.ds.get(str(table or "").upper())
        return d["props"]["name"] if d else None

    def _field_for(self, table: str, col: str):
        return self.fields.get((table, col.upper()))

    def rewrite_sql(self, text: str, ctx: dict, local: bool) -> str | None:
        from modules.sapbo import bo_sql
        resolved, _notes = bo_sql.resolve(text, prompt_mode="param")
        by_upper = {k.upper(): k for k in self.ds}
        home = (ctx.get("object") or {}).get("table") or (ctx.get("table") or {}).get("name")

        def resolver(t, c):
            tk = by_upper.get(t, t)
            f = self._field_for(tk, c)
            if f is None or tk not in self.ds:
                raise KeyError(f"{t}.{c}")
            if local:
                if tk != home:
                    raise KeyError(f"{t}.{c} (another table)")
                return None, f["name"]
            return self.ds[tk]["props"]["name"], f["name"]
        out, _rules, err = bo_sql.rewrite(resolved.replace(":", "__p_"), self.meta.get("dialect") or "oracle",
                                          resolver)
        if err:
            raise ValueError(err)
        return out.replace("__p_", ":")

    # ------------------------------------------------------------- rule application
    def _rules_for(self, el: str):
        kind = self.meta["kind"]
        for r in self.rules["rules"]:
            if r.get("for") != el or not r.get("enabled", True):
                continue
            if r.get("applies_to") and kind not in r["applies_to"]:
                continue
            yield r

    def _flag(self, sev, rule, element, msg):
        self.findings.append({"severity": sev, "rule": rule, "element": element, "message": msg})

    def _apply(self, el: str, ctx: dict, label: str, on_action) -> tuple[bool, list[str]]:
        """Run every matching rule on one element. Returns (skipped, rule ids applied)."""
        applied, skipped = [], False
        for r in self._rules_for(el):
            try:
                if not holds(self.r, r.get("when") or {}, ctx, el):
                    continue
            except Exception as e:  # noqa: BLE001
                self.stats[r["id"]]["errors"] += 1
                self._flag("error", r["id"], label, f"condition failed: {e}")
                continue
            self.stats[r["id"]]["matched"] += 1
            then = r["then"]
            try:
                for a, v in then.items():
                    if a in ("stop", "skip"):
                        continue
                    if a == "flag":
                        f = self.r.render(v, ctx)
                        self._flag(f.get("severity", "info"), r["id"], label, f.get("message") or r.get("title"))
                        continue
                    if a == "primary_key":
                        on_action(a, bool(self.r.render(v, ctx)), r["id"])
                        continue
                    on_action(a, self._render_props(v, ctx), r["id"])
                self.stats[r["id"]]["applied"] += 1
                applied.append(r["id"])
            except Exception as e:  # noqa: BLE001
                self.stats[r["id"]]["errors"] += 1
                self._flag("warning", r["id"], label, f"could not apply: {e}")
            if then.get("skip"):
                skipped = True
            if then.get("stop") or skipped:
                break
        return skipped, applied

    def _render_props(self, v: dict, ctx: dict) -> dict:
        out = {}
        for k, x in (v or {}).items():
            out[k] = self.r.render(x, ctx)
        return out

    @staticmethod
    def _merge(target: dict, props: dict) -> None:
        for k, v in props.items():
            if v in (None, "", []):
                continue
            if k == "synonyms":
                target[k] = list(dict.fromkeys(_as_list(target.get(k)) + [str(s) for s in _as_list(v)]))
            else:
                target[k] = v

    # ------------------------------------------------------------- phases
    def run(self) -> Result:
        self._tables()
        self._columns()
        self._joins()
        self._objects()
        self._model()
        doc = self._assemble()
        return Result(doc, self.findings, self.stats, self.trace, self.vars, self.vars_why)

    def _tables(self):
        for t in self.meta["tables"]:
            ctx = dict(self.base, table=t)
            props, metrics = {}, []

            def act(a, p, rid):
                if a == "dataset":
                    self._merge(props, p)
                    if props.get("name"):
                        t["dataset"] = props["name"]
                elif a == "metric":
                    metrics.append((p, rid))
            skipped, applied = self._apply("table", ctx, f"table {t['name']}", act)
            if skipped or not props.get("name"):
                if not skipped:
                    self._flag("info", None, f"table {t['name']}", "no rule made a dataset of it")
                t["dataset"] = None
                self.trace.append({"kind": "table", "element": t["name"], "output": "— left out —",
                                   "rules": applied})
                continue
            props["name"] = _uniq(str(props["name"]), self.used_ds)
            t["dataset"] = props["name"]
            props.setdefault("source", t.get("source") or t["name"])
            self.ds[t["name"]] = {"props": props, "rules": applied, "fields": [], "pk": [], "metrics": [],
                                  "used_fields": set(), "used_metrics": set(), "table": t}
            for p, rid in metrics:
                self._add_metric(p, rid, f"table {t['name']}", t["name"])
            self.trace.append({"kind": "table", "element": t["name"], "output": f"dataset {props['name']}",
                               "rules": applied})

    def _columns(self):
        for tname, d in self.ds.items():
            t = d["table"]
            for c in t["columns"]:
                ctx = dict(self.base, table=t, column=c)
                props, metrics, pk = {}, [], [False]

                def act(a, p, rid):
                    if a == "field":
                        self._merge(props, p)
                        if props.get("name"):
                            c["field"] = props["name"]
                    elif a == "primary_key":
                        pk[0] = p
                    elif a == "metric":
                        metrics.append((p, rid))
                label = f"column {tname}.{c['name']}"
                skipped, applied = self._apply("column", ctx, label, act)
                if skipped or not props.get("name"):
                    c["field"] = None
                    self.trace.append({"kind": "column", "element": f"{tname}.{c['name']}", "output": "— left out —",
                                       "rules": applied})
                    continue
                props["name"] = _uniq(snake(props["name"]) if not re.fullmatch(r"[A-Za-z_]\w*", str(props["name"]))
                                      else str(props["name"]), d["used_fields"])
                props.setdefault("expression", c["name"])
                c["field"] = props["name"]
                props["_rules"] = applied
                props["_column"] = c["name"]
                d["fields"].append(props)
                self.fields[(tname, c["name"].upper())] = props
                if pk[0]:
                    d["pk"].append(props["name"])
                for p, rid in metrics:
                    self._add_metric(p, rid, label, tname)
                self.trace.append({"kind": "column", "element": f"{tname}.{c['name']}",
                                   "output": f"field {d['props']['name']}.{props['name']}", "rules": applied})

    def _ensure_field(self, tname: str, col: str, why: str) -> str | None:
        f = self._field_for(tname, col)
        if f:
            return f["name"]
        d = self.ds.get(tname)
        if not d:
            return None
        name = _uniq(snake(col), d["used_fields"])
        f = {"name": name, "expression": col.lower() if self.meta["kind"] == "sap_bo" else col,
             "description": f"Key column (added so the {why} can name it)", "_rules": [], "_column": col}
        d["fields"].append(f)
        self.fields[(tname, col.upper())] = f
        return name

    def _joins(self):
        used = set()
        for j in self.meta["joins"]:
            label = f"join {j.get('id')}"
            fd, td = self.ds.get(j["from_table"]), self.ds.get(j["to_table"])
            if not fd or not td:
                self.trace.append({"kind": "join", "element": j.get("id"), "output": "— left out (table not in "
                                   "the model) —", "rules": []})
                continue
            j["from_dataset"], j["to_dataset"] = fd["props"]["name"], td["props"]["name"]
            ctx = dict(self.base, join=j)
            props = {}
            skipped, applied = self._apply("join", ctx, label, lambda a, p, rid: self._merge(props, p))
            if skipped or not props.get("name"):
                self.trace.append({"kind": "join", "element": j.get("id"), "output": "— left out —", "rules": applied})
                continue
            fc = props.get("from_columns") or [self._ensure_field(j["from_table"], c, "relationship")
                                               for c in j["from_columns"]]
            tc = props.get("to_columns") or [self._ensure_field(j["to_table"], c, "relationship")
                                             for c in j["to_columns"]]
            rel = {"name": _uniq(str(props["name"]), used), "from": props.get("from") or j["from_dataset"],
                   "to": props.get("to") or j["to_dataset"], "from_columns": fc, "to_columns": tc}
            if props.get("synonyms"):
                rel["ai_context"] = {"synonyms": _as_list(props["synonyms"])}
            if self.rules["settings"].get("trace"):
                rel["nonportable_extensions"] = [{"vendor_name": VENDOR, "data": {
                    "rules": applied, "source": j.get("expression") or j.get("id")}}]
            self.rels.append(rel)
            self.trace.append({"kind": "join", "element": j.get("id"), "output": f"relationship {rel['name']}",
                               "rules": applied})

    def _add_metric(self, p: dict, rid: str, label: str, table: str | None):
        if not p.get("name") or not p.get("expression"):
            self._flag("warning", rid, label, "metric left out: it needs a name and an expression")
            return
        if p.get("scope") == "dataset" or p.get("dataset"):
            tname = table
            if p.get("dataset"):
                tname = next((k for k, d in self.ds.items() if d["props"]["name"] == p["dataset"]), None)
            d = self.ds.get(tname) if tname else None
            if not d:
                self._flag("warning", rid, label, "dataset metric left out: its dataset is not in the model")
                return
            p = dict(p, name=_uniq(snake(p["name"]), d["used_metrics"]), _rules=[rid])
            d["metrics"].append(p)
            out = f"metric {d['props']['name']}.{p['name']}"
        else:
            want = snake(p["name"])
            p = dict(p, name=_uniq(want, self.used_metrics), _rules=[rid])
            if p["name"] != want:
                self._flag("info", rid, label, f"a metric named {want} already exists, so this one is {p['name']}")
            self.metrics.append(p)
            out = f"metric {p['name']}"
        self.trace.append({"kind": "metric", "element": label.split(" ", 1)[-1], "output": out, "rules": [rid]})

    def _objects(self):
        for o in self.meta["objects"]:
            o["dataset"] = self.dataset_name(o.get("table"))
            ctx = dict(self.base, object=o)
            label = f"{o['kind']} '{o['name']}'"
            outs = []

            def act(a, p, rid):
                if a == "metric":
                    self._add_metric(p, rid, label, o.get("table"))
                    outs.append("metric")
                elif a == "field":
                    outs.append(self._object_field(o, p, rid, label))
                elif a == "extension":
                    if p.get("key"):
                        val = {k: v for k, v in (p.get("value") or {}).items() if v not in (None, "", [])} \
                            if isinstance(p.get("value"), dict) else p.get("value")
                        self.ext.setdefault(str(p["key"]), []).append(val)
                        outs.append(f"extension {p['key']}")
            skipped, applied = self._apply("object", ctx, label, act)
            if not any(x and x.startswith(("field", "extension")) for x in outs):
                self.trace.append({"kind": "object", "element": o["name"],
                                   "output": "— left out —" if skipped or not applied else ", ".join(
                                       x for x in outs if x) or "—", "rules": applied})

    def _object_field(self, o, p, rid, label) -> str | None:
        mode = p.get("mode") or "auto"
        if mode in ("auto", "enrich") and o.get("bare_column"):
            f = self._field_for(o["table"], o["column"]) if o.get("table") else None
            if f:
                upd = {k: v for k, v in p.items() if k not in ("mode", "name", "expression", "dataset")}
                self._merge(f, upd)
                f["_rules"] = list(dict.fromkeys(f["_rules"] + [rid]))
                f.setdefault("_objects", []).append(o["name"])
                d = self.ds[o["table"]]
                out = f"field {d['props']['name']}.{f['name']} (enriched)"
                self.trace.append({"kind": "object", "element": o["name"], "output": out, "rules": [rid]})
                return out
            if mode == "enrich":
                self._flag("info", rid, label, "its column is not a field in the model, so nothing was enriched")
                return None
        if mode == "enrich":
            return None
        tname = o.get("table")
        if p.get("dataset"):
            tname = next((k for k, d in self.ds.items() if d["props"]["name"] == p["dataset"]), None)
        d = self.ds.get(tname) if tname else None
        if not d or not p.get("name") or not p.get("expression"):
            self._flag("warning", rid, label, "field left out: it needs a dataset (one table), a name and an "
                                              "expression")
            return None
        f = {k: v for k, v in p.items() if k not in ("mode", "dataset") and v not in (None, "", [])}
        f["name"] = _uniq(snake(f["name"]), d["used_fields"])
        f["_rules"], f["_objects"] = [rid], [o["name"]]
        d["fields"].append(f)
        out = f"field {d['props']['name']}.{f['name']} (added)"
        self.trace.append({"kind": "object", "element": o["name"], "output": out, "rules": [rid]})
        return out

    def _model(self):
        ctx = dict(self.base, model={"datasets": len(self.ds), "metrics": len(self.metrics),
                                     "relationships": len(self.rels)})
        _skipped, applied = self._apply("model", ctx, "model",
                                        lambda a, p, rid: self._merge(self.model, p))
        self.model["_rules"] = applied

    # ------------------------------------------------------------- output
    def _ai(self, src: dict):
        ai = {}
        if src.get("instructions"):
            ai["instructions"] = str(src["instructions"])
        if src.get("synonyms"):
            ai["synonyms"] = [str(s) for s in _as_list(src["synonyms"])][:10]
        return ai or None

    def _ext(self, data: dict):
        data = {k: v for k, v in data.items() if v not in (None, "", [], {})}
        return [{"vendor_name": VENDOR, "data": data}] if data and self.rules["settings"].get("trace") else None

    def _dtype(self, v, label):
        if v in (None, ""):
            return None
        if v in DATATYPES:
            return v
        self._flag("warning", None, label, f"datatype `{v}` is not an Ossie DataType; left out")
        return None

    def _field_out(self, f: dict, ds_name: str) -> dict:
        out = {"name": f["name"], "expression": {"sql": str(f["expression"])}}
        if f.get("is_time") in (True, "true", "True"):
            out["dimension"] = {"is_time": True}
        if f.get("label"):
            out["label"] = str(f["label"])
        if f.get("description"):
            out["description"] = str(f["description"])
        dt = self._dtype(f.get("datatype"), f"field {ds_name}.{f['name']}")
        if dt:
            out["datatype"] = dt
        ai = self._ai(f)
        if ai:
            out["ai_context"] = ai
        ext = self._ext({"rules": f.get("_rules"), "column": f.get("_column"), "bo_objects": f.get("_objects")})
        if ext:
            out["nonportable_extensions"] = ext
        return out

    def _metric_out(self, m: dict) -> dict:
        out = {"name": m["name"], "expression": {"sql": str(m["expression"])}}
        if m.get("description"):
            out["description"] = str(m["description"])
        dt = self._dtype(m.get("datatype"), f"metric {m['name']}")
        if dt:
            out["datatype"] = dt
        ai = self._ai(m)
        if ai:
            out["ai_context"] = ai
        ext = self._ext({"rules": m.get("_rules")})
        if ext:
            out["nonportable_extensions"] = ext
        return out

    def _assemble(self) -> dict:
        settings = self.rules.get("settings") or {}
        name = self.model.get("name") or self.r.render(settings.get("model_name") or "", self.base) \
            or snake(self.meta["name"]) or "model"
        doc = {"version": OSSIE_VERSION, "name": snake(name) if not re.fullmatch(r"\w+", str(name)) else str(name)}
        desc = self.model.get("description") or self.r.render(settings.get("model_description") or "", self.base)
        if desc:
            doc["description"] = str(desc)
        ai = self._ai(self.model)
        if ai:
            doc["ai_context"] = ai
        datasets = []
        for d in self.ds.values():
            p = d["props"]
            ds = {"name": p["name"], "source": str(p["source"])}
            pk = _as_list(p.get("primary_key")) or d["pk"]
            names = {f["name"] for f in d["fields"]}
            pk = [x if x in names else (self._field_for(d["table"]["name"], str(x)) or {}).get("name") for x in pk]
            if pk and all(pk):
                ds["primary_key"] = list(dict.fromkeys(pk))
            elif pk:
                self._flag("warning", None, f"dataset {p['name']}", "primary key left out: a key column is not a field")
            if p.get("description"):
                ds["description"] = str(p["description"])
            ai = self._ai(p)
            if ai:
                ds["ai_context"] = ai
            if not d["fields"]:
                self._flag("warning", None, f"dataset {p['name']}", "it has no fields")
            ds["fields"] = [self._field_out(f, p["name"]) for f in d["fields"]]
            if d["metrics"]:
                ds["metrics"] = [self._metric_out(m) for m in d["metrics"]]
            ext = self._ext({"rules": d["rules"], "table": d["table"]["name"], "role": d["table"].get("role")})
            if ext:
                ds["nonportable_extensions"] = ext
            datasets.append(ds)
        doc["datasets"] = datasets
        if self.rels:
            doc["relationships"] = self.rels
        if self.metrics:
            doc["metrics"] = [self._metric_out(m) for m in self.metrics]
        ext = {"rule_set": self.rules.get("name"), "input": self.base["meta"]["source_label"],
               "input_name": self.meta["name"], **self.ext}
        if self.model.get("_rules") and settings.get("trace"):
            ext["rules"] = self.model["_rules"]
        doc["nonportable_extensions"] = [{"vendor_name": VENDOR, "data": ext}]
        return doc


def run(rules, meta: dict) -> Result:
    """Run a rule set (text or parsed) over normalized metadata."""
    doc, warnings = load_rules(rules)
    meta = copy.deepcopy(meta)
    res = Engine(doc, meta).run()
    res.warnings = warnings
    return res
