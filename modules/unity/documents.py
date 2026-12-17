"""
Learned knowledge from documents: business definitions found in Markdown, text, PDF and
glossary files become document snippets (raw "bronze" knowledge) that stewards review and
promote into governed Pages.

What counts as a definition:
  **Term**: meaning          bold term, colon or dash
  Term: meaning              a short term (1-6 words) at the start of a line
  Term means / is defined as / refers to / is calculated as ...
  ## Term  + its first paragraph
  | Term | Definition |       Markdown glossary tables
  CSV with term + definition columns

Each snippet keeps its provenance (file, line or page, who uploaded it, when), the classes
whose names its term mentions (so it inherits their tables' permissions), and a confidence
that grows with how explicit the definition is.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import datetime, timezone

from . import ensure
from .knowledge import words

DEF_VERBS = r"(?:means|is defined as|refers to|is calculated as|is computed as|represents|is the)"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[*_`]+", "", s or "")).strip(" -:|")


def text_of(name: str, data: bytes) -> list[tuple[str, str]]:
    """[(location, text)] for a file: one chunk per PDF page, one per text file."""
    low = name.lower()
    if low.endswith(".pdf"):
        from pypdf import PdfReader
        r = PdfReader(io.BytesIO(data))
        return [(f"page {i}", p.extract_text() or "") for i, p in enumerate(r.pages, 1)]
    return [("", data.decode("utf-8-sig", "replace"))]


def _glossary_csv(text: str) -> list[dict]:
    try:
        rows = list(csv.DictReader(io.StringIO(text)))
    except Exception:  # noqa: BLE001
        return []
    if not rows:
        return []
    cols = {c.lower().strip(): c for c in rows[0] if c}
    term = next((cols[c] for c in ("term", "name", "concept", "business term", "title") if c in cols), None)
    defin = next((cols[c] for c in ("definition", "description", "meaning", "body") if c in cols), None)
    if not term or not defin:
        return []
    syn = next((cols[c] for c in ("synonyms", "aliases", "also known as") if c in cols), None)
    dom = next((cols[c] for c in ("domain", "domains") if c in cols), None)
    out = []
    for i, r in enumerate(rows, 2):
        if (r.get(term) or "").strip() and (r.get(defin) or "").strip():
            out.append({"term": r[term].strip(), "text": r[defin].strip(), "location": f"row {i}", "confidence": 0.9,
                        "synonyms": [s.strip() for s in re.split(r"[;,|]", r.get(syn) or "") if s.strip()] if syn else [],
                        "domains": [d.strip() for d in re.split(r"[;,|]", r.get(dom) or "") if d.strip()] if dom else []})
    return out


def extract(text: str, location: str = "") -> list[dict]:
    """Definitions found in one chunk of text: [{term, text, location, confidence}]."""
    out: list[dict] = []
    lines = text.splitlines()
    seen = set()

    def add(term, body, line_no, conf):
        term, body = _clean(term), _clean(body)
        if not term or not body or len(body) < 8 or len(term) > 80 or len(term.split()) > 6:
            return
        k = term.lower()
        if k in seen:
            return
        seen.add(k)
        loc = ", ".join(x for x in (location, f"line {line_no}" if line_no else "") if x)
        out.append({"term": term, "text": body[:1200], "location": loc, "confidence": conf})

    # markdown glossary tables
    for i, ln in enumerate(lines, 1):
        cells = [c.strip() for c in ln.strip().strip("|").split("|")] if ln.strip().startswith("|") else []
        if len(cells) >= 2 and not re.match(r"^:?-{2,}", cells[0]) and cells[0].lower() not in ("term", "name"):
            if len(cells[1]) > 8 and not set(cells[1]) <= set("-: "):
                add(cells[0], cells[1], i, 0.8)
    for i, ln in enumerate(lines, 1):
        s = re.sub(r"^(?:[-*•]|\d+[.)])\s+", "", ln.strip()).strip()
        m = re.match(r"^\*\*(.+?)\*\*\s*[:\-–—]\s*(.+)$", s)
        if m:
            add(m.group(1), m.group(2), i, 0.85)
            continue
        m = re.match(rf"^(?:the |an? )?([A-Za-z][\w\s/&()%-]{{1,60}}?)\s+{DEF_VERBS}\s+(.+)$", s, re.I)
        if m and len(m.group(1).split()) <= 6:
            add(m.group(1), s, i, 0.75)
            continue
        m = re.match(r"^([A-Z][\w /&()%-]{1,60}?)\s*[:–—]\s+(.{8,})$", s)
        if m and len(m.group(1).split()) <= 6 and not m.group(1).lower().startswith(("note", "see", "http")):
            add(m.group(1), m.group(2), i, 0.6)
    # headings followed by a paragraph
    for i, ln in enumerate(lines):
        m = re.match(r"^#{2,4}\s+(.+)$", ln.strip())
        if not m:
            continue
        para = []
        for nxt in lines[i + 1:]:
            if nxt.strip().startswith("#"):
                break
            if nxt.strip():
                para.append(nxt.strip())
            elif para:
                break
        if para and not para[0].startswith(("|", "-", "*", "```")):
            add(m.group(1), " ".join(para), i + 1, 0.5)
    return out


def _match_classes(onto: dict, term: str, body: str) -> list[str]:
    """Classes the term names (by class name, table name or synonym)."""
    tw = set(words(term))
    hits = []
    for cid, c in onto.get("classes", {}).items():
        names = [set(words(n)) for n in [cid, c.get("source_table") or "", *(c.get("synonyms") or [])]]
        if any(n and n <= tw for n in names):
            hits.append(cid)
    return hits[:5]


def learn(onto: dict, files: list[tuple[str, bytes]], author: str = "", domain: str | None = None) -> dict:
    """Read documents and add / refresh their definitions as document snippets.
    Returns {"added", "updated", "files", "skipped": [(file, reason)]}."""
    ensure(onto)
    from .. import governance as gv
    by_id = {s["id"]: s for s in onto["doc_snippets"]}
    added = updated = 0
    skipped = []
    for name, data in files:
        try:
            if name.lower().endswith(".csv"):
                found = _glossary_csv(data.decode("utf-8-sig", "replace"))
                if not found:
                    skipped.append((name, "no term / definition columns"))
                    continue
            else:
                found = [d for loc, txt in text_of(name, data) for d in extract(txt, loc)]
        except Exception as e:  # noqa: BLE001
            skipped.append((name, str(e)[:200]))
            continue
        if not found:
            skipped.append((name, "no definitions found"))
        for d in found:
            sid = hashlib.sha1(f"{name}|{d['term'].lower()}".encode()).hexdigest()[:12]
            classes = _match_classes(onto, d["term"], d["text"])
            doms = d.get("domains") or ([domain] if domain else []) or list(dict.fromkeys(
                x for c in classes for x in onto["classes"][c].get("domains") or []))
            rec = {"id": sid, "term": d["term"], "text": d["text"], "source": name, "location": d["location"],
                   "confidence": d["confidence"], "classes": classes, "domains": doms,
                   "synonyms": d.get("synonyms") or [], "author": author or None, "learned_at": _now()}
            if sid in by_id:
                keep = {k: by_id[sid].get(k) for k in ("status", "promoted_to") if by_id[sid].get(k)}
                by_id[sid].update(rec | keep)
                updated += 1
            else:
                onto["doc_snippets"].append(rec)
                by_id[sid] = rec
                added += 1
            for x in doms:
                if x not in gv.domain_names(onto):
                    gv.upsert_domain(onto, x)
    return {"added": added, "updated": updated, "files": len(files), "skipped": skipped}


def promote_to_page(onto: dict, snippet_id: str, by: str = "", status: str = "draft") -> str:
    """Turn a document snippet into a governed Page (bronze -> governed). Returns the page id."""
    from .. import governance as gv
    s = next((x for x in onto.get("doc_snippets", []) if x["id"] == snippet_id), None)
    if s is None:
        raise KeyError(snippet_id)
    body = (f"# {s['term']}\n\n## What it means\n\n{s['text']}\n\n## Source\n\n"
            f"- {s.get('source')}" + (f" ({s['location']})" if s.get("location") else ""))
    pid = gv.upsert_page(onto, s["term"], body, domains=s.get("domains") or [], owner=by, status=status,
                         links=[f"class:{c}" for c in s.get("classes") or []], provenance=f"document:{s.get('source')}",
                         synonyms=s.get("synonyms") or [], by=by)
    s["status"], s["promoted_to"] = "promoted", f"page:{pid}"
    return pid


def dismiss(onto: dict, snippet_id: str) -> None:
    for s in onto.get("doc_snippets", []):
        if s["id"] == snippet_id:
            s["status"] = "dismissed"
