"""
Vendored from Ontology Studio modules/sapbo/pdf_import.py for the standalone BO metadata extractor.
The only change: _parses() is a stdlib heuristic instead of sqlglot, so the tool needs pypdf and nothing else.

SAP BusinessObjects universe documents (PDF or text) -> extract bundles, one per universe.

Teams often can't run an extractor against the BO server, so they send the universe documentation instead:

* **UDT** (classic Universe Designer, ``.unv``): *File > Print* (to PDF) gives **one** document with the classes and
  objects *and* the tables, joins and contexts.
* **IDT** (Information Design Tool, ``.unx``): *Save As* (PDF/TXT) is run once per resource, so each universe needs
  **two** documents: the **Business Layer** (``.blx``: folders, dimensions, attributes, measures, filters) and the
  **Data Foundation** (``.dfx``: tables, columns, joins, contexts).

This module reads any number of such documents, works out for each one which tool and which layer(s) it holds and
which universe(s) it describes (one document may hold several universes), pairs IDT Business Layer and Data
Foundation documents of the same universe, merges them, and writes a regular extract bundle
(``manifest`` / ``universe`` / ``mapping``, no reports) that the existing pipeline turns into Apache Ossie.

Nothing is guessed silently: a missing layer, an inferred table or a join without cardinality becomes a warning in
the import report, in the gap report and in the Ossie model's ``SAP_BO`` extension and ``ai_context``.

The document layout differs between BO versions and print options, so parsing is label-driven and tolerant:
``Label: value`` lines (Name, Type, Qualification, Select, Where, Data type, Projection function, Expression,
Cardinality, Columns, ...), ``Kind: Name`` record headings (Class, Folder, Dimension, Table, Join, Context, ...),
section headings (Tables, Joins, Contexts, Objects, ...) and bare join expressions in a Joins section.

    docs = [pdf_import.read_document(name, data) for name, data in files]
    imp = pdf_import.build(docs)                # {"documents": [...], "universes": [...]}
    for u in imp["universes"]:
        bundle = u["bundle"]                    # feed to pipeline.run(bundle, ...)
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import html
import io
import re
from collections import OrderedDict

BUSINESS, FOUNDATION = "business", "foundation"
LAYER_LABEL = {BUSINESS: "Business Layer", FOUNDATION: "Data Foundation"}
UDT, IDT, UNKNOWN = "UDT", "IDT", "unknown"
PLACEHOLDER_CATALOG = "sap_bo"          # catalog used in Ossie sources for BO tables with no Unity Catalog mapping

# ------------------------------------------------------------------------------------------------ text extraction


class DocumentError(ValueError):
    pass


def pdf_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as e:  # pragma: no cover
        raise DocumentError("Reading PDFs needs the 'pypdf' package (pip install pypdf).") from e
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception as e:  # noqa: BLE001
                raise DocumentError("the PDF is password protected") from e
        pages = [(p.extract_text() or "") for p in reader.pages]
    except DocumentError:
        raise
    except Exception as e:  # noqa: BLE001
        raise DocumentError(f"the PDF can't be read ({str(e).splitlines()[0]})") from e
    text = "\n".join(pages)
    if len(text.strip()) < 20:
        raise DocumentError("the PDF has no text layer (it is probably scanned). Export it again from Designer/IDT "
                            "or run OCR first.")
    return text


def _html_text(s: str) -> str:
    s = re.sub(r"(?is)<(script|style).*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d|table)>", "\n", s)
    s = re.sub(r"(?i)</t[dh]>", "  ", s)
    return html.unescape(re.sub(r"<[^>]+>", "", s))


def read_document(name: str, data: bytes) -> dict:
    """Bytes of an uploaded file -> {"file", "text"} (PDF, TXT or HTML)."""
    low = name.lower()
    if low.endswith(".pdf") or data[:5] == b"%PDF-":
        text = pdf_text(data)
    else:
        text = data.decode("utf-8-sig", errors="replace")
        if low.endswith((".htm", ".html")) or "<html" in text[:500].lower():
            text = _html_text(text)
    return {"file": name, "text": text}


# ------------------------------------------------------------------------------------------------ vocabulary
def _k(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


# record headings ("Kind: Name" or a bare "Kind" heading followed by Name:)
KINDS = {
    "class": "folder", "folder": "folder", "subclass": "folder", "sub class": "folder", "sub folder": "folder",
    "subfolder": "folder",
    "object": "object", "business object": "object", "dimension": "Dimension", "detail": "Attribute",
    "attribute": "Attribute", "measure": "Measure", "condition": "Filter", "filter": "Filter",
    "predefined condition": "Filter", "predefined filter": "Filter", "business filter": "Filter",
    "table": "table", "database table": "table", "standard table": "table", "alias": "alias",
    "alias table": "alias", "derived table": "derived", "join": "join", "context": "context",
    "prompt": "prompt", "parameter": "prompt", "hierarchy": "hierarchy", "navigation path": "hierarchy",
}
# section headings: kind of the records that follow
SECTIONS = {
    "classes": "folder", "folders": "folder", "classes and objects": "object", "objects": "object",
    "business objects": "object", "dimensions": "Dimension", "details": "Attribute", "attributes": "Attribute",
    "measures": "Measure", "conditions": "Filter", "filters": "Filter", "predefined conditions": "Filter",
    "predefined filters": "Filter", "tables": "table", "database tables": "table", "standard tables": "table",
    "aliases": "alias", "alias tables": "alias", "derived tables": "derived", "joins": "join", "contexts": "context",
    "prompts": "prompt", "parameters": "prompt", "hierarchies": "hierarchy", "navigation paths": "hierarchy",
    "business layer": None, "data foundation": None, "general information": "general", "general": "general",
    "summary": "general", "universe parameters": "general", "universe information": "general",
    "list of components": None, "component descriptions": None, "full description": None,
    "component description": None, "list of values": "lovs", "lists of values": "lovs", "strategies": "general",
    "connection": "general", "connections": "general", "security": "security", "security profiles": "security",
    "access restrictions": "security", "row restrictions": "security", "columns": "columns",
}
# property labels -> canonical key
PROPS = {
    "name": "name", "object name": "name", "class name": "name", "folder name": "name", "table name": "name",
    "context name": "name", "join name": "name", "description": "description", "business name": "business_name",
    "type": "type", "object type": "type", "qualification": "qualification", "data type": "datatype",
    "datatype": "datatype", "select": "select", "sql definition": "select", "select statement": "select",
    "select clause": "select", "sql select": "select", "sql": "sql", "definition": "select", "formula": "select",
    "where": "where", "where clause": "where", "sql where": "where", "filter": "where",
    "projection": "projection", "projection function": "projection", "projection aggregate": "projection",
    "aggregation": "projection", "aggregation function": "projection", "aggregate function": "projection",
    "how is it projected": "projection", "aggregation projection": "projection",
    "folder": "folder", "class": "folder", "parent class": "folder", "parent folder": "folder", "path": "path",
    "location": "path", "parent": "parent", "associated dimension": "parent", "dimension": "parent",
    "state": "state", "status": "state", "visible": "visible", "hidden": "hidden", "show": "visible",
    "expression": "expression", "join expression": "expression", "join": "expression",
    "cardinality": "cardinality", "cardinalities": "cardinality", "outer join": "outer", "outer": "outer",
    "join type": "join_type", "shortcut": "shortcut", "shortcut join": "shortcut",
    "contexts": "contexts", "joins": "joins", "joins in context": "joins", "included joins": "joins",
    "columns": "columns", "table columns": "columns", "table": "table", "tables": "tables",
    "alias of": "alias_of", "original table": "alias_of", "aliased table": "alias_of", "source table": "alias_of",
    "derived table sql": "sql", "sql expression": "sql", "list of values": "lov", "lov": "lov",
    "associate a list of values": "lov", "format": "format", "number format": "format", "display format": "format",
    "connection": "connection", "connection name": "connection", "database": "database",
    "database engine": "database", "dbms": "database", "middleware": "database", "data source": "database",
    "owner": "qualifier", "qualifier": "qualifier", "schema": "qualifier", "universe": "universe",
    "universe name": "universe", "universe file": "universe", "universe file name": "universe",
    "file name": "file_name", "filename": "file_name", "short name": "file_name", "business layer": "business_layer",
    "business layer name": "business_layer", "data foundation": "data_foundation",
    "data foundation name": "data_foundation", "levels": "levels", "objects": "levels", "default values": "default",
    "default value": "default", "prompt text": "prompt_text", "question": "prompt_text", "multiple values": "multi",
    "allow multiple values": "multi", "optional": "optional", "primary key": "primary_key", "key": "primary_key",
    "keys": "primary_key", "created": "created", "modified": "modified", "author": "author", "revision": "revision",
    "comments": "description", "comment": "description", "id": "bo_id", "identifier": "bo_id",
}
# labels whose value can run over several lines
MULTILINE = {"description", "select", "where", "sql", "expression", "columns", "joins", "levels", "default",
             "primary_key", "contexts", "tables"}

DATATYPES = {"character": "String", "char": "String", "string": "String", "text": "String", "long text": "String",
             "varchar": "String", "number": "Numeric", "numeric": "Numeric", "integer": "Numeric",
             "decimal": "Numeric", "double": "Numeric", "float": "Numeric", "real": "Numeric", "date": "Date",
             "datetime": "DateTime", "date time": "DateTime", "timestamp": "DateTime", "boolean": "Boolean",
             "blob": "String"}
ITEM_TYPES = {"dimension": "Dimension", "detail": "Attribute", "attribute": "Attribute", "measure": "Measure",
              "condition": "Filter", "filter": "Filter", "predefined condition": "Filter",
              "predefined filter": "Filter", "business filter": "Filter"}
PROJECTIONS = {"none": "None", "sum": "Sum", "max": "Max", "maximum": "Max", "min": "Min", "minimum": "Min",
               "count": "Count", "average": "Average", "avg": "Average", "delegated": "Delegated",
               "database delegated": "Delegated", "db delegated": "Delegated"}
DIALECTS = [("sql server", "tsql"), ("ms sql", "tsql"), ("mssql", "tsql"), ("microsoft sql", "tsql"),
            ("oracle", "oracle"), ("teradata", "teradata"), ("postgres", "postgres"), ("mysql", "mysql"),
            ("snowflake", "snowflake"), ("redshift", "redshift"), ("bigquery", "bigquery"), ("hive", "hive"),
            ("spark", "spark"), ("databricks", "databricks"), ("netezza", "postgres"), ("sybase", "tsql"),
            ("db2", ""), ("hana", ""), ("odbc", "")]

_ID = r"[A-Za-z_\"\[][\w$#\"\]]*"
_JOIN_RE = re.compile(rf"(?:{_ID}\.){{1,2}}{_ID}\s*(?:=|<=|>=|<>|<|>|\bbetween\b)\s*(?:{_ID}\.){{1,2}}{_ID}",
                      re.I)
_COLREF = re.compile(rf"(?<![\w.@'])((?:{_ID}\.)?{_ID})\.({_ID})(?![\w(])")
_CARD = re.compile(r"\b(1|n|m|one|many)\s*(?:-|,|:|\bto\b|_)\s*(1|n|m|one|many)\b", re.I)
_NOISE = re.compile(r"^(page\s*\d+(\s*(of|/)\s*\d+)?|\d+\s*(of|/)\s*\d+|\d+|-+\s*\d+\s*-+)$", re.I)
_LABEL = re.compile(r"^\s*([A-Za-z][A-Za-z /()_-]{0,40}?)\s*[:=]\s*(.*)$")
_KIND_HEAD = re.compile(r"^\s*(" + "|".join(sorted((re.escape(k) for k in KINDS), key=len, reverse=True))
                        + r")\s*(?:[:\-–]\s*|\s+)(\S.*)$", re.I)
_SQL_WORDS = {"select", "from", "where", "and", "or", "case", "when", "then", "else", "end", "sum", "count", "max",
              "min", "avg", "distinct", "null", "not", "in", "is", "like", "between", "as", "on"}


# ------------------------------------------------------------------------------------------------ records
def _clean_lines(text: str) -> list[str]:
    out, seen_counts = [], {}
    raw = [re.sub(r"[ \t ]+", " ", ln).strip() for ln in text.replace("\r", "\n").split("\n")]
    for ln in raw:
        if ln:
            seen_counts[ln] = seen_counts.get(ln, 0) + 1
    pages = text.count("\f") + 1
    for ln in raw:
        if not ln or _NOISE.match(ln):
            continue
        # running page headers/footers repeat on many pages and carry no structure
        if pages > 2 and seen_counts.get(ln, 0) >= max(3, pages - 1) and not _LABEL.match(ln) and len(ln) > 25:
            continue
        out.append(ln)
    return out


def _section_of(line: str):
    key = _k(line.rstrip(":"))
    key = re.sub(r"^\d+(\s\d+)*\s", "", key)                 # "3.2 Joins" -> "joins"
    if key in SECTIONS and len(line) <= 60:
        return True, SECTIONS[key]
    return False, None


def _records(lines: list[str]) -> list[dict]:
    """Group lines into records: {"kind", "props": {key: value}, "lines": [...]}."""
    recs: list[dict] = []
    section = None
    cur = None
    last_key = None

    def new(kind, name=None):
        nonlocal cur, last_key
        cur = {"kind": kind, "section": section, "props": OrderedDict(), "lines": []}
        if name:
            cur["props"]["name"] = name.strip()
        recs.append(cur)
        last_key = None
        return cur

    for ln in lines:
        is_sec, sec_kind = _section_of(ln)
        m_prop = _LABEL.match(ln)
        if is_sec and cur is not None and m_prop and _k(m_prop.group(1)) in PROPS and ln.rstrip().endswith(":"):
            is_sec = False                                  # "Joins:" / "Columns:" inside a record is a property
        if is_sec:
            section = sec_kind
            cur, last_key = None, None
            if sec_kind == "general":
                new("general")
            continue
        m_kind = _KIND_HEAD.match(ln)
        m_lab = _LABEL.match(ln)
        lab = _k(m_lab.group(1)) if m_lab else None
        if m_kind and not (m_lab and lab in PROPS and lab not in KINDS):
            kind_word = _k(m_kind.group(1))
            rest = m_kind.group(2).strip()
            # "Table: X" is a heading; "Type: Dimension" is not (handled above). Skip SQL-looking lines.
            if not (kind_word == "table" and section == "join") and not re.match(r"(?i)^(of|is|in|the)\b", rest):
                if KINDS[kind_word] == "join" and _JOIN_RE.search(rest):
                    new("join")
                    cur["props"]["expression"] = rest
                    last_key = "expression"
                else:
                    new(KINDS[kind_word], rest.rstrip(":"))
                continue
        if m_lab and lab in PROPS:
            key, val = PROPS[lab], m_lab.group(2).strip()
            if key == "name" and (cur is None or "name" in cur["props"]):
                new(section if section not in (None, "general") else "unknown")
            elif key == "expression" and cur is not None and cur["props"].get("expression") \
                    and cur["kind"] in ("join", "unknown", None) and last_key != "expression":
                new("join")                                 # next join in a list of Expression:/Cardinality: pairs
            elif cur is None:
                new(section or "unknown")
            if key in cur["props"] and key not in MULTILINE:
                cur["props"].setdefault("_dups", []).append((key, val))
            else:
                cur["props"][key] = val if key not in cur["props"] else cur["props"][key] + "\n" + val
            last_key = key
            continue
        # a bare join expression in a Joins section starts a join record
        if section == "join" and _JOIN_RE.search(ln) and (cur is None or cur["props"].get("expression")
                                                          and last_key != "expression"):
            new("join")
            cur["props"]["expression"] = ln
            last_key = "expression"
            continue
        if cur is None:
            if section in ("table", "alias", "derived", "context", "folder", "object", "Dimension", "Attribute",
                           "Measure", "Filter", "prompt", "hierarchy") and _looks_like_name(ln):
                new(section, ln)
            continue
        if last_key in MULTILINE:
            cur["props"][last_key] = (cur["props"].get(last_key, "") + "\n" + ln).strip()
        elif section == "columns" or cur["kind"] in ("table", "alias", "derived") and _looks_like_column(ln):
            cur["props"]["columns"] = (cur["props"].get("columns", "") + "\n" + ln).strip()
        else:
            cur["lines"].append(ln)
    return recs


def _looks_like_name(ln: str) -> bool:
    return 0 < len(ln) <= 80 and not _JOIN_RE.search(ln) and not ln.lower().startswith(("select ", "where "))


def _looks_like_column(ln: str) -> bool:
    return bool(re.match(r"^[A-Za-z_][\w$#]*\s*(?:[:\-]\s*|\s+|\()[A-Za-z]", ln)) and len(ln) < 100


# ------------------------------------------------------------------------------------------------ interpretation
def _datatype(s: str | None):
    if not s:
        return None
    key = _k(s)
    for k in sorted(DATATYPES, key=len, reverse=True):
        if key == k or key.startswith(k + " "):
            return DATATYPES[k]
    return None


def _cardinality(s: str | None):
    """'1-N' / 'N-1' / '1-1' / 'N-N' or None. In BO notation the first side is the left table of the join."""
    if not s:
        return None
    m = _CARD.search(s)
    if not m:
        return None
    side = {"1": "1", "one": "1", "n": "N", "m": "N", "many": "N"}
    return f"{side[m.group(1).lower()]}-{side[m.group(2).lower()]}"


def _bool(s: str | None):
    if s is None:
        return None
    return _k(s) in ("yes", "true", "y", "1", "checked", "on", "hidden")


def _split_list(s: str | None) -> list[str]:
    if not s:
        return []
    parts = re.split(r"\n|;|,(?![^(]*\))", s)
    return [p.strip(" -•*\t") for p in parts if p.strip(" -•*\t")]


def _join_list(s: str | None) -> list[str]:
    """Join references of a context, one per line; an expression wrapped over two lines is put back together."""
    out: list[str] = []
    for ln in (s or "").split("\n"):
        ln = ln.strip(" -•*\t")
        if not ln:
            continue
        if out and not _JOIN_RE.match(ln) and (_JOIN_RE.search(out[-1]) or re.search(r"(?i)(\band|=|between)$", out[-1])):
            out[-1] = _sql(out[-1] + "\n" + ln, True)
        else:
            out += [x.strip() for x in re.split(r";|,(?![^(]*\))", ln) if x.strip()] if not _JOIN_RE.search(ln) \
                else [ln]
    return out


def _first_line(s: str | None) -> str:
    return (s or "").strip().split("\n")[0].strip()


_SQL_KEYWORDS = {
    "select", "from", "where", "and", "or", "not", "in", "is", "null", "like", "between", "case", "when", "then",
    "else", "end", "as", "on", "join", "inner", "left", "right", "outer", "full", "cross", "group", "by", "order",
    "having", "distinct", "union", "all", "exists", "asc", "desc", "interval", "year", "month", "day", "over",
    "partition", "rows", "range", "preceding", "following", "current", "row", "unbounded", "with", "top", "limit",
    "escape", "date", "timestamp", "cast", "extract", "true", "false", "mono", "multi", "free", "constrained",
    "persistent", "primary_key", "not_persistent", "sysdate", "current_date", "current_timestamp"}
_TOKEN = re.compile(r"'(?:[^']|'')*'|\"[^\"]*\"|\[[^\]]*\]|@\w+|[A-Za-z_][\w$#]*(?:\.[A-Za-z_][\w$#]*)*|\d+(?:\.\d+)?|"
                    r"<>|<=|>=|!=|\|\||[(),=<>+\-*/%;:]|\S")


def _parses(sql: str) -> bool:
    """Standalone stand-in for a SQL parser (no sqlglot): balanced brackets and quotes, and no two bare words
    side by side that aren't keywords, which is what a word broken by PDF wrapping looks like."""
    s = sql or ""
    if s.count("'") % 2 or s.count('"') % 2:
        return False
    depth = 0
    for ch in re.sub(r"'(?:[^']|'')*'", "''", s):
        depth += ch == "("
        depth -= ch == ")"
        if depth < 0:
            return False
    if depth:
        return False
    toks = _TOKEN.findall(s)
    prev_word = False
    prev = ""
    for t in toks:
        word = bool(re.fullmatch(r"[A-Za-z_][\w$#]*(?:\.[A-Za-z_][\w$#]*)*", t)) and t.lower() not in _SQL_KEYWORDS
        if word and prev_word and prev.lower() != "as":
            return False
        prev_word = word
        prev = t
    return True


