"""
Describe a model in plain English and get an Apache Ossie skeleton, with no LLM call
(after Ontology Anything's "describe the schema in plain English").

One sentence per line or per full stop. What it reads:

  A Customer has a name, an email (key) and a tier (one of gold, silver or bronze).
  An Order has an order id (key), a total (number, in USD) and a placed date.
  An Order is placed by one Customer.              many-to-one: Order gets customer_id -> Customer
  A Customer has many Orders.                      one-to-many: the same link seen from the other side
  Many Orders contain many Products.               many-to-many (needs a bridge table; noted)
  A Customer is a person or company that buys from us.        description
  A Wholesale Customer is a kind of Customer.     sub-type (kept as a note and a description)
  Customers are also called clients or buyers.    synonyms
  Revenue is the sum of Order total.               metric (sum, average, minimum, maximum, count / number of,
  Order count is the number of Orders.              number of distinct)
  Average order value is Revenue divided by Order count.     ratio of two metrics

Field hints in brackets: key, required, number / integer / decimal / text / date / datetime / timestamp /
boolean / yes-no, "in <unit>", "one of a, b or c". Words ending in date / _at / time become dates.
`parse(text)` returns (Ossie document, notes); every line it cannot read is listed in the notes.
"""
from __future__ import annotations

import re

ARTICLE = r"(?:an?|the|each|every)"
_SPLIT_FIELDS = re.compile(r",\s*(?![^()]*\))|\s+and\s+(?![^()]*\))")
AGG = {"sum": "SUM", "total": "SUM", "average": "AVG", "mean": "AVG", "minimum": "MIN", "min": "MIN",
       "maximum": "MAX", "max": "MAX", "count": "COUNT", "number": "COUNT"}
TYPES = {"number": "Decimal", "numeric": "Decimal", "decimal": "Decimal", "amount": "Decimal", "money": "Decimal",
         "integer": "Integer", "int": "Integer", "whole number": "Integer", "count": "Integer",
         "text": "String", "string": "String", "date": "Date", "datetime": "DateTime", "timestamp": "DateTime",
         "time": "DateTime", "boolean": "Boolean", "yes/no": "Boolean", "yes-no": "Boolean", "flag": "Boolean"}


def snake(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(text).strip().lower()).strip("_")


def singular(word: str) -> str:
    w = word.strip()
    low = w.lower()
    if low.endswith("ies") and len(w) > 4:
        return w[:-3] + ("Y" if w[-3:].isupper() else "y")
    if re.search(r"(ss|sh|ch|x|z)es$", low):
        return w[:-2]
    if low.endswith("s") and not low.endswith("ss") and len(w) > 3:
        return w[:-1]
    return w


def plural(word: str) -> str:
    low = word.lower()
    if re.search(r"[^aeiou]y$", low):
        return word[:-1] + "ies"
    if re.search(r"(s|sh|ch|x|z)$", low):
        return word + "es"
    return word + "s"


def _stem(cid: str) -> str:
    """'OrderProduct' -> 'order_product'."""
    return snake("_".join(re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z0-9]+", cid) or [cid]))


def table_name(cid: str) -> str:
    """'OrderProduct' -> 'order_products'."""
    words = re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z0-9]+", cid) or [cid]
    words[-1] = plural(words[-1])
    return snake("_".join(words))


def concept(name: str) -> str:
    """'wholesale customers' -> 'WholesaleCustomer'."""
    words = re.findall(r"[A-Za-z0-9]+", name)
    if not words:
        return ""
    words[-1] = singular(words[-1])
    return "".join(w[:1].upper() + w[1:] for w in words)


def _strip_article(s: str) -> str:
    return re.sub(rf"^(?:{ARTICLE}|one|many|several|multiple|some)\s+", "", s.strip(), flags=re.I)


