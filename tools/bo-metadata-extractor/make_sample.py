#!/usr/bin/env python3
"""
Writes a small, synthetic test folder for the extractor (no SAP data needed):

    <out>/Mini_Sales_bundle.zip      extract bundle: universe "Mini Sales" + 2 Web Intelligence reports
    <out>/Mini_Sales_universe.txt    Universe Designer (UDT) print of the same universe, as text
    <out>/Marketing_BL.txt           IDT Business Layer of a 2nd universe, no Data Foundation
    <out>/Legacy.unv                 a stand-in for a native SAP binary file

Expected result of `python bo_extract.py <out>`: 2 universes (Mini Sales merged from the zip and the UDT text),
4 tables, 4 joins, 2 contexts, 1 conflict ('Revenue'), 1 shared definition ('Sales Amount' = 'Revenue' in Mini
Sales), 1 shared WHERE rule (filter 'Open Orders' = restriction of 'Open Order Amount'), 1 shared calculation used by both reports, Marketing's Data Foundation reported missing, Legacy.unv
inventoried only.

    python make_sample.py sample_folder
"""
import json
import pathlib
import sys
import zipfile

UNIVERSE = {
    "id": "UNX_MINI", "cuid": "AZminiSales000000001", "name": "Mini Sales", "type": "unv",
    "description": "Small sales universe for testing.",
    "connection": {"name": "MINI_ORACLE", "dialect": "oracle", "qualifier": "SALES"},
    "dataFoundation": {
        "tables": [
            {"id": "T_ORDERS", "name": "ORDERS", "type": "table", "qualifier": "SALES",
             "columns": [{"name": "ORDER_ID", "dataType": "NUMBER(10)"}, {"name": "CUSTOMER_ID", "dataType": "NUMBER(10)"},
                         {"name": "ORDER_DATE", "dataType": "DATE"}, {"name": "AMOUNT", "dataType": "NUMBER(12,2)"},
                         {"name": "STATUS", "dataType": "VARCHAR2(10)"}], "primary_key": ["ORDER_ID"]},
            {"id": "T_CUSTOMERS", "name": "CUSTOMERS", "type": "table", "qualifier": "SALES",
             "columns": [{"name": "CUSTOMER_ID", "dataType": "NUMBER(10)"}, {"name": "CUSTOMER_NAME", "dataType": "VARCHAR2(100)"},
                         {"name": "REGION", "dataType": "VARCHAR2(20)"}], "primary_key": ["CUSTOMER_ID"]},
            {"id": "T_BANDS", "name": "AMOUNT_BANDS", "type": "table", "qualifier": "SALES",
             "columns": [{"name": "BAND", "dataType": "VARCHAR2(10)"}, {"name": "LO", "dataType": "NUMBER"},
                         {"name": "HI", "dataType": "NUMBER"}]},
            {"id": "T_BILL_TO", "name": "BILL_TO", "type": "alias", "aliasOf": "CUSTOMERS", "qualifier": "SALES",
             "columns": [{"name": "CUSTOMER_ID", "dataType": "NUMBER(10)"}, {"name": "CUSTOMER_NAME", "dataType": "VARCHAR2(100)"}]},
        ],
        "joins": [
            {"id": "J1", "expression": "ORDERS.CUSTOMER_ID=CUSTOMERS.CUSTOMER_ID", "cardinality": "N-1"},
            {"id": "J2", "expression": "ORDERS.AMOUNT BETWEEN AMOUNT_BANDS.LO AND AMOUNT_BANDS.HI", "cardinality": "N-1"},
            {"id": "J3", "expression": "ORDERS.CUSTOMER_ID=BILL_TO.CUSTOMER_ID", "cardinality": "N-1", "outer": True},
            {"id": "J4", "expression": "CUSTOMERS.REGION=BILL_TO.CUSTOMER_NAME", "cardinality": None, "shortcut": True},
        ],
        "contexts": [
            {"id": "C1", "name": "Orders by customer", "joins": ["J1", "J2"]},
            {"id": "C2", "name": "Orders by bill-to", "joins": ["J3", "J2"]},
        ],
    },
    "businessLayer": {
        "items": [
            {"id": "O_CUST", "type": "Dimension", "path": "Mini Sales\\Customer", "name": "Customer",
             "description": "Customer name.", "select": "CUSTOMERS.CUSTOMER_NAME", "dataType": "String",
             "lov": {"name": "LOV Customer"}},
            {"id": "O_REG", "type": "Dimension", "path": "Mini Sales\\Customer", "name": "Region",
             "description": "Sales region.", "select": "CUSTOMERS.REGION", "dataType": "String"},
            {"id": "O_DATE", "type": "Dimension", "path": "Mini Sales\\Time", "name": "Order Date",
             "description": "Order date.", "select": "ORDERS.ORDER_DATE", "dataType": "Date"},
            {"id": "O_BAND", "type": "Dimension", "path": "Mini Sales\\Orders", "name": "Amount Band",
             "description": "Order size band.", "select": "AMOUNT_BANDS.BAND", "dataType": "String"},
            {"id": "M_REV", "type": "Measure", "path": "Mini Sales\\Measures", "name": "Revenue",
             "description": "Sum of order amounts.", "select": "SUM(ORDERS.AMOUNT)", "projection": "Sum",
             "dataType": "Numeric"},
            {"id": "M_SALES", "type": "Measure", "path": "Mini Sales\\Legacy", "name": "Sales Amount",
             "description": "Old name for revenue.", "select": "sum( orders.amount )", "projection": "Sum",
             "dataType": "Numeric"},
            {"id": "M_OPEN", "type": "Measure", "path": "Mini Sales\\Measures", "name": "Open Order Amount",
             "description": "Amount of open orders.", "select": "SUM(ORDERS.AMOUNT)", "where": "ORDERS.STATUS = 'OPEN'",
             "projection": "Sum", "dataType": "Numeric"},
            {"id": "M_CNT", "type": "Measure", "path": "Mini Sales\\Measures", "name": "Order Count",
             "description": "Number of orders.", "select": "COUNT(DISTINCT ORDERS.ORDER_ID)", "projection": "Sum",
             "dataType": "Numeric"},
            {"id": "F_OPEN", "type": "Filter", "path": "Mini Sales\\Filters", "name": "Open Orders",
             "description": "Only open orders.", "where": "ORDERS.STATUS = 'OPEN'"},
            {"id": "F_REG", "type": "Filter", "path": "Mini Sales\\Filters", "name": "Region Prompt",
             "description": "Asks for regions.",
             "where": "@Select(Customer\\Region) IN @Prompt('Select Region(s):','A','Customer\\Region',multi,constrained,persistent)"},
        ],
        "parameters": [{"id": "P_REG", "name": "Select Region(s):", "dataType": "String", "multi": True,
                        "optional": False, "boundObject": "O_REG"}],
        "hierarchies": [{"id": "H_GEO", "name": "Geography", "levels": ["O_REG", "O_CUST"]}],
        "securityProfiles": [{"id": "S_EAST", "type": "rowRestriction", "name": "East team", "table": "CUSTOMERS",
                              "where": "CUSTOMERS.REGION = 'East'", "groups": ["East sales"]}],
    },
}

