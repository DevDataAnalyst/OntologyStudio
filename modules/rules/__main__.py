"""CLI: python -m modules.rules <metadata file> [-r rules.yaml] [-o out.ossie.yaml] [--report]

Runs a rule set (the built-in one by default) over a metadata file (SAP BO bundle .zip or universe documents,
information_schema columns .csv, studio ontology .yaml or metadata .json) and writes the Ossie model.
"""
from __future__ import annotations

import argparse
import pathlib
import sys

from modules import ossie

from . import adapt, engine
from . import metadata as md


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m modules.rules", description=__doc__.splitlines()[0])
    ap.add_argument("metadata", help="metadata file")
    ap.add_argument("-r", "--rules", help="rule set YAML (default: the built-in set)")
    ap.add_argument("-o", "--out", help="output folder or .yaml file (default: print to stdout)")
    ap.add_argument("--report", action="store_true", help="print rule status, findings and suggestions")
    a = ap.parse_args(argv)
    p = pathlib.Path(a.metadata)
    text = pathlib.Path(a.rules).read_text(encoding="utf-8") if a.rules else engine.default_text()
    try:
        doc, warns = engine.load_rules(text)
    except engine.RuleSetError as e:
        print("Rule set problems:\n" + "\n".join(f"  - {x}" for x in e.problems), file=sys.stderr)
        return 2
    rc = 0
    for meta in md.load_upload(p.name, p.read_bytes()):
        res = engine.run(doc, meta)
        rep = ossie.validate_document(res.ossie)
        rc = rc or (0 if rep.ok else 1)
        if a.out:
            out = pathlib.Path(a.out)
            f = out if out.suffix in (".yaml", ".yml") else out / f"{res.ossie['name']}.ossie.yaml"
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(res.yaml, encoding="utf-8")
            print(f"{f}: {'valid' if rep.ok else rep.headline()}", file=sys.stderr)
        else:
            print(res.yaml)
        if a.report:
            fit = adapt.report(doc, meta, res)
            for w in warns:
                print(f"warning: {w}", file=sys.stderr)
            for r in fit["status"]:
                print(f"  {r['status']:<15} {r['id']:<32} {r['why']}", file=sys.stderr)
            for f_ in res.findings:
                print(f"  [{f_['severity']}] {f_['element']}: {f_['message']}", file=sys.stderr)
            for s in fit["suggestions"]:
                print(f"  suggestion {s['id']}: {s['reason']}", file=sys.stderr)
    return rc


if __name__ == "__main__":
    sys.exit(main())