class _Model:
    def __init__(self):
        self.datasets: dict[str, dict] = {}
        self.rels: list[dict] = []
        self.metrics: list[dict] = []
        self.notes: list[str] = []
        self.order: list[str] = []

    def ds(self, name: str) -> dict:
        cid = concept(name)
        if cid not in self.datasets:
            self.datasets[cid] = {"name": cid, "fields": {}, "pk": [], "description": None, "synonyms": [],
                                  "parent": None}
            self.order.append(cid)
        return self.datasets[cid]

    def known(self, name: str) -> str | None:
        cid = concept(name)
        return cid if cid in self.datasets else None


def _field(model: _Model, ds: dict, spec: str) -> None:
    spec = _strip_article(spec.strip().rstrip("."))
    m = re.match(r"(.*?)\s*\((.*)\)\s*$", spec)
    name, hints = (m.group(1), m.group(2)) if m else (spec, "")
    fname = snake(name)
    if not fname:
        return
    f = {"name": fname, "datatype": None, "description": None, "values": None, "unit": None, "required": False}
    for h in [x.strip() for x in re.split(r",\s*(?![^,]*\bor\b[^,]*$)|;", hints) if x.strip()] if hints else []:
        low = h.lower()
        one_of = re.match(r"one of\s+(.+)", low)
        if one_of:
            vals = [v.strip(" '\"") for v in re.split(r",\s*|\s+or\s+|\s+and\s+", h[len("one of"):].strip())]
            f["values"] = [v for v in vals if v]
            f["datatype"] = f["datatype"] or "String"
        elif low in ("key", "id", "identifier", "primary key", "unique key"):
            if fname not in ds["pk"]:
                ds["pk"].append(fname)
            f["required"] = True
        elif low in ("required", "mandatory", "not null"):
            f["required"] = True
        elif low.startswith("in "):
            f["unit"] = h[3:].strip()
            f["datatype"] = f["datatype"] or "Decimal"
        elif low in TYPES:
            f["datatype"] = TYPES[low]
        else:
            model.notes.append(f"{ds['name']}.{fname}: did not understand “{h}”")
    if not f["datatype"]:
        if re.search(r"(^|_)(date|day|dob)$|_on$", fname):
            f["datatype"] = "Date"
        elif re.search(r"(_at|_time|timestamp)$", fname):
            f["datatype"] = "DateTime"
        elif re.search(r"(^|_)(id|key|number|no|code)$", fname) and fname not in ("phone_number",):
            f["datatype"] = "String" if fname.endswith("code") else "Integer"
        elif re.search(r"(amount|price|total|cost|revenue|value|rate|pct|percent)$", fname):
            f["datatype"] = "Decimal"
        elif re.search(r"(count|qty|quantity)$", fname):
            f["datatype"] = "Integer"
        elif re.search(r"^(is|has)_", fname):
            f["datatype"] = "Boolean"
        else:
            f["datatype"] = "String"
    ds["fields"].setdefault(fname, f)


def _ensure_pk(ds: dict) -> str:
    if not ds["pk"]:
        pk = f"{_stem(ds['name'])}_id"
        ds["fields"].setdefault(pk, {"name": pk, "datatype": "Integer", "description": "Identifier (added)",
                                     "values": None, "unit": None, "required": True})
        ds["fields"] = {pk: ds["fields"].pop(pk), **ds["fields"]}
        ds["pk"].append(pk)
    return ds["pk"][0]


def _link(model: _Model, many: str, one: str, verb: str, line: str) -> None:
    """`many` holds the foreign key to `one`."""
    a, b = model.ds(many), model.ds(one)
    pk = _ensure_pk(b)
    fk = pk if pk.startswith(_stem(b["name"])) else f"{_stem(b['name'])}_{pk}"
    if fk in a["fields"] and fk in a["pk"]:
        fk = f"{_stem(b['name'])}_ref"
    a["fields"].setdefault(fk, {"name": fk, "datatype": b["fields"][pk]["datatype"],
                                "description": f"The {b['name']} this {a['name']} {verb}".strip(),
                                "values": None, "unit": None, "required": False})
    name = snake(f"{_stem(a['name'])} {verb} {_stem(b['name'])}") if verb else \
        f"{_stem(a['name'])}_to_{_stem(b['name'])}"
    if any(r["from"] == a["name"] and r["to"] == b["name"] and r["from_columns"] == [fk] for r in model.rels):
        return
    model.rels.append({"name": name, "from": a["name"], "to": b["name"], "from_columns": [fk], "to_columns": [pk],
                       "description": line})