def _sql(s: str | None, sql: bool = False) -> str | None:
    """Join wrapped lines. For SQL, a break inside a word (PDF wrapping) is closed up when that makes it parse."""
    if not s:
        return None
    parts = [x.strip() for x in s.split("\n") if x.strip()]
    if not parts:
        return None
    out = " ".join(parts)
    if sql and len(parts) > 1 and not _parses(out):
        joined = parts[0]
        for nxt in parts[1:]:
            glue = "" if re.search(r"[\w$#]$", joined) and re.match(r"[\w$#]", nxt) else " "
            cand_tight, cand_space = joined + glue + nxt, joined + " " + nxt
            joined = cand_tight if glue == "" and _parses(cand_tight) and not _parses(cand_space) \
                else cand_space
        if _parses(joined):
            out = joined
        else:
            tight = re.sub(r"([\w$#])\n([\w$#])", r"\1\2", "\n".join(parts)).replace("\n", " ")
            out = tight if _parses(tight) else out
    return out


def _column(line: str):
    """'CUSTOMER_ID VARCHAR2(20) PK' / 'CUSTOMER_ID (Number)' / 'CUSTOMER_ID: Date' -> (name, type, is_key)."""
    m = re.match(r"^\s*([A-Za-z_\"\[](?:[\w$#\"\] ]*?[\w$#\"\]])?)\s*(?:[:\-]\s*|\(\s*|\s+)(.*)$", line)
    if not m:
        nm = line.strip().strip('"[]')
        return (nm, None, False) if re.fullmatch(r"[\w$#]+", nm) else None
    name, rest = m.group(1).strip().strip('"[]'), m.group(2).strip()
    if rest.count(")") > rest.count("("):                 # "CUSTOMER_ID (Number)" -> "Number"
        rest = rest[:rest.rfind(")")] + rest[rest.rfind(")") + 1:]
    if " " in name or not re.fullmatch(r"[\w$#]+", name):
        return None
    if _k(name) in ("name", "column", "column name", "type", "data type"):
        return None                                     # table header row
    key = bool(re.search(r"\b(pk|primary key|key)\b", rest, re.I))
    typ = re.sub(r"\b(pk|primary key|key|not null|null|yes|no)\b", "", rest, flags=re.I).strip(" ,")
    if typ.startswith("(") and typ.endswith(")"):
        typ = typ[1:-1].strip()
    return name, (typ or None), key


