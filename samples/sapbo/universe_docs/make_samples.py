"""
Write synthetic SAP BO universe documents (PDF) from the CNR Finance sample bundle, in the three shapes teams send:

  udt/CNR_Finance_universe.pdf                    Universe Designer print: classes/objects + tables/joins/contexts
  idt/CNR_Finance_Business_Layer.pdf              IDT "Save As" of the .blx
  idt/CNR_Finance_Data_Foundation.pdf             IDT "Save As" of the .dfx
  business_layer_only/Two_universes_BL.pdf        two IDT business layers in one PDF, no data foundation

They are synthetic and only approximate the real layouts (which vary by BO version and print options); the importer
is label-driven so it copes with either. Needs reportlab (dev only):  python samples/sapbo/universe_docs/make_samples.py
"""
from __future__ import annotations

import json
import pathlib
import sys

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer
from xml.sax.saxutils import escape

HERE = pathlib.Path(__file__).resolve().parent
U = json.loads((HERE.parent / "cnr_finance" / "universe.json").read_text(encoding="utf-8"))
ST = getSampleStyleSheet()


def P(text, style="BodyText"):
    return Paragraph(escape(str(text)), ST[style])


def write(path: pathlib.Path, flow, title):
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(path), pagesize=A4, title=title, author="synthetic sample",
                            invariant=1)
    doc.build(flow, onFirstPage=_footer, onLaterPages=_footer)


def _footer(canvas, doc):
    canvas.setFont("Helvetica", 8)
    canvas.drawString(40, 20, f"Page {doc.page}")


def folder_of(it):
    return it["path"].split("\\", 1)[1] if "\\" in it["path"] else ""


def by_id(i):
    return next(x for x in U["businessLayer"]["items"] if x["id"] == i)


# ------------------------------------------------------------------------------------------------ IDT
def idt_business_layer(u, name, with_df_ref=True):
    f = [P(f"Business Layer: {name}.blx", "Title"), P("General Information", "Heading1"),
         P(f"Universe: {name}.unx"), P(f"Description: {u.get('description', '')}")]
    if with_df_ref:
        f += [P(f"Data Foundation: {name}.dfx")]
    f += [P("Connection: CNR_FIN_ORACLE.cnx"), P("Database: Oracle 19c"),
          P("Created with: Information Design Tool 4.3"), P("Business Layer", "Heading1")]
    items = u["businessLayer"]["items"]
    for folder in dict.fromkeys(folder_of(i) for i in items):
        f += [P(f"Folder: {folder}", "Heading2")]
        for it in [i for i in items if folder_of(i) == folder]:
            f += [P(f"{it['type']}: {it['name']}", "Heading3")]
            if it.get("description"):
                f += [P(f"Description: {it['description']}")]
            if it["type"] != "Filter":
                f += [P(f"Data Type: {it.get('dataType', 'String')}")]
                f += [P(f"SELECT: {it.get('select', '')}")]
            if it.get("where"):
                f += [P(f"WHERE: {it['where']}")]
            if it["type"] == "Measure":
                f += [P(f"Projection Function: {it.get('projection', 'Sum')}")]
            if it.get("parent"):
                f += [P(f"Associated Dimension: {by_id(it['parent'])['name']}")]
            f += [P(f"State: {it.get('state', 'Active')}"), Spacer(1, 4)]
    if u["businessLayer"].get("parameters"):
        f += [P("Parameters", "Heading1")]
        for p in u["businessLayer"]["parameters"]:
            f += [P(f"Name: {p['name']}"), P(f"Data Type: {p.get('dataType')}"),
                  P(f"Allow multiple values: {'Yes' if p.get('multi') else 'No'}"),
                  P(f"Default values: {', '.join(map(str, p.get('default', [])))}")]
    if u["businessLayer"].get("hierarchies"):
        f += [P("Navigation Paths", "Heading1")]
        for h in u["businessLayer"]["hierarchies"]:
            f += [P(f"Name: {h['name']}"), P("Objects: " + ", ".join(by_id(x)["name"] for x in h["levels"]))]
    return f


def idt_data_foundation(u, name):
    df = u["dataFoundation"]
    jexpr = {j["id"]: j["expression"] for j in df["joins"]}
    f = [P(f"Data Foundation: {name}.dfx", "Title"), P("General Information", "Heading1"),
         P("Connection: CNR_FIN_ORACLE.cnx"), P("Database: Oracle 19c"), P("Owner: CNR_FIN"),
         P("Tables", "Heading1")]
    for t in df["tables"]:
        head = {"table": "Table", "alias": "Alias Table", "derived": "Derived Table"}[t["type"]]
        f += [P(f"{head}: {t['qualifier'] + '.' if t.get('qualifier') and t['type'] == 'table' else ''}{t['name']}",
                "Heading3")]
        if t.get("aliasOf"):
            f += [P(f"Original Table: {t['aliasOf']}")]
        if t.get("sql"):
            f += [P(f"SQL Expression: {t['sql']}")]
        f += [P("Columns:")]
        f += [P(f"{c['name']} {c.get('dataType') or ''}") for c in t.get("columns", [])]
    f += [PageBreak(), P("Joins", "Heading1")]
    words = {"N-1": "N-1 (many to one)", "1-1": "1-1 (one to one)", "1-N": "1-N (one to many)"}
    for j in df["joins"]:
        f += [P(f"Expression: {j['expression']}"), P(f"Cardinality: {words.get(j.get('cardinality'), 'Unknown')}"),
              P(f"Join Type: {'Left Outer' if j.get('outer') else 'Inner'}{' (shortcut)' if j.get('shortcut') else ''}"),
              Spacer(1, 4)]
    f += [P("Contexts", "Heading1")]
    for c in df["contexts"]:
        f += [P(f"Context: {c['name']}", "Heading3"), P(f"Description: {c.get('description', '')}"),
              P("Joins:")] + [P(jexpr[x]) for x in c["joins"]]
    return f