SQL = ("SELECT CUSTOMERS.REGION, SUM(ORDERS.AMOUNT) FROM SALES.ORDERS ORDERS, SALES.CUSTOMERS CUSTOMERS "
       "WHERE ORDERS.CUSTOMER_ID=CUSTOMERS.CUSTOMER_ID AND ORDERS.STATUS = 'OPEN' GROUP BY CUSTOMERS.REGION")


def report(rid, name, objects, conditions, variables):
    return {"id": rid, "cuid": f"AZmini{rid}000000000000", "name": name, "folder": "Public Folders/Sales",
            "usage": {"refreshes_90d": 10, "users_90d": 3},
            "dataProviders": [{"id": "DP0", "name": "Query 1", "dataSourceId": "UNX_MINI", "dataSourceType": "unx",
                               "querySpecification": {"resultObjects": objects,
                                                      "filters": {"operator": "And", "conditions": conditions}},
                               "customSql": False, "promptValues": {}, "queryPlan": {"statements": [SQL]}}],
            "variables": variables,
            "reports": [{"id": "RPT1", "name": "Report 1",
                         "blocks": [{"id": "B1", "type": "Table", "axes": ["Region"], "measures": ["Revenue"]}]}]}


SHARE = {"id": "V1", "name": "Share %", "qualification": "Measure", "formula": "=[Revenue]/[Revenue] In Report"}
REPORTS = [
    report("R1", "R1 Open revenue by region", ["O_REG", "M_REV"], [{"predefinedFilter": "F_OPEN"}],
           [SHARE, {"id": "V2", "name": "Big Region", "qualification": "Dimension",
                    "formula": "=If([Revenue] > 1000) Then \"Big\" Else \"Small\""}]),
    report("R2", "R2 Revenue share", ["O_REG", "O_CUST", "M_REV"], [{"predefinedFilter": "F_OPEN"}],
           [{**SHARE, "id": "V9", "name": "Revenue Share"}]),
]

