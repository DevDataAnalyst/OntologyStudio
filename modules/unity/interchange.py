"""
Import and export in open formats, so the ontology is not locked into one tool.

  RDF / OWL   classes -> owl:Class, columns -> owl:DatatypeProperty, relationships -> owl:ObjectProperty,
              domains -> skos:ConceptScheme / skos:Concept (skos:broader for subdomains), pages ->
              skos:Concept with skos:definition, metrics / rules / actions -> individuals of
              os:Metric / os:Rule / os:Action with their SQL. Serialised as Turtle, RDF/XML (OWL) or
              JSON-LD. Import reads any of them (and N-Triples): labels, comments and alt labels merge
              into matching classes; skos concepts and unmatched OWL classes become draft pages, so no
              knowledge is lost.
  OKF 0.3     Open Knowledge Format: a folder of Markdown files with YAML front matter (index.md declares
              okf_version). Tables, metrics, rules, pages and domains become concepts with sources,
              owners, tags (domains), glossary_terms (synonyms), generated / verified stamps (a certified
              asset carries a human: review). Import maps types back and keeps unknown fields.
  Glossary    CSV term, definition[, domain, synonyms, owner, status] -> pages (bulk import).
  Bundle      ontology-as-code: domains.yaml, stewards.yaml, actions.yaml, benchmarks.yaml and
              pages/<id>.md — reviewable in pull requests and deployable from CI (see cli.py).
  Ossie       already handled by modules/ossie (the whole model travels in its studio extension).
"""
from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import datetime, timezone

import yaml

from . import ensure

OS_NS = "https://ontologystudio.dev/ns#"
XSD = {"integer": "integer", "int": "integer", "bigint": "long", "smallint": "short", "decimal": "decimal",
       "numeric": "decimal", "double": "double", "float": "double", "real": "double", "boolean": "boolean",
       "bool": "boolean", "date": "date", "timestamp": "dateTime", "datetime": "dateTime", "string": "string",
       "varchar": "string", "text": "string", "char": "string"}
OKF_VERSION = "0.3"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _local(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]+", "_", str(name)).strip("_") or "x"