def _metric_expr(model: _Model, text: str) -> tuple[str | None, str | None]:
    """'the sum of Order total' -> ('SUM(order.total)', base). Returns (None, reason) when unreadable."""
    t = text.strip().rstrip(".")
    ratio = re.match(r"(.+?)\s+(?:divided by|over|per)\s+(.+)$", t, re.I)
    if ratio:
        left, lb = _metric_expr(model, ratio.group(1))
        right, rb = _metric_expr(model, ratio.group(2))
        if left and right:
            return f"({left}) / NULLIF({right}, 0)", lb
        return None, lb if not left else rb
    named = next((m for m in model.metrics if m["name"] == snake(t) or snake(t) == snake(m.get("label", ""))), None)
    if named:
        return named["expression"]["sql"], named.get("_base")
    m = re.match(r"(?:the\s+)?(sum|total|average|mean|minimum|min|maximum|max|count|number)\s+of\s+"
                 r"(distinct\s+)?(.+)$", t, re.I)
    if not m:
        return None, f"“{t}” is not “the sum / average / number of …”"
    agg, distinct, rest = AGG[m.group(1).lower()], bool(m.group(2)), _strip_article(m.group(3))
    words = rest.split()
    for n in range(len(words), 0, -1):            # longest known concept first: "Order total" -> Order + total
        cid = model.known(" ".join(words[:n]))
        if cid:
            col = snake(" ".join(words[n:]))
            ds = model.datasets[cid]
            if not col:
                if agg != "COUNT":
                    return None, f"say which {cid} field to {m.group(1).lower()}"
                return f"COUNT({'DISTINCT ' if distinct else ''}{cid}.{_ensure_pk(ds)})", cid
            if col not in ds["fields"]:
                alt = next((f for f in ds["fields"] if f.endswith(col) or col.endswith(f)), None)
                if not alt:
                    return None, f"{cid} has no field “{col}”"
                col = alt
            inner = f"DISTINCT {cid}.{col}" if distinct else f"{cid}.{col}"
            return f"{agg}({inner})", cid
    return None, f"no concept named in “{rest}”"


SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])|\n+")


def parse(text: str, source_prefix: str = "", model_name: str = "described_model") -> tuple[dict, list[str]]:
    model = _Model()
    lines = [s.strip(" .\t") for s in SENTENCE.split(text or "") if s.strip(" .\t")]
    lines = [s for s in lines if not s.startswith("#")]
    deferred: list[str] = []
    rel_lines: list[str] = []
    for phase in ("fields", "relationships"):
        for line in (lines if phase == "fields" else rel_lines):
            _read_line(model, line, phase, deferred, rel_lines)
    _finish(model, deferred)
    return _to_ossie(model, source_prefix, model_name), model.notes


