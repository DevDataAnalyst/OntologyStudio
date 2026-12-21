"""
Unity Catalog connector (FR-2, FR-5, FR-19), ported from modules/uc.py.

It reads information_schema across catalogs (keys, comments, cross-catalog foreign keys), profiles
tables with the three-timeout circuit breaker, reads lineage from system.access and mines joins
from system.query.history. All SQL goes through a SqlRunner, so it runs as whichever identity the
connection is set to (ADR-003).
"""
from __future__ import annotations

from modules import uc

from .base import BROWSE, JOIN_OVERLAP, LINEAGE, PROFILE, QUERY_HISTORY, Connector, ScanContext, ScanResult


class UnityCatalogConnector(Connector):
    kind = "unity_catalog"
    label = "Databricks Unity Catalog"
    capabilities = frozenset({BROWSE, PROFILE, LINEAGE, QUERY_HISTORY, JOIN_OVERLAP})

    def __init__(self, run):
        self.run = run

    # browse ------------------------------------------------------------------------------------
    def list_catalogs(self) -> list[str]:
        return uc.list_catalogs(self.run)

    def list_schemas(self, catalog: str) -> list[str]:
        return uc.list_schemas(self.run, catalog)

    def list_tables(self, catalog: str, schema: str) -> list[dict]:
        df = uc.list_tables(self.run, catalog, schema)
        return [{"name": r.table_name, "type": str(r.table_type), "comment": r.comment or None,
                 "full_name": f"{catalog}.{schema}.{r.table_name}"} for r in df.itertuples(index=False)]

    # scan --------------------------------------------------------------------------------------
    @staticmethod
    def selection(request: dict) -> list[str]:
        names = list(request.get("tables") or [])
        for sch in request.get("schemas") or []:           # "catalog.schema" means every table in it
            names.append(sch)
        return names

    def expand(self, names: list[str], cap: int) -> list[str]:
        out: list[str] = []
        for n in names:
            parts = n.split(".")
            if len(parts) == 2:
                out += [t["full_name"] for t in self.list_tables(*parts)]
            elif len(parts) == 3:
                out.append(n)
            else:
                raise ValueError(f"Use catalog.schema or catalog.schema.table, not {n!r}.")
        out = list(dict.fromkeys(out))
        return out[:cap]

    def scan(self, request: dict, options, ctx: ScanContext) -> ScanResult:
        cap = min(int(options.max_tables or uc.MAX_TABLES), uc.MAX_TABLES)
        names = self.selection(request)
        if not names:
            raise ValueError("Pick at least one table or schema.")
        ctx.tick(0.02, "Listing the selected objects")
        fqns = self.expand(names, cap)
        if not fqns:
            raise ValueError("No tables found in the selection, or no permission to see them.")
        notes = []
        if len(fqns) == cap and len(names) > 0:
            notes.append(f"The scan reads at most {cap} tables; the rest of the selection was left out.")
        ctx.tick(0.05, f"Reading {len(fqns)} objects from Unity Catalog")
        ds = uc.extract_objects(self.run, fqns, profile=options.profile, enum_max=options.enum_max,
                                progress=lambda f, m: ctx.tick(0.05 + f * 0.5, m))
        lineage = joins = None
        if options.lineage:
            ctx.tick(0.56, "Reading lineage")
            lineage = uc.read_lineage(self.run, fqns, options.lineage_days)
            ds.warnings += lineage.pop("warnings", [])
        if options.query_history:
            ctx.tick(0.6, "Mining joins from query history")
            qh = uc.read_query_joins(self.run, fqns, options.history_days)
            joins = qh["joins"]
            ds.warnings += qh["warnings"]
            if qh["queries"]:
                notes.append(f"Parsed {qh['queries']} queries, {len(joins)} distinct join pairs.")
        return ScanResult(schema=ds, lineage=lineage, joins=joins, run_sql=self.run,
                          table_ref=lambda t: uc.bq(*t.full_name.split(".")),
                          quote=lambda c: f"`{c}`", notes=notes)