# --------------------------------------------------------------------------- #
# RDF / OWL
# --------------------------------------------------------------------------- #
def to_graph(onto: dict, base: str | None = None):
    from rdflib import RDF, RDFS, Graph, Literal, Namespace, URIRef
    from rdflib.namespace import DCTERMS, OWL, SKOS, XSD as XS
    ensure(onto)
    base = base or onto.get("iri") or onto.get("base_iri") or "http://example.org/ontology/"
    if not base.endswith(("/", "#")):
        base += "/"
    EX, OS = Namespace(base), Namespace(OS_NS)
    g = Graph()
    g.bind("ex", EX)
    g.bind("os", OS)
    g.bind("owl", OWL)
    g.bind("skos", SKOS)
    g.bind("dcterms", DCTERMS)
    onto_iri = URIRef(base.rstrip("/#"))
    g.add((onto_iri, RDF.type, OWL.Ontology))
    if onto.get("name"):
        g.add((onto_iri, RDFS.label, Literal(onto["name"])))
    g.add((onto_iri, DCTERMS.modified, Literal(_now())))
    for k in ("Metric", "Rule", "Action"):
        g.add((OS[k], RDF.type, OWL.Class))
    for k in ("expression", "status", "domain", "sourceTable", "sqlHint", "actionKind", "target", "owner"):
        g.add((OS[k], RDF.type, OWL.AnnotationProperty))

    dom_iri = {}
    scheme = EX["domains"]
    if onto.get("domains"):
        g.add((scheme, RDF.type, SKOS.ConceptScheme))
        g.add((scheme, RDFS.label, Literal("Business domains")))
    for d in onto.get("domains", []):
        dom_iri[d["name"]] = EX["domain/" + _local(d["name"])]
    for d in onto.get("domains", []):
        u = dom_iri[d["name"]]
        g.add((u, RDF.type, SKOS.Concept))
        g.add((u, SKOS.inScheme, scheme))
        g.add((u, SKOS.prefLabel, Literal(d["name"])))
        if d.get("description"):
            g.add((u, SKOS.definition, Literal(d["description"])))
        if d.get("parent") in dom_iri:
            g.add((u, SKOS.broader, dom_iri[d["parent"]]))
        else:
            g.add((scheme, SKOS.hasTopConcept, u))

    def gov(u, x, status=None):
        for d in x.get("domains") or []:
            if d in dom_iri:
                g.add((u, OS.domain, dom_iri[d]))
        if status:
            g.add((u, OS.status, Literal(status)))

    cls_iri = {}
    for cid, c in onto.get("classes", {}).items():
        u = cls_iri[cid] = EX[_local(cid)]
        g.add((u, RDF.type, OWL.Class))
        g.add((u, RDFS.label, Literal(c.get("label") or cid)))
        if c.get("description"):
            g.add((u, RDFS.comment, Literal(c["description"])))
        for s in c.get("synonyms") or []:
            g.add((u, SKOS.altLabel, Literal(s)))
        if c.get("source_fqn") or c.get("source_table"):
            g.add((u, OS.sourceTable, Literal(c.get("source_fqn") or c.get("source_table"))))
        gov(u, c, (c.get("certification") or {}).get("status"))
        for pid, p in c.get("data_properties", {}).items():
            pu = EX[f"{_local(cid)}.{_local(pid)}"]
            g.add((pu, RDF.type, OWL.DatatypeProperty))
            g.add((pu, RDFS.domain, u))
            g.add((pu, RDFS.label, Literal(p.get("label") or pid)))
            rng = str(p.get("range") or "")
            t = rng.split(":", 1)[1] if rng.startswith("xsd:") else XSD.get(
                str(p.get("datatype") or p.get("sql_type") or "string").split("(")[0].lower(), "string")
            g.add((pu, RDFS.range, XS[t]))
            if p.get("description"):
                g.add((pu, RDFS.comment, Literal(p["description"])))
            for s in p.get("synonyms") or []:
                g.add((pu, SKOS.altLabel, Literal(s)))
    for pid, p in onto.get("object_properties", {}).items():
        if p.get("domain") not in cls_iri or p.get("range") not in cls_iri:
            continue
        pu = EX["rel/" + _local(pid)]
        g.add((pu, RDF.type, OWL.ObjectProperty))
        g.add((pu, RDFS.label, Literal(p.get("label") or pid)))
        g.add((pu, RDFS.domain, cls_iri[p["domain"]]))
        g.add((pu, RDFS.range, cls_iri[p["range"]]))
        if p.get("cardinality") in ("many-to-one", "one-to-one"):
            g.add((pu, RDF.type, OWL.FunctionalProperty))
    for kind, coll, extra in (("Metric", "metrics", (("sql", "expression"),)),
                              ("Rule", "rules", (("sql_hint", "sqlHint"),)),
                              ("Action", "actions", (("kind", "actionKind"), ("target", "target")))):
        for m in onto.get(coll, []):
            u = EX[f"{kind.lower()}/{_local(m['name'])}"]
            g.add((u, RDF.type, OS[kind]))
            g.add((u, RDFS.label, Literal(m.get("label") or m["name"])))
            if m.get("description"):
                g.add((u, RDFS.comment, Literal(m["description"])))
            for s in m.get("synonyms") or []:
                g.add((u, SKOS.altLabel, Literal(s)))
            for src, prop in extra:
                if m.get(src):
                    g.add((u, OS[prop], Literal(str(m[src]))))
            base_c = m.get("base_class")
            if base_c in cls_iri:
                g.add((u, RDFS.seeAlso, cls_iri[base_c]))
            for c in m.get("applies_to") or m.get("classes") or []:
                if c in cls_iri:
                    g.add((u, RDFS.seeAlso, cls_iri[c]))
            if m.get("owner"):
                g.add((u, OS.owner, Literal(m["owner"])))
            gov(u, m, m.get("status"))
    for p in onto.get("pages", []):
        u = EX["page/" + _local(p["id"])]
        g.add((u, RDF.type, SKOS.Concept))
        g.add((u, SKOS.prefLabel, Literal(p.get("title") or p["id"])))
        g.add((u, SKOS.definition, Literal(p.get("body") or "")))
        for s in p.get("synonyms") or []:
            g.add((u, SKOS.altLabel, Literal(s)))
        for link in p.get("links") or []:
            if link.startswith("class:") and link[6:] in cls_iri:
                g.add((u, SKOS.related, cls_iri[link[6:]]))
        if p.get("owner"):
            g.add((u, OS.owner, Literal(p["owner"])))
        gov(u, p, p.get("status"))
    return g