def _read_line(model: _Model, line: str, phase: str, deferred: list[str], rel_lines: list[str]) -> None:
    if True:
        low = line.lower()
        m = re.match(rf"^(?:{ARTICLE}\s+)?(.+?)\s+(?:has|have|contains?|includes?|records?)\s+(?!many\b|one\b|several\b|multiple\b|a single\b)(.+)$", line, re.I)
        many_rel = re.match(rf"^(?:{ARTICLE}\s+)?(.+?)\s+(has|have|contains?|includes?|owns?|places?|makes?|holds?)\s+"
                            r"(?:many|several|multiple|zero or more|one or more)\s+(.+)$", line, re.I)
        one_rel = re.match(rf"^(?:{ARTICLE}\s+)?(.+?)\s+((?:is|are)\s+\w+\s+(?:by|to|in|for|from|at|on)|belongs to|"
                           r"\w+s?\s+to|\w+s|has)\s+(?:exactly\s+)?(?:one|a single|a|an)\s+(.+)$", line, re.I)
        m2m = re.match(r"^many\s+(.+?)\s+(\w+)\s+many\s+(.+)$", line, re.I)
        kind_of = re.match(rf"^(?:{ARTICLE}\s+)?(.+?)\s+is\s+(?:a|an)\s+(?:kind|type|sort)\s+of\s+(.+)$", line, re.I)
        called = re.match(r"^(.+?)\s+(?:are|is)\s+also\s+(?:called|known as)\s+(.+)$", line, re.I)
        metric = re.match(r"^(.+?)\s+(?:is|=|means)\s+((?:the\s+)?(?:sum|total|average|mean|minimum|min|maximum|max|"
                          r"count|number)\s+of\s+.+|.+\s+(?:divided by|over)\s+.+)$", line, re.I)
        desc = re.match(rf"^(?:{ARTICLE}\s+)?(.+?)\s+(?:is|are|means)\s+(?:a|an|the|one|any)\s+(.+)$", line, re.I)
        if kind_of:
            child, parent = model.ds(kind_of.group(1)), model.ds(_strip_article(kind_of.group(2)))
            child["parent"] = parent["name"]
            child["description"] = child["description"] or f"A kind of {parent['name']}."
        elif called:
            cid = concept(_strip_article(called.group(1)))
            syn = [snake(s).replace("_", " ") for s in re.split(r",\s*|\s+or\s+|\s+and\s+", called.group(2))]
            if cid in model.datasets:
                model.datasets[cid]["synonyms"] += [s for s in syn if s]
            else:
                deferred.append(line)
        elif metric and not low.startswith(("a ", "an ", "each ", "every ")):
            deferred.append(line)                     # after all concepts and fields are known
        elif phase == "fields" and (m2m or (many_rel and not re.search(r"\(", many_rel.group(3))) or (
                one_rel and not re.search(r"\(|,", one_rel.group(3)) and len(one_rel.group(3).split()) <= 4
                and one_rel.group(2).lower() != "has")):
            rel_lines.append(line)                    # after every concept has its fields and keys
        elif m2m:
            a, b = model.ds(m2m.group(1)), model.ds(m2m.group(3))
            bridge = model.ds(f"{a['name']} {b['name']}")
            bridge["description"] = f"Bridge table: which {plural(b['name'])} each {a['name']} {m2m.group(2)}."
            _link(model, bridge["name"], a["name"], "", line)
            _link(model, bridge["name"], b["name"], "", line)
            model.notes.append(f"{a['name']}–{b['name']} is many-to-many: added the bridge {bridge['name']}.")
        elif many_rel and not re.search(r"\(", many_rel.group(3)):
            _link(model, many_rel.group(3), many_rel.group(1), f"of {many_rel.group(1)}".lower(), line)
            one, many = concept(many_rel.group(1)), concept(many_rel.group(3))
            model.rels[-1]["name"] = f"{_stem(many)}_{_stem(one)}"
        elif one_rel and not re.search(r"\(|,", one_rel.group(3)) and len(one_rel.group(3).split()) <= 4 \
                and not (one_rel.group(2).lower() == "has" and not model.known(one_rel.group(3))):
            _link(model, one_rel.group(1), one_rel.group(3), one_rel.group(2).lower(), line)
        elif m:
            ds = model.ds(m.group(1))
            for spec in _SPLIT_FIELDS.split(m.group(2)):
                if spec and spec.strip():
                    _field(model, ds, spec)
        elif desc:
            ds = model.ds(desc.group(1))
            ds["description"] = line.rstrip(".") + "."
        else:
            model.notes.append(f"Could not read: “{line}”")