# ------------------------------------------------------------------------------------------------ UDT
def udt_universe(u, name):
    q = {"Dimension": "Dimension", "Attribute": "Detail", "Measure": "Measure"}
    t = {"Numeric": "Number", "String": "Character", "Date": "Date", "DateTime": "Date", "Boolean": "Number"}
    df, items = u["dataFoundation"], u["businessLayer"]["items"]
    f = [P("Universe Designer - universe documentation", "Title"), P("General Information", "Heading1"),
         P(f"Universe Name: {name}"), P(f"File name: {name.replace(' ', '_')}.unv"),
         P(f"Description: {u.get('description', '')}"), P("Connection: CNR_FIN_ORACLE"),
         P("Database engine: Oracle 19c"), P("Component Descriptions", "Heading1"), P("Classes", "Heading2")]
    for folder in dict.fromkeys(folder_of(i) for i in items):
        f += [P(f"Class: {folder}", "Heading3")]
        for it in [i for i in items if folder_of(i) == folder]:
            if it["type"] == "Filter":
                f += [P(f"Condition: {it['name']}"), P(f"Description: {it.get('description', '')}"),
                      P(f"Where: {it.get('where', '')}"), Spacer(1, 4)]
                continue
            f += [P(f"Object: {it['name']}"), P(f"Qualification: {q[it['type']]}"),
                  P(f"Type: {t.get(it.get('dataType'), 'Character')}"),
                  P(f"Description: {it.get('description', '')}"), P(f"Select: {it.get('select', '')}")]
            if it.get("where"):
                f += [P(f"Where: {it['where']}")]
            if it["type"] == "Measure":
                f += [P(f"Aggregation function: {it.get('projection', 'Sum')}")]
            f += [Spacer(1, 4)]
    f += [PageBreak(), P("Tables", "Heading2")]
    for tb in df["tables"]:
        kind = {"table": "Table", "alias": "Alias", "derived": "Derived Table"}[tb["type"]]
        f += [P(f"{kind}: {tb['name']}", "Heading3")]
        if tb.get("aliasOf"):
            f += [P(f"Alias of: {tb['aliasOf']}")]
        if tb.get("sql"):
            f += [P(f"SQL: {tb['sql']}")]
        f += [P("Columns:")] + [P(f"{c['name']} ({c.get('dataType') or 'Character'})") for c in tb["columns"]]
    f += [P("Joins", "Heading2")]
    for j in df["joins"]:
        f += [P(f"Join: {j['expression']}"), P(f"Cardinality: {(j.get('cardinality') or '').lower() or 'not set'}"),
              P(f"Outer join: {'Yes' if j.get('outer') else 'No'}")]
    jexpr = {j["id"]: j["expression"] for j in df["joins"]}
    f += [P("Contexts", "Heading2")]
    for c in df["contexts"]:
        f += [P(f"Context: {c['name']}", "Heading3"), P("Joins:")] + [P(jexpr[x]) for x in c["joins"]]
    return f


HR = {"description": "Headcount and hires (synthetic).", "businessLayer": {"items": [
    {"type": "Dimension", "path": "HR Headcount\\Employee", "name": "Employee Id", "select": "EMPLOYEE.EMP_ID",
     "dataType": "Numeric", "description": "Personnel number."},
    {"type": "Dimension", "path": "HR Headcount\\Organisation", "name": "Department",
     "select": "DEPARTMENT.DEPT_NAME", "dataType": "String", "description": "Org unit name."},
    {"type": "Measure", "path": "HR Headcount\\Measures", "name": "Headcount",
     "select": "COUNT(DISTINCT EMPLOYEE.EMP_ID)", "dataType": "Numeric", "projection": "Sum",
     "description": "Active employees."},
    {"type": "Filter", "path": "HR Headcount\\Filters", "name": "Active only",
     "where": "EMPLOYEE.STATUS = 'A'", "description": "Active status."}],
    "parameters": [], "hierarchies": []}}


def main(out=HERE):
    out = pathlib.Path(out)
    write(out / "udt" / "CNR_Finance_universe.pdf", udt_universe(U, "CNR Finance"), "CNR Finance universe")
    write(out / "idt" / "CNR_Finance_Business_Layer.pdf", idt_business_layer(U, "CNR Finance"), "BL")
    write(out / "idt" / "CNR_Finance_Data_Foundation.pdf", idt_data_foundation(U, "CNR Finance"), "DF")
    both = idt_business_layer(U, "CNR Finance", with_df_ref=False) + [PageBreak()] + \
        idt_business_layer(HR, "HR Headcount", with_df_ref=False)
    write(out / "business_layer_only" / "Two_universes_BL.pdf", both, "Two business layers")
    return out


if __name__ == "__main__":
    print(main(sys.argv[1] if len(sys.argv) > 1 else HERE))
