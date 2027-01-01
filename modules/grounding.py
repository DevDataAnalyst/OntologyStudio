"""
Evidence check for what the LLM proposes ("proof before output", after Ontology Anything by gogoymh, Apache-2.0).

The model may say an item comes from an uploaded document ("provenance": "docs/<file>"). That claim is only
believed when the exact sentence it quotes in "evidence" is found in that document. Then the item keeps a
pointer to where it was found (file, line, quote). Everything that cannot be proven is not dropped: it goes to
onto["held"] with a reason, and the ✅ Review queue lets a person accept or dismiss it.

Policy (see `verdict`):
  descriptions / synonyms   kept as "llm" when the model does not claim a document; held when it claims one
                            and the quote is not there
  value meanings, rules,    definitions people will trust, so they need a quote found in a document;
  metrics                   a metric must also be an aggregate SQL expression
"""
from __future__ import annotations

import datetime as _dt
import difflib
import hashlib
import json
import re
import unicodedata

DEFINITIONS = ("value_meaning", "rule", "metric")     # need evidence from a document
FUZZY_MIN = 0.9                                        # share of the quote's words that must match, in order
MIN_QUOTE_WORDS = 3

REASONS = {
    "no_quote": "says it comes from {file} but quotes nothing from it",
    "unknown_document": "cites {file}, which was not uploaded",
    "quote_not_found": "quotes “{quote}”, which is not in {file}",
    "no_evidence": "is not backed by any uploaded document",
    "too_short": "quotes too little to prove anything (“{quote}”)",
    "not_aggregate": "has SQL that does not aggregate, so it cannot be a metric",
}

SHORT = {"no_quote": "no quote", "unknown_document": "cites a document that was not uploaded",
         "quote_not_found": "quote not in the document", "no_evidence": "no document backs it",
         "too_short": "quote too short", "not_aggregate": "SQL does not aggregate"}

_QUOTES = str.maketrans({"‘": "'", "’": "'", "‚": "'", "‛": "'", "“": '"', "”": '"', "„": '"', "‟": '"',
                         "–": "-", "—": "-", "‐": "-", "‑": "-", "−": "-", "\u00a0": " "})