def export_rdf(onto: dict, fmt: str = "turtle", base: str | None = None) -> str:
    """fmt: turtle | xml (OWL RDF/XML) | json-ld | nt"""
    out = to_graph(onto, base).serialize(format=fmt)
    return out.decode("utf-8") if isinstance(out, bytes) else out


def import_rdf(onto: dict, text: str, fmt: str | None = None, by: str = "") -> dict:
    """Merge an RDF / OWL / SKOS document into the ontology. Returns counts."""
    from rdflib import RDF, RDFS, Graph, URIRef
    from rdflib.namespace import OWL, SKOS
    from .. import governance as gv
    ensure(onto)
    g = Graph()
    fmts = [fmt] if fmt else ["turtle", "xml", "json-ld", "nt"]
    err = None
    for f in fmts:
        try:
            g.parse(data=text, format=f)
            break
        except Exception as e:  # noqa: BLE001
            err, g = e, Graph()
    if not len(g):
        raise ValueError(f"Could not read the RDF document: {err}")

    def label(u):
        for p in (SKOS.prefLabel, RDFS.label):
            v = g.value(u, p)
            if v is not None:
                return str(v)
        s = str(u)
        return re.split(r"[/#]", s.rstrip("/#"))[-1]

    def alts(u):
        return [str(x) for x in g.objects(u, SKOS.altLabel)]

    by_name = {k.lower(): k for k in onto.get("classes", {})}
    by_name.update({str(c.get("label") or "").lower(): k for k, c in onto.get("classes", {}).items() if c.get("label")})
    n = {"classes_updated": 0, "pages": 0, "domains": 0}
    # domains: concepts in a scheme labelled like domains, or with skos:broader between them in a scheme
    schemes = set(g.subjects(RDF.type, SKOS.ConceptScheme))
    dom_nodes = {u for u in g.subjects(SKOS.inScheme, None) if any(g.triples((u, SKOS.inScheme, s)) for s in schemes)
                 and "domain" in str(u).lower()}
    for u in dom_nodes:
        parent = g.value(u, SKOS.broader)
        gv.upsert_domain(onto, label(u), label(parent) if parent in dom_nodes else None,
                         str(g.value(u, SKOS.definition) or ""))
        n["domains"] += 1
    for u in set(g.subjects(RDF.type, OWL.Class)):
        if isinstance(u, URIRef) and str(u).startswith(OS_NS):
            continue
        name = label(u)
        key = by_name.get(name.lower()) or by_name.get(_local(name).lower())
        comment = g.value(u, RDFS.comment)
        if key:
            c = onto["classes"][key]
            if comment and not c.get("description"):
                c["description"] = str(comment)
            c["synonyms"] = list(dict.fromkeys((c.get("synonyms") or []) + alts(u)))
            n["classes_updated"] += 1
        elif comment or alts(u):
            if gv.upsert_page_or_draft(onto, name, f"# {name}\n\n{comment or ''}\n\n_Imported OWL class (no table yet)._",
                                       owner=by, provenance="import:owl", synonyms=alts(u), by=by):
                n["pages"] += 1
    for u in set(g.subjects(RDF.type, SKOS.Concept)) - dom_nodes:
        d = g.value(u, SKOS.definition)
        if d is None:
            continue
        title = label(u)
        st = str(g.value(u, URIRef(OS_NS + "status")) or "draft")
        doms = [label(x) for x in g.objects(u, URIRef(OS_NS + "domain"))]
        existing = next((p for p in onto["pages"] if p.get("title", "").lower() == title.lower()), None)
        if gv.upsert_page_or_draft(onto, title, str(d), domains=doms, owner=by,
                                   status=st if st in gv.STATUSES else "draft", provenance="import:rdf",
                                   synonyms=alts(u), page_id=existing["id"] if existing else None, by=by):
            n["pages"] += 1
    return n


