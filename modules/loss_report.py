"""
Export loss report (after Ontology Anything's --loss-report): write the model in each export format, read the
output back, and count what each format kept. No format holds everything; this says what you give up before you
hand a model to another tool.

Facets counted in the studio model and in every read-back:
  concepts, columns, concept / column descriptions, synonyms, relationships, join conditions, metrics,
  metric SQL, rules, code meanings, governance (domains / certification), evidence (proven AI items)

`report(onto)` returns {"facets": [...], "targets": [{"key", "label", "kept": {facet: n}, "notes": [...]}],
"source": {facet: n}}. Each target is measured from its real output, except where a note says otherwise.
"""
from __future__ import annotations

import copy
import csv
import io
import re
import xml.etree.ElementTree as ET

FACETS = [
    ("concepts", "Concepts (tables)"), ("columns", "Columns"), ("concept_desc", "Concept descriptions"),
    ("column_desc", "Column descriptions"), ("synonyms", "Synonyms"), ("relationships", "Relationships"),
    ("join_conditions", "Join conditions"), ("metrics", "Metrics"), ("metric_sql", "Metric SQL"),
    ("rules", "Rules"), ("code_meanings", "Code meanings"), ("governance", "Domains / certification"),
    ("evidence", "Evidence for AI items"),
]
KEYS = [k for k, _ in FACETS]


def _zero() -> dict:
    return {k: 0 for k in KEYS}


def _governed(x: dict) -> bool:
    return bool(x.get("domains") or (x.get("certification") or {}).get("status") not in (None, "", "draft")
                or x.get("status") in ("certified", "deprecated"))


def count(onto: dict) -> dict:
    """The facets of a studio ontology."""
    from .graph_export import edges
    n = _zero()
    classes = onto.get("classes") or {}
    n["concepts"] = len(classes)
    for c in classes.values():
        props = c.get("data_properties") or {}
        n["columns"] += len(props)
        n["concept_desc"] += bool(c.get("description"))
        n["column_desc"] += sum(bool(p.get("description")) for p in props.values())
        n["synonyms"] += len(c.get("synonyms") or []) + sum(len(p.get("synonyms") or []) for p in props.values())
        n["governance"] += _governed(c)
        n["evidence"] += isinstance(c.get("evidence"), dict) + sum(isinstance(p.get("evidence"), dict)
                                                                  for p in props.values())
    es = edges(onto)
    n["relationships"] = len(es)
    n["join_conditions"] = sum(bool(e["join"]) for e in es)
    for m in onto.get("metrics") or []:
        n["metrics"] += 1
        n["metric_sql"] += bool(m.get("sql"))
        n["synonyms"] += len(m.get("synonyms") or [])
        n["governance"] += _governed(m)
        n["evidence"] += isinstance(m.get("evidence"), dict)
    for r in onto.get("rules") or []:
        n["rules"] += 1
        n["synonyms"] += len(r.get("synonyms") or [])
        n["evidence"] += isinstance(r.get("evidence"), dict)
    for v in onto.get("value_meanings") or []:
        n["code_meanings"] += sum(bool(x) for x in (v.get("values") or {}).values())
        n["evidence"] += isinstance(v.get("evidence"), dict)
    return n


# --------------------------------------------------------------------------- #
# Read-backs, one per format
# --------------------------------------------------------------------------- #
def _ossie(onto: dict, include_studio: bool) -> tuple[dict, list[str]]:
    from .ossie import convert
    doc, notes = convert.from_ontology(copy.deepcopy(onto), include_studio=include_studio)
    back = convert.to_ontology(doc)
    return count(back), notes[:5]


def _metric_views(onto: dict) -> tuple[dict, list[str]]:
    from . import metric_views as mv
    n, notes = _zero(), []
    views = mv.build_all(onto)
    tables: set[str] = set()
    joins: set[tuple[str, str]] = set()

    def walk(parent: str, js: list):
        for j in js or []:
            tables.add(str(j.get("source")))
            joins.add((parent, str(j.get("source"))))
            walk(str(j.get("source")), j.get("joins"))

    measure_names: set[str] = set()
    for v in views.values():
        tables.add(str(v.get("source")))
        walk(str(v.get("source")), v.get("joins"))
        for f in v.get("fields") or v.get("dimensions") or []:
            n["columns"] += 1
            n["column_desc"] += bool(f.get("comment"))
            n["synonyms"] += len(f.get("synonyms") or [])
        for m in v.get("measures") or []:
            measure_names.add(str(m.get("name")).lower())
            n["synonyms"] += len(m.get("synonyms") or [])
    by_table = {}
    for cid, c in (onto.get("classes") or {}).items():
        for t in (c.get("source_table"), c.get("source_fqn")):
            if t:
                by_table[str(t).lower()] = cid
    n["concepts"] = len({by_table.get(t.lower(), t) for t in tables if t and t != "None"})
    n["relationships"] = n["join_conditions"] = len(joins)
    for m in onto.get("metrics") or []:
        if re.sub(r"[^a-z0-9]+", "_", str(m["name"]).lower()).strip("_") in measure_names or \
                str(m["name"]).lower() in measure_names:
            n["metrics"] += 1
            n["metric_sql"] += bool(m.get("sql"))
    facts = mv.fact_classes(onto)
    missing = [f for f in facts if f not in views]
    if not views:
        notes.append("No fact tables, so no metric view is built: mark a class as a fact first.")
    if missing:
        notes.append("Facts without a view: " + ", ".join(missing[:8]))
    notes.append("Counted on the views' YAML; columns are the views' dimensions, so dimension tables that no "
                 "fact joins to are not in any view.")
    return n, notes


