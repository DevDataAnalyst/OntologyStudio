#!/usr/bin/env python3
"""
SAP BusinessObjects metadata extractor (standalone, offline).

Put this tool (or bo-extract.exe) in a folder that holds your SAP BO zip(s) and, optionally, universe PDFs,
then run ONE command:

    bo-extract                      (Windows exe)        or        python bo_extract.py
    bo-extract D:\\BO\\finance -o finance_metadata.json

It reads every file in the folder (and every zip, nested zips included) and writes ONE JSON file,
``bo_metadata.json``, holding everything it found: universes, connections, tables, columns, joins, contexts,
business objects (dimensions, attributes, measures, filters), prompts, lists of values, hierarchies, row
security, rules, Web Intelligence reports (queries, generated SQL, variables, blocks), repository inventory
(folders, documents, users, groups, schedules, rights, usage), lineage edges, a completeness matrix and
findings.

"No duplicate meanings": every business meaning appears once.
* The same universe seen in several inputs (bundle + PDFs) is merged; each element lists its ``sources``.
* Business objects with the same definition (same SQL, same filter, same type), wherever they live, share one
  ``concept``; their different names become ``synonyms``.
* Rules (filters, restrictions, security, prompts, aggregate awareness, theta/outer joins...) are kept once in
  ``rules`` and referenced by id from objects, reports and joins.
* Report variables with the same formula are one ``calculation`` used by several reports.
* Two things with the same name but different logic are NOT merged: both are kept and a ``conflict`` finding
  names them.

Inputs it reads fully
* Extract bundles (manifest.json, universe.json, mapping.json, reports/*.json) from Ontology Studio's live
  extraction or tools/sapbo-sl-extractor, including several bundles in one zip.
* Repository scans (Ontology Studio "Complete repository scan" zip: staging/bo_*.csv, completeness.csv,
  bundles/*.zip).
* Semantic Layer SDK files: universe.json (sl-extractor), Starschema folders JSON, crystal.json.
* Audit usage CSV and security rights CSV.
* Universe documents: Universe Designer (UDT, .unv) prints and IDT Business Layer + Data Foundation
  "Save as" PDFs/TXT/HTML (needs the ``pypdf`` package, bundled in the exe).
* mapping CSV (bo_table,uc_table).

Inputs it can only inventory (SAP binary formats): .unx, .unv, .lcmbiar, .biar, .wid, .rep, .rpt, .blx, .dfx,
.cnx, .cns. They are listed with size and checksum and flagged; get their content with the extractor tools or
universe PDFs (the completeness matrix says how).

Standard library only (plus pypdf for PDFs). Python 3.9+.
"""
from __future__ import annotations

import argparse
import csv
import datetime as _dt
import hashlib
import io
import json
import os
import pathlib
import re
import sys
import zipfile
from collections import OrderedDict, defaultdict

TOOL = "bo-metadata-extractor"
VERSION = "1.0.0"
SCHEMA = "bo-metadata/1.0"
DEFAULT_OUT = "bo_metadata.json"
MAX_ZIP_DEPTH = 4

NATIVE = {
    ".unx": "IDT universe (.unx, SAP binary)",
    ".unv": "Universe Designer universe (.unv, SAP binary)",
    ".lcmbiar": "Promotion Management / LCM archive (.lcmbiar)",
    ".biar": "Import Wizard archive (.biar)",
    ".wid": "Web Intelligence document (.wid, SAP binary)",
    ".rep": "Desktop Intelligence document (.rep)",
    ".rpt": "Crystal Reports file (.rpt)",
    ".blx": "IDT business layer resource (.blx)",
    ".dfx": "IDT data foundation resource (.dfx)",
    ".dfs": "IDT data foundation resource (.dfs)",
    ".cnx": "IDT relational connection (.cnx)",
    ".cns": "IDT secured connection shortcut (.cns)",
    ".lcmjar": "LCM job archive (.lcmjar)",
}
DOC_EXT = (".pdf", ".txt", ".htm", ".html")
CARD = {"N-1": "many_to_one", "1-N": "one_to_many", "1-1": "one_to_one", "N-N": "many_to_many",
        "M-N": "many_to_many", "N-M": "many_to_many", "1-M": "one_to_many", "M-1": "many_to_one"}
INVERSE = {"many_to_one": "one_to_many", "one_to_many": "many_to_one", "one_to_one": "one_to_one",
           "many_to_many": "many_to_many"}
AGG_FUNCS = ("COUNT DISTINCT", "COUNT", "SUM", "AVG", "MIN", "MAX", "MEDIAN", "STDDEV", "VARIANCE")
WEBI_CONDITIONAL = re.compile(r"\b(If|Where|In|ForEach|ForAll|Previous|RelativeValue|RunningSum|RunningCount|"
                              r"RunningAverage|Rank|Percentage)\b")


# =============================================================================================== small helpers
def now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def slug(s, keep_case=False) -> str:
    s = str(s or "").strip()
    s = s if keep_case else s.lower()
    s = re.sub(r"%", " pct ", s)
    return re.sub(r"[^\w]+", "_", s).strip("_") or "x"


def nkey(name) -> str:
    """Name key used to decide that two names mean the same thing ('Fiscal Year' == 'fiscal_year')."""
    return re.sub(r"[^a-z0-9%]+", "", str(name or "").lower())


def norm_sql(s) -> str:
    """SQL key: case and whitespace insensitive, schema qualifiers dropped (CNR_FIN.FREIGHT -> FREIGHT)."""
    if not s:
        return ""
    s = re.sub(r"'(?:[^']|'')*'", lambda m: m.group(0).replace(" ", "\u0001"), str(s))
    s = re.sub(r"\s+", " ", s).strip().upper()
    s = re.sub(r"\b[A-Z_][\w$#]*\.([A-Z_][\w$#]*\.[A-Z_][\w$#]*)\b", r"\1", s)
    s = re.sub(r"\s*([(),=<>+\-*/])\s*", r"\1", s)
    return s.replace("\u0001", " ")


def h8(*parts) -> str:
    return hashlib.sha1("\u0000".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:8]


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def first(*vals):
    for v in vals:
        if v not in (None, "", [], {}):
            return v
    return None


def uniq(seq):
    return list(OrderedDict.fromkeys(x for x in seq if x not in (None, "")))


def jload(data: bytes):
    return json.loads(data.decode("utf-8-sig"))


def csv_rows(data: bytes) -> list[dict]:
    text = data.decode("utf-8-sig", errors="replace")
    return [{(k or "").strip(): (v or "").strip() for k, v in r.items()} for r in csv.DictReader(io.StringIO(text))]