# --------------------------------------------------------------------------- #
# OKF 0.3 (Open Knowledge Format)
# --------------------------------------------------------------------------- #
def _front(meta: dict, body: str) -> str:
    meta = {k: v for k, v in meta.items() if v not in (None, [], "", {})}
    return "---\n" + yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, width=200) + "---\n\n" + body.strip() + "\n"


def _parse_md(text: str) -> tuple[dict, str]:
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, re.S)
    if not m:
        return {}, text
    try:
        meta = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError:
        meta = {}
    return (meta if isinstance(meta, dict) else {}), m.group(2)


def _actor(p: str | None) -> str | None:
    if not p:
        return None
    return p if re.match(r"^(human|process|team):", p) or "/" in p else f"human:{p}"


def export_okf(onto: dict, title: str | None = None) -> dict[str, str]:
    """{relative path: markdown} for an OKF 0.3 bundle."""
    ensure(onto)
    files: dict[str, str] = {}
    links: dict[str, list[str]] = {}
    gen = {"by": "ontology-studio/unity", "at": _now()}

    def verified(by, at, status):
        return [{"by": _actor(by), "at": at or gen["at"]}] if status == "certified" and by else None

    for d in onto.get("domains", []):
        path = f"domains/{_local(d['name']).lower()}.md"
        kids = [x["name"] for x in onto["domains"] if x.get("parent") == d["name"]]
        body = f"# {d['name']}\n\n{d.get('description') or ''}\n"
        if d.get("parent"):
            body += f"\nPart of [{d['parent']}](./{_local(d['parent']).lower()}.md).\n"
        if kids:
            body += "\nSubdomains: " + ", ".join(f"[{k}](./{_local(k).lower()}.md)" for k in kids) + "\n"
        files[path] = _front({"type": "Domain", "description": d.get("description"),
                              "owners": [_actor(d["owner"])] if d.get("owner") else None,
                              "stewards": onto.get("stewards", {}).get(d["name"]), "generated": gen}, body)
        links.setdefault("Domains", []).append(f"- [{d['name']}]({path})")
    for cid, c in onto.get("classes", {}).items():
        cert = c.get("certification") or {}
        path = f"tables/{_local(cid).lower()}.md"
        cols = "\n".join(f"| {p.get('source_column') or pid} | {p.get('datatype') or p.get('sql_type') or ''} | "
                         f"{(p.get('description') or '').replace('|', '/')} |" for pid, p in c.get("data_properties", {}).items())
        body = f"# {cid}\n\n{c.get('description') or ''}\n\n| Column | Type | Description |\n|---|---|---|\n{cols}\n"
        files[path] = _front({
            "type": "Table", "description": (c.get("description") or "")[:300] or None,
            "sources": [{"id": "uc", "resource": c.get("source_fqn") or c.get("source_table"), "title": "Unity Catalog table"}]
            if (c.get("source_fqn") or c.get("source_table")) else None,
            "tags": c.get("domains"), "owners": [_actor(cert["owner"])] if cert.get("owner") else None,
            "glossary_terms": c.get("synonyms"), "status": cert.get("status"), "generated": gen,
            "verified": verified(cert.get("certified_by"), cert.get("certified_at"), cert.get("status"))}, body)
        links.setdefault("Tables", []).append(f"- [{cid}]({path})")
    for coll, typ, folder in (("metrics", "Metric", "metrics"), ("rules", "Rule", "rules"), ("actions", "Action", "actions")):
        for m in onto.get(coll, []):
            path = f"{folder}/{_local(m['name']).lower()}.md"
            sql = m.get("sql") or m.get("sql_hint") or m.get("target")
            body = f"# {m.get('label') or m['name']}\n\n{m.get('description') or ''}\n"
            if sql:
                body += f"\n```sql\n{sql}\n```\n"
            rel = m.get("base_class") or None
            if rel:
                body += f"\nComputed over [{rel}](../tables/{_local(rel).lower()}.md).\n"
            files[path] = _front({
                "type": typ, "description": (m.get("description") or "")[:300] or None, "tags": m.get("domains"),
                "owners": [_actor(m["owner"])] if m.get("owner") else None, "glossary_terms": m.get("synonyms"),
                "status": m.get("status"), "expression": m.get("sql"), "base_class": rel,
                "applies_to": m.get("applies_to"), "action_kind": m.get("kind") if typ == "Action" else None,
                "requires_approval": m.get("requires_approval") if typ == "Action" else None,
                "generated": gen, "verified": verified(m.get("certified_by"), m.get("certified_at"), m.get("status"))}, body)
            links.setdefault(f"{typ}s", []).append(f"- [{m.get('label') or m['name']}]({path})")
    for p in onto.get("pages", []):
        path = f"pages/{p['id']}.md"
        files[path] = _front({
            "type": "Page", "description": p.get("description"), "tags": p.get("domains"),
            "owners": [_actor(p["owner"])] if p.get("owner") else None, "glossary_terms": p.get("synonyms"),
            "status": p.get("status"), "links": p.get("links"),
            "generated": {"by": p.get("provenance") or "human", "at": p.get("created_at") or gen["at"]}
            if str(p.get("provenance") or "").startswith(("agent", "import", "document", "insight")) else None,
            "verified": verified(p.get("certified_by"), p.get("certified_at"), p.get("status")),
            **(p.get("okf_extra") or {})}, p.get("body") or f"# {p.get('title')}")
        links.setdefault("Pages", []).append(f"- [{p.get('title')}]({path})")
    idx = f"# {title or onto.get('name') or 'Ontology'}\n\n"
    for sec, ls in links.items():
        idx += f"## {sec}\n\n" + "\n".join(ls) + "\n\n"
    files["index.md"] = _front({"okf_version": OKF_VERSION, "title": title or onto.get("name") or "Ontology",
                                "description": "Exported from Ontology Studio"}, idx)
    return files