def norm(text: str) -> str:
    """Lower case, one kind of quote and dash, single spaces; markdown emphasis and table pipes removed."""
    t = unicodedata.normalize("NFKC", str(text or "")).translate(_QUOTES).lower()
    t = re.sub(r"[*_`|>#]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _words(text: str) -> list[str]:
    return [w.strip(".,'-") for w in re.findall(r"[a-z0-9$%.,'-]+", norm(text)) if w.strip(".,'-")]


def _line_of(raw: str, needle_words: list[str]) -> int:
    """1-based line in the raw document where the quote starts (its first two words found together)."""
    head = " ".join(needle_words[:2])
    for i, line in enumerate(raw.splitlines(), 1):
        if head and head in " ".join(_words(line)):
            return i
    first = needle_words[0] if needle_words else ""
    for i, line in enumerate(raw.splitlines(), 1):
        if first and first in _words(line):
            return i
    return 1


def locate(quote: str, text: str) -> dict | None:
    """Where `quote` appears in `text`: {"line", "match": "exact" | "fuzzy", "score"}, or None.
    Exact after normalising case, spacing, quotes and markdown; otherwise fuzzy, when at least 90% of the quote's
    words appear in the same order within a window of the document (small OCR or punctuation differences)."""
    qw, tw = _words(quote), _words(text)
    if len(qw) < MIN_QUOTE_WORDS or not tw:          # one or two words prove nothing
        return None
    if f" {' '.join(qw)} " in f" {' '.join(tw)} ":    # whole words only: "customer" is not in "customers"
        return {"line": _line_of(text, qw), "match": "exact", "score": 1.0}
    n, best, at = len(qw), 0.0, -1
    starts = {w for w in qw[:3]}
    for i, w in enumerate(tw):
        if w not in starts:
            continue
        win = tw[max(0, i - 2): i + n + 3]
        sm = difflib.SequenceMatcher(None, qw, win, autojunk=False)
        score = sum(b.size for b in sm.get_matching_blocks()) / n
        if score > best:
            best, at = score, i
            if best == 1.0:
                break
    if best >= FUZZY_MIN:
        return {"line": _line_of(text, tw[at: at + n]), "match": "fuzzy", "score": round(best, 3)}
    return None


def find(quote: str, docs: dict[str, str], prefer: str | None = None) -> dict | None:
    """Look in the cited document first, then in the others. Returns evidence {file, line, quote, match, score}."""
    order = ([prefer] if prefer in docs else []) + [f for f in docs if f != prefer]
    for f in order:
        hit = locate(quote, docs[f])
        if hit:
            return {"file": f, "quote": str(quote).strip()[:300], **hit}
    return None


def _cited_file(prov: str | None) -> str | None:
    p = str(prov or "")
    m = re.match(r"docs/(.+)", p)
    return m.group(1).strip() if m else None


def verdict(kind: str, item: dict, docs: dict[str, str] | None) -> tuple[bool, str | None, dict | None]:
    """(keep, reason, evidence). kind: class | data_property | object_property | value_meaning | rule | metric."""
    docs = docs or {}
    if kind == "metric":
        from .metric_views import is_aggregate
        if item.get("sql") and not is_aggregate(str(item["sql"])):
            return False, "not_aggregate", None
    cited = _cited_file(item.get("provenance"))
    quote = str(item.get("evidence") or "").strip()
    if cited is None and not quote:
        if kind in DEFINITIONS:
            return False, "no_evidence", None
        return True, None, None                      # a plain LLM description: kept, labelled "llm"
    if not quote:
        return False, "no_quote", None
    if cited and not docs:
        return False, "unknown_document", None
    if len(_words(quote)) < MIN_QUOTE_WORDS:
        return False, "too_short", None
    ev = find(quote, docs, cited)
    if ev:
        return True, None, ev
    if cited and cited not in docs:
        return False, "unknown_document", None
    return False, "quote_not_found", None


def explain(reason: str, item: dict) -> str:
    file = _cited_file(item.get("provenance")) or "a document"
    quote = str(item.get("evidence") or "")
    quote = quote if len(quote) <= 90 else quote[:87] + "…"
    return REASONS.get(reason, reason).format(file=file, quote=quote)


def held_id(kind: str, target: str, item: dict) -> str:
    raw = json.dumps({"k": kind, "t": target, "i": item}, sort_keys=True, default=str)
    return "held_" + hashlib.sha1(raw.encode()).hexdigest()[:12]


def hold(onto: dict, kind: str, target: str, item: dict, reason: str) -> dict:
    """Add an unproven item to onto["held"] (once)."""
    held = onto.setdefault("held", [])
    hid = held_id(kind, target, item)
    for h in held:
        if h["id"] == hid:
            return h
    rec = {"id": hid, "kind": kind, "target": target, "item": item, "reason": reason,
           "why": explain(reason, item), "at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")}
    held.append(rec)
    return rec


def label(kind: str, target: str) -> str:
    return {"class": f"description of {target}", "data_property": f"description of column {target}",
            "object_property": f"description of relationship {target}", "value_meaning": f"code meanings of {target}",
            "rule": f"rule {target}", "metric": f"metric {target}"}.get(kind, f"{kind} {target}")


def accept(onto: dict, held_id_: str, by: str | None = None) -> str | None:
    """A person accepts a held item: it is merged as the LLM proposed it, marked as approved by them."""
    from .llm_enrich import merge_one
    held = onto.get("held") or []
    for h in held:
        if h["id"] == held_id_:
            item = dict(h["item"])
            item["provenance"] = f"{item.get('provenance') or 'llm'}+approved:{by or 'reviewer'}"
            merge_one(onto, h["kind"], h["target"], item)
            held.remove(h)
            return label(h["kind"], h["target"])
    return None


def dismiss(onto: dict, held_id_: str) -> None:
    onto["held"] = [h for h in onto.get("held") or [] if h["id"] != held_id_]


def summary(onto: dict) -> dict:
    """Counts for the UI: what was proven, held, and why."""
    held = onto.get("held") or []
    proven = 0
    for c in (onto.get("classes") or {}).values():
        proven += bool(c.get("evidence"))
        proven += sum(bool(p.get("evidence")) for p in (c.get("data_properties") or {}).values())
    for k in ("rules", "metrics", "value_meanings"):
        proven += sum(bool(x.get("evidence")) for x in onto.get(k) or [])
    reasons: dict[str, int] = {}
    for h in held:
        reasons[h["reason"]] = reasons.get(h["reason"], 0) + 1
    return {"proven": proven, "held": len(held), "reasons": reasons}
