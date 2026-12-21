"""
The model as a graph for other tools (formats after Ontology Anything's outputs):

  to_mermaid     Mermaid erDiagram or flowchart text: GitHub, GitLab, Confluence and most Markdown viewers draw it
  to_graphml     GraphML XML: yEd, Gephi, Cytoscape, NetworkX
  to_neo4j_csv   nodes.csv + relationships.csv in neo4j-admin import format, plus an import.cypher for LOAD CSV

Nodes are concepts (classes) and metrics; edges are relationships (one per join, many-to-one direction) and
metric -> base concept. Columns travel as node properties (GraphML, Neo4j) or entity attributes (Mermaid ER).
"""
from __future__ import annotations

import csv
import io
import json
import re
from xml.sax.saxutils import escape, quoteattr

# --------------------------------------------------------------------------- #
# Shared graph view of the ontology
# --------------------------------------------------------------------------- #
CARD = {"many-to-one": ("}o", "||"), "one-to-one": ("|o", "||"), "one-to-many": ("||", "o{"),
        "many-to-many": ("}o", "o{")}


def edges(onto: dict) -> list[dict]:
    """One edge per joined relationship; the one-to-many inverse of a many-to-one is skipped (same join)."""
    out, seen = [], set()
    classes = onto.get("classes") or {}
    for pid, p in (onto.get("object_properties") or {}).items():
        if p.get("domain") not in classes or p.get("range") not in classes:
            continue
        j = p.get("join") or {}
        sig = frozenset([(p["domain"], p["range"]), (p["range"], p["domain"])]), \
            json.dumps(sorted([*j.get("from", []), *j.get("to", [])]))
        if sig in seen:
            continue
        if p.get("cardinality") == "one-to-many" and any(
                q.get("domain") == p["range"] and q.get("range") == p["domain"] and q.get("cardinality") == "many-to-one"
                for q in (onto.get("object_properties") or {}).values()):
            continue
        seen.add(sig)
        out.append({"id": pid, "from": p["domain"], "to": p["range"], "label": p.get("label") or pid,
                    "cardinality": p.get("cardinality") or "many-to-one", "description": p.get("description") or "",
                    "join": " AND ".join(f"{a} = {b}" for a, b in zip(j.get("from", []), j.get("to", [])))})
    return out


def _ident(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_]", "_", str(name))
    return s if s and not s[0].isdigit() else f"n_{s}"


def _mm_text(text: str, n: int = 80) -> str:
    t = re.sub(r"\s+", " ", str(text or "")).replace('"', "'")
    return t if len(t) <= n else t[: n - 1] + "…"


# --------------------------------------------------------------------------- #
# Mermaid
# --------------------------------------------------------------------------- #
def _mm_type(t: str | None) -> str:
    t = str(t or "string").split(":")[-1].split("(")[0]
    return _ident(t) or "string"


def to_mermaid(onto: dict, style: str = "er", columns: bool = True, max_columns: int = 12) -> str:
    """style "er": erDiagram with columns and crow's-foot cardinality; "flow": flowchart with concepts and metrics."""
    classes = onto.get("classes") or {}
    lines = []
    if style == "er":
        lines.append("erDiagram")
        for cid, c in classes.items():
            if not columns:
                lines.append(f"    {_ident(cid)}")
                continue
            lines.append(f"    {_ident(cid)} {{")
            ident = set(c.get("identifier") or [])
            props = list((c.get("data_properties") or {}).items())
            for pid, p in props[:max_columns]:
                key = " PK" if (p.get("identifier") or pid in ident or p.get("source_column") in ident) else ""
                cmt = f' "{_mm_text(p.get("description"), 60)}"' if p.get("description") else ""
                lines.append(f"        {_mm_type(p.get('range'))} {_ident(p.get('source_column') or pid)}{key}{cmt}")
            if len(props) > max_columns:
                lines.append(f'        string more_columns "{len(props) - max_columns} more"')
            lines.append("    }")
        for e in edges(onto):
            left, right = CARD.get(e["cardinality"], CARD["many-to-one"])
            lines.append(f'    {_ident(e["from"])} {left}--{right} {_ident(e["to"])} : "{_mm_text(e["label"], 40)}"')
        return "\n".join(lines) + "\n"
    lines.append("flowchart LR")
    for cid, c in classes.items():
        role = c.get("role") or "entity"
        lines.append(f'    {_ident(cid)}["{_mm_text(cid, 40)}<br/><i>{role}</i>"]')
    for e in edges(onto):
        lines.append(f'    {_ident(e["from"])} -->|"{_mm_text(e["label"], 40)}"| {_ident(e["to"])}')
    for m in onto.get("metrics") or []:
        if m.get("base_class") in classes:
            mid = "m_" + _ident(m["name"])
            lines.append(f'    {mid}(["{_mm_text(m["name"], 40)}"])')
            lines.append(f"    {mid} -.-> {_ident(m['base_class'])}")
    lines.append("    classDef metric fill:#fde2e4,stroke:#c0392b;")
    ms = [("m_" + _ident(m["name"])) for m in onto.get("metrics") or [] if m.get("base_class") in classes]
    if ms:
        lines.append(f"    class {','.join(ms)} metric;")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- #
# GraphML
# --------------------------------------------------------------------------- #
NODE_KEYS = ("kind", "label", "table", "role", "description", "synonyms", "columns", "sql", "status", "provenance")
EDGE_KEYS = ("label", "cardinality", "join", "description")