def import_okf(onto: dict, files: dict[str, str], by: str = "") -> dict:
    """Merge an OKF bundle ({path: markdown}). Tables merge into matching classes; metrics with an
    expression and a known base class become metrics; domains become domains; every other typed
    concept becomes a page (unknown fields kept in okf_extra)."""
    from .. import governance as gv
    from .. import ontology_edit as ed
    ensure(onto)
    n = {"concepts": 0, "classes_updated": 0, "metrics": 0, "pages": 0, "domains": 0, "documents": 0}
    known = {"type", "description", "sources", "generated", "verified", "stale_after", "status", "superseded_by",
             "tags", "owners", "glossary_terms", "links", "stewards", "expression", "base_class", "applies_to",
             "action_kind", "requires_approval"}
    for path, text in sorted(files.items()):
        name = path.rsplit("/", 1)[-1]
        if not name.endswith(".md") or name in ("index.md", "log.md"):
            continue
        meta, body = _parse_md(text)
        typ = str(meta.get("type") or "")
        if not typ:
            n["documents"] += 1
            continue
        n["concepts"] += 1
        m = re.search(r"^#\s+(.+)$", body, re.M)
        title = m.group(1).strip() if m else name[:-3].replace("-", " ").replace("_", " ")
        tags = [str(t) for t in meta.get("tags") or []]
        owner = str((meta.get("owners") or [""])[0] or "").replace("human:", "") or by
        status = meta.get("status") if meta.get("status") in gv.STATUSES else "draft"
        syn = [str(s) for s in meta.get("glossary_terms") or []]
        low = typ.lower()
        if low == "domain":
            gv.upsert_domain(onto, title, None, meta.get("description") or "", owner)
            if meta.get("stewards"):
                onto["stewards"][title] = list(meta["stewards"])
            n["domains"] += 1
        elif low == "table" and title in onto.get("classes", {}):
            c = onto["classes"][title]
            if meta.get("description") and not c.get("description"):
                c["description"] = meta["description"]
            c["synonyms"] = list(dict.fromkeys((c.get("synonyms") or []) + syn))
            if tags:
                gv.set_class_domains(onto, title, list(dict.fromkeys((c.get("domains") or []) + tags)))
            n["classes_updated"] += 1
        elif low == "metric" and meta.get("expression") and meta.get("base_class") in onto.get("classes", {}):
            ed.upsert_metric(onto, title, meta["base_class"], meta["expression"], meta.get("description") or "",
                             synonyms=syn)
            key = re.sub(r"\W+", "_", title.strip()).strip("_").lower()
            mm = next((x for x in onto["metrics"] if x["name"] == key), None)
            if mm is not None:
                if status != "draft" and not _may_publish(onto, by, tags):
                    status = "draft"                     # stewardship: the importer may not certify here
                mm.update({"domains": tags, "status": status, "owner": owner or None, "provenance": "import:okf"})
            n["metrics"] += 1
        else:
            extra = {k: v for k, v in meta.items() if k not in known}
            existing = next((p for p in onto["pages"] if p.get("title", "").lower() == title.lower()), None)
            pid = gv.upsert_page_or_draft(onto, title, body, domains=tags, owner=owner, status=status,
                                          provenance=f"import:okf:{typ}", synonyms=syn,
                                          links=[x for x in meta.get("links") or [] if isinstance(x, str)],
                                          page_id=existing["id"] if existing else None, by=by)
            if pid is None:
                n.setdefault("skipped", 0)
                n["skipped"] += 1
                continue
            page = next(p for p in onto["pages"] if p["id"] == pid)
            if meta.get("description"):
                page["description"] = meta["description"]
            if extra:
                page["okf_extra"] = extra
            n["pages"] += 1
    return n


