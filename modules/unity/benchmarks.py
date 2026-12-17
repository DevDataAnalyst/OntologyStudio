"""
Drift detection: benchmark the ontology against your own golden questions over time.

A benchmark question has an expected SQL (or an expected answer). A run asks every question
through the same engine as Ask, executes both queries and compares the result sets. Each run is
kept, so accuracy over time shows whether a model change (new version, new pages, a deprecated
metric) made answers better or worse; regressions name the questions that broke.
"""
from __future__ import annotations

import math
import uuid
from datetime import datetime, timezone
from typing import Callable

from . import ensure


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def add_question(onto: dict, question: str, expected_sql: str = "", expected_answer: str = "",
                 domain: str | None = None, by: str = "") -> str:
    ensure(onto)
    if not question.strip():
        raise ValueError("A benchmark question needs text.")
    qid = uuid.uuid4().hex[:8]
    onto["benchmarks"]["questions"].append({"id": qid, "question": question.strip(), "expected_sql": expected_sql.strip(),
                                            "expected_answer": expected_answer.strip(), "domain": domain or None,
                                            "added_by": by or None, "added_at": now()})
    return qid


def delete_question(onto: dict, qid: str) -> None:
    b = ensure(onto)["benchmarks"]
    b["questions"] = [q for q in b["questions"] if q["id"] != qid]


def from_examples(onto: dict) -> int:
    """Seed benchmark questions from verified examples (thumbs-up Ask answers). Returns how many were added."""
    ensure(onto)
    have = {q["question"].lower() for q in onto["benchmarks"]["questions"]}
    n = 0
    for e in onto.get("examples") or []:
        q, sql = e.get("question"), e.get("sql")
        if q and sql and q.lower() not in have:
            add_question(onto, q, sql, by=e.get("by") or "")
            have.add(q.lower())
            n += 1
    return n


def _norm(v):
    if v is None:
        return None
    if isinstance(v, float):
        return None if math.isnan(v) else round(v, 4)
    try:
        f = float(v)
        return round(f, 4)
    except (TypeError, ValueError):
        return str(v).strip().lower()


def same_result(a, b) -> bool:
    """Two result frames match when they hold the same rows (in any order). Columns are aligned by name when
    both frames use the same names (in any order, case ignored), otherwise by position; values stay tied to
    their column, so swapping two columns' values is a mismatch."""
    if a is None or b is None or a.shape != b.shape:
        return False
    na, nb = [str(c).lower() for c in a.columns], [str(c).lower() for c in b.columns]
    if len(set(na)) == len(na) and sorted(na) == sorted(nb):
        b = b.iloc[:, [nb.index(c) for c in na]]
    ra = sorted(tuple(str(_norm(x)) for x in row) for row in a.itertuples(index=False))
    rb = sorted(tuple(str(_norm(x)) for x in row) for row in b.itertuples(index=False))
    return ra == rb


def run(onto: dict, answer_fn: Callable[[str, str | None], dict], execute: Callable | None,
        label: str = "", by: str = "") -> dict:
    """Ask every benchmark question. answer_fn(question, domain) -> {"sql", "status", "result"};
    execute(sql) -> DataFrame. Stores and returns the run."""
    ensure(onto)
    results = []
    for q in onto["benchmarks"]["questions"]:
        r = {"id": q["id"], "question": q["question"]}
        try:
            a = answer_fn(q["question"], q.get("domain"))
            r["sql"], r["status"] = a.get("sql"), a.get("status")
            got = a.get("result")
            if got is None and execute and a.get("sql"):
                got = execute(a["sql"])
            if q.get("expected_sql") and execute:
                ok = same_result(got, execute(q["expected_sql"]))
            elif q.get("expected_answer") and got is not None:
                ok = q["expected_answer"].strip().lower() in got.to_string().lower()
            else:
                ok = a.get("status") == "ok"
            r["ok"] = bool(ok)
        except Exception as e:  # noqa: BLE001
            r["ok"], r["error"] = False, str(e)[:300]
        results.append(r)
    acc = round(sum(r["ok"] for r in results) / len(results), 3) if results else None
    rec = {"id": uuid.uuid4().hex[:8], "at": now(), "label": label or None, "by": by or None,
           "accuracy": acc, "results": results}
    onto["benchmarks"]["runs"].append(rec)
    del onto["benchmarks"]["runs"][:-50]
    return rec


def drift(onto: dict) -> dict:
    """Compare the last two runs: accuracy change and the questions that regressed / got fixed."""
    runs = ensure(onto)["benchmarks"]["runs"]
    if len(runs) < 2:
        return {"runs": len(runs), "delta": None, "regressed": [], "fixed": []}
    a, b = runs[-2], runs[-1]
    prev = {r["id"]: r["ok"] for r in a["results"]}
    regressed = [r["question"] for r in b["results"] if prev.get(r["id"]) is True and not r["ok"]]
    fixed = [r["question"] for r in b["results"] if prev.get(r["id"]) is False and r["ok"]]
    delta = None if a["accuracy"] is None or b["accuracy"] is None else round(b["accuracy"] - a["accuracy"], 3)
    return {"runs": len(runs), "delta": delta, "regressed": regressed, "fixed": fixed,
            "previous": a["accuracy"], "latest": b["accuracy"]}