def _power_bi(onto: dict) -> tuple[dict, list[str]]:
    from . import powerbi as pb
    n, notes = _zero(), []
    classes = onto.get("classes") or {}
    n["concepts"] = len(classes)
    for cid in classes:
        rows = pb.column_rows(onto, cid)
        n["columns"] += len(rows)
        n["column_desc"] += sum(bool(r.get("Description")) for r in rows)
        n["synonyms"] += sum(len([s for s in str(r.get("Q&A synonyms") or "").split(",") if s.strip()])
                             for r in rows)
        try:
            n["concept_desc"] += bool(pb.table_card(onto, cid).get("Description"))
        except Exception:  # noqa: BLE001
            pass
    rels = pb.relationships(onto, include_dates=False)
    n["relationships"] = n["join_conditions"] = len(rels)
    ms = pb.measures(onto)
    done = [m for m in ms if m["Translated"]]
    n["metrics"] = n["metric_sql"] = len(done)
    n["synonyms"] += sum(len([s for s in m["Synonyms"].split(",") if s.strip()]) for m in done)
    n["concept_desc"] = min(n["concept_desc"], count(onto)["concept_desc"])
    failed = [m["Metric"] for m in ms if not m["Translated"]]
    if failed:
        notes.append("Measures to translate to DAX by hand: " + ", ".join(failed[:8]))
    return n, notes


def _rdf(onto: dict) -> tuple[dict, list[str]]:
    from rdflib import RDF, RDFS, Graph
    from rdflib.namespace import OWL, SKOS
    from .unity import interchange as ic
    g = Graph()
    g.parse(data=ic.export_rdf(copy.deepcopy(onto), "turtle"), format="turtle")
    n = _zero()

    def typed(name: str) -> set:
        return {s for t in g.objects(None, RDF.type) if str(t).endswith(f"#{name}") or str(t).endswith(f"/{name}")
                for s in g.subjects(RDF.type, t)}

    builtin = {"Metric", "Rule", "Action"}
    classes = {s for s in g.subjects(RDF.type, OWL.Class) if str(s).rsplit("/", 1)[-1].rsplit("#", 1)[-1]
               not in builtin}
    props = set(g.subjects(RDF.type, OWL.DatatypeProperty))
    n["concepts"], n["columns"] = len(classes), len(props)
    n["concept_desc"] = sum(1 for s in classes if (s, RDFS.comment, None) in g)
    n["column_desc"] = sum(1 for s in props if (s, RDFS.comment, None) in g)
    n["synonyms"] = len(list(g.triples((None, SKOS.altLabel, None))))
    n["relationships"] = min(len(set(g.subjects(RDF.type, OWL.ObjectProperty))), count(onto)["relationships"])
    metrics, rules = typed("Metric") - classes, typed("Rule") - classes
    n["metrics"], n["rules"] = len(metrics), len(rules)
    n["metric_sql"] = sum(1 for s in metrics if any(str(p).endswith("expression") for p, _ in g.predicate_objects(s)))
    n["governance"] = len({s for s, p, _ in g if (str(p).endswith("status") or str(p).endswith("domain"))
                           and (s, RDF.type, SKOS.Concept) not in g})
    return n, ["Relationships keep their ends but not their join columns."]


def _graphml(onto: dict) -> tuple[dict, list[str]]:
    from .graph_export import to_graphml
    root = ET.fromstring(to_graphml(onto))
    ns = {"g": "http://graphml.graphdrawing.org/xmlns"}
    keys = {k.get("id"): k.get("attr.name") for k in root.findall("g:key", ns)}
    n = _zero()
    for node in root.iter("{http://graphml.graphdrawing.org/xmlns}node"):
        d = {keys[x.get("key")]: x.text or "" for x in node.findall("g:data", ns)}
        _graph_row(n, d.get("kind"), d.get("description"), d.get("synonyms"), d.get("columns"), d.get("sql"),
                   d.get("status"))
    for e in root.iter("{http://graphml.graphdrawing.org/xmlns}edge"):
        d = {keys[x.get("key")]: x.text or "" for x in e.findall("g:data", ns)}
        if d.get("label") != "MEASURES":
            n["relationships"] += 1
            n["join_conditions"] += bool(d.get("join"))
    return n, []