def validate_okf(files: dict[str, str]) -> list[str]:
    """Structural checks the OKF spec asks for (no JSON Schema exists for OKF)."""
    errs = []
    if "index.md" not in files:
        errs.append("index.md is missing (the bundle root must have one).")
    else:
        meta, _ = _parse_md(files["index.md"])
        if not meta.get("okf_version"):
            errs.append("index.md should declare okf_version.")
    for path, text in files.items():
        if path.endswith(".md") and path.rsplit("/", 1)[-1] not in ("index.md", "log.md"):
            meta, body = _parse_md(text)
            if text.startswith("---") and not meta:
                errs.append(f"{path}: front matter is not valid YAML.")
            if "[[" in body:
                errs.append(f"{path}: uses wiki links; OKF uses standard Markdown links.")
            for v in meta.get("verified") or []:
                if isinstance(v, dict) and not v.get("by"):
                    errs.append(f"{path}: a verified entry has no 'by'.")
    return errs


# --------------------------------------------------------------------------- #
# Glossary CSV (bulk import)
# --------------------------------------------------------------------------- #
def import_glossary(onto: dict, text: str, by: str = "", status: str = "draft") -> dict:
    """CSV with term + definition (+ domain, synonyms, owner, status) columns -> pages."""
    from .. import governance as gv
    ensure(onto)
    rows = list(csv.DictReader(io.StringIO(text)))
    if not rows:
        return {"pages": 0, "skipped": 0}
    cols = {c.lower().strip(): c for c in rows[0] if c}

    def col(*names):
        return next((cols[n] for n in names if n in cols), None)
    t, d = col("term", "name", "concept", "business term", "title"), col("definition", "description", "meaning", "body")
    if not t or not d:
        raise ValueError("The glossary needs a 'term' and a 'definition' column.")
    dc, sc, oc, stc = col("domain", "domains"), col("synonyms", "aliases"), col("owner", "steward"), col("status")
    n = skipped = 0
    for r in rows:
        term, definition = (r.get(t) or "").strip(), (r.get(d) or "").strip()
        if not term or not definition:
            skipped += 1
            continue
        st = (r.get(stc) or "").strip().lower() if stc else ""
        st = {"published": "certified", "approved": "certified"}.get(st, st)
        existing = next((p for p in onto["pages"] if p.get("title", "").lower() == term.lower()), None)
        pid = gv.upsert_page_or_draft(onto, term, f"# {term}\n\n{definition}",
                       domains=[x.strip() for x in re.split(r"[;,|]", r.get(dc) or "") if x.strip()] if dc else [],
                       owner=(r.get(oc) or "").strip() if oc else by,
                       status=st if st in gv.STATUSES else status, provenance="import:glossary",
                       synonyms=[x.strip() for x in re.split(r"[;,|]", r.get(sc) or "") if x.strip()] if sc else [],
                       page_id=existing["id"] if existing else None, by=by)
        if pid is None:
            skipped += 1
            continue
        n += 1
    return {"pages": n, "skipped": skipped}