def _node_rows(onto: dict) -> list[dict]:
    rows = []
    for cid, c in (onto.get("classes") or {}).items():
        cols = [str(p.get("source_column") or pid) for pid, p in (c.get("data_properties") or {}).items()]
        rows.append({"id": cid, "kind": "Concept", "label": cid,
                     "table": c.get("source_fqn") or c.get("source_table") or "", "role": c.get("role") or "",
                     "description": c.get("description") or "", "synonyms": ";".join(c.get("synonyms") or []),
                     "columns": ";".join(cols), "sql": "",
                     "status": (c.get("certification") or {}).get("status") or "",
                     "provenance": str(c.get("provenance") or "")})
    for m in onto.get("metrics") or []:
        rows.append({"id": f"metric:{m['name']}", "kind": "Metric", "label": m["name"], "table": "",
                     "role": "metric", "description": m.get("description") or "",
                     "synonyms": ";".join(m.get("synonyms") or []), "columns": "", "sql": m.get("sql") or "",
                     "status": m.get("status") or "", "provenance": str(m.get("provenance") or ""),
                     "_base": m.get("base_class")})
    return rows


def to_graphml(onto: dict) -> str:
    rows = _node_rows(onto)
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">']
    for k in NODE_KEYS:
        out.append(f'  <key id="n_{k}" for="node" attr.name="{k}" attr.type="string"/>')
    for k in EDGE_KEYS:
        out.append(f'  <key id="e_{k}" for="edge" attr.name="{k}" attr.type="string"/>')
    out.append(f'  <graph id={quoteattr(str((onto.get("ontology") or {}).get("name") or "ontology"))} '
               'edgedefault="directed">')
    for r in rows:
        out.append(f"    <node id={quoteattr(r['id'])}>")
        for k in NODE_KEYS:
            if r.get(k):
                out.append(f'      <data key="n_{k}">{escape(str(r[k]))}</data>')
        out.append("    </node>")
    n = 0
    for e in edges(onto):
        n += 1
        out.append(f"    <edge id=\"e{n}\" source={quoteattr(e['from'])} target={quoteattr(e['to'])}>")
        for k in EDGE_KEYS:
            if e.get(k):
                out.append(f'      <data key="e_{k}">{escape(str(e[k]))}</data>')
        out.append("    </edge>")
    for r in rows:
        if r.get("_base") in (onto.get("classes") or {}):
            n += 1
            out.append(f"    <edge id=\"e{n}\" source={quoteattr(r['id'])} target={quoteattr(r['_base'])}>")
            out.append('      <data key="e_label">MEASURES</data>')
            out.append("    </edge>")
    out += ["  </graph>", "</graphml>"]
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- #
# Neo4j
# --------------------------------------------------------------------------- #
def _rel_type(label: str) -> str:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(label))
    return (re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_").upper() or "RELATED_TO")


def to_neo4j_csv(onto: dict) -> dict[str, str]:
    """{"nodes.csv", "relationships.csv", "import.cypher"}. Headers follow neo4j-admin import
    (`id:ID`, `:LABEL`, `:START_ID`, `:END_ID`, `:TYPE`); import.cypher does the same with LOAD CSV."""
    rows = _node_rows(onto)
    nb = io.StringIO()
    w = csv.writer(nb, lineterminator="\n")
    w.writerow(["id:ID", ":LABEL", "name", "table", "role", "description", "synonyms:string[]", "columns:string[]",
                "sql", "status", "provenance"])
    for r in rows:
        w.writerow([r["id"], r["kind"], r["label"], r["table"], r["role"], r["description"], r["synonyms"],
                    r["columns"], r["sql"], r["status"], r["provenance"]])
    rb = io.StringIO()
    w = csv.writer(rb, lineterminator="\n")
    w.writerow([":START_ID", ":END_ID", ":TYPE", "name", "cardinality", "join", "description"])
    for e in edges(onto):
        w.writerow([e["from"], e["to"], _rel_type(e["label"]), e["id"], e["cardinality"], e["join"], e["description"]])
    for r in rows:
        if r.get("_base") in (onto.get("classes") or {}):
            w.writerow([r["id"], r["_base"], "MEASURES", r["label"], "", "", ""])
    cypher = """// Copy nodes.csv and relationships.csv to Neo4j's import folder, then run:
CREATE CONSTRAINT node_id IF NOT EXISTS FOR (n:Node) REQUIRE n.id IS UNIQUE;
LOAD CSV WITH HEADERS FROM 'file:///nodes.csv' AS r
CALL apoc.create.node(['Node', r.`:LABEL`], {id: r.`id:ID`, name: r.name, table: r.table, role: r.role,
  description: r.description, synonyms: split(coalesce(r.`synonyms:string[]`, ''), ';'),
  columns: split(coalesce(r.`columns:string[]`, ''), ';'), sql: r.sql, status: r.status,
  provenance: r.provenance}) YIELD node RETURN count(node);
LOAD CSV WITH HEADERS FROM 'file:///relationships.csv' AS r
MATCH (a:Node {id: r.`:START_ID`}), (b:Node {id: r.`:END_ID`})
CALL apoc.create.relationship(a, r.`:TYPE`, {name: r.name, cardinality: r.cardinality, join: r.join,
  description: r.description}, b) YIELD rel RETURN count(rel);
// Without APOC: neo4j-admin database import full --nodes=nodes.csv --relationships=relationships.csv --array-delimiter=";"
"""
    return {"nodes.csv": nb.getvalue(), "relationships.csv": rb.getvalue(), "import.cypher": cypher}