def _finish(model: _Model, deferred: list[str]) -> None:
    for line in deferred:
        called = re.match(r"^(.+?)\s+(?:are|is)\s+also\s+(?:called|known as)\s+(.+)$", line, re.I)
        if called:
            cid = model.known(_strip_article(called.group(1)))
            if not cid:
                model.notes.append(f"Synonyms for an unknown concept: “{line}”")
                continue
            model.datasets[cid]["synonyms"] += [snake(s).replace("_", " ")
                                                for s in re.split(r",\s*|\s+or\s+|\s+and\s+", called.group(2))]
            continue
        metric = re.match(r"^(.+?)\s+(?:is|=|means)\s+(.+)$", line, re.I)
        expr, base = _metric_expr(model, metric.group(2))
        if not expr:
            model.notes.append(f"Metric “{metric.group(1)}”: {base}")
            continue
        model.metrics.append({"name": snake(metric.group(1)), "label": metric.group(1).strip(),
                              "expression": {"sql": expr}, "description": line.rstrip(".") + ".", "_base": base})


def _to_ossie(model: _Model, prefix: str, name: str) -> dict:
    pre = (prefix.strip().rstrip(".") + ".") if prefix.strip() else ""
    datasets = []
    for cid in model.order:
        d = model.datasets[cid]
        _ensure_pk(d)
        fields = []
        for f in d["fields"].values():
            desc = f.get("description") or ""
            if f.get("unit"):
                desc = (desc + " " if desc else "") + f"In {f['unit']}."
            if f.get("values"):
                desc = (desc + " " if desc else "") + "One of: " + ", ".join(f["values"]) + "."
            fd = {"name": f["name"], "expression": {"sql": f["name"]}, "datatype": f["datatype"]}
            if desc:
                fd["description"] = desc
            if f["datatype"] in ("Date", "DateTime"):
                fd["dimension"] = {"is_time": True}
            ext = {k: v for k, v in (("allowed_values", f.get("values")), ("unit", f.get("unit")),
                                     ("required", f.get("required") or None)) if v}
            if ext:
                fd["nonportable_extensions"] = [{"vendor_name": "ONTOLOGY_STUDIO",
                                                 "data": {**ext, "provenance": "plain-english"}}]
            fields.append(fd)
        ds = {"name": cid, "source": pre + table_name(cid), "primary_key": list(d["pk"]), "fields": fields}
        if d["description"]:
            ds["description"] = d["description"]
        if d["synonyms"]:
            ds["ai_context"] = {"synonyms": sorted(set(d["synonyms"]))}
        ext = {"provenance": "plain-english"}
        if d["parent"]:
            ext["subtype_of"] = d["parent"]
        ds["nonportable_extensions"] = [{"vendor_name": "ONTOLOGY_STUDIO", "data": ext}]
        datasets.append(ds)
    doc = {"version": "0.3.0.dev0", "name": snake(name) or "described_model", "datasets": datasets}
    if model.rels:
        doc["relationships"] = [{k: v for k, v in r.items() if k != "description"} for r in model.rels]
    if model.metrics:
        doc["metrics"] = []
        for m in model.metrics:
            doc["metrics"].append({"name": m["name"], "expression": {"sql": m["expression"]["sql"]},
                                   "description": m["description"]})
    return doc


EXAMPLE = """A Customer has a name, an email (key) and a tier (one of gold, silver or bronze).
Customers are also called clients or buyers.
A Customer is a person or company that buys from us.
An Order has an order id (key), a total (number, in USD) and a placed date.
An Order is placed by one Customer.
Many Orders contain many Products.
A Product has a sku (key), a name and a list price (in USD).
A Wholesale Customer is a kind of Customer.
Revenue is the sum of Order total.
Order count is the number of Orders.
Average order value is Revenue divided by Order count."""