# --------------------------------------------------------------------------- #
# Ontology as code
# --------------------------------------------------------------------------- #
def export_bundle(onto: dict) -> dict[str, str]:
    """{path: text}: the governed knowledge as files you keep in git and review in pull requests."""
    from .. import governance as gv
    ensure(onto)
    dump = lambda x: yaml.safe_dump(x, sort_keys=False, allow_unicode=True, width=200)  # noqa: E731
    files = {
        "domains.yaml": dump({"domains": onto.get("domains", []), "curators": onto.get("curators", []),
                              "stewardship_enforced": bool(onto.get("stewardship_enforced"))}),
        "stewards.yaml": dump({"stewards": onto.get("stewards", {})}),
        "actions.yaml": dump({"actions": onto.get("actions", [])}),
        "benchmarks.yaml": dump({"questions": onto.get("benchmarks", {}).get("questions", [])}),
        "assignments.yaml": dump({
            "classes": {cid: {"domains": c.get("domains") or [], **({"certification": c["certification"]}
                                                                   if c.get("certification") else {})}
                        for cid, c in onto.get("classes", {}).items() if c.get("domains") or c.get("certification")},
            "metrics": {m["name"]: {k: m.get(k) for k in ("domains", "status", "owner") if m.get(k)}
                        for m in onto.get("metrics", []) if m.get("domains") or m.get("status")}}),
    }
    for name, text in gv.pages_markdown(onto).items():
        files[f"pages/{name}"] = text
    return files


def _may_publish(onto: dict, by: str | None, domains: list[str] | None) -> bool:
    from .manager import can_publish
    return can_publish(onto, by, domains)


def import_bundle(onto: dict, files: dict[str, str], by: str = "", trusted: bool = False) -> dict:
    """Apply an ontology-as-code bundle (the reverse of export_bundle). Pages are matched by id.
    trusted=True is for a reviewed deployment pipeline (the CLI `apply`): stewardship checks are skipped
    because the pull request review is the approval. Otherwise, when stewardship is enforced, statuses the
    importer may not set are left as they are (pages fall back to draft)."""
    from .. import governance as gv
    ensure(onto)
    n = {"domains": 0, "pages": 0, "actions": 0, "stewards": 0, "questions": 0, "assignments": 0}
    y = lambda p: (yaml.safe_load(files[p]) or {}) if p in files else {}  # noqa: E731
    doms = y("domains.yaml")
    for d in doms.get("domains") or []:
        if d.get("name"):
            gv.upsert_domain(onto, d["name"], d.get("parent"), d.get("description") or "", d.get("owner") or "")
            n["domains"] += 1
    from .manager import can_manage_stewardship
    if trusted or can_manage_stewardship(onto, by):    # who governs is itself governed
        if "curators" in doms:
            onto["curators"] = list(doms.get("curators") or [])
        if "stewardship_enforced" in doms:
            onto["stewardship_enforced"] = bool(doms["stewardship_enforced"])
        st = y("stewards.yaml").get("stewards") or {}
        if st:
            onto["stewards"] = {k: list(v or []) for k, v in st.items()}
            n["stewards"] = len(st)
    acts = y("actions.yaml").get("actions")
    if acts is not None and not trusted and onto.get("stewardship_enforced") and not can_manage_stewardship(onto, by):
        acts = None                                    # actions are curated knowledge too
    if acts is not None:
        onto["actions"] = list(acts)
        n["actions"] = len(acts)
    qs = y("benchmarks.yaml").get("questions")
    if qs is not None:
        onto["benchmarks"]["questions"] = list(qs)
        n["questions"] = len(qs)
    asg = y("assignments.yaml")
    for cid, a in (asg.get("classes") or {}).items():
        if cid in onto.get("classes", {}):
            gv.set_class_domains(onto, cid, a.get("domains") or [])
            if a.get("certification") and (trusted or _may_publish(onto, by, a.get("domains") or [])):
                onto["classes"][cid]["certification"] = a["certification"]
            n["assignments"] += 1
    for name, a in (asg.get("metrics") or {}).items():
        m = next((x for x in onto.get("metrics", []) if x["name"] == name), None)
        if m is not None:
            if not trusted and not _may_publish(onto, by, a.get("domains") or m.get("domains") or []):
                a = {k: v for k, v in a.items() if k != "status"}
            m.update(a)
            n["assignments"] += 1
    for path, text in files.items():
        if path.startswith("pages/") and path.endswith(".md"):
            meta, body = _parse_md(text)
            pid = path[len("pages/"):-3]
            exists = any(p["id"] == pid for p in onto["pages"])
            kw = dict(domains=meta.get("domains") or [], owner=meta.get("owner") or "",
                      status=meta.get("status") or "draft", links=meta.get("links") or [],
                      provenance=meta.get("provenance") or "code", page_id=pid if exists else None,
                      synonyms=meta.get("synonyms") or [])
            if trusted:                               # reviewed pipeline: keep the certifier the file records
                new_id = gv.upsert_page(onto, meta.get("title") or pid, body.lstrip("\n"), **kw,
                                        by=meta.get("certified_by") or by, enforce=False)
            else:                                     # the importer is checked, never the file's claim
                new_id = gv.upsert_page_or_draft(onto, meta.get("title") or pid, body.lstrip("\n"), **kw, by=by)
            if new_id is None:
                continue
            if not exists and new_id != pid:         # keep the file's id so later imports update it
                page = next(p for p in onto["pages"] if p["id"] == new_id)
                if not any(p["id"] == pid for p in onto["pages"]):
                    page["id"] = pid
            n["pages"] += 1
    return n