def _universe_name_from_file(fn: str) -> str:
    stem = re.sub(r"(?i)\.(pdf|txt|html?)$", "", fn.replace("\\", "/").split("/")[-1])
    return stem


def norm_key(name: str | None) -> str:
    """Name -> pairing key: 'eFashion Business Layer.pdf' and 'efashion_DF.dfx' both -> 'efashion'."""
    if not name:
        return ""
    s = name.replace("\\", "/").split("/")[-1].lower()
    s = re.sub(r"\.(pdf|txt|html?|unx|unv|blx|dfx|dfs|cnx|cns)\b", " ", s)
    s = re.sub(r"(business[\s_-]*layer|data[\s_-]*foundation|universe|layer|foundation|report|export|extract|"
               r"documentation|document|print|summary)", " ", s)
    s = re.sub(r"(^|[\s_\-.])(bl|df|blx|dfx|unx|unv|idt|udt|v\d+)(?=$|[\s_\-.])", " ", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def _scores(text: str, recs: list[dict]) -> dict:
    t = text.lower()

    def n(pat):
        return len(re.findall(pat, t))
    udt = (3 * n(r"\.unv\b") + 3 * n(r"universe designer") + 2 * n(r"\bdesigner\b") + 3 * n(r"list of components")
           + 2 * n(r"component descriptions?") + 2 * n(r"^\s*qualification\s*:", ) + n(r"\bstrateg(y|ies)\b")
           + sum(1 for r in recs if r["kind"] == "folder" and r.get("_word") == "class")
           + 2 * n(r"(?m)^\s*class\s*[:\-]") + 2 * n(r"(?m)^\s*qualification\s*[:]") + n(r"(?m)^\s*detail\b")
           + n(r"(?m)^\s*condition\s*[:\-]"))
    idt = (3 * n(r"\.unx\b") + 3 * n(r"\.blx\b") + 3 * n(r"\.dfx\b") + 2 * n(r"\.cnx\b|\.cns\b")
           + 3 * n(r"information design tool") + 2 * n(r"business layer") + 2 * n(r"data foundation")
           + 2 * n(r"(?m)^\s*folder\s*[:\-]") + n(r"(?m)^\s*attribute\b") + 2 * n(r"projection function")
           + n(r"(?m)^\s*filter\s*[:\-]"))
    return {"udt": udt, "idt": idt}


def _split_universes(lines: list[str]) -> list[tuple[str | None, list[str]]]:
    """Split a document where the universe (or business layer / data foundation) identity changes."""
    pats = [re.compile(r"(?i)^(universe(?: name| file(?: name)?)?|business layer(?: name)?)\s*[:\-]\s*(\S.*)$"),
            re.compile(r"(?i)^(data foundation(?: name)?)\s*[:\-]\s*(\S.*)$")]
    for pat in pats:
        hits = [(i, m.group(2).strip()) for i, ln in enumerate(lines) if (m := pat.match(ln))]
        names = list(dict.fromkeys(norm_key(h[1]) for h in hits if norm_key(h[1])))
        if len(names) >= 2:
            cuts, cur = [], None
            for i, nm in hits:
                if norm_key(nm) and norm_key(nm) != cur:
                    cur = norm_key(nm)
                    start = i
                    # include a section heading right above the identity line
                    while start > 0 and _section_of(lines[start - 1])[0]:
                        start -= 1
                    cuts.append((start, nm))
            cuts[0] = (0, cuts[0][1])
            out = []
            for k, (start, nm) in enumerate(cuts):
                end = cuts[k + 1][0] if k + 1 < len(cuts) else len(lines)
                out.append((nm, lines[start:end]))
            return out
        if pat is pats[0] and names:
            return [(hits[0][1], lines)]
    return [(None, lines)]


def _ident(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_").upper() or "X"


def parse_part(lines: list[str]) -> dict:
    """Records of one universe part -> business-layer and data-foundation content."""
    recs = _records(lines)
    info: dict = {}
    folders, items, tables, joins, contexts, prompts, hierarchies, security = [], [], [], [], [], [], [], []
    current_folder = None
    for r in recs:
        p = r["props"]
        kind = r["kind"]
        typ_raw = _first_line(p.get("type"))
        qual = _first_line(p.get("qualification"))
        # general/unknown records and property-only records feed universe-level info
        for key in ("universe", "business_layer", "data_foundation", "connection", "database", "qualifier",
                    "file_name"):
            if p.get(key) and key not in info:
                info[key] = _first_line(p[key])
        if kind in ("general", "lovs"):
            if kind == "general" and p.get("description") and "description" not in info:
                info["description"] = _sql(p["description"])
            if kind == "general" and p.get("name") and "name" not in info:
                info["name"] = _first_line(p["name"])
            continue
        if kind in ("unknown", None) or kind == "object":
            t = _k(qual or typ_raw)
            if t in ITEM_TYPES:
                kind = ITEM_TYPES[t]
            elif kind == "unknown" and _k(typ_raw) in KINDS:
                kind = KINDS[_k(typ_raw)]
            elif p.get("expression") and _JOIN_RE.search(p["expression"]):
                kind = "join"
            elif p.get("columns"):
                kind = "table"
            elif p.get("joins"):
                kind = "context"
            elif p.get("select"):
                kind = "Dimension" if kind == "object" else "object_untyped"
            elif kind == "unknown":
                continue
        if kind == "folder":
            nm = _first_line(p.get("name"))
            if nm:
                parent = _first_line(p.get("folder") or p.get("parent"))
                path = _first_line(p.get("path")) or (f"{parent}\\{nm}" if parent else nm)
                current_folder = path.replace("/", "\\")
                folders.append({"name": nm, "path": current_folder, "description": _sql(p.get("description"))})
            continue
        if kind in ("Dimension", "Attribute", "Measure", "Filter", "object_untyped"):
            nm = _first_line(p.get("name"))
            if not nm:
                continue
            t = _k(qual or typ_raw)
            itype = ITEM_TYPES.get(t) or (kind if kind != "object_untyped" else
                                          ("Measure" if re.match(r"(?i)\s*(sum|count|avg|max|min)\s*\(",
                                                                 p.get("select") or "") else "Dimension"))
            dt = _datatype(p.get("datatype")) or (_datatype(typ_raw) if _k(typ_raw) not in ITEM_TYPES else None)
            folder = _first_line(p.get("path") or p.get("folder")) or current_folder or ""
            folder = folder.replace("/", "\\")
            sel, where = _sql(p.get("select"), True), _sql(p.get("where"), True)
            if itype == "Filter" and sel and not where:
                sel, where = None, sel
            proj = PROJECTIONS.get(_k(_first_line(p.get("projection")))) if p.get("projection") else None
            hidden = _bool(p.get("hidden"))
            if hidden is None and p.get("visible") is not None:
                hidden = not _bool(p.get("visible"))
            if hidden is None and p.get("state"):
                hidden = _k(p["state"]) == "hidden"
            items.append({"type": itype, "name": nm, "folder": folder, "description": _sql(p.get("description")),
                          "select": sel, "where": where, "dataType": dt, "projection": proj,
                          "parent": _first_line(p.get("parent")) or None, "hidden": bool(hidden),
                          "state": "Active" if _k(p.get("state") or "active") not in ("deprecated", "hidden")
                          else _first_line(p.get("state")).title(),
                          "format": _first_line(p.get("format")) or None, "lov": _first_line(p.get("lov")) or None,
                          "qualification_raw": qual or typ_raw or None})
            continue
        if kind in ("table", "alias", "derived"):
            nm = _first_line(p.get("name"))
            if not nm:
                continue
            ttype = {"alias": "alias", "derived": "derived"}.get(kind, "table")
            tk = _k(typ_raw)
            if "alias" in tk:
                ttype = "alias"
            elif "derived" in tk:
                ttype = "derived"
            qual_t, base = None, nm
            if "." in nm and " " not in nm:
                qual_t, base = nm.rsplit(".", 1)
            cols, pk = [], [c.strip() for c in _split_list(p.get("primary_key"))]
            for ln in (p.get("columns") or "").split("\n"):
                col = _column(ln) if ln.strip() else None
                if col:
                    cols.append({"name": col[0], "dataType": col[1]})
                    if col[2]:
                        pk.append(col[0])
            tables.append({"name": base.strip('"[]'), "qualifier": qual_t or _first_line(p.get("qualifier")) or None,
                           "type": ttype, "aliasOf": _first_line(p.get("alias_of")) or None,
                           "sql": _sql(p.get("sql"), True) if ttype == "derived" else None,
                           "columns": cols, "primary_key": list(dict.fromkeys(pk)),
                           "description": _sql(p.get("description"))})
            continue
        if kind == "join":
            expr = _sql(p.get("expression"), True) or _sql(p.get("name")) or ""
            if not _JOIN_RE.search(expr):
                expr = next((x for x in r["lines"] if _JOIN_RE.search(x)), expr)
            if not _JOIN_RE.search(expr):
                continue
            card_src = p.get("cardinality") or " ".join(r["lines"]) or ""
            jt = _k(p.get("join_type") or "")
            joins.append({"name": _first_line(p.get("name")) if p.get("name") and not
                          _JOIN_RE.search(p.get("name")) else None,
                          "expression": expr, "cardinality": _cardinality(card_src),
                          "outer": bool(_bool(p.get("outer")) or "outer" in jt or "(+)" in expr),
                          "shortcut": bool(_bool(p.get("shortcut")) or "shortcut" in jt)})
            continue
        if kind == "context":
            nm = _first_line(p.get("name"))
            if nm:
                contexts.append({"name": nm, "description": _sql(p.get("description")),
                                 "joins": _join_list(p.get("joins") or "\n".join(r["lines"]))})
            continue
        if kind == "prompt":
            nm = _first_line(p.get("prompt_text") or p.get("name"))
            if nm:
                prompts.append({"name": nm, "dataType": _datatype(p.get("datatype")),
                                "multi": bool(_bool(p.get("multi"))), "optional": bool(_bool(p.get("optional"))),
                                "default": _split_list(p.get("default"))})
            continue
        if kind == "hierarchy":
            nm = _first_line(p.get("name"))
            if nm:
                hierarchies.append({"name": nm, "levels": _split_list(p.get("levels") or "\n".join(r["lines"]))})
            continue
        if kind == "security":
            nm = _first_line(p.get("name"))
            if nm:
                security.append({"name": nm, "table": _first_line(p.get("table")) or None,
                                 "where": _sql(p.get("where"), True)})
    return {"info": info, "folders": folders, "items": items, "tables": tables, "joins": joins,
            "contexts": contexts, "prompts": prompts, "hierarchies": hierarchies, "security": security}


def analyse(doc: dict) -> list[dict]:
    """One document -> parts (one per universe it describes), each classified (tool, layers)."""
    lines = _clean_lines(doc["text"])
    parts = []
    split = _split_universes(lines)
    for idx, (ident, plines) in enumerate(split):
        parsed = parse_part(plines)
        info = parsed["info"]
        text = "\n".join(plines)
        sc = _scores(text, [])
        has_bl = bool(parsed["items"])
        has_df = bool(parsed["joins"] or any(t["columns"] for t in parsed["tables"]) or parsed["contexts"])
        layers = [x for x, ok in ((BUSINESS, has_bl), (FOUNDATION, has_df)) if ok]
        # IDT data foundation report names the .dfx; a business layer report names its .blx / universe
        if sc["udt"] > sc["idt"]:
            tool, why = UDT, f"Designer (UDT) markers {sc['udt']} vs IDT {sc['idt']}"
        elif sc["idt"] > sc["udt"]:
            tool, why = IDT, f"Information Design Tool markers {sc['idt']} vs UDT {sc['udt']}"
        elif has_bl and has_df:
            tool, why = UDT, "objects and tables/joins in one document (UDT print layout)"
        elif layers:
            tool, why = IDT, "a single layer per document (IDT 'Save As' layout)"
        else:
            tool, why = UNKNOWN, "no universe structure recognised"
        if layers == [FOUNDATION]:
            own = info.get("data_foundation") or info.get("name") or ident
        else:
            own = info.get("universe") or info.get("business_layer") or ident or info.get("name")
        name = own or _universe_name_from_file(doc["file"])
        df_ref = info.get("data_foundation") if BUSINESS in layers else None
        parts.append({"file": doc["file"], "part": idx + 1, "parts_in_file": len(split), "tool": tool,
                      "tool_reason": why, "layers": layers, "name": _clean_name(name), "key": norm_key(name),
                      "df_ref": norm_key(df_ref) if df_ref else None, "parsed": parsed,
                      "counts": {"folders": len(parsed["folders"]), "objects": len(parsed["items"]),
                                 "tables": len(parsed["tables"]), "joins": len(parsed["joins"]),
                                 "contexts": len(parsed["contexts"])}})
    return parts


def _clean_name(s: str) -> str:
    s = re.sub(r"(?i)\.(pdf|txt|html?|unx|unv|blx|dfx)$", "", (s or "").strip())
    return s.strip(" -_") or "Universe"


# ------------------------------------------------------------------------------------------------ grouping
def assign(parts: list[dict], overrides: dict | None = None) -> None:
    """Set part['universe'] (group label). Pairs IDT Data Foundation parts with their Business Layer part.

    overrides: {"<file>#<part>": "<universe label>"} from the UI wins over everything."""
    overrides = overrides or {}
    for p in parts:
        p["universe"], p["paired_by"] = None, None
    bls = [p for p in parts if BUSINESS in p["layers"]]
    dfs = [p for p in parts if p["layers"] == [FOUNDATION]]
    for p in bls:
        p["universe"], p["paired_by"] = p["name"], "own name"
    used = set()
    for d in dfs:
        match = ([b for b in bls if b["df_ref"] and b["df_ref"] == d["key"]]
                 or [b for b in bls if b["key"] and b["key"] == d["key"]]
                 or [b for b in bls if b["key"] and d["key"] and (b["key"] in d["key"] or d["key"] in b["key"])])
        match = [b for b in match if FOUNDATION not in b["layers"]]
        if match:
            d["universe"] = match[0]["universe"]
            d["paired_by"] = "data foundation named by the business layer" if match[0]["df_ref"] == d["key"] \
                else "matching names"
            used.add(id(match[0]))
    # one leftover business layer + one leftover data foundation: pair them, and say so
    lone_b = [b for b in bls if FOUNDATION not in b["layers"] and id(b) not in used
              and not any(d["universe"] == b["universe"] for d in dfs)]
    lone_d = [d for d in dfs if d["universe"] is None]
    if len(lone_b) == 1 and len(lone_d) == 1:
        lone_d[0]["universe"] = lone_b[0]["universe"]
        lone_d[0]["paired_by"] = "the only unpaired business layer and data foundation (check this)"
    for p in parts:
        if p["universe"] is None:
            p["universe"], p["paired_by"] = p["name"], "own name"
        o = overrides.get(f"{p['file']}#{p['part']}")
        if o:
            p["universe"], p["paired_by"] = o, "set by you"


# ------------------------------------------------------------------------------------------------ merge -> bundle
def _dialect(text: str) -> tuple[str, str | None]:
    t = (text or "").lower()
    for word, d in DIALECTS:
        if word in t:
            return d, word
    return "", None


def _infer_tables(items: list[dict]) -> dict[str, dict]:
    """Tables and columns referenced by object SQL (used when there is no Data Foundation)."""
    found: dict[str, dict] = OrderedDict()
    for it in items:
        for sql in (it.get("select"), it.get("where")):
            if not sql:
                continue
            s = re.sub(r"'[^']*'", "''", sql)
            s = re.sub(r"@\w+\s*\(", "(", s)
            for m in _COLREF.finditer(s):
                tbl, col = m.group(1).strip('"[]'), m.group(2).strip('"[]')
                if tbl.lower() in _SQL_WORDS or re.fullmatch(r"\d+", col):
                    continue
                qual = None
                if "." in tbl:
                    qual, tbl = tbl.rsplit(".", 1)
                t = found.setdefault(tbl.upper(), {"name": tbl.upper(), "qualifier": qual, "type": "table",
                                                   "columns": OrderedDict(), "inferred": True})
                t["columns"][col.upper()] = None
    for t in found.values():
        t["columns"] = [{"name": c, "dataType": None} for c in t["columns"]]
    return found


def _join_key(expr: str) -> str:
    return re.sub(r"\s+", "", expr).upper()


def merge(label: str, parts: list[dict], mapping: dict | None = None) -> dict:
    """Parts assigned to one universe -> {"name", "tool", "layers", "warnings", "bundle", ...}."""
    mapping = {k.upper(): v for k, v in (mapping or {}).items()}
    tools = {p["tool"] for p in parts if p["tool"] != UNKNOWN}
    tool = tools.pop() if len(tools) == 1 else (UNKNOWN if not tools else "mixed")
    warnings: list[dict] = []

    def warn(sev, code, msg):
        warnings.append({"severity": sev, "code": code, "message": msg})

    info: dict = {}
    folders, items, tables, joins, contexts, prompts, hierarchies, security = (OrderedDict(), OrderedDict(),
                                                                               OrderedDict(), OrderedDict(), [], [],
                                                                               [], [])
    bl_files, df_files = [], []
    for p in parts:
        pr = p["parsed"]
        for k, v in pr["info"].items():
            info.setdefault(k, v)
        if BUSINESS in p["layers"]:
            bl_files.append(p["file"])
        if FOUNDATION in p["layers"]:
            df_files.append(p["file"])
        for f in pr["folders"]:
            folders.setdefault(f["path"].upper(), f)
        for it in pr["items"]:
            items.setdefault((it["folder"].upper(), it["name"].upper(), it["type"]), it)
        for t in pr["tables"]:
            key = t["name"].upper()
            if key in tables and t["columns"] and not tables[key]["columns"]:
                tables[key] = t
            tables.setdefault(key, t)
        for j in pr["joins"]:
            joins.setdefault(_join_key(j["expression"]), j)
        contexts += pr["contexts"]
        prompts += pr["prompts"]
        hierarchies += pr["hierarchies"]
        security += pr["security"]

    has_bl, has_df = bool(items), bool(joins or any(t["columns"] for t in tables.values()) or contexts)
    layers = [x for x, ok in ((BUSINESS, has_bl), (FOUNDATION, has_df)) if ok]
    missing = [x for x in (BUSINESS, FOUNDATION) if x not in layers]
    files = list(dict.fromkeys(p["file"] for p in parts))

    # ---------------- completeness warnings
    if tool == "mixed":
        warn("warning", "mixed_tools", "These documents look like they come from both Designer (UDT) and the "
             "Information Design Tool (IDT). Check that they really describe the same universe.")
    if FOUNDATION in missing and has_bl:
        if tool == UDT:
            warn("error", "udt_no_tables", "This Designer (UDT) print has classes and objects but no tables or "
                 "joins. Print the universe again with Tables, Joins and Contexts selected under Component "
                 "descriptions, so tables, join keys and cardinalities come through.")
        else:
            warn("error", "missing_data_foundation", "Only the Business Layer was supplied. An IDT universe needs "
                 "two documents: the Business Layer and the Data Foundation. Without the Data Foundation there "
                 "are no table definitions, column types, joins, cardinalities or contexts, so the Ossie model "
                 "has no relationships and its datasets are inferred from the objects' SQL. Ask for the Data "
                 "Foundation PDF (in IDT: right-click the .dfx > Save As > PDF) and add it here.")
    if BUSINESS in missing and has_df:
        warn("error", "missing_business_layer", "Only the Data Foundation was supplied, so there are no business "
             "objects (dimensions, attributes, measures, filters). Every column was turned into a plain field and "
             "the model has no metrics. Ask for the Business Layer PDF (in IDT: right-click the .blx > Save As > "
             "PDF) and add it here.")
    if not layers:
        warn("error", "nothing_found", "No universe objects, tables or joins were recognised in "
             f"{', '.join(files)}. Check that the file is a Designer print or an IDT 'Save As' report with a "
             "text layer.")
    if len(bl_files) > 1 and tool == IDT:
        warn("info", "several_business_layers", f"Business Layer content came from {len(bl_files)} documents "
             f"({', '.join(bl_files)}); objects with the same folder and name were kept once.")

    # ---------------- tables
    inferred = _infer_tables(list(items.values()))
    if not has_df:
        for k, t in inferred.items():
            tables.setdefault(k, t)
        if inferred:
            warn("warning", "inferred_tables", f"{len(inferred)} tables were inferred from object SQL "
                 f"({', '.join(list(inferred)[:8])}{'…' if len(inferred) > 8 else ''}). Their column types and "
                 "keys are unknown.")
    else:
        missing_tbl = [k for k in inferred if k not in tables and not any(
            (t.get("aliasOf") or "").upper() == k for t in tables.values())]
        for k in missing_tbl:
            tables[k] = inferred[k]
        if missing_tbl:
            warn("warning", "objects_on_unknown_tables", f"Objects read {len(missing_tbl)} tables that the Data "
                 f"Foundation document doesn't list ({', '.join(missing_tbl[:8])}). Check that the Data Foundation "
                 "PDF belongs to this universe.")
        # columns used by objects/joins but not listed on the table
        for k, t in tables.items():
            if t.get("inferred"):
                continue
            listed = {c["name"].upper() for c in t["columns"]}
            for c in (inferred.get(k) or {}).get("columns", []):
                if listed and c["name"] not in listed:
                    t["columns"].append({"name": c["name"], "dataType": None})

    qualifier = info.get("qualifier") or next((t["qualifier"] for t in tables.values() if t.get("qualifier")), None)
    dialect, engine = _dialect(" ".join(str(info.get(k) or "") for k in ("database", "connection")) + " "
                               + " ".join(p["parsed"]["info"].get("database", "") for p in parts))
    if not engine:
        warn("info", "unknown_dialect", "The database engine isn't named in the documents, so object SQL is "
             "parsed as generic SQL.")

    # ---------------- ids, joins, contexts
    df_tables = []
    for i, t in enumerate(tables.values(), 1):
        df_tables.append({"id": f"T_{_ident(t['name'])}", "name": t["name"].upper(), "type": t["type"],
                          "qualifier": t.get("qualifier") or qualifier,
                          **({"aliasOf": t["aliasOf"].upper()} if t.get("aliasOf") else {}),
                          **({"sql": t["sql"]} if t.get("sql") else {}),
                          "columns": [{"name": c["name"].upper(), "dataType": c.get("dataType")} for c in t["columns"]],
                          **({"description": t["description"]} if t.get("description") else {}),
                          "extraction": "inferred from object SQL" if t.get("inferred") else "data foundation"})
    df_joins, by_expr, by_name = [], {}, {}
    no_card = 0
    for i, j in enumerate(joins.values(), 1):
        jid = f"J{i:02d}"
        expr = re.sub(r"\s*=\s*", "=", j["expression"]) if " between " not in j["expression"].lower() \
            else j["expression"]
        expr = re.sub(r'["\[\]]', "", expr)
        card = j.get("cardinality")
        if card is None:
            no_card += 1
        df_joins.append({"id": jid, "expression": expr, "cardinality": card, "outer": j.get("outer", False),
                         "shortcut": j.get("shortcut", False)})
        by_expr[_join_key(expr)] = jid
        if j.get("name"):
            by_name[j["name"].upper()] = jid
    if no_card and has_df:
        warn("warning", "joins_without_cardinality", f"{no_card} of {len(df_joins)} joins have no cardinality in "
             "the document. They become relationships only where a primary key tells the direction; set the "
             "cardinality in the universe (or in mapping) and re-import.")
    df_contexts, unresolved_ctx = [], 0
    for c in contexts:
        ids = []
        for ref in c["joins"]:
            jid = by_expr.get(_join_key(re.sub(r'["\[\]]', "", ref))) or by_name.get(ref.upper())
            if jid:
                ids.append(jid)
            elif _JOIN_RE.search(ref) or ref.upper().startswith("J"):
                unresolved_ctx += 1
        df_contexts.append({"id": f"C_{_ident(c['name'])}", "name": c["name"], "description": c.get("description")
                            or "", "joins": list(dict.fromkeys(ids))})
    if unresolved_ctx:
        warn("warning", "context_joins_unresolved", f"{unresolved_ctx} join references in contexts didn't match "
             "a join of the Data Foundation.")
    if has_df and not contexts and len(df_joins) > 1:
        warn("info", "no_contexts", "No contexts were found. If the universe has several fact tables, check that "
             "the Contexts section was included in the export.")

    # ---------------- business layer
    uname = label
    bl_items, ids = [], set()
    if not has_bl and has_df:
        # Data Foundation only: one plain dimension per column so the datasets still carry fields
        for t in df_tables:
            if t["type"] == "derived" and not t["columns"]:
                continue
            for c in t["columns"]:
                bl_items.append({"type": "Dimension", "name": c["name"].replace("_", " ").title(),
                                 "folder": t["name"].title(), "description": None,
                                 "select": f"{t['name']}.{c['name']}", "where": None,
                                 "dataType": _datatype(c.get("dataType")) or "String", "projection": None,
                                 "parent": None, "hidden": False, "state": "Active", "format": None, "lov": None,
                                 "generated": True})
    for it in list(items.values()) + bl_items:
        base = f"O_{_ident(it['name'])}"
        oid, n = base, 2
        while oid in ids:
            oid, n = f"{base}_{n}", n + 1
        ids.add(oid)
        it["_id"] = oid
    name_to_id = {}
    for it in list(items.values()) + bl_items:
        name_to_id.setdefault(it["name"].upper(), it["_id"])
    out_items, no_sql = [], []
    for it in list(items.values()) + bl_items:
        folder = it["folder"] or ""
        path = folder if folder.upper().startswith(uname.upper() + "\\") else (
            f"{uname}\\{folder}" if folder else uname)
        rec = {"id": it["_id"], "type": it["type"], "path": path, "name": it["name"],
               "description": it.get("description") or "", "state": it.get("state", "Active"),
               "hidden": it.get("hidden", False), "select": it.get("select") or "",
               "projection": it.get("projection") or ("Sum" if it["type"] == "Measure" else "None"),
               "dataType": it.get("dataType") or ("Numeric" if it["type"] == "Measure" else "String")}
        if it.get("where"):
            rec["where"] = it["where"]
        if it.get("parent") and it["parent"].upper() in name_to_id:
            rec["parent"] = name_to_id[it["parent"].upper()]
        if it.get("format"):
            rec["format"] = {"numberFormat": it["format"]}
        if it.get("lov"):
            rec["lov"] = {"name": it["lov"], "automaticRefresh": None}
        if it.get("generated"):
            rec["extraction"] = "generated from a Data Foundation column (no Business Layer)"
        if it["type"] == "Measure" and not it.get("projection"):
            rec["extraction"] = "projection not in the document; Sum assumed"
        if it["type"] != "Filter" and not rec["select"]:
            no_sql.append(it["name"])
        if it["type"] == "Filter" and not rec.get("where") and not rec["select"]:
            no_sql.append(it["name"])
        out_items.append(rec)
    if no_sql:
        warn("warning", "objects_without_sql", f"{len(no_sql)} objects have no SQL definition in the document "
             f"({', '.join(no_sql[:6])}{'…' if len(no_sql) > 6 else ''}). Print/save with the object "
             "definitions (Select/Where) included.")
    measures_no_proj = sum(1 for it in items.values() if it["type"] == "Measure" and not it.get("projection"))
    if measures_no_proj:
        warn("info", "projection_assumed", f"{measures_no_proj} measures have no projection function in the "
             "document; Sum was assumed.")

    params = [{"id": f"P_{_ident(p['name'])}", "name": p["name"], "dataType": p.get("dataType") or "String",
               "multi": p.get("multi", False), "optional": p.get("optional", False), "default": p.get("default", [])}
              for p in prompts]
    hiers = [{"id": f"H_{_ident(h['name'])}", "name": h["name"],
              "levels": [name_to_id[x.upper()] for x in h["levels"] if x.upper() in name_to_id]}
             for h in hierarchies]
    secs = [{"id": f"S_{_ident(s['name'])}", "type": "rowRestriction", "name": s["name"], "table": s.get("table"),
             "where": s.get("where"), "groups": []} for s in security]

    # ---------------- mapping: BO table -> source used in Ossie
    obj_logical = {"Numeric": "Decimal", "String": "String", "Date": "Date", "DateTime": "DateTime",
                   "Boolean": "Boolean"}
    direct_types = {re.sub(r'["\[\]\s]', "", it["select"]).upper(): obj_logical[it["dataType"]]
                    for it in items.values() if it.get("select") and it.get("dataType") in obj_logical
                    and re.fullmatch(r"[\w$#\"\[\]]+\.[\w$#\"\[\]]+", it["select"].strip())}
    map_rows, unmapped = [], 0
    for t in df_tables:
        if t["type"] == "derived":
            continue
        base = (t.get("aliasOf") or t["name"]).upper()
        uc = mapping.get(t["name"]) or mapping.get(base)
        if not uc:
            unmapped += 1
            q = t.get("qualifier") or "bo"
            uc = f"{PLACEHOLDER_CATALOG}.{q}.{base}".lower()
        src = next((x for x in df_tables if x["name"] == base), t)
        pk = []
        for p in parts:
            for pt in p["parsed"]["tables"]:
                if pt["name"].upper() == base:
                    pk = pk or [c.lower() for c in pt.get("primary_key", [])]
        cols = {}
        for c in src["columns"]:
            if c.get("dataType"):
                cols[c["name"].lower()] = _logical(c["dataType"])
            elif f"{base}.{c['name']}" in direct_types:      # type known only from the object that reads it
                cols[c["name"].lower()] = direct_types[f"{base}.{c['name']}"]
        map_rows.append({"bo_table": t["name"], "uc_table": uc, "uc_columns": cols,
                         "uc_primary_key": pk})
    if unmapped:
        warn("info", "sources_are_bo_tables", f"{unmapped} tables have no Unity Catalog mapping, so their Ossie "
             f"`source` is a placeholder `{PLACEHOLDER_CATALOG}.<owner>.<table>` named after the BO table. Upload a mapping CSV (bo_table,uc_table) to "
             "point them at Unity Catalog.")

    universe_type = "unv" if tool == UDT else "unx"
    status = {"tool": tool, "layers_found": [LAYER_LABEL[x] for x in layers],
              "layers_missing": [LAYER_LABEL[x] for x in missing], "complete": not missing,
              "files": files, "business_layer_files": bl_files, "data_foundation_files": df_files,
              "warnings": warnings}
    now = _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    uid = "UNV_" + _ident(uname)
    manifest = {
        "bundle_version": "0.1",
        "source_system": {"type": "sap_bo", "version": f"{'Universe Designer (UDT, .unv)' if tool == UDT else ''}"
                          f"{'Information Design Tool (IDT, .unx)' if tool == IDT else ''}" or "unknown"},
        "extracted_at": now, "extractor": "Ontology Studio universe document import (PDF/TXT)",
        "universe": uid, "reports": [],
        "extraction_methods": {
            "universe.businessLayer": f"document:{', '.join(bl_files)}" if bl_files else "not supplied",
            "universe.dataFoundation": f"document:{', '.join(df_files)}" if df_files else "not supplied",
            "reports": "not supplied"},
        "counts": {"tables": len(df_tables), "joins": len(df_joins), "contexts": len(df_contexts),
                   "items": len(out_items), "reports": 0},
        "document_import": status,
    }
    universe = {
        "id": uid, "cuid": hashlib.sha1(uname.encode()).hexdigest()[:20], "name": uname, "type": universe_type,
        "description": info.get("description") or "",
        "connection": {"name": info.get("connection"), "dialect": dialect, "qualifier": qualifier,
                       "engine": info.get("database")},
        "dataFoundation": {"tables": df_tables, "joins": df_joins, "contexts": df_contexts},
        "businessLayer": {"items": out_items, "parameters": params, "hierarchies": hiers, "securityProfiles": secs},
    }
    return {"name": uname, "tool": tool, "layers": layers, "missing": missing, "complete": not missing,
            "files": files, "warnings": warnings, "status": status,
            "bundle": {"manifest": manifest, "universe": universe, "mapping": {"tables": map_rows}, "reports": []}}


def _logical(t: str | None) -> str:
    s = (t or "").lower()
    if re.search(r"date|time", s):
        return "Date" if "date" in s and "time" not in s else "DateTime" if "time" in s else "Date"
    if re.search(r"num|int|dec|float|double|real|money", s):
        return "Integer" if re.search(r"\bint|number\(\d+\)$|number\(\d+,\s*0\)", s) else "Decimal"
    if "bool" in s or s == "bit":
        return "Boolean"
    return "String"


# ------------------------------------------------------------------------------------------------ entry points
def build(docs: list[dict], overrides: dict | None = None, mapping: dict | None = None) -> dict:
    """Documents -> {"documents": [part rows], "universes": [merge results]}."""
    parts = []
    errors = []
    for d in docs:
        if d.get("error"):
            errors.append({"file": d["file"], "error": d["error"]})
            continue
        parts += analyse(d)
    assign(parts, overrides)
    groups: dict[str, list[dict]] = OrderedDict()
    for p in parts:
        groups.setdefault(p["universe"], []).append(p)
    universes = [merge(label, ps, mapping) for label, ps in groups.items()]
    rows = [{"file": p["file"], "part": p["part"], "parts_in_file": p["parts_in_file"], "detected_name": p["name"],
             "universe": p["universe"], "tool": p["tool"], "layers": [LAYER_LABEL[x] for x in p["layers"]],
             "paired_by": p["paired_by"], "tool_reason": p["tool_reason"], **p["counts"]} for p in parts]
    return {"documents": rows, "universes": universes, "errors": errors}


def expand_zips(files: list[tuple[str, bytes]]) -> tuple[list[tuple[str, bytes]], dict | None]:
    """Unpack .zip uploads: universe documents inside become files; a *mapping*.csv inside becomes the mapping."""
    import zipfile
    out, mapping = [], None
    for name, data in files:
        if not name.lower().endswith(".zip"):
            out.append((name, data))
            continue
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in sorted(z.infolist(), key=lambda i: i.filename):
                fn = info.filename.replace("\\", "/")
                base = fn.split("/")[-1]
                if info.is_dir() or base.startswith(".") or "__MACOSX" in fn:
                    continue
                low = base.lower()
                if low.endswith((".pdf", ".txt", ".htm", ".html")) and not low.startswith("readme"):
                    out.append((base, z.read(info)))
                elif low.endswith(".csv") and "mapping" in low:
                    mapping = {**(mapping or {}), **read_mapping_csv(z.read(info).decode("utf-8-sig"))}
    return out, mapping


def from_files(files: list[tuple[str, bytes]], overrides: dict | None = None, mapping: dict | None = None) -> dict:
    files, zmap = expand_zips(files)
    if zmap:
        mapping = {**zmap, **(mapping or {})}
    docs = []
    for name, data in files:
        try:
            docs.append(read_document(name, data))
        except DocumentError as e:
            docs.append({"file": name, "error": str(e)})
    return build(docs, overrides, mapping)


def read_mapping_csv(text: str) -> dict:
    """CSV with columns bo_table,uc_table (header optional) -> {BO_TABLE: uc_table}."""
    import csv
    out = {}
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 2 or not row[0].strip():
            continue
        if _k(row[0]) in ("bo table", "bo_table", "table") and _k(row[1]).startswith("uc"):
            continue
        out[row[0].strip().upper()] = row[1].strip()
    return out


def report_md(imp: dict) -> str:
    """Import report (Markdown): documents, detected tool/layers, pairing and warnings per universe."""
    lines = ["# Universe document import", "", "| File | Part | Universe | Tool | Layers | Objects | Tables | Joins | "
             "Paired by |", "|---|---|---|---|---|---|---|---|---|"]
    for r in imp["documents"]:
        lines.append(f"| {r['file']} | {r['part']}/{r['parts_in_file']} | {r['universe']} | {r['tool']} | "
                     f"{', '.join(r['layers']) or 'none'} | {r['objects']} | {r['tables']} | {r['joins']} | "
                     f"{r['paired_by']} |")
    for e in imp.get("errors", []):
        lines.append(f"| {e['file']} | – | – | – | unreadable: {e['error']} | | | | |")
    for u in imp["universes"]:
        lines += ["", f"## {u['name']} ({u['tool']})", "",
                  f"Layers found: {', '.join(LAYER_LABEL[x] for x in u['layers']) or 'none'} · "
                  f"missing: {', '.join(LAYER_LABEL[x] for x in u['missing']) or 'none'}", ""]
        icon = {"error": "⛔", "warning": "⚠️", "info": "ℹ️"}
        lines += [f"- {icon.get(w['severity'], '')} **{w['code']}**: {w['message']}" for w in u["warnings"]] or \
                 ["- No warnings."]
    return "\n".join(lines) + "\n"


def completeness_note(status: dict | None) -> str | None:
    """One paragraph for the Ossie model's ai_context when the universe was imported incomplete."""
    if not status or status.get("complete"):
        return None
    miss = " and ".join(status.get("layers_missing") or [])
    if "Data Foundation" in miss and "Business Layer" not in miss:
        return ("This model was built from the SAP BO Business Layer only (no Data Foundation), so table joins "
                "are unknown: do not combine datasets in one query unless a relationship is listed, and treat "
                "dataset sources as unverified.")
    if "Business Layer" in miss and "Data Foundation" not in miss:
        return ("This model was built from the SAP BO Data Foundation only (no Business Layer): fields are raw "
                "columns without business names or descriptions, and there are no governed metrics.")
    return f"This model was built from an incomplete SAP BO universe export (missing: {miss})."
