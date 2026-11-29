"""A tiny stand-in for the Unity Catalog SQL the lineage explorer runs (system.access + information_schema)."""
import re

import pandas as pd

EDGES = [  # source, target, events
    ("fin.bronze.ap_invoices_raw", "fin.silver.ap_invoices", 40),
    ("fin.silver.cost_centers", "fin.semantic.ap_invoices_metrics", 12),
    ("fin.silver.gl_accounts", "fin.semantic.ap_invoices_metrics", 12),
    ("fin.silver.ap_invoices", "fin.semantic.ap_invoices_metrics", 12),
    ("fin.semantic.ap_invoices_metrics", "fin.semantic.v_r06_b1", 5),
    ("fin.silver.ap_invoices", "fin.gold.ap_aging", 30),
]
COLS = [  # source, column, target, column
    ("fin.silver.ap_invoices", "vendor_name", "fin.semantic.ap_invoices_metrics", "vendor_name"),
    ("fin.silver.ap_invoices", "invoice_amount", "fin.semantic.ap_invoices_metrics", "ap_invoiced_amount"),
    ("fin.silver.cost_centers", "region", "fin.semantic.ap_invoices_metrics", "cost_center_region"),
    ("fin.silver.gl_accounts", "account_name", "fin.semantic.ap_invoices_metrics", "account_name"),
    ("fin.semantic.ap_invoices_metrics", "vendor_name", "fin.semantic.v_r06_b1", "Vendor Name"),
    ("fin.semantic.ap_invoices_metrics", "ap_invoiced_amount", "fin.semantic.v_r06_b1", "AP Invoiced Amount"),
    ("fin.bronze.ap_invoices_raw", "vendor", "fin.silver.ap_invoices", "vendor_name"),
]
TABLES = {
    "fin.bronze.ap_invoices_raw": ("MANAGED", [("vendor", "string"), ("amount", "string"), ("doc_id", "string")]),
    "fin.silver.cost_centers": ("MANAGED", [("cost_center_id", "string"), ("cost_center_name", "string"),
                                            ("region", "string")]),
    "fin.silver.gl_accounts": ("MANAGED", [("account_number", "int"), ("account_name", "string"),
                                           ("account_type", "string"), ("statement_line", "string")]),
    "fin.silver.ap_invoices": ("MANAGED", [("ap_document_id", "string"), ("vendor_name", "string"),
                                           ("vendor_category", "string"), ("invoice_date", "date"),
                                           ("due_date", "date"), ("account_number", "int"),
                                           ("cost_center_id", "string"), ("invoice_amount", "decimal(18,2)"),
                                           ("open_amount", "decimal(18,2)"), ("status", "string"),
                                           ("paid_flag", "boolean")]),
    "fin.semantic.ap_invoices_metrics": ("METRIC_VIEW", [("vendor_name", "string"), ("vendor_category", "string"),
                                                         ("cost_center_region", "string"),
                                                         ("account_name", "string"),
                                                         ("ap_invoiced_amount", "decimal(38,2)")]),
    "fin.semantic.v_r06_b1": ("VIEW", [("Vendor Name", "string"), ("AP Invoiced Amount", "decimal(38,2)")]),
    "fin.gold.ap_aging": ("MANAGED", [("vendor_name", "string"), ("bucket", "string"), ("amount", "double")]),
}
TAGS = {"fin.silver.ap_invoices": [("ontology_certification", "draft"), ("domain", "finance")],
        "fin.semantic.ap_invoices_metrics": [("Finance", "")]}


def run(query: str, params=None) -> pd.DataFrame:
    params = params or {}
    vals = [v.lower() for k, v in params.items() if re.fullmatch(r"p\d+", k)]
    q = " ".join(query.split())
    if "system.access.table_lineage" in q:
        up = "lower(target_table_full_name) IN" in q
        down = "lower(source_table_full_name) IN" in q
        rows = [{"src": s, "tgt": t, "src_type": "TABLE", "tgt_type": "TABLE", "events": n,
                 "last_seen": "2026-11-20 10:00:00"}
                for s, t, n in EDGES if (up and t in vals) or (down and s in vals)]
        return pd.DataFrame(rows, columns=["src", "tgt", "src_type", "tgt_type", "events", "last_seen"])
    if "system.access.column_lineage" in q:
        rows = [{"src": s, "scol": sc, "tgt": t, "tcol": tc, "events": 3}
                for s, sc, t, tc in COLS if s in vals and t in vals]
        return pd.DataFrame(rows, columns=["src", "scol", "tgt", "tcol", "events"])
    cat = re.search(r"FROM `([^`]+)`\.information_schema\.(\w+)", q)
    pairs = {(params[k], params["n" + k[1:]]) for k in params if re.fullmatch(r"s\d+", k)}
    wanted = {f"{cat.group(1)}.{s}.{n}" for s, n in pairs}
    if cat.group(2) == "tables":
        return pd.DataFrame([{"s": t.split(".")[1], "n": t.split(".")[2], "table_type": TABLES[t][0],
                              "table_owner": "Finance Data Team", "comment": f"Demo {t}"}
                             for t in wanted if t in TABLES])
    if cat.group(2) == "columns":
        return pd.DataFrame([{"s": t.split(".")[1], "n": t.split(".")[2], "column_name": c, "data_type": ty}
                             for t in sorted(wanted) if t in TABLES for c, ty in TABLES[t][1]])
    if cat.group(2) == "table_tags":
        return pd.DataFrame([{"s": t.split(".")[1], "n": t.split(".")[2], "tag_name": k, "tag_value": v}
                             for t in wanted for k, v in TAGS.get(t, [])],
                            columns=["s", "n", "tag_name", "tag_value"])
    raise AssertionError(q)