def validate_bundle(onto: dict, files: dict[str, str] | None = None) -> list[str]:
    """Checks to run in CI before a bundle is deployed."""
    from .. import governance as gv
    probe = onto
    if files is not None:
        import copy
        probe = copy.deepcopy(onto)
        import_bundle(probe, files, trusted=True)
    errs = []
    names = set(gv.domain_names(probe))
    for d in probe.get("domains", []):
        if d.get("parent") and d["parent"] not in names:
            errs.append(f"Domain '{d['name']}' has an unknown parent '{d['parent']}'.")
    for dom in (probe.get("stewards") or {}):
        if dom not in names:
            errs.append(f"stewards.yaml names an unknown domain '{dom}'.")
    seen = {}
    for p in probe.get("pages", []):
        for d in p.get("domains") or []:
            if d not in names:
                errs.append(f"Page '{p['id']}' is in an unknown domain '{d}'.")
        if p.get("status") == "certified":
            for d in p.get("domains") or [""]:
                k = (d, (p.get("title") or "").strip().lower())
                if k in seen:
                    errs.append(f"Two certified pages are called '{p.get('title')}' in domain '{d}' "
                                f"({seen[k]}, {p['id']}); display names must be unique per domain.")
                seen[k] = p["id"]
        if len(p.get("title") or "") > 200:
            errs.append(f"Page '{p['id']}' title is longer than 200 characters.")
        if len(p.get("synonyms") or []) > 50:
            errs.append(f"Page '{p['id']}' has more than 50 synonyms.")
    for a in probe.get("actions", []):
        for d in a.get("domains") or []:
            if d not in names:
                errs.append(f"Action '{a['name']}' is in an unknown domain '{d}'.")
    return errs


def zip_files(files: dict[str, str], root: str = "") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path, text in files.items():
            z.writestr(f"{root}/{path}" if root else path, text)
    return buf.getvalue()


def unzip_files(data: bytes) -> dict[str, str]:
    """{path: text} for the .md / .yaml / .yml files in a zip; a single top folder is stripped."""
    out = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = [n for n in z.namelist() if not n.endswith("/") and n.lower().endswith((".md", ".yaml", ".yml"))
                 and "__MACOSX" not in n]
        tops = {n.split("/", 1)[0] for n in names if "/" in n}
        strip = len(tops) == 1 and all("/" in n for n in names)
        for n in names:
            if z.getinfo(n).file_size > 5_000_000:
                continue
            key = n.split("/", 1)[1] if strip else n
            out[key] = z.read(n).decode("utf-8-sig", "replace")
    return out
