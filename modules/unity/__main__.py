"""
Ontology as code from the command line (CI / deployment pipelines).

  python -m modules.unity export   MODEL.ossie.yaml OUT_DIR            governed knowledge -> files for git
  python -m modules.unity validate MODEL.ossie.yaml BUNDLE_DIR          CI check; exit 1 on problems
  python -m modules.unity apply    MODEL.ossie.yaml BUNDLE_DIR -o NEW.ossie.yaml
  python -m modules.unity okf      MODEL.ossie.yaml OUT_DIR             OKF 0.3 bundle
  python -m modules.unity rdf      MODEL.ossie.yaml OUT.ttl [--format turtle|xml|json-ld]
  python -m modules.unity push-pages MODEL.ossie.yaml [--dry-run]       Pages -> Databricks Unity Ontology
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

import yaml


def _load(path: str) -> dict:
    from ..ossie import CURRENT_VERSION, load_text, to_ontology, upgrade
    text = pathlib.Path(path).read_text(encoding="utf-8")
    doc, problems = load_text(text, path)
    if doc is None:
        sys.exit("; ".join(p.message for p in problems) or f"Could not read {path}")
    if "classes" in doc and "datasets" not in doc:           # a studio ontology YAML
        return doc
    if str(doc.get("version", "")) != CURRENT_VERSION:
        doc = upgrade(doc)[0][0]
    return to_ontology(doc, path)


def _read_dir(d: str) -> dict[str, str]:
    root = pathlib.Path(d)
    return {str(p.relative_to(root)).replace("\\", "/"): p.read_text(encoding="utf-8")
            for p in root.rglob("*") if p.is_file() and p.suffix in (".md", ".yaml", ".yml")}


def _write_dir(d: str, files: dict[str, str]) -> None:
    root = pathlib.Path(d)
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    print(f"Wrote {len(files)} files to {root}")


def main(argv: list[str] | None = None) -> int:
    from . import databricks as dbx
    from . import interchange as ix
    ap = argparse.ArgumentParser(prog="python -m modules.unity", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("export", "okf"):
        p = sub.add_parser(name)
        p.add_argument("model")
        p.add_argument("out")
    p = sub.add_parser("validate")
    p.add_argument("model")
    p.add_argument("bundle")
    p = sub.add_parser("apply")
    p.add_argument("model")
    p.add_argument("bundle")
    p.add_argument("-o", "--output", required=True)
    p = sub.add_parser("rdf")
    p.add_argument("model")
    p.add_argument("out")
    p.add_argument("--format", default="turtle", choices=["turtle", "xml", "json-ld", "nt"])
    p = sub.add_parser("push-pages")
    p.add_argument("model")
    p.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    onto = _load(a.model)
    if a.cmd == "export":
        _write_dir(a.out, ix.export_bundle(onto))
    elif a.cmd == "okf":
        _write_dir(a.out, ix.export_okf(onto))
    elif a.cmd == "rdf":
        pathlib.Path(a.out).write_text(ix.export_rdf(onto, a.format), encoding="utf-8")
        print(f"Wrote {a.out}")
    elif a.cmd == "validate":
        errs = ix.validate_bundle(onto, _read_dir(a.bundle))
        for e in errs:
            print(f"ERROR {e}")
        print("OK" if not errs else f"{len(errs)} problem(s)")
        return 1 if errs else 0
    elif a.cmd == "apply":
        files = _read_dir(a.bundle)
        errs = ix.validate_bundle(onto, files)
        if errs:
            print("\n".join(f"ERROR {e}" for e in errs))
            return 1
        n = ix.import_bundle(onto, files, trusted=True)
        from ..ossie import dump_yaml, from_ontology
        doc, _ = from_ontology(onto)
        pathlib.Path(a.output).write_text(dump_yaml(doc), encoding="utf-8")
        print(f"Applied {json.dumps(n)} -> {a.output}")
    elif a.cmd == "push-pages":
        rows = dbx.push_pages(onto, dry_run=a.dry_run)
        print(yaml.safe_dump(rows, sort_keys=False))
        return 1 if any(r["action"] == "error" for r in rows) else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