def ckey(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def pick(row: dict, *names):
    idx = {ckey(k): v for k, v in row.items()}
    for n in names:
        v = idx.get(ckey(n))
        if v not in (None, ""):
            return v
    return None


# =============================================================================================== SQL helpers
_ID = r"[A-Za-z_\"\[][\w$#\"\]]*"
_COLREF = re.compile(rf"(?<![\w.@'])((?:{_ID}\.)?{_ID})\.({_ID})(?![\w(])")
_SELECT_REF = re.compile(r"@Select\s*\(\s*([^)]*?)\s*\)", re.I)
_WHERE_REF = re.compile(r"@Where\s*\(\s*([^)]*?)\s*\)", re.I)
_PROMPT = re.compile(r"@Prompt\s*\(", re.I)
_AGG_AWARE = re.compile(r"@Aggregate_Aware\s*\(", re.I)
_VARIABLE = re.compile(r"@Variable\s*\(\s*'([^']*)'\s*\)", re.I)


def _strip_ident(s: str) -> str:
    return s.strip().strip('"[]').upper()


def _strings_blanked(s: str) -> str:
    return re.sub(r"'(?:[^']|'')*'", lambda m: "'" + " " * (len(m.group(0)) - 2) + "'", s or "")


def col_refs(sql) -> list[tuple[str, str]]:
    """TABLE.COLUMN references (schema qualifier dropped), outside string literals."""
    out = []
    for m in _COLREF.finditer(_strings_blanked(sql or "")):
        tbl = _strip_ident(m.group(1).split(".")[-1])
        col = _strip_ident(m.group(2))
        out.append((tbl, col))
    return list(OrderedDict.fromkeys(out))


def balanced_args(s: str, start: int) -> tuple[list[str], int]:
    """Arguments of the call whose '(' is at s[start]; returns (args, index after ')')."""
    depth, cur, args, i, q = 0, [], [], start, False
    while i < len(s):
        ch = s[i]
        if ch == "'" and not (i + 1 < len(s) and s[i + 1] == "'" and q):
            q = not q
        elif q and ch == "'":
            cur.append(ch)
            i += 1
        if not q:
            if ch == "(":
                depth += 1
                if depth == 1:
                    i += 1
                    continue
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    args.append("".join(cur).strip())
                    return args, i + 1
            elif ch == "," and depth == 1:
                args.append("".join(cur).strip())
                cur = []
                i += 1
                continue
        cur.append(ch)
        i += 1
    args.append("".join(cur).strip())
    return args, len(s)


def prompts_in(sql) -> list[dict]:
    out = []
    s = sql or ""
    for m in _PROMPT.finditer(s):
        args, _end = balanced_args(s, m.end() - 1)
        a = [x.strip() for x in args]

        def unq(x):
            return x[1:-1].replace("''", "'") if len(x) >= 2 and x[0] == x[-1] == "'" else x
        p = {"text": unq(a[0]) if a else None,
             "datatype": {"N": "Numeric", "C": "String", "D": "Date", "DT": "DateTime", "U": "Unicode"}.get(
                 unq(a[1]).upper(), unq(a[1])) if len(a) > 1 else None,
             "lov": unq(a[2]) if len(a) > 2 else None}
        flags = [x.lower() for x in a[3:]]
        p["multi"] = "multi" in flags if flags else None
        p["constrained"] = ("constrained" in flags) if flags else None
        p["persistent"] = ("persistent" in flags) if flags else None
        p["optional"] = "optional" in " ".join(flags) if flags else None
        defaults = [unq(x) for x in a[6:] if x and x.lower() not in ("mono", "multi", "free", "constrained",
                                                                       "persistent", "not_persistent",
                                                                       "primary_key", "optional")]
        if defaults:
            p["defaults"] = defaults
        out.append(p)
    return out


def aggregate_aware(sql) -> list[str] | None:
    s = sql or ""
    m = _AGG_AWARE.search(s)
    if not m:
        return None
    args, _ = balanced_args(s, m.end() - 1)
    return [a for a in args if a]


def aggregation(sql, projection=None) -> str | None:
    s = _strings_blanked(sql or "").upper()
    if re.search(r"\bCOUNT\s*\(\s*DISTINCT\b", s):
        return "COUNT_DISTINCT"
    for f in AGG_FUNCS[1:]:
        if re.search(rf"\b{f}\s*\(", s):
            return f
    if projection and str(projection).lower() not in ("none", "", "null"):
        return str(projection).upper()
    return None


def parse_join(expr: str) -> dict:
    """'A.X=B.Y AND A.Z=B.Z' -> pairs; BETWEEN / <> / >= ... -> theta; anything else -> complex."""
    e = " ".join((expr or "").split())
    out = {"pairs": [], "operator": None, "kind": "complex", "left_table": None, "right_table": None,
           "extra_predicates": []}
    if not e:
        return out
    parts = re.split(r"\s+AND\s+(?![^()]*\))", e, flags=re.I)
    # BETWEEN x AND y was split: glue it back
    glued, i = [], 0
    while i < len(parts):
        p = parts[i]
        if re.search(r"\bBETWEEN\b", p, re.I) and i + 1 < len(parts):
            p = p + " AND " + parts[i + 1]
            i += 1
        glued.append(p)
        i += 1
    tables = []
    theta = False
    for p in glued:
        m = re.fullmatch(rf"\(?\s*((?:{_ID}\.){{1,2}}{_ID})\s*(=|<>|!=|<=|>=|<|>)\s*((?:{_ID}\.){{1,2}}{_ID})\s*\)?",
                         p.strip())
        if m:
            lt, lc = [_strip_ident(x) for x in m.group(1).split(".")[-2:]]
            rt, rc = [_strip_ident(x) for x in m.group(3).split(".")[-2:]]
            if m.group(2) == "=" and lt != rt:
                out["pairs"].append({"left": {"table": lt, "column": lc}, "right": {"table": rt, "column": rc}})
                tables += [lt, rt]
                continue
            theta = True
        elif re.search(r"\bBETWEEN\b", p, re.I):
            theta = True
        out["extra_predicates"].append(p)
        tables += [t for t, _ in col_refs(p)]
    tables = uniq(tables)
    if tables:
        out["left_table"] = tables[0]
        out["right_table"] = tables[1] if len(tables) > 1 else None
    if out["pairs"] and not out["extra_predicates"]:
        out["kind"], out["operator"] = "equi", "="
    elif out["pairs"] or theta:
        out["kind"] = "theta"
        m = re.search(r"\b(BETWEEN)\b|(<>|!=|<=|>=|<|>)", " ".join(out["extra_predicates"]), re.I)
        out["operator"] = (m.group(1) or m.group(2)).upper() if m else "complex"
    if len(tables) == 1:
        out["kind"] = "self_restriction"
    return out


def join_key(expr: str) -> str:
    """Same join written either way round ('A.X=B.Y' / 'B.Y = A.X') -> one key."""
    n = norm_sql(expr)
    parts = sorted(re.split(r"\bAND\b(?![^()]*\))", n))
    out = []
    for p in parts:
        if "=" in p and not re.search(r"[<>!]=|BETWEEN", p) and p.count("=") == 1:
            a, b = p.split("=")
            out.append("=".join(sorted([a.strip(), b.strip()])))
        else:
            out.append(p.strip())
    return " AND ".join(sorted(out))


def webi_refs(formula) -> list[str]:
    return uniq(m.strip() for m in re.findall(r"\[([^\]]+)\]", formula or ""))


def webi_functions(formula) -> list[str]:
    return uniq(re.findall(r"\b([A-Z][A-Za-z]+)\s*\(", formula or ""))


def norm_formula(f) -> str:
    s = re.sub(r"\s+", "", str(f or "")).lower()
    return s[1:] if s.startswith("=") else s


# =============================================================================================== input collection
class Inputs:
    """Everything found in the folder, classified, before it is merged."""

    def __init__(self):
        self.files: list[dict] = []          # one row per file / zip entry looked at
        self.bundles: list[dict] = []        # {"universe": {...}, "manifest", "mapping", "reports", "origin", "method"}
        self.loose_reports: list[dict] = []  # report JSON with no universe next to it
        self.docs: list[tuple[str, bytes, str]] = []   # universe PDFs / TXT / HTML (name, bytes, origin)
        self.mapping: dict[str, str] = {}    # BO table -> target table
        self.usage: list[dict] = []
        self.security: list[dict] = []
        self.crystal: list[dict] = []
        self.repo_tables: dict[str, list[dict]] = defaultdict(list)
        self.repo_completeness: list[dict] = []
        self.native: list[dict] = []

    def note(self, path, kind, status, **extra):
        row = {"path": path, "kind": kind, "status": status, **{k: v for k, v in extra.items() if v is not None}}
        self.files.append(row)
        return row


def classify_json(doc) -> str:
    if isinstance(doc, dict):
        if "dataFoundation" in doc or "businessLayer" in doc:
            return "universe"
        if "dataProviders" in doc:
            return "report"
        if "bundle_version" in doc or ("extraction_methods" in doc and "source_system" in doc):
            return "manifest"
        if isinstance(doc.get("tables"), list) and all(isinstance(t, dict) and "bo_table" in t
                                                       for t in doc["tables"][:5]):
            return "mapping"
        if isinstance(doc.get("reports"), list) and any(isinstance(r, dict) and ("formulas" in r or "tables" in r)
                                                        for r in doc["reports"]):
            return "crystal"
        if "folders" in doc and not ("raw" in doc and "supplements" in doc):
            return "starschema"
        if "raw" in doc and "supplements" in doc:
            return "inventory"
    return "unknown"


def classify_csv(rows: list[dict], name: str) -> str:
    head = {ckey(k) for k in (rows[0].keys() if rows else [])}
    low = name.lower()
    if "botable" in head or ("mapping" in low and len(head) >= 2):
        return "mapping"
    if "principalname" in head or "principalid" in head:
        return "security"
    if "eventtype" in head or "objectname" in head and "events" in head:
        return "usage"
    return "unknown"


def collect(root: pathlib.Path, out_path: pathlib.Path) -> Inputs:
    inp = Inputs()
    skip = {out_path.resolve()}
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.resolve() in skip:
            continue
        rel = str(p.relative_to(root)).replace("\\", "/")
        if p.name.startswith(("~$", ".")) or p.suffix.lower() in (".exe", ".py", ".pyc", ".bat", ".spec", ".md"):
            continue
        if p.name.lower() == out_path.name.lower() or p.name.lower().startswith("bo_metadata"):
            continue
        try:
            data = p.read_bytes()
        except OSError as e:
            inp.note(rel, "unreadable", "error", error=str(e))
            continue
        ingest(inp, rel, data, depth=0)
    return inp


def ingest(inp: Inputs, path: str, data: bytes, depth: int) -> None:
    low = path.lower()
    ext = os.path.splitext(low)[1]
    if ext in NATIVE:
        native(inp, path, data, ext)
        return
    if ext == ".zip" or (zipfile.is_zipfile(io.BytesIO(data)) and ext not in DOC_EXT + (".json", ".csv")):
        if depth >= MAX_ZIP_DEPTH:
            inp.note(path, "zip", "skipped", error="zip nested too deep")
            return
        read_zip(inp, path, data, depth + 1)
        return
    if ext in DOC_EXT:
        if os.path.basename(low).startswith("readme"):
            inp.note(path, "readme", "ignored")
            return
        inp.docs.append((os.path.basename(path), data, path))
        inp.note(path, "universe_document", "read")
        return
    if ext == ".json":
        try:
            doc = jload(data)
        except ValueError as e:
            inp.note(path, "json", "error", error=f"not valid JSON: {e}")
            return
        kind = classify_json(doc)
        if kind == "universe":
            inp.bundles.append({"universe": doc, "manifest": {}, "mapping": {"tables": []}, "reports": [],
                                "origin": [path], "method": "universe.json (SDK / sl-extractor)"})
        elif kind == "report":
            inp.loose_reports.append({"report": doc, "origin": path})
        elif kind == "mapping":
            for t in doc.get("tables", []):
                if t.get("bo_table") and t.get("uc_table"):
                    inp.mapping[t["bo_table"].upper()] = t["uc_table"]
        elif kind == "crystal":
            for r in doc.get("reports") or []:
                if isinstance(r, dict):
                    inp.crystal.append({**r, "_origin": path})
        elif kind == "starschema":
            inp.bundles.append({"universe": starschema_universe(doc, path), "manifest": {},
                                "mapping": {"tables": []}, "reports": [], "origin": [path],
                                "method": "Starschema extractor folders JSON (names only, no SQL)"})
        elif kind == "inventory":
            read_inventory(inp, path, doc)
        inp.note(path, f"json:{kind}", "read" if kind != "unknown" else "ignored")
        return
    if ext == ".csv":
        rows = csv_rows(data)
        kind = classify_csv(rows, path)
        if kind == "mapping":
            for r in rows:
                bo = pick(r, "bo_table", "bo table", "source_table")
                tgt = pick(r, "uc_table", "target_table", "target", "uc table")
                if not bo and len(r) >= 2:
                    vals = list(r.values())
                    bo, tgt = vals[0], vals[1]
                if bo and tgt:
                    inp.mapping[bo.upper()] = tgt
        elif kind == "security":
            inp.security += [{**read_security_row(r), "_origin": path} for r in rows]
        elif kind == "usage":
            inp.usage += [{**r, "_origin": path} for r in rows]
        inp.note(path, f"csv:{kind}", "read" if kind != "unknown" else "ignored", rows=len(rows))
        return
    inp.note(path, "other", "ignored")


def native(inp: Inputs, path: str, data: bytes, ext: str) -> None:
    row = {"path": path, "format": NATIVE[ext], "extension": ext, "bytes": len(data), "sha256": sha256(data),
           "container": None, "entries": []}
    if zipfile.is_zipfile(io.BytesIO(data)):
        row["container"] = "zip"
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                infos = [i for i in z.infolist() if not i.is_dir()]
                row["entries"] = [{"name": i.filename, "bytes": i.file_size} for i in infos[:500]]
                row["entry_count"] = len(infos)
                # an LCMBIAR / BIAR can carry readable parts (nested zips, XML/JSON manifests): read what we can
                for i in infos:
                    sub_ext = os.path.splitext(i.filename.lower())[1]
                    if sub_ext in (".zip", ".json", ".csv") + DOC_EXT or sub_ext in NATIVE:
                        ingest(inp, f"{path}!/{i.filename}", z.read(i), depth=1)
        except zipfile.BadZipFile:
            pass
    inp.native.append(row)
    inp.note(path, "native_sap_file", "inventoried_only",
             error="SAP binary format: the content can't be read without SAP's SDK. See completeness.")


def read_zip(inp: Inputs, path: str, data: bytes, depth: int) -> None:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        inp.note(path, "zip", "error", error=str(e))
        return
    with z:
        names = [n for n in z.namelist() if not n.endswith("/") and "__MACOSX" not in n
                 and not os.path.basename(n).startswith(".")]
        norm = {n: n.replace("\\", "/") for n in names}
        inp.note(path, "zip", "read", entries=len(names))
        used = set()
        # 1) repository scan (staging CSVs)
        staging = [n for n in names if re.search(r"(^|/)staging/bo_[\w]+\.csv$", norm[n])]
        if staging:
            for n in staging:
                table = re.search(r"bo_([\w]+)\.csv$", norm[n]).group(1)
                rows = csv_rows(z.read(n))
                inp.repo_tables[table] += [{**r, "_origin": f"{path}!/{n}"} for r in rows]
                used.add(n)
            for n in names:
                if norm[n].endswith("completeness.csv"):
                    inp.repo_completeness += csv_rows(z.read(n))
                    used.add(n)
                elif re.search(r"(inventory\.json|REPORT\.md|\.sql|\.parquet)$", norm[n]):
                    used.add(n)          # derived files of the scan; the staging CSVs already hold their rows
            inp.note(path, "repository_scan", "read", tables=len(staging))
        # 2) extract bundles: every folder holding a universe.json
        uni = [n for n in names if norm[n].split("/")[-1].lower() == "universe.json"]
        for n in uni:
            prefix = norm[n][: -len("universe.json")]
            def member(base):
                for m in names:
                    if norm[m].lower() == (prefix + base).lower():
                        return m
                return None
            try:
                u = jload(z.read(n))
            except ValueError as e:
                inp.note(f"{path}!/{n}", "json", "error", error=str(e))
                used.add(n)
                continue
            if classify_json(u) != "universe":
                continue
            man_n, map_n = member("manifest.json"), member("mapping.json")
            reps = [m for m in names if norm[m].lower().startswith((prefix + "reports/").lower())
                    and norm[m].lower().endswith(".json")]
            b = {"universe": u, "manifest": jload(z.read(man_n)) if man_n else {},
                 "mapping": jload(z.read(map_n)) if map_n else {"tables": []},
                 "reports": [], "origin": [f"{path}!/{prefix or ''}"],
                 "method": "extract bundle" if man_n else "universe.json (SDK / sl-extractor)"}
            for m in sorted(reps):
                try:
                    b["reports"].append(jload(z.read(m)))
                except ValueError as e:
                    inp.note(f"{path}!/{m}", "json", "error", error=str(e))
                used.add(m)
            inp.bundles.append(b)
            used.update(x for x in (n, man_n, map_n) if x)
            inp.note(f"{path}!/{prefix}", "extract_bundle" if man_n else "universe_json", "read",
                     reports=len(b["reports"]))
        # 3) everything else, one by one (PDFs, CSVs, nested zips, native files, loose JSON)
        for n in names:
            if n in used:
                continue
            ingest(inp, f"{path}!/{norm[n]}", z.read(n), depth)


def read_inventory(inp: Inputs, path: str, inv: dict) -> None:
    """inventory.json alone (no staging CSVs): take the supplements and deep bundles it carries."""
    sup = inv.get("supplements") or {}
    inp.usage += [{**r, "_origin": path} for r in sup.get("usage", [])]
    inp.security += [{**r, "_origin": path} for r in sup.get("security", [])]
    inp.crystal += [{**r, "_origin": path} for r in sup.get("crystal", [])]
    for s in sup.get("universes", []):
        u = (s.get("sdk") or {}).get("universe") or {}
        u = {**u, "name": u.get("name") or s.get("name")}
        inp.bundles.append({"universe": u, "manifest": {}, "mapping": {"tables": []}, "reports": [],
                            "origin": [f"{path} (supplement {s.get('file')})"], "method": "repository supplement"})
    for k, d in (inv.get("deep") or {}).items():
        if isinstance(d, dict) and d.get("bundle"):
            b = d["bundle"]
            inp.bundles.append({**b, "origin": [f"{path} (deep {k})"], "method": "repository scan (deep)"})
    for part, rows in (inv.get("raw") or {}).items():
        for r in rows:
            inp.repo_tables[part].append({"id": str(r.get("SI_ID", "")), "cuid": str(r.get("SI_CUID", "")),
                                          "name": str(r.get("SI_NAME", "")), "kind": str(r.get("SI_KIND", "")),
                                          "parent_id": str(r.get("SI_PARENTID", "")), "_origin": path})


def read_security_row(r: dict) -> dict:
    g = str(pick(r, "granted") or "").strip().lower()
    return {"object_id": pick(r, "object_id") or "", "object_cuid": pick(r, "object_cuid") or "",
            "object_name": pick(r, "object_name") or "", "object_kind": pick(r, "object_kind") or "",
            "principal_id": pick(r, "principal_id") or "", "principal_name": pick(r, "principal_name") or "",
            "principal_kind": pick(r, "principal_kind") or "", "role": pick(r, "role") or "",
            "right": pick(r, "right") or "", "granted": {"true": True, "1": True, "yes": True, "granted": True,
                                                         "false": False, "0": False, "no": False,
                                                         "denied": False}.get(g),
            "inherited": pick(r, "inherited") or "", "scope": pick(r, "scope") or ""}


def starschema_universe(doc: dict, path: str) -> dict:
    folders = (doc.get("folders") or {}).get("folders") if isinstance(doc.get("folders"), dict) else doc.get("folders")
    items = []
    for f in folders or []:
        fpath = "\\".join(x for x in [f.get("path") or "", f.get("name") or ""] if x)
        for key, kind in (("attributes", "Dimension"), ("measures", "Measure"), ("filters", "Filter")):
            for o in f.get(key) or []:
                name = o.get("Name") or o.get("name")
                items.append({"id": str(o.get("Id") or o.get("id") or name), "type": kind, "path": fpath,
                              "name": name, "description": o.get("description") or ""})
    name = doc.get("name") or re.sub(r"\.json$", "", path.replace("\\", "/").split("/")[-1], flags=re.I)
    if name.lower() in ("universe", "folders"):
        name = path.replace("\\", "/").split("/")[-2] if "/" in path else name
    return {"name": name, "businessLayer": {"items": items}, "dataFoundation": {}}


def read_documents(inp: Inputs, warnings: list) -> None:
    if not inp.docs:
        return
    try:
        here = pathlib.Path(__file__).resolve().parent
        if str(here) not in sys.path:
            sys.path.insert(0, str(here))
        import bo_pdf
    except Exception as e:  # noqa: BLE001
        warnings.append(f"Universe documents found but the PDF reader isn't available: {e}")
        for _, _, origin in inp.docs:
            inp.note(origin, "universe_document", "error", error=str(e))
        return
    docs = []
    for name, data, origin in inp.docs:
        try:
            d = bo_pdf.read_document(name, data)
            d["_origin"] = origin
            docs.append(d)
        except Exception as e:  # noqa: BLE001
            docs.append({"file": name, "error": str(e)})
            inp.note(origin, "universe_document", "error", error=str(e))
    imp = bo_pdf.build(docs, mapping={k: v for k, v in inp.mapping.items()} or None)
    origin_of = {os.path.basename(o): o for _, _, o in inp.docs}
    for u in imp["universes"]:
        b = u["bundle"]
        di = (b.get("manifest") or {}).get("document_import") or {}
        files = [f if isinstance(f, str) else (f.get("file") or "") for f in di.get("files", [])]
        b = {**b, "origin": [origin_of.get(f, f) for f in files] or ["universe documents"],
             "method": f"universe document ({di.get('tool') or 'PDF'})", "doc_import": di}
        inp.bundles.append(b)
    for e in imp.get("errors", []):
        warnings.append(f"{e['file']}: {e['error']}")


# =============================================================================================== the model
class Model:
    def __init__(self):
        self.universes: "OrderedDict[str, dict]" = OrderedDict()
        self.connections: "OrderedDict[str, dict]" = OrderedDict()
        self.reports: "OrderedDict[str, dict]" = OrderedDict()
        self.findings: list[dict] = []
        self.sources: list[str] = []

    def find(self, severity, code, message, refs=None, **extra):
        self.findings.append({"severity": severity, "code": code, "message": message,
                              "refs": uniq(refs or []), **extra})


def merge_value(m: Model, rec: dict, key: str, val, src: str, ref: str, label: str) -> None:
    """Fill a field; when two sources disagree keep the first, record the other, and raise a finding."""
    if val in (None, "", [], {}):
        return
    cur = rec.get(key)
    if cur in (None, "", [], {}):
        rec[key] = val
        return
    if key in ("select", "where", "sql", "expression"):
        same = norm_sql(cur) == norm_sql(val)
    elif isinstance(cur, (list, tuple)) and isinstance(val, (list, tuple)):
        same = [str(x).strip().lower() for x in cur] == [str(x).strip().lower() for x in val]
    elif isinstance(cur, str) and isinstance(val, str):
        same = cur.strip().lower() == val.strip().lower()
    else:
        same = cur == val
    if same:
        return
    alt = rec.setdefault("alternatives", {}).setdefault(key, [])
    if not any(a["value"] == val for a in alt):
        alt.append({"value": val, "source": src})
        m.find("warning", "source_disagreement",
               f"{label}: '{key}' differs between sources ('{str(cur)[:80]}' vs '{str(val)[:80]}'). "
               "The first is kept; the other is under alternatives.", [ref])


def add_source(rec: dict, src: str) -> None:
    rec.setdefault("sources", [])
    if src not in rec["sources"]:
        rec["sources"].append(src)


def universe_key(u: dict, origin: str) -> str:
    name = u.get("name") or u.get("id") or origin
    name = re.sub(r"\.(unx|unv)$", "", str(name), flags=re.I)
    return slug(name)


def add_bundle(m: Model, b: dict, mapping_overrides: dict) -> None:
    u = b.get("universe") or {}
    src = " + ".join(b.get("origin") or ["?"])
    m.sources.append(src)
    ukey = universe_key(u, src)
    U = m.universes.get(ukey)
    if U is None:
        U = m.universes[ukey] = {
            "id": f"universe:{ukey}", "key": ukey, "name": re.sub(r"\.(unx|unv)$", "", str(u.get("name") or ukey),
                                                                  flags=re.I),
            "bo_ids": [], "cuid": None, "type": None, "description": None, "connection": None, "sources": [],
            "extraction": [], "_tables": OrderedDict(), "_joins": OrderedDict(), "_contexts": OrderedDict(),
            "_items": OrderedDict(), "_item_ids": {}, "_prompts": OrderedDict(), "_hier": OrderedDict(),
            "_security": OrderedDict(), "_mapping": {}, "_lov": OrderedDict()}
    add_source(U, src)
    ref = U["id"]
    # universe documents (PDF) carry made-up ids (O_<NAME>, T_<NAME>, a hashed cuid): use them only to resolve
    # references inside the same document, never to match other sources.
    synthetic = str(b.get("method") or "").startswith("universe document")
    if synthetic:
        u = {**u, "cuid": None, "id": None}
    for k in ("cuid", "type", "description"):
        merge_value(m, U, k, u.get(k), src, ref, f"Universe {U['name']}")
    if u.get("id"):
        U["bo_ids"] = uniq(U["bo_ids"] + [str(u["id"])])
    man = b.get("manifest") or {}
    di = b.get("doc_import") or man.get("document_import") or {}
    U["extraction"].append({k: v for k, v in {
        "source": src, "method": b.get("method"), "extractor": man.get("extractor"),
        "extracted_at": man.get("extracted_at"), "source_system": man.get("source_system"),
        "methods": man.get("extraction_methods"), "layers_found": di.get("layers_found"),
        "layers_missing": di.get("layers_missing"), "warnings": di.get("warnings") or None}.items() if v})

    df_missing = "Data Foundation" in (di.get("layers_missing") or [])
    for w in di.get("warnings") or []:
        if isinstance(w, dict) and w.get("code") not in ("joins_without_cardinality", "sources_are_bo_tables"):
            m.find(w.get("severity") or "warning", w.get("code") or "document_import",
                   f"Universe {U['name']} ({src}): {w.get('message')}", [U["id"]])
    conn = {k: v for k, v in (u.get("connection") or {}).items() if v not in (None, "")}
    if conn.get("name") or conn.get("dialect") and not synthetic:
        cname = re.sub(r"\.(cnx|cns)$", "", str(conn.get("name") or ""), flags=re.I)
        ck = slug(cname or f"{ukey}_connection")
        C = m.connections.setdefault(ck, {"id": f"connection:{ck}", "name": cname or ck, "dialect": None,
                                          "qualifier": None, "database": None, "universes": [], "sources": []})
        for k in ("dialect", "qualifier", "database"):
            merge_value(m, C, k, conn.get(k), src, C["id"], f"Connection {C['name']}")
        C["universes"] = uniq(C["universes"] + [U["id"]])
        add_source(C, src)
        U["connection"] = C["id"]

    df = u.get("dataFoundation") or {}
    bl = u.get("businessLayer") or {}
    for row in (b.get("mapping") or {}).get("tables", []) or []:
        if row.get("bo_table") and row.get("uc_table"):
            U["_mapping"][row["bo_table"].upper()] = row["uc_table"]
    U["_mapping"].update(mapping_overrides)

    # ---- tables
    tid_to_name = {}
    for t in df.get("tables") or []:
        if df_missing:
            t = {**t, "inferred": True}       # read off object SQL, not a Data Foundation
        name = _strip_ident(t.get("name") or "")
        if not name:
            continue
        tid_to_name[str(t.get("id") or name)] = name
        T = U["_tables"].setdefault(name, {"id": f"table:{ukey}/{name}", "universe": U["id"], "name": name,
                                           "bo_ids": [], "kind": None, "alias_of": None, "qualifier": None,
                                           "owner": None, "sql": None, "description": None, "_cols": OrderedDict(),
                                           "primary_key": [], "inferred": bool(t.get("inferred")),
                                           "sources": []})
        add_source(T, src)
        if not t.get("inferred"):
            T["inferred"] = False         # a real Data Foundation saw it
        if t.get("id") and not synthetic:
            T["bo_ids"] = uniq(T["bo_ids"] + [str(t["id"])])
        merge_value(m, T, "kind", (t.get("type") or "table").lower(), src, T["id"], f"Table {name}")
        merge_value(m, T, "alias_of", _strip_ident(t.get("aliasOf") or t.get("alias_of") or "") or None, src,
                    T["id"], f"Table {name}")
        merge_value(m, T, "qualifier", t.get("qualifier"), src, T["id"], f"Table {name}")
        merge_value(m, T, "owner", t.get("owner"), src, T["id"], f"Table {name}")
        merge_value(m, T, "sql", t.get("sql"), src, T["id"], f"Derived table {name}")
        merge_value(m, T, "description", t.get("description"), src, T["id"], f"Table {name}")
        for c in t.get("columns") or []:
            cn = _strip_ident(c.get("name") or "")
            if not cn:
                continue
            Cc = T["_cols"].setdefault(cn, {"id": f"column:{ukey}/{name}.{cn}", "name": cn, "datatype": None,
                                            "description": None, "is_key": False, "sources": []})
            add_source(Cc, src)
            merge_value(m, Cc, "datatype", c.get("dataType") or c.get("datatype"), src, Cc["id"],
                        f"Column {name}.{cn}")
            merge_value(m, Cc, "description", c.get("description"), src, Cc["id"], f"Column {name}.{cn}")
            if c.get("key") or c.get("primaryKey") or c.get("is_key"):
                Cc["is_key"] = True
        pk = [_strip_ident(x) for x in (t.get("primary_key") or t.get("primaryKey") or [])]
        T["primary_key"] = uniq(T["primary_key"] + pk)

    # ---- joins
    jid_to_key = {}
    for j in df.get("joins") or []:
        expr = j.get("expression") or ""
        if not expr.strip():
            continue
        k = join_key(expr)
        jid_to_key[str(j.get("id") or k)] = k
        J = U["_joins"].setdefault(k, {"id": f"join:{ukey}/{h8(k)}", "universe": U["id"], "bo_ids": [],
                                       "expression": " ".join(expr.split()), "cardinality": None, "outer": None,
                                       "shortcut": None, "contexts": [], "sources": []})
        add_source(J, src)
        if j.get("id") and not synthetic:
            J["bo_ids"] = uniq(J["bo_ids"] + [str(j["id"])])
        merge_value(m, J, "cardinality", j.get("cardinality"), src, J["id"], f"Join {expr}")
        for flag in ("outer", "shortcut"):
            v = j.get(flag)
            if v is not None and J[flag] in (None, False):
                J[flag] = v
        if j.get("outerSide") or j.get("outer_side"):
            J["outer_side"] = j.get("outerSide") or j.get("outer_side")

    # ---- contexts
    for c in df.get("contexts") or []:
        name = c.get("name") or c.get("id")
        if not name:
            continue
        X = U["_contexts"].setdefault(nkey(name), {"id": f"context:{ukey}/{slug(name)}", "universe": U["id"],
                                                    "name": name, "description": None, "_join_keys": [],
                                                    "sources": []})
        add_source(X, src)
        merge_value(m, X, "description", c.get("description"), src, X["id"], f"Context {name}")
        for jid in c.get("joins") or []:
            k = jid_to_key.get(str(jid)) or (join_key(jid) if "=" in str(jid) or " " in str(jid) else None)
            if k:
                X["_join_keys"] = uniq(X["_join_keys"] + [k])
            else:
                X.setdefault("_unresolved", []).append(str(jid))

    # ---- business layer items
    local: dict[str, dict] = {}          # this source's own object ids -> merged object
    parents: list[tuple[dict, str]] = []
    for it in bl.get("items") or []:
        name = (it.get("name") or "").strip()
        if not name:
            continue
        itype = (it.get("type") or "Dimension").strip()
        path = (it.get("path") or "").replace("/", "\\")
        folder = path.split("\\", 1)[1] if "\\" in path else path
        if nkey(folder) == nkey(U["name"]):
            folder = ""
        k = (nkey(folder), nkey(name), itype.lower() if itype.lower() == "filter" else "obj")
        bo_id = str(it.get("id") or "")
        if bo_id and not synthetic and bo_id in U["_item_ids"]:
            k = U["_item_ids"][bo_id]
        O = U["_items"].get(k)
        if O is None:
            O = U["_items"][k] = {"id": f"object:{ukey}/{slug(folder) + '/' if folder else ''}{slug(name)}"
                                        + ("" if itype.lower() != "filter" else "#filter"),
                                  "universe": U["id"], "bo_ids": [], "name": name, "type": itype,
                                  "folder": folder or None, "description": None, "select": None, "where": None,
                                  "projection": None, "datatype": None, "format": None, "lov": None,
                                  "hidden": None, "state": None, "parent": None, "sources": []}
        add_source(O, src)
        if bo_id:
            local[bo_id] = O
        if bo_id and not synthetic:
            O["bo_ids"] = uniq(O["bo_ids"] + [bo_id])
            U["_item_ids"][bo_id] = k
        lbl = f"Object {folder + chr(92) if folder else ''}{name}"
        merge_value(m, O, "type", itype, src, O["id"], lbl)
        for kk, vv in (("description", it.get("description")), ("select", it.get("select")),
                       ("where", it.get("where")), ("datatype", it.get("dataType")),
                       ("state", it.get("state"))):
            merge_value(m, O, kk, vv, src, O["id"], lbl)
        if it.get("parent"):
            parents.append((O, str(it["parent"])))
        proj = it.get("projection")
        if proj and not it.get("projection_assumed"):
            merge_value(m, O, "projection", proj, src, O["id"], lbl)
        elif proj and not O.get("projection"):
            O["projection"], O["projection_assumed"] = proj, True
        fmt = it.get("format")
        if isinstance(fmt, dict):
            fmt = fmt.get("numberFormat") or fmt.get("format") or json.dumps(fmt, sort_keys=True)
        merge_value(m, O, "format", fmt, src, O["id"], lbl)
        if it.get("hidden") is not None and O["hidden"] in (None, False):
            O["hidden"] = bool(it.get("hidden"))
        lov = it.get("lov")
        if lov:
            lname = lov.get("name") if isinstance(lov, dict) else str(lov)
            L = U["_lov"].setdefault(nkey(lname), {"id": f"lov:{ukey}/{slug(lname)}", "universe": U["id"],
                                                   "name": lname, "objects": [], "properties": {}, "sources": []})
            add_source(L, src)
            if isinstance(lov, dict):
                L["properties"].update({k2: v2 for k2, v2 in lov.items() if k2 != "name"})
            L["objects"] = uniq(L["objects"] + [O["id"]])
            O["lov"] = L["id"]
        for extra in ("synonyms", "technicalName", "businessName", "keys", "navigationPath", "aggregateAware"):
            if it.get(extra):
                O.setdefault("extra", {})[extra] = it[extra]

    by_name_local = defaultdict(list)
    for O in U["_items"].values():
        by_name_local[nkey(O["name"])].append(O)

    def resolve_obj(ref):
        ref = str(ref)
        O = local.get(ref)
        if O is None:
            c = by_name_local.get(nkey(ref.replace("/", "\\").split("\\")[-1]), [])
            O = c[0] if len(c) == 1 else None
        return O
    for O, pref in parents:
        P = resolve_obj(pref)
        merge_value(m, O, "parent", P["id"] if P else pref, src, O["id"], f"Object {O['name']}")

    # ---- prompts, hierarchies, security
    for p in bl.get("parameters") or []:
        name = p.get("name") or p.get("id")
        P = U["_prompts"].setdefault(nkey(name), {"id": f"prompt:{ukey}/{slug(name)}", "universe": U["id"],
                                                  "name": name, "bo_ids": [], "text": None, "datatype": None,
                                                  "multi": None, "optional": None, "constrained": None,
                                                  "persistent": None, "defaults": None, "bound_object": None,
                                                  "defined_in": "business_layer", "sources": []})
        add_source(P, src)
        if p.get("id") and not synthetic:
            P["bo_ids"] = uniq(P["bo_ids"] + [str(p["id"])])
        for kk, vv in (("text", p.get("text") or p.get("question") or p.get("name")), ("datatype", p.get("dataType")),
                       ("multi", p.get("multi")), ("optional", p.get("optional")),
                       ("constrained", p.get("constrained")), ("persistent", p.get("persistent")),
                       ("defaults", p.get("default"))):
            if synthetic and vv is False:
                continue                     # documents only say "yes"; a missing flag isn't a "no"
            merge_value(m, P, kk, vv, src, P["id"], f"Prompt {name}")
        if p.get("boundObject"):
            Ob = resolve_obj(p["boundObject"])
            merge_value(m, P, "bound_object", Ob["id"] if Ob else str(p["boundObject"]), src, P["id"],
                        f"Prompt {name}")
    for h in bl.get("hierarchies") or []:
        name = h.get("name") or h.get("id")
        H = U["_hier"].setdefault(nkey(name), {"id": f"hierarchy:{ukey}/{slug(name)}", "universe": U["id"],
                                               "name": name, "_levels": [], "sources": []})
        add_source(H, src)
        if not H["_levels"]:
            H["_levels"] = [(resolve_obj(x) or {}).get("id") or str(x) for x in h.get("levels") or []]
    for s in bl.get("securityProfiles") or []:
        name = s.get("name") or s.get("id")
        S = U["_security"].setdefault(nkey(name), {"name": name, "type": s.get("type"), "table": s.get("table"),
                                                   "where": s.get("where"), "groups": s.get("groups") or [],
                                                   "sources": []})
        add_source(S, src)
        for kk in ("type", "table", "where"):
            merge_value(m, S, kk, s.get(kk), src, f"universe:{ukey}", f"Security profile {name}")
        if isinstance(s.get("groups"), list):
            S["groups"] = uniq([json.dumps(g, sort_keys=True) if isinstance(g, dict) else g for g in S["groups"]]
                               + [json.dumps(g, sort_keys=True) if isinstance(g, dict) else g
                                  for g in s["groups"]])

    for r in b.get("reports") or []:
        add_report(m, r, src, U)


def add_report(m: Model, r: dict, src: str, U: dict | None) -> None:
    key = str(r.get("cuid") or r.get("id") or r.get("name"))
    R = m.reports.get(key)
    if R is None:
        R = m.reports[key] = {"id": f"report:{slug(r.get('cuid') or r.get('id') or r.get('name'), True)}",
                              "bo_id": r.get("id"), "cuid": r.get("cuid"), "name": r.get("name"),
                              "type": r.get("type") or "Webi", "folder": r.get("folder"), "usage": r.get("usage"),
                              "_raw": json.loads(json.dumps(r)), "_universe": U["id"] if U else None,
                              "sources": []}
    else:
        merge_report(m, R, r, src)
    add_source(R, src)


def merge_report(m: Model, R: dict, r: dict, src: str) -> None:
    """The same report from another input: add what the first copy lacks, record what differs."""
    raw = R["_raw"]
    for k in ("folder", "usage", "name", "type"):
        if r.get(k) not in (None, "", {}, []):
            if R.get(k) in (None, "", {}, []):
                R[k] = r[k]
            elif k != "usage" and str(R[k]).strip().lower() != str(r[k]).strip().lower():
                merge_value(m, R, k, r[k], src, R["id"], f"Report {R['name']}")
    def merge_list(key, ident, label, compare):
        have = raw.setdefault(key, [])
        index = {str(x.get(ident) or x.get("name")): x for x in have if isinstance(x, dict)}
        for x in r.get(key) or []:
            if not isinstance(x, dict):
                continue
            k = str(x.get(ident) or x.get("name"))
            cur = index.get(k)
            if cur is None:
                have.append(json.loads(json.dumps(x)))
                index[k] = have[-1]
                continue
            for f in compare:
                a, b = cur.get(f), x.get(f)
                if b in (None, "", [], {}):
                    continue
                if a in (None, "", [], {}):
                    cur[f] = b
                elif json.dumps(a, sort_keys=True) != json.dumps(b, sort_keys=True):
                    alt = R.setdefault("alternatives", {}).setdefault(f"{key}/{k}/{f}", [])
                    if not any(y["value"] == b for y in alt):
                        alt.append({"value": b, "source": src})
                        m.find("warning", "source_disagreement", f"Report {R['name']}: {label} {k} '{f}' differs "
                               "between sources. The first is kept; the other is under alternatives.", [R["id"]])
    merge_list("dataProviders", "id", "data provider", ("name", "dataSourceId", "querySpecification", "queryPlan",
                                                         "customSql", "promptValues"))
    merge_list("variables", "id", "variable", ("name", "qualification", "formula"))
    tabs = raw.setdefault("reports", [])
    tindex = {str(t.get("id") or t.get("name")): t for t in tabs if isinstance(t, dict)}
    for t in r.get("reports") or []:
        k = str(t.get("id") or t.get("name"))
        if k not in tindex:
            tabs.append(json.loads(json.dumps(t)))
            continue
        bl = tindex[k].setdefault("blocks", [])
        bids = {str(b.get("id")) for b in bl}
        bl += [json.loads(json.dumps(b)) for b in t.get("blocks") or [] if str(b.get("id")) not in bids]
    for k in ("constructs_intended",):
        if r.get(k):
            raw[k] = uniq((raw.get(k) or []) + list(r[k]))


# =============================================================================================== resolve + dedupe
def build(m: Model, inp: Inputs, root: pathlib.Path, warnings: list) -> dict:
    out = OrderedDict()
    out["schema"] = SCHEMA
    out["tool"] = {"name": TOOL, "version": VERSION, "generated_at": now(),
                   "folder": str(root), "python": sys.version.split()[0]}
    tables, columns, joins, contexts, objects, prompts, lovs, hiers = [], [], [], [], [], [], [], []
    rules: "OrderedDict[str, dict]" = OrderedDict()
    edges: list[dict] = []
    edge_seen = set()

    def edge(a, rel, b, **extra):
        if not a or not b:
            return
        k = (a, rel, b)
        if k in edge_seen:
            return
        edge_seen.add(k)
        edges.append({"from": a, "rel": rel, "to": b, **extra})

    family = {"object_restriction": "where", "predefined_filter": "where"}   # both are a WHERE added to SQL

    def rule(rtype, name, logic, applies_to, universe=None, src=None, **extra):
        k = f"{family.get(rtype, rtype)}|{norm_sql(logic) if rtype not in ('context', 'aggregate_awareness') else logic}"
        R = rules.get(k)
        if R is not None and R["type"] != rtype:
            R["also_used_as"] = uniq((R.get("also_used_as") or []) + [rtype])
        if R is None:
            R = rules[k] = {"id": f"rule:{rtype}/{slug(name)}", "type": rtype, "name": name, "logic": logic,
                            "applies_to": [], "universes": [], "names": [], **extra, "sources": []}
            ids = {x["id"] for x in rules.values() if x is not R}
            if R["id"] in ids:
                R["id"] += f"_{h8(k)}"
        R["applies_to"] = uniq(R["applies_to"] + list(applies_to or []))
        if universe:
            R["universes"] = uniq(R["universes"] + [universe])
        R["names"] = uniq(R["names"] + [name])
        if src:
            for s in (src if isinstance(src, list) else [src]):
                add_source(R, s)
        return R["id"]

    obj_by_univ_name: dict[tuple[str, str], list[dict]] = defaultdict(list)
    obj_by_univ_boid: dict[tuple[str, str], dict] = {}
    all_objects: list[dict] = []

    for ukey, U in m.universes.items():
        uid = U["id"]
        # ---- tables (+ tables only seen in object SQL, marked inferred)
        for name, T in U["_tables"].items():
            T["target_table"] = U["_mapping"].get(name) or U["_mapping"].get(T.get("alias_of") or "")
            cols = list(T.pop("_cols").values())
            for c in cols:
                c["table"] = T["id"]
                if c["name"] in T["primary_key"]:
                    c["is_key"] = True
            T["columns"] = [c["id"] for c in cols]
            columns += cols
            if T.get("alias_of"):
                base = U["_tables"].get(T["alias_of"])
                edge(T["id"], "ALIAS_OF", base["id"] if base else f"table:{ukey}/{T['alias_of']}")
            if T.get("sql"):
                T["reads_tables"] = [f"table:{ukey}/{t}" for t in uniq(_derived_tables(T["sql"]))]
                for t in T["reads_tables"]:
                    edge(T["id"], "DERIVED_FROM", t)
                rule("derived_table", T["name"], " ".join(T["sql"].split()), [T["id"]], uid, T["sources"])
            if U.get("connection"):
                edge(T["id"], "IN_CONNECTION", U["connection"])
            edge(T["id"], "IN_UNIVERSE", uid)
            T = {k: v for k, v in T.items() if v not in (None, [], {}) or k in ("columns",)}
            tables.append(T)
        # ---- joins
        ctx_of_join = defaultdict(list)
        for X in U["_contexts"].values():
            for k in X["_join_keys"]:
                ctx_of_join[k].append(X["id"])
        for k, J in U["_joins"].items():
            pj = parse_join(J["expression"])
            card = CARD.get(str(J.get("cardinality") or "").upper().replace(" ", "").replace("..", "-"))
            J.update({"kind": pj["kind"], "operator": pj["operator"],
                      "left_table": f"table:{ukey}/{pj['left_table']}" if pj["left_table"] else None,
                      "right_table": f"table:{ukey}/{pj['right_table']}" if pj["right_table"] else None,
                      "column_pairs": [{"left": f"column:{ukey}/{p['left']['table']}.{p['left']['column']}",
                                        "right": f"column:{ukey}/{p['right']['table']}.{p['right']['column']}"}
                                       for p in pj["pairs"]],
                      "extra_predicates": pj["extra_predicates"] or None,
                      "cardinality_label": card, "contexts": ctx_of_join.get(k, [])})
            if not J.get("cardinality"):
                m.find("warning", "join_without_cardinality", f"Join {J['expression']} has no cardinality.",
                       [J["id"]])
            for side in ("left_table", "right_table"):
                tn = (J.get(side) or "").split("/", 1)[-1]
                if J.get(side) and tn not in U["_tables"] and U["_tables"]:
                    m.find("warning", "join_on_unknown_table", f"Join {J['expression']} uses table {tn}, which "
                           "isn't in the data foundation.", [J["id"]])
            J["rules"] = []
            if pj["kind"] in ("theta", "complex", "self_restriction"):
                J["rules"].append(rule("join_condition", f"{pj['left_table']} {pj['operator'] or ''} "
                                       f"{pj['right_table'] or ''}".strip(), J["expression"], [J["id"]], uid,
                                       J["sources"], note="Not a key equality: range/theta or complex join."))
            if J.get("outer"):
                J["rules"].append(rule("outer_join", J["expression"], J["expression"], [J["id"]], uid, J["sources"],
                                       note="Outer join: rows without a match are kept"
                                            + (f" on the {J['outer_side']} side." if J.get("outer_side") else ".")))
            if J.get("shortcut"):
                J["rules"].append(rule("shortcut_join", J["expression"], J["expression"], [J["id"]], uid,
                                       J["sources"], note="Shortcut join: an optional short path the SQL "
                                                          "generator may take instead of the full join path."))
            edge(J["left_table"], "JOINS", J["right_table"], via=J["id"])
            J = {kk: vv for kk, vv in J.items() if vv not in (None, [], {})}
            joins.append(J)
        for X in U["_contexts"].values():
            X["joins"] = [U["_joins"][k]["id"] for k in X.pop("_join_keys") if k in U["_joins"]]
            unresolved = X.pop("_unresolved", None)
            if unresolved:
                m.find("warning", "context_unknown_join", f"Context {X['name']} lists joins that aren't in the "
                       f"data foundation: {', '.join(unresolved)}.", [X["id"]])
            X["rule"] = rule("context", X["name"], " AND ".join(sorted(
                U["_joins"][k2]["expression"] for k2 in U["_joins"] if U["_joins"][k2]["id"] in X["joins"])),
                [X["id"]], uid, X["sources"], note="Query path: the SQL generator only combines the joins of one "
                                                   "context in one statement (loops are resolved this way).")
            contexts.append(X)
        # ---- objects
        for O in U["_items"].values():
            obj_by_univ_name[(uid, nkey(O["name"]))].append(O)
            for b in O["bo_ids"]:
                obj_by_univ_boid[(uid, b)] = O
            all_objects.append(O)
        for L in U["_lov"].values():
            lovs.append(L)
        for P in U["_prompts"].values():
            prompts.append(P)

    # second pass on objects (needs every object for @Select)
    prompt_index: dict[tuple[str, str], dict] = {(P["universe"], nkey(P["text"] or P["name"])): P for P in prompts}
    for O in all_objects:
        uid = O["universe"]
        U = next(x for x in m.universes.values() if x["id"] == uid)
        ukey = U["key"]
        sel, wh = O.get("select") or "", O.get("where") or ""
        refs = col_refs(sel + " " + wh)
        O["columns"] = uniq(f"column:{ukey}/{t}.{c}" for t, c in refs)
        O["tables"] = uniq(f"table:{ukey}/{t}" for t, _ in refs)
        for t, _ in refs:
            if U["_tables"] and t not in U["_tables"]:
                m.find("warning", "object_uses_unknown_table", f"Object '{O['name']}' reads {t}, which isn't in "
                       "the data foundation.", [O["id"]])
        if not U["_tables"] and refs:
            O["tables_inferred_from_sql"] = True
        O["aggregation"] = aggregation(sel, O.get("projection")) if O["type"].lower() == "measure" else None
        O["references"] = []
        for mm in list(_SELECT_REF.finditer(sel + " " + wh)) + list(_WHERE_REF.finditer(sel + " " + wh)):
            target = mm.group(1).replace("/", "\\")
            tname = target.split("\\")[-1]
            tfold = target.split("\\")[0] if "\\" in target else ""
            cands = [x for x in obj_by_univ_name.get((uid, nkey(tname)), [])
                     if not tfold or nkey(x.get("folder")) == nkey(tfold) or nkey(tfold) in nkey(x.get("folder"))]
            if cands:
                O["references"].append(cands[0]["id"])
                edge(O["id"], "REFERENCES", cands[0]["id"])
            else:
                m.find("warning", "unresolved_reference", f"Object '{O['name']}' refers to {mm.group(0)}, which "
                       "isn't in the business layer.", [O["id"]])
        O["references"] = uniq(O["references"])
        O["variables"] = uniq(_VARIABLE.findall(sel + " " + wh)) or None
        O["rules"] = []
        aa = aggregate_aware(sel)
        if aa:
            O["rules"].append(rule("aggregate_awareness", O["name"], " | ".join(aa), [O["id"]], uid, O["sources"],
                                   alternatives_in_order=aa,
                                   note="@Aggregate_Aware: the first expression whose tables are compatible with "
                                        "the query is used (most aggregated first)."))
        if wh and O["type"].lower() != "filter":
            O["rules"].append(rule("object_restriction", O["name"], wh, [O["id"]], uid, O["sources"],
                                   note="WHERE clause added to every query that uses this object."))
        if O["type"].lower() == "filter":
            O["rules"].append(rule("predefined_filter", O["name"], wh or sel, [O["id"]], uid, O["sources"],
                                   description=O.get("description")))
        for p in prompts_in(sel + " " + wh):
            key = (uid, nkey(p["text"]))
            P = prompt_index.get(key)
            if P is None:
                pname = p["text"] or "prompt"
                P = {"id": f"prompt:{ukey}/{slug(pname)}", "universe": uid, "name": pname, "bo_ids": [],
                     "text": p["text"], "datatype": p["datatype"], "multi": p["multi"], "optional": p["optional"],
                     "constrained": p["constrained"], "persistent": p["persistent"], "defaults": p.get("defaults"),
                     "lov_reference": p["lov"], "defined_in": "object_sql", "sources": list(O["sources"])}
                prompts.append(P)
                prompt_index[key] = P
            else:
                for kk in ("datatype", "multi", "optional", "constrained", "persistent"):
                    if P.get(kk) is None and p.get(kk) is not None:
                        P[kk] = p[kk]
                if p["lov"] and not P.get("lov_reference"):
                    P["lov_reference"] = p["lov"]
            P.setdefault("used_by", [])
            P["used_by"] = uniq(P["used_by"] + [O["id"]])
            edge(O["id"], "PROMPTS_WITH", P["id"])
        for c in O["columns"]:
            edge(O["id"], "READS_COLUMN", c)
        if not O.get("description"):
            m.find("info", "missing_description", f"Object '{O['name']}' has no description.", [O["id"]])
        if O["type"].lower() != "filter" and not sel:
            m.find("warning", "object_without_sql", f"Object '{O['name']}' has no SELECT in any input (names-only "
                   "source such as REST or Starschema); add the SDK universe.json or universe PDFs.", [O["id"]])
        edge(O["id"], "IN_UNIVERSE", uid)

    for P in prompts:
        if str(P.get("bound_object") or "").startswith("object:"):
            edge(P["id"], "BOUND_TO", P["bound_object"])
        P["rule"] = rule("prompt", P["name"], f"{P.get('text') or P['name']} ({P.get('datatype') or '?'}"
                         f"{', multi' if P.get('multi') else ''}{', optional' if P.get('optional') else ''})",
                         [P["id"]] + (P.get("used_by") or []), P["universe"], P.get("sources"),
                         defaults=P.get("defaults"))

    for U in m.universes.values():
        for H in U["_hier"].values():
            lv = H.pop("_levels")
            H["levels"] = lv
            for a, b in zip(lv, lv[1:]):
                edge(a, "DRILLS_TO", b, hierarchy=H["id"])
            hiers.append(H)
        for S in U["_security"].values():
            tname = _strip_ident(S.get("table") or "")
            rule("row_security", S["name"], S.get("where") or "", [f"table:{U['key']}/{tname}"] if tname else [],
                 U["id"], S["sources"], groups=S.get("groups") or None, profile_type=S.get("type"))

    # ---- concepts: one per meaning
    concepts: "OrderedDict[str, dict]" = OrderedDict()
    for O in all_objects:
        t = O["type"].lower()
        kind = "filter" if t == "filter" else ("measure" if t == "measure" else
                                               "attribute" if t in ("attribute", "detail") else "dimension")
        definition = norm_sql(O.get("where") if kind == "filter" else O.get("select"))
        if not definition:
            definition = f"(no sql) {nkey(O['name'])}"          # names only: the name is all we know
        key = f"{kind}|{definition}|{norm_sql(O.get('where')) if kind != 'filter' else ''}|" \
              f"{(O.get('projection') or '').lower() if kind == 'measure' and not O.get('projection_assumed') else ''}"
        C = concepts.get(key)
        if C is None:
            C = concepts[key] = {"id": None, "name": O["name"], "kind": kind,
                                 "definition": {"select": O.get("select"), "where": O.get("where"),
                                                "aggregation": O.get("aggregation"),
                                                "projection": O.get("projection")},
                                 "description": O.get("description"), "datatype": O.get("datatype"),
                                 "synonyms": [], "objects": [], "universes": [], "tables": [], "columns": [],
                                 "rules": [], "folders": []}
        C["objects"].append(O["id"])
        C["universes"] = uniq(C["universes"] + [O["universe"]])
        C["tables"] = uniq(C["tables"] + O["tables"])
        C["columns"] = uniq(C["columns"] + O["columns"])
        C["rules"] = uniq(C["rules"] + O["rules"])
        C["folders"] = uniq(C["folders"] + [O.get("folder")])
        if nkey(O["name"]) != nkey(C["name"]):
            C["synonyms"] = uniq(C["synonyms"] + [O["name"]])
        if not C.get("description") and O.get("description"):
            C["description"] = O["description"]
        elif O.get("description") and C["description"] and O["description"].strip() != C["description"].strip():
            C.setdefault("other_descriptions", [])
            if O["description"] not in C["other_descriptions"]:
                C["other_descriptions"].append(O["description"])
        O["_concept_key"] = key
    used_ids = set()
    by_name = defaultdict(list)
    for key, C in concepts.items():
        base = f"concept:{C['kind']}/{slug(C['name'])}"
        cid = base
        n = 2
        while cid in used_ids:
            cid = f"{base}_{n}"
            n += 1
        used_ids.add(cid)
        C["id"] = cid
        by_name[nkey(C["name"])].append(C)
        for s in C["synonyms"]:
            by_name[nkey(s)].append(C)
        if len(C["objects"]) > 1:
            same_u = len(C["universes"]) == 1
            m.find("info", "shared_definition" if not same_u else "duplicate_definition",
                   f"{len(C['objects'])} business objects share one definition ({C['name']}"
                   f"{', synonyms: ' + ', '.join(C['synonyms']) if C['synonyms'] else ''})"
                   + (" in one universe: a likely duplicate." if same_u else " across universes: kept as one "
                      "concept."), C["objects"])
    for nm, cs in by_name.items():
        cs = list({c["id"]: c for c in cs}.values())
        named_only = [c for c in cs if not (c["definition"].get("select") or c["definition"].get("where"))]
        cs = [c for c in cs if c not in named_only]
        for c in named_only:                 # names only (no SQL): can't tell, so say so instead of a conflict
            others = [x["id"] for x in cs + named_only if x is not c]
            if others:
                c["possibly_same_as"] = uniq((c.get("possibly_same_as") or []) + others)
                m.find("info", "name_only_match", f"'{c['name']}' has no SQL in the inputs; it may mean the same as "
                       f"{', '.join(others)}. Add its SQL to decide.", [c["id"]] + others)
        if len(cs) > 1:
            for c in cs:
                c["conflicts_with"] = uniq((c.get("conflicts_with") or []) + [x["id"] for x in cs if x is not c])
            m.find("warning", "conflict", f"'{cs[0]['name']}' has {len(cs)} different definitions: "
                   + "; ".join(f"{c['id']} = {(c['definition'].get('select') or c['definition'].get('where') or '?')[:80]}"
                               for c in cs) + ". They are kept apart; pick the right one per use.",
                   [c["id"] for c in cs])
    for O in all_objects:
        O["concept"] = concepts[O.pop("_concept_key")]["id"]
        edge(O["id"], "MEANS", O["concept"])

    # ---- reports
    calcs: "OrderedDict[str, dict]" = OrderedDict()
    reports_out = []
    used_objects = set()
    concept_by_name = {}
    for C in concepts.values():
        for n in [C["name"]] + C["synonyms"]:
            concept_by_name.setdefault(nkey(n), C["id"])
    univ_lookup = {}
    for U in m.universes.values():
        for k in [U["key"], nkey(U["name"]), U.get("cuid")] + U["bo_ids"]:
            if k:
                univ_lookup[str(k)] = U
                univ_lookup[nkey(k)] = U
    for R in m.reports.values():
        r = R.pop("_raw")
        default_u = R.pop("_universe")
        dps = []
        for dp in r.get("dataProviders") or []:
            ds = str(dp.get("dataSourceId") or "")
            U = univ_lookup.get(ds) or univ_lookup.get(nkey(ds)) or (
                next((x for x in m.universes.values() if x["id"] == default_u), None) if default_u else None)
            uid = U["id"] if U else None
            qs = dp.get("querySpecification") or {}
            objs = []
            for oid in qs.get("resultObjects") or []:
                O = obj_by_univ_boid.get((uid, str(oid))) if uid else None
                if O is None and uid:
                    O = next(iter(obj_by_univ_name.get((uid, nkey(oid)), [])), None)
                if O:
                    objs.append(O["id"])
                    used_objects.add(O["id"])
                else:
                    objs.append(f"unknown:{oid}")
                    m.find("error", "unknown_object", f"{R['name']} / {dp.get('name') or dp.get('id')} uses object "
                           f"{oid}, which isn't in universe {ds or '?'}.", [R["id"]])
            conds, filt_rules, prm = [], [], []
            for c in ((qs.get("filters") or {}).get("conditions")) or []:
                if "predefinedFilter" in c:
                    O = obj_by_univ_boid.get((uid, str(c["predefinedFilter"]))) if uid else None
                    if O:
                        used_objects.add(O["id"])
                        filt_rules += O["rules"]
                    else:
                        conds.append({"predefined_filter": c["predefinedFilter"], "resolved": False})
                    continue
                O = obj_by_univ_boid.get((uid, str(c.get("object")))) if uid else None
                cond = {"object": O["id"] if O else c.get("object"), "operator": c.get("operator"),
                        "values": c.get("values"), "prompt": None}
                if c.get("prompt"):
                    P = next((p for p in prompts if p["universe"] == uid and str(c["prompt"]) in p.get("bo_ids", [])),
                             None)
                    cond["prompt"] = P["id"] if P else c["prompt"]
                    prm.append(cond["prompt"])
                if O:
                    used_objects.add(O["id"])
                pn = next((p["name"] for p in prompts if p["id"] == cond["prompt"]), c.get("prompt"))
                logic = f"[{O['name'] if O else c.get('object')}] {c.get('operator')} " + (
                    f"@Prompt('{pn}')" if c.get("prompt") else json.dumps(c.get("values")))
                filt_rules.append(rule("report_filter", f"{O['name'] if O else c.get('object')} "
                                       f"{c.get('operator')}", logic, [R["id"]], uid, R["sources"]))
                conds.append(cond)
            stmts = []
            for i, sql in enumerate((dp.get("queryPlan") or {}).get("statements") or []):
                st_tables = uniq(_derived_tables(sql))
                aliases = set(st_tables) | {a.upper() for a in re.findall(
                    r"\b(?:FROM|JOIN|,)\s*(?:[\w$#\"]+\.)*[\w$#\"]+\s+(?:AS\s+)?([A-Za-z_][\w$#]*)", sql or "", re.I)}
                refs = [(t, c) for t, c in col_refs(sql) if t in aliases and c not in set(st_tables)]
                stmts.append({"index": i + 1, "sql": sql, "tables": st_tables,
                              "columns": uniq(f"{t}.{c}" for t, c in refs)})
                for t in st_tables:
                    if uid:
                        edge(dpid_of(R, dp), "SQL_READS", f"table:{U['key']}/{t}")
            if not stmts:
                m.find("warning", "missing_sql", f"{R['name']} / {dp.get('name') or dp.get('id')}: no generated SQL "
                       "captured.", [R["id"]])
            dpid = dpid_of(R, dp)
            dps.append({k: v for k, v in {
                "id": dpid, "name": dp.get("name"), "universe": uid, "source_type": dp.get("dataSourceType"),
                "objects": objs, "conditions": conds or None, "rules": uniq(filt_rules) or None,
                "prompts": uniq(prm) or None, "prompt_values": dp.get("promptValues") or None,
                "custom_sql": dp.get("customSql") or None, "sql_statements": stmts}.items() if v is not None})
            edge(R["id"], "HAS_QUERY", dpid)
            if uid:
                edge(dpid, "QUERIES", uid)
            for o in objs:
                edge(dpid, "USES", o)
            for ru in filt_rules:
                edge(dpid, "FILTERED_BY", ru)
        var_ids = []
        for v in r.get("variables") or []:
            f = v.get("formula") or ""
            q = v.get("qualification") or "Measure"
            k = f"{q.lower()}|{norm_formula(f)}"
            Cc = calcs.get(k)
            if Cc is None:
                Cc = calcs[k] = {"id": None, "name": v.get("name"), "qualification": q, "formula": f,
                                 "functions": webi_functions(f), "references": webi_refs(f),
                                 "conditional_or_contextual": bool(WEBI_CONDITIONAL.search(f)),
                                 "synonyms": [], "used_in": [], "sources": []}
            if nkey(v.get("name")) != nkey(Cc["name"]):
                Cc["synonyms"] = uniq(Cc["synonyms"] + [v.get("name")])
            Cc["used_in"] = uniq(Cc["used_in"] + [R["id"]])
            for s in R["sources"]:
                add_source(Cc, s)
            var_ids.append(k)
        blocks = []
        for tab in r.get("reports") or []:
            for blk in tab.get("blocks") or []:
                blocks.append({"report_tab": tab.get("name"), "id": blk.get("id"), "type": blk.get("type"),
                               "axes": blk.get("axes"), "measures": blk.get("measures"),
                               **{k: blk[k] for k in ("filters", "sorts", "breaks", "ranking") if blk.get(k)}})
        R.update({"data_providers": dps, "_var_keys": var_ids, "blocks": blocks or None,
                  "constructs": r.get("constructs_intended") or None})
        reports_out.append(R)
    # calculation ids, conflicts, references
    cused = set()
    cby_name = defaultdict(list)
    for k, Cc in calcs.items():
        base = f"calc:{slug(Cc['name'])}"
        cid, n = base, 2
        while cid in cused:
            cid, n = f"{base}_{n}", n + 1
        cused.add(cid)
        Cc["id"] = cid
        cby_name[nkey(Cc["name"])].append(Cc)
    for nm, cs in cby_name.items():
        if len(cs) > 1:
            for c in cs:
                c["conflicts_with"] = [x["id"] for x in cs if x is not c]
            m.find("warning", "conflict", f"Report variable '{cs[0]['name']}' has {len(cs)} different formulas: "
                   + "; ".join(f"{c['id']} = {c['formula'][:80]}" for c in cs) + ".", [c["id"] for c in cs])
    calc_by_name = defaultdict(list)
    for c in calcs.values():
        for n in [c["name"]] + c["synonyms"]:
            calc_by_name[nkey(n)].append(c)
    concepts_by_name = defaultdict(list)
    for C in concepts.values():
        for n in [C["name"]] + C["synonyms"]:
            concepts_by_name[nkey(n)].append(C["id"])
    obj_concept = {O["id"]: O["concept"] for O in all_objects}
    report_concepts = {R["id"]: {obj_concept.get(o) for dp in R["data_providers"] for o in dp["objects"]}
                       for R in reports_out}
    for Cc in calcs.values():
        refs_out = []
        in_reports = set().union(*[report_concepts.get(r_, set()) for r_ in Cc["used_in"]]) if Cc["used_in"] else set()
        for ref in Cc["references"]:
            cands = [c["id"] for c in calc_by_name.get(nkey(ref), []) if set(c["used_in"]) & set(Cc["used_in"])]
            if not cands:
                cands = [x for x in concepts_by_name.get(nkey(ref), []) if x in in_reports] or \
                        concepts_by_name.get(nkey(ref), [])
            row = {"name": ref, "ref": cands[0] if cands else f"unresolved:{ref}"}
            if len(cands) > 1:
                row["ambiguous"] = cands
            refs_out.append(row)
        Cc["references"] = refs_out
        for x in Cc["references"]:
            if not x["ref"].startswith("unresolved:"):
                edge(Cc["id"], "REFERENCES", x["ref"])
        if Cc["conditional_or_contextual"]:
            Cc["rule"] = rule("report_calculation", Cc["name"], Cc["formula"], Cc["used_in"], None, Cc["sources"],
                              note="Web Intelligence formula with conditional or context logic.")
    for R in reports_out:
        R["variables"] = uniq(calcs[k]["id"] for k in R.pop("_var_keys")) or None
        for v in R["variables"] or []:
            edge(R["id"], "DEFINES", v)

    if reports_out:
        for O in all_objects:
            if O["id"] not in used_objects:
                O["used_by_reports"] = False
        n_unused = sum(1 for O in all_objects if O.get("used_by_reports") is False)
        if n_unused:
            m.find("info", "unused_objects", f"{n_unused} business objects aren't used by any report in the "
                   "inputs (only the reports provided were checked).",
                   [O["id"] for O in all_objects if O.get("used_by_reports") is False][:200])

    # ---- graph checks: tables with no join, loops not covered by contexts
    for U in m.universes.values():
        jt = defaultdict(set)
        for J in joins:
            if J["universe"] == U["id"] and J.get("left_table") and J.get("right_table"):
                jt[J["left_table"]].add(J["right_table"])
                jt[J["right_table"]].add(J["left_table"])
        for T in tables:
            if T["universe"] == U["id"] and T["id"] not in jt and len(U["_tables"]) > 1 and U["_joins"]:
                m.find("warning", "isolated_table", f"Table {T['name']} has no join.", [T["id"]])
        n_e = sum(1 for J in joins if J["universe"] == U["id"] and J.get("left_table") and J.get("right_table")
                  and J.get("kind") == "equi" and not J.get("shortcut"))
        n_v = len(jt)
        comps = _components(jt)
        cycles = n_e - n_v + comps
        if cycles > 0:
            m.find("info" if U["_contexts"] else "warning", "loops",
                   f"Universe {U['name']}: the join graph has {cycles} independent loop(s); "
                   + ("contexts are defined to resolve them." if U["_contexts"] else
                      "no contexts are defined, so queries may return wrong results."), [U["id"]])
        # fan / chasm trap candidates: a table on the one side of two or more one-to-many joins
        many_side = defaultdict(list)
        for J in joins:
            if J["universe"] != U["id"] or J.get("kind") != "equi":
                continue
            lab = J.get("cardinality_label")
            if lab == "many_to_one":
                many_side[J["right_table"]].append(J["left_table"])
            elif lab == "one_to_many":
                many_side[J["left_table"]].append(J["right_table"])
        for one, manys in many_side.items():
            if len(set(manys)) >= 2:
                m.find("info", "chasm_trap_candidate", f"{one.split('/')[-1]} is on the one side of joins to "
                       f"{', '.join(sorted(x.split('/')[-1] for x in set(manys)))}: measures from these tables in "
                       "one query need separate SQL (contexts or multiple statements).", [one] + sorted(set(manys)))

    # ---- assemble
    ulist = []
    for U in m.universes.values():
        ulist.append({k: v for k, v in U.items() if not k.startswith("_") and v not in (None, [], {})} | {
            "counts": {"tables": len(U["_tables"]), "joins": len(U["_joins"]), "contexts": len(U["_contexts"]),
                       "objects": len(U["_items"]), "prompts": sum(1 for p in prompts if p["universe"] == U["id"]),
                       "hierarchies": len(U["_hier"]), "row_security": len(U["_security"])},
            "layers": {"data_foundation": bool(U["_joins"] or any(not t.get("inferred")
                                                                  for t in U["_tables"].values())),
                       "tables_inferred_from_object_sql": sum(1 for t in U["_tables"].values() if t.get("inferred")),
                       "business_layer": bool(U["_items"]),
                       "object_sql": any(o.get("select") or o.get("where") for o in U["_items"].values())}})
        if U.get("connection"):
            edge(U["id"], "USES_CONNECTION", U["connection"])

    for O in all_objects:
        for kk in list(O):
            if O[kk] in (None, [], {}) and kk not in ("rules",):
                del O[kk]
        objects.append(O)

    repo = repository_section(inp, m, edge)
    crystal = crystal_section(inp, edge)
    out["inputs"] = {"files": inp.files, "native_sap_files": inp.native, "warnings": warnings or None}
    out["summary"] = OrderedDict([
        ("universes", len(ulist)), ("connections", len(m.connections)), ("tables", len(tables)),
        ("columns", len(columns)), ("joins", len(joins)), ("contexts", len(contexts)),
        ("business_objects", len(objects)), ("concepts", len(concepts)), ("prompts", len(prompts)),
        ("lists_of_values", len(lovs)), ("hierarchies", len(hiers)), ("rules", len(rules)),
        ("reports", len(reports_out)), ("calculations", len(calcs)), ("lineage_edges", len(edges)),
        ("repository_objects", sum(len(v) for v in (repo or {}).values() if isinstance(v, list))),
        ("crystal_reports", len(crystal or [])), ("native_sap_files", len(inp.native)),
        ("findings", None)])
    out["completeness"] = completeness(m, inp, ulist, reports_out, repo)
    out["universes"] = ulist
    out["connections"] = list(m.connections.values())
    out["tables"] = tables
    out["columns"] = columns
    out["joins"] = joins
    out["contexts"] = contexts
    out["concepts"] = list(concepts.values())
    out["business_objects"] = objects
    out["prompts"] = [{k: v for k, v in p.items() if v not in (None, [], {})} for p in prompts]
    out["lists_of_values"] = lovs
    out["hierarchies"] = hiers
    out["rules"] = list(rules.values())
    out["reports"] = [{k: v for k, v in R.items() if v not in (None, [], {})} for R in reports_out]
    out["calculations"] = list(calcs.values())
    out["crystal_reports"] = crystal
    out["repository"] = repo
    out["lineage"] = edges
    sev = {"error": 0, "warning": 1, "info": 2}
    m.findings.sort(key=lambda f: (sev.get(f["severity"], 3), f["code"]))
    out["findings"] = m.findings
    out["summary"]["findings"] = {s: sum(1 for f in m.findings if f["severity"] == s) for s in sev}
    out["glossary_index"] = sorted(
        [{"term": n, "ref": C["id"], "kind": C["kind"]} for C in concepts.values() for n in [C["name"]] + C["synonyms"]]
        + [{"term": n, "ref": c["id"], "kind": "calculation"} for c in calcs.values() for n in [c["name"]] + c["synonyms"]],
        key=lambda x: (x["term"].lower(), x["ref"]))
    return out


def dpid_of(R, dp) -> str:
    return f"{R['id']}/dp/{slug(dp.get('id') or dp.get('name'), True)}"


def _derived_tables(sql) -> list[str]:
    s = _strings_blanked(sql or "")
    s = re.sub(r"\b(EXTRACT|TRIM|SUBSTRING|POSITION|OVERLAY)\s*\(([^()]*?)\bFROM\b", r"\1(\2 _FROM_ ", s, flags=re.I)
    out = []
    for m in re.finditer(r"\b(?:FROM|JOIN)\s+([^;]+?)(?=\bWHERE\b|\bGROUP\b|\bORDER\b|\bHAVING\b|\bUNION\b|\)|$)",
                         s, re.I | re.S):
        for part in re.split(r",|\bJOIN\b", m.group(1), flags=re.I):
            part = re.sub(r"\b(INNER|LEFT|RIGHT|FULL|OUTER|CROSS)\b", " ", part, flags=re.I).strip()
            part = re.split(r"\bON\b", part, flags=re.I)[0].strip()
            tok = part.split()
            if tok and not tok[0].startswith("("):
                out.append(_strip_ident(tok[0].split(".")[-1]))
    return uniq(out)


def _components(adj) -> int:
    seen, n = set(), 0
    for v in adj:
        if v in seen:
            continue
        n += 1
        stack = [v]
        while stack:
            x = stack.pop()
            if x in seen:
                continue
            seen.add(x)
            stack += list(adj[x] - seen)
    return n


def repository_section(inp: Inputs, m: Model, edge) -> dict | None:
    if not inp.repo_tables and not inp.usage and not inp.security:
        return None
    rep = OrderedDict()
    for name, rows in inp.repo_tables.items():
        if name in ("edges",):
            continue
        seen, out = set(), []
        for r in rows:
            r = {k: v for k, v in r.items() if v not in ("", None)}
            key = r.get("id") or r.get("si_id") or r.get("cuid") or json.dumps(r, sort_keys=True)
            if (name, key) in seen:
                continue
            seen.add((name, key))
            out.append(r)
        rep[name] = out
    if inp.repo_tables.get("edges"):
        for e in inp.repo_tables["edges"]:
            edge(f"bo:{e.get('src_type')}:{e.get('src_id')}", e.get("rel") or "RELATED",
                 f"bo:{e.get('dst_type')}:{e.get('dst_id')}", source="repository scan")
    if inp.security and "security" not in rep:
        rep["security"] = inp.security
    if inp.usage and "usage" not in rep:
        rep["usage"] = inp.usage
    return rep


def crystal_section(inp: Inputs, edge) -> list | None:
    seen, out = set(), []
    for r in inp.crystal:
        key = str(r.get("cuid") or r.get("id") or r.get("name"))
        if key in seen:
            continue
        seen.add(key)
        rid = f"crystal:{slug(key, True)}"
        rec = {"id": rid, "bo_id": r.get("id"), "cuid": r.get("cuid"), "name": r.get("name"), "path": r.get("path"),
               "tables": r.get("tables") or [], "links": r.get("links") or [], "formulas": r.get("formulas") or [],
               "parameters": r.get("parameters") or [], "commands": r.get("commands") or [],
               "record_selection": r.get("selection") or r.get("recordSelection") or None,
               "groups": r.get("groups") or [], "subreports": r.get("subreports") or [],
               "source": r.get("_origin")}
        for t in rec["tables"]:
            if isinstance(t, dict) and t.get("name"):
                edge(rid, "READS_TABLE", f"physical:{(t.get('qualifier') + '.') if t.get('qualifier') else ''}"
                                         f"{t['name']}")
        out.append({k: v for k, v in rec.items() if v not in (None, [], {})})
    return out or None


def completeness(m: Model, inp: Inputs, ulist, reports, repo) -> list[dict]:
    rows = []

    def add(area, layer, status, count, source, how=""):
        rows.append({"area": area, "layer": layer, "status": status, "count": count, "source": source,
                     "how_to_complete": how or None})
    for U in ulist:
        a = f"Universe {U['name']}"
        L = U["layers"]
        src = "; ".join(uniq(e.get("method") or "" for e in U.get("extraction", [])))
        add(a, "Data Foundation (tables, columns, joins, contexts)", "captured" if L["data_foundation"] else "missing",
            U["counts"]["tables"] - L["tables_inferred_from_object_sql"], src,
            "" if L["data_foundation"] else "Add the Data Foundation: run the Semantic Layer SDK extractor "
            "(universe.json), or for IDT add the Data Foundation PDF (Save As on the .dfx); for UDT print the "
            "universe with tables and joins.")
        add(a, "Business Layer (folders, dimensions, measures, filters)", "captured" if L["business_layer"]
            else "missing", U["counts"]["objects"], src,
            "" if L["business_layer"] else "Add the Business Layer PDF (IDT .blx Save As) or the universe.json.")
        add(a, "Object SQL (SELECT / WHERE of every object)", "captured" if L["object_sql"] else "missing",
            sum(1 for o in m.universes[U["key"]]["_items"].values() if o.get("select") or o.get("where")), src,
            "" if L["object_sql"] else "The source held names only (REST or Starschema). Add the SDK universe.json "
            "or universe PDFs.")
        add(a, "Joins with cardinality", "captured" if U["counts"]["joins"] and not any(
            f["code"] == "join_without_cardinality" and any(r.startswith(f"join:{U['key']}/") for r in f["refs"])
            for f in m.findings) else ("partial" if U["counts"]["joins"] else "missing"), U["counts"]["joins"], src,
            "Set cardinalities in IDT/Designer (Detect cardinalities) and extract again." if U["counts"]["joins"]
            else "")
        add(a, "Connection", "captured" if U.get("connection") else "missing", 1 if U.get("connection") else 0, src,
            "" if U.get("connection") else "The connection comes with the SDK universe.json or the repository "
                                           "scan.")
    add("Reports", "Web Intelligence documents (queries, SQL, variables, blocks)",
        "captured" if reports else "not provided", len(reports), "extract bundle reports/*.json",
        "" if reports else "Run the live extraction (Raylight REST) or the repository scan's deep step to add "
                           "reports.")
    if repo:
        for k in ("folders", "universes", "connections", "documents", "users", "groups", "schedules", "security",
                  "usage"):
            add("Repository (CMS)", k, "captured" if repo.get(k) else "missing", len(repo.get(k) or []),
                "repository scan", "" if repo.get(k) else f"Include {k} in the repository scan.")
    else:
        add("Repository (CMS)", "Folders, documents, users, groups, schedules", "not provided", 0, "",
            "Run the repository scan (Ontology Studio: Complete repository scan) and put its zip in the folder.")
    sec = (repo or {}).get("security") or inp.security
    use = (repo or {}).get("usage") or inp.usage
    add("Security", "Rights on folders, universes, connections, documents", "captured" if sec else
        "not provided", len(sec), "security CSV / repository scan", "" if sec else
        "Run the SL extractor with --security and put security.csv in the folder.")
    add("Usage", "Audit database usage (views, refreshes, users)", "captured" if use or any(
        r.get("usage") for r in reports) else "not provided", len(use), "Audit CSV / repository scan / report usage",
        "" if use or any(r.get("usage") for r in reports) else "Run the Audit query (audit_usage.sql from the repository scan) and save it as CSV.")
    for n in inp.native:
        add("Native SAP files", n["path"], "inventoried only", 1, n["format"],
            "SAP binary: its content isn't readable offline. Open it on the BO server and extract with the SDK "
            "tool, or export the universe documentation to PDF (IDT: Business Layer + Data Foundation; UDT: "
            "File > Print) and drop the PDFs here.")
    for r in inp.repo_completeness:
        add(f"Repository scan: {r.get('area')}", r.get("layer") or "", r.get("status") or "", r.get("count") or "",
            r.get("source") or "", r.get("how_to_complete") or "")
    return rows


# =============================================================================================== CLI
def run(folder: str, out: str | None = None, mapping_csv: str | None = None, quiet: bool = False) -> dict:
    root = pathlib.Path(folder).expanduser().resolve()
    if not root.is_dir():
        raise SystemExit(f"Not a folder: {root}")
    out_path = pathlib.Path(out).expanduser() if out else root / DEFAULT_OUT
    if not out_path.is_absolute():
        out_path = (pathlib.Path.cwd() / out_path).resolve()
    warnings: list[str] = []
    inp = collect(root, out_path)
    if mapping_csv:
        ingest(inp, mapping_csv, pathlib.Path(mapping_csv).read_bytes(), 0)
    read_documents(inp, warnings)
    m = Model()
    mp = {k.upper(): v for k, v in inp.mapping.items()}
    for b in inp.bundles:
        add_bundle(m, b, mp)
    for lr in inp.loose_reports:
        r = lr["report"]
        ds = None
        for dp in r.get("dataProviders") or []:
            ds = ds or dp.get("dataSourceId")
        U = next((u for u in m.universes.values() if ds and (ds in u["bo_ids"] or nkey(ds) == nkey(u["name"]))),
                 None)
        add_report(m, r, lr["origin"], U)
    if not m.universes and not m.reports and not inp.repo_tables and not inp.native:
        warnings.append("No SAP BO metadata found in the folder (expected a bundle zip, a repository scan zip, "
                        "universe PDFs or native SAP files).")
    doc = build(m, inp, root, warnings)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(out_path.suffix + ".tmp")
    tmp.write_text(json.dumps(doc, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    os.replace(tmp, out_path)
    if not quiet:
        s = doc["summary"]
        print(f"{TOOL} {VERSION}: read {len(inp.files)} file(s) in {root}")
        for k, v in s.items():
            if k != "findings":
                print(f"  {k.replace('_', ' '):<20} {v}")
        print(f"  findings             {s['findings']['error']} error, {s['findings']['warning']} warning, "
              f"{s['findings']['info']} info")
        missing = [r for r in doc["completeness"] if r["status"] in ("missing", "inventoried only")]
        if missing:
            print("  NOT complete. Missing layers:")
            for r in missing[:15]:
                print(f"   - {r['area']}: {r['layer']} ({r['status']})")
        for w in warnings:
            print(f"  ! {w}")
        print(f"Wrote {out_path}")
    return doc


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="bo-extract", description="Extract all SAP BusinessObjects metadata found in "
                                 "a folder (bundle zips, repository scans, universe PDFs) into one JSON file.")
    ap.add_argument("folder", nargs="?", default=None, help="folder to read (default: the current folder)")
    ap.add_argument("-o", "--out", help=f"output JSON (default: <folder>/{DEFAULT_OUT})")
    ap.add_argument("-m", "--mapping", help="optional CSV bo_table,target_table")
    ap.add_argument("-q", "--quiet", action="store_true")
    ap.add_argument("--version", action="version", version=f"{TOOL} {VERSION} ({SCHEMA})")
    a = ap.parse_args(argv)
    folder = a.folder
    if folder is None:
        folder = os.getcwd()
        if getattr(sys, "frozen", False):          # double-clicked exe: read the exe's own folder
            exe_dir = os.path.dirname(sys.executable)
            if pathlib.Path(folder).resolve() != pathlib.Path(exe_dir).resolve():
                folder = exe_dir
    try:
        run(folder, a.out, a.mapping, a.quiet)
        code = 0
    except SystemExit as e:
        print(e, file=sys.stderr)
        code = 2
    if getattr(sys, "frozen", False) and len(sys.argv) == 1 and sys.stdin and sys.stdin.isatty():
        try:
            input("Press Enter to close...")
        except EOFError:
            pass
    return code


if __name__ == "__main__":
    sys.exit(main())