UDT_TEXT = """Universe Designer - universe documentation
General Information
Universe Name: Mini Sales
Connection: MINI_ORACLE
Database engine: Oracle 19c
Classes
Class: Customer
Object: Customer
Qualification: Dimension
Type: Character
Description: Customer name.
Select: CUSTOMERS.CUSTOMER_NAME
Object: Region
Qualification: Dimension
Type: Character
Description: Sales region.
Select: CUSTOMERS.REGION
Class: Measures
Object: Revenue
Qualification: Measure
Type: Number
Description: Sum of order amounts.
Select: SUM(ORDERS.AMOUNT)
Projection function: Sum
Tables
Table: ORDERS
Columns:
ORDER_ID (NUMBER(10))
CUSTOMER_ID (NUMBER(10))
ORDER_DATE (DATE)
AMOUNT (NUMBER(12,2))
STATUS (VARCHAR2(10))
Table: CUSTOMERS
Columns:
CUSTOMER_ID (NUMBER(10))
CUSTOMER_NAME (VARCHAR2(100))
REGION (VARCHAR2(20))
Joins
Join: ORDERS.CUSTOMER_ID=CUSTOMERS.CUSTOMER_ID
Cardinality: n-1
Outer join: No
"""

MARKETING_BL = """Information Design Tool - Business Layer
Business Layer: Marketing
Folder: Campaigns
Dimension: Campaign
Description: Campaign name.
Select: CAMPAIGNS.NAME
Measure: Revenue
Description: Campaign revenue.
Select: SUM(CAMPAIGN_RESULTS.REVENUE)
Projection function: Sum
"""


def main(out: str) -> None:
    d = pathlib.Path(out)
    d.mkdir(parents=True, exist_ok=True)
    manifest = {"bundle_version": "0.1", "source_system": {"type": "sap_bo", "version": "synthetic"},
                "extracted_at": "2026-12-31T00:00:00Z", "extractor": "make_sample.py", "universe": "UNX_MINI",
                "reports": [r["id"] for r in REPORTS]}
    with zipfile.ZipFile(d / "Mini_Sales_bundle.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, indent=2))
        z.writestr("universe.json", json.dumps(UNIVERSE, indent=2))
        for r in REPORTS:
            z.writestr(f"reports/{r['id']}.json", json.dumps(r, indent=2))
    (d / "Mini_Sales_universe.txt").write_text(UDT_TEXT, encoding="utf-8")
    (d / "Marketing_BL.txt").write_text(MARKETING_BL, encoding="utf-8")
    (d / "Legacy.unv").write_bytes(b"\x00\x01SAP-binary-stand-in")
    print(f"Wrote sample folder {d.resolve()}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "sample_folder")
