"""
⚙️ Rule Engine: a YAML rule set that turns input metadata into an Apache Ossie model.

    metadata.py   adapters: SAP BO extract bundle / universe documents, the studio's catalog model, an
                  information_schema columns CSV or a metadata JSON -> one normalized metadata shape
    engine.py     the rule language (conditions, actions, templates and filters) and the runner
    adapt.py      dynamic adaptation: `auto` variables resolved from the loaded metadata, per-rule status
                  (active / no match / not applicable) and suggested rules for patterns the set misses
    default.rules.yaml  the built-in rule set

The language is documented in docs/rules/rule-engine.md.
"""
from .adapt import pin_vars, report, suggestions
from .engine import RuleSetError, default_text, dump_rules, load_rules, run
from .metadata import from_bundle, from_columns_csv, from_json, from_ontology, load_upload

__all__ = ["pin_vars", "report", "suggestions", "RuleSetError", "default_text", "dump_rules", "load_rules", "run",
           "from_bundle", "from_columns_csv", "from_json", "from_ontology", "load_upload"]