def _graph_row(n, kind, desc, syn, cols, sql, status):
    if kind == "Concept":
        n["concepts"] += 1
        n["concept_desc"] += bool(desc)
        n["columns"] += len([c for c in str(cols or "").split(";") if c])
    elif kind == "Metric":
        n["metrics"] += 1
        n["metric_sql"] += bool(sql)
    n["synonyms"] += len([s for s in str(syn or "").split(";") if s])
    n["governance"] += status not in (None, "", "draft")


def _neo4j(onto: dict) -> tuple[dict, list[str]]:
    from .graph_export import to_neo4j_csv
    files = to_neo4j_csv(onto)
    n = _zero()
    for r in csv.DictReader(io.StringIO(files["nodes.csv"])):
        _graph_row(n, r[":LABEL"], r["description"], r["synonyms:string[]"], r["columns:string[]"], r["sql"],
                   r["status"])
    for r in csv.DictReader(io.StringIO(files["relationships.csv"])):
        if r[":TYPE"] != "MEASURES":
            n["relationships"] += 1
            n["join_conditions"] += bool(r["join"])
    return n, []


def _mermaid(onto: dict) -> tuple[dict, list[str]]:
    from .graph_export import to_mermaid
    n = _zero()
    for line in to_mermaid(onto, "er").splitlines()[1:]:
        s = line.strip()
        if s.endswith("{"):
            n["concepts"] += 1
        elif re.search(r"\s[|}][o|]--[|o][|{]\s", f" {s} "):
            n["relationships"] += 1
        elif s and s != "}" and line.startswith("        ") and "more_columns" not in s:
            n["columns"] += 1
            n["column_desc"] += s.endswith('"')
    return n, ["The ER diagram shows at most 12 columns per concept."]


TARGETS = [
    ("ossie", "Apache Ossie (portable only)", lambda o: _ossie(o, False)),
    ("ossie_ext", "Apache Ossie + studio extension", lambda o: _ossie(o, True)),
    ("metric_views", "Databricks metric views", _metric_views),
    ("power_bi", "Power BI (DAX + model)", _power_bi),
    ("rdf", "RDF / OWL (Turtle)", _rdf),
    ("neo4j", "Neo4j CSV", _neo4j),
    ("graphml", "GraphML", _graphml),
    ("mermaid", "Mermaid ER diagram", _mermaid),
]


def report(onto: dict, targets: list[str] | None = None) -> dict:
    src = count(onto)
    out = []
    for key, label, fn in TARGETS:
        if targets and key not in targets:
            continue
        try:
            kept, notes = fn(onto)
            kept = {k: min(int(kept.get(k, 0)), src[k]) for k in KEYS}
            out.append({"key": key, "label": label, "kept": kept, "notes": notes, "error": None})
        except Exception as e:  # noqa: BLE001
            out.append({"key": key, "label": label, "kept": None, "notes": [], "error": str(e)[:300]})
    return {"facets": FACETS, "source": src, "targets": out}


def table(rep: dict) -> list[dict]:
    """Rows for a dataframe: one per facet, "kept / total" per target ("—" when the model has none)."""
    rows = []
    for k, label in rep["facets"]:
        total = rep["source"][k]
        row = {"What": label, "In the model": total}
        for t in rep["targets"]:
            if t["kept"] is None:
                row[t["label"]] = "error"
            elif not total:
                row[t["label"]] = "—"
            else:
                kept = t["kept"][k]
                row[t["label"]] = "✓ all" if kept == total else f"{kept} of {total}"
        rows.append(row)
    return rows


def score(t: dict, src: dict) -> float:
    """Share of the model's items a target kept (facets the model has, weighted by count)."""
    if not t.get("kept"):
        return 0.0
    tot = sum(src.values())
    return round(sum(t["kept"].values()) / tot, 3) if tot else 1.0


def markdown(rep: dict) -> str:
    heads = ["What", "In the model"] + [t["label"] for t in rep["targets"]]
    lines = ["# Export loss report", "", "| " + " | ".join(heads) + " |", "|" + "---|" * len(heads)]
    for r in table(rep):
        lines.append("| " + " | ".join(str(r[h]) for h in heads) + " |")
    lines.append("")
    for t in rep["targets"]:
        if t["error"]:
            lines.append(f"- **{t['label']}**: could not be measured ({t['error']})")
        for nline in t["notes"]:
            lines.append(f"- **{t['label']}**: {nline}")
    return "\n".join(lines) + "\n"
