"""
The saved format: Apache Ossie YAML, pinned to one version per release (ADR-006).

The engine edits the studio ontology dict in memory; what is stored, diffed and deployed is the
Ossie document, with studio-only details (provenance, suggestions, layout) kept in
nonportable_extensions under the ONTOLOGY_STUDIO vendor, so the round trip is lossless.
"""
from __future__ import annotations

import difflib

from modules import ossie

OSSIE_VERSION = ossie.CURRENT_VERSION          # "0.3.0.dev0" (ADR-006)


class ModelError(ValueError):
    """The model can't be saved or deployed; .report holds the validation findings."""

    def __init__(self, message: str, report: dict | None = None):
        super().__init__(message)
        self.report = report or {}


def report_dict(rep) -> dict:
    return {
        "ok": rep.ok,
        "headline": rep.headline(),
        "version": rep.version,
        "checks": dict(rep.checks),
        "stats": dict(rep.stats),
        "findings": [{"severity": f.severity, "check": f.check, "path": f.path, "line": f.line,
                      "message": f.message, "hint": f.hint} for f in rep.findings],
    }


def to_ossie(onto: dict, include_layout: bool = True) -> tuple[dict, str, list[str]]:
    """Ontology -> (Ossie document, YAML text, conversion notes). Layout is kept (FR-8)."""
    doc, notes = ossie.from_ontology(onto, include_studio=True, include_layout=include_layout)
    return doc, ossie.dump_yaml(doc), notes


def validate_ossie_text(text: str, file_name: str = "model.ossie.yaml") -> dict:
    return report_dict(ossie.validate_text(text, file_name))


def load_ossie_text(text: str, file_name: str = "model.ossie.yaml", allow_errors: bool = False,
                    model_index: int = 0) -> tuple[dict, dict]:
    """Ossie text -> (current-version document, validation report). Older versions are upgraded."""
    rep = ossie.validate_text(text, file_name)
    if rep.document is None or (rep.errors and not allow_errors):
        raise ModelError(rep.headline(), report_dict(rep))
    doc = rep.document
    if rep.profile is not None and rep.profile.wrapped:
        docs, _ = ossie.upgrade(doc)
        doc = docs[min(model_index, len(docs) - 1)]
    elif rep.profile is not None and not rep.profile.current:
        docs, _ = ossie.upgrade(doc)
        doc = docs[0]
    return doc, report_dict(rep)


def from_ossie(text: str, file_name: str = "model.ossie.yaml", allow_errors: bool = False) -> dict:
    doc, _ = load_ossie_text(text, file_name, allow_errors=allow_errors)
    return ossie.to_ontology(doc, file_name)


def diff_text(old: str, new: str, old_name: str = "older", new_name: str = "newer") -> str:
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), old_name, new_name))
