"""
A small in-memory stand-in for a Databricks SQL warehouse.

It answers the information_schema queries the Unity Catalog connector and the Databricks compiler
run, and applies the DDL a deploy sends (volumes, comments, tags, constraints, metric views), so a
scan -> compile -> plan -> apply -> plan cycle can be tested without a workspace.
"""
from __future__ import annotations

import re

import pandas as pd

CAT, SCH = "shop", "sales"

TABLES = {
    "fact_orders": ("MANAGED", [("order_id", "BIGINT"), ("customer_id", "BIGINT"), ("product_id", "BIGINT"),
                                ("order_date", "DATE"), ("amount", "DECIMAL(18,2)"), ("quantity", "INT")]),
    "dim_customer": ("MANAGED", [("customer_id", "BIGINT"), ("customer_name", "STRING"), ("region", "STRING")]),
    "dim_product": ("MANAGED", [("product_id", "BIGINT"), ("product_name", "STRING"), ("category", "STRING")]),
}
PKS = {"fact_orders": ["order_id"], "dim_customer": ["customer_id"], "dim_product": ["product_id"]}
FKS = {"fact_orders": [("fk_cust", ["customer_id"], "dim_customer"), ("fk_prod", ["product_id"], "dim_product")]}


class FakeWarehouse:
    def __init__(self):
        self.objects = {f"{CAT}.{SCH}.{t}": typ for t, (typ, _) in TABLES.items()}
        self.columns = {f"{CAT}.{SCH}.{t}": list(cols) for t, (_, cols) in TABLES.items()}
        self.table_comments: dict[str, str] = {}
        self.column_comments: dict[str, str] = {}
        self.tags: dict[str, dict] = {}
        self.constraints: dict[str, set] = {}
        self.volumes: set[str] = set()
        self.views: dict[str, str] = {}
        self.statements: list[str] = []
        self.fail_on: list[str] = []          # substrings that make a statement fail

    # ------------------------------------------------------------------------------------------ #
    def __call__(self, sql: str, params: dict | None = None) -> pd.DataFrame:
        params = params or {}
        s = " ".join(sql.split())
        low = s.lower()
        if any(f.lower() in low for f in self.fail_on):
            raise RuntimeError(f"[PERMISSION_DENIED] fake failure for: {s[:60]}")
        if low.startswith("select") and "information_schema" in low:
            return self._info(low, params)
        if low.startswith("select") and "system." in low:
            raise RuntimeError("[TABLE_OR_VIEW_NOT_FOUND] system tables are not enabled in the fake")
        if low.startswith("select"):
            raise RuntimeError("profiling is not supported by the fake")
        self.statements.append(sql)
        self._ddl(sql)
        return pd.DataFrame()

    def _names(self, params, prefix="p"):
        return [v for k, v in params.items() if re.fullmatch(rf"{prefix}\d+", k)]

    def _info(self, low: str, params: dict) -> pd.DataFrame:
        names = set(self._names(params))
        sch = params.get("s")
        if "information_schema.catalogs" in low:
            return pd.DataFrame({"catalog_name": [CAT]})
        if "information_schema.schemata" in low:
            return pd.DataFrame({"schema_name": [SCH]})
        if "information_schema.volumes" in low:
            return pd.DataFrame({"volume_name": sorted(self.volumes)})
        if "from `shop`.information_schema.tables" in low:
            rows = [(fq.split(".")[2], typ, self.table_comments.get(fq)) for fq, typ in self.objects.items()
                    if fq.split(".")[1] == sch and (not names or fq.split(".")[2] in names)]
            df = pd.DataFrame(rows, columns=["table_name", "table_type", "comment"])
            if "table_owner" in low:
                df["table_owner"], df["created"], df["last_altered"], df["data_source_format"] = "me", None, None, "DELTA"
            return df
        if "information_schema.columns" in low:
            rows = []
            for fq, cols in self.columns.items():
                t = fq.split(".")[2]
                if fq.split(".")[1] == sch and (not names or t in names):
                    for c, typ in cols:
                        rows.append((t, c, typ, "YES", None, self.column_comments.get(f"{fq}.{c}")))
            return pd.DataFrame(rows, columns=["table_name", "column_name", "full_data_type", "is_nullable",
                                               "column_default", "comment"])
        if "information_schema.table_tags" in low:
            rows = [(fq.split(".")[2], k, v) for fq, tg in self.tags.items() for k, v in tg.items()
                    if not names or fq.split(".")[2] in names]
            return pd.DataFrame(rows, columns=["table_name", "tag_name", "tag_value"])
        if "information_schema.table_constraints tc" in low:      # the connector's key query
            rows = []
            for t, pk in PKS.items():
                if t in names:
                    rows += [(t, f"pk_{t}", "PRIMARY KEY", c, i + 1) for i, c in enumerate(pk)]
            for t, fks in FKS.items():
                if t in names:
                    for cname, cols, _ in fks:
                        rows += [(t, cname, "FOREIGN KEY", c, i + 1) for i, c in enumerate(cols)]
            return pd.DataFrame(rows, columns=["table_name", "constraint_name", "constraint_type", "column_name",
                                               "ordinal_position"])
        if "information_schema.table_constraints" in low:          # the compiler's live-state query
            rows = [(fq.split(".")[2], n) for fq, ns in self.constraints.items() for n in ns]
            return pd.DataFrame(rows, columns=["table_name", "constraint_name"])
        if "information_schema.referential_constraints" in low:
            rows = [(cname, CAT, SCH, f"pk_{ref}") for fks in FKS.values() for cname, _, ref in fks]
            return pd.DataFrame(rows, columns=["constraint_name", "rc", "rs", "rn"])
        if "information_schema.key_column_usage" in low:
            ref = params["n"].removeprefix("pk_")
            return pd.DataFrame({"table_name": [ref] * len(PKS[ref]), "column_name": PKS[ref]})
        raise RuntimeError(f"fake warehouse can't answer: {low[:80]}")

    def _ddl(self, sql: str) -> None:
        s = sql.strip()
        unq = lambda x: ".".join(p.strip("`") for p in x.split("."))  # noqa: E731
        if m := re.match(r"CREATE VOLUME IF NOT EXISTS (\S+)", s):
            self.volumes.add(unq(m.group(1)).split(".")[2].lower())
        elif m := re.match(r"COMMENT ON TABLE (\S+) IS '(.*)'$", s, re.S):
            self.table_comments[unq(m.group(1))] = m.group(2).replace("\\'", "'")
        elif m := re.match(r"ALTER TABLE (\S+) ALTER COLUMN `([^`]+)` COMMENT '(.*)'$", s, re.S):
            self.column_comments[f"{unq(m.group(1))}.{m.group(2)}"] = m.group(3).replace("\\'", "'")
        elif m := re.match(r"ALTER TABLE (\S+) SET TAGS \((.*)\)$", s, re.S):
            pairs = re.findall(r"'([^']*)' = '([^']*)'", m.group(2))
            self.tags.setdefault(unq(m.group(1)), {}).update(dict(pairs))
        elif m := re.match(r"ALTER TABLE (\S+) ADD CONSTRAINT `([^`]+)`", s):
            self.constraints.setdefault(unq(m.group(1)), set()).add(m.group(2).lower())
        elif m := re.match(r"CREATE OR REPLACE VIEW (\S+)\s+WITH METRICS", s):
            fq = unq(m.group(1))
            self.objects[fq] = "METRIC_VIEW"
            self.views[fq] = s
        elif m := re.match(r"DROP VIEW IF EXISTS (\S+)", s):
            fq = unq(m.group(1))
            self.objects.pop(fq, None)
            self.views.pop(fq, None)
        else:
            raise RuntimeError(f"fake warehouse can't run: {s[:80]}")


class FakeFiles:
    def __init__(self):
        self.files: dict[str, str] = {}

    def write(self, path: str, text: str) -> None:
        self.files[path] = text

    def read(self, path: str) -> str | None:
        return self.files.get(path)
