"""
Normalized concepts → canonical Apache Ossie model (WS4), spec 0.3.0.dev0 (the version Ontology Studio's
validator targets).

Portable parts: datasets (UC source, primary key, fields with Databricks SQL), relationships (many → one,
field arrays), model-level metrics referencing dataset.field.

What Ossie can't say natively rides in `nonportable_extensions` with vendor_name SAP_BO:
  * per element: BO object id, folder, scope (universe / report:<id>), provenance of each property,
    the original BO expression, format, trace (bo → sir → ossie)
  * metrics: kind, components (metric-to-metric composition, since an Ossie metric can't reference another),
    the metric-view form of composed measures, windows (offset / cumulative / trailing), filter
  * model: hierarchies, prompts (parameters), predefined filters, report calculations that stay in BI,
    same-name variants, security inventory, findings summary

Only approved values (EXTRACTED / DERIVED / HUMAN_APPROVED / HUMAN_EDITED) become definitions. LLM proposals
go into the extension as `proposals`, never into description / synonyms.
"""
from __future__ import annotations

import yaml

from . import provenance as pv
from .pdf_import import completeness_note

VERSION = "0.3.0.dev0"
VENDOR = "SAP_BO"
MV_DIALECT = "DATABRICKS_METRIC_VIEW"
CONVERSION_STATUSES = ("Canonical", "SAP_BO extension", "Manual review", "Unsupported", "Not converted")


def _prov(rec: dict | None) -> dict:
    if not rec:
        return {}
    out = {"state": rec.get("state")}
    if rec.get("rule_id"):
        out["rule"] = rec["rule_id"]
    if rec.get("by") and rec["state"] in (pv.HUMAN_APPROVED, pv.HUMAN_EDITED, pv.HUMAN_REJECTED, pv.LLM_PROPOSED):
        out["by"] = rec["by"]
    return out


def _proposal(rec: dict | None):
    if rec and rec.get("state") == pv.LLM_PROPOSED:
        return {"value": rec.get("proposal"), "by": rec.get("by"), "confidence": rec.get("confidence"),
                "prompt_id": rec.get("prompt_id")}
    return None


def _ext(data: dict) -> list[dict]:
    return [{"vendor_name": VENDOR, "data": {k: v for k, v in data.items() if v not in (None, "", [], {})}}]


def _ai(desc_syn: dict | None) -> dict | None:
    syn = pv.approved_value(desc_syn) if desc_syn else None
    return {"synonyms": list(syn)[:10]} if syn else None


def build(c: dict, name: str | None = None) -> dict:
    u = c["universe"]
    datasets = []
    for d in c["datasets"].values():
        fields = []
        for f in d["fields"].values():
            fd = {"name": f["name"], "expression": {"sql": f["expression"]["value"]}}
            if f.get("label") and f.get("role") == "dimension":
                fd["label"] = f["label"]
            desc = pv.approved_value(f.get("description"))
            if desc:
                fd["description"] = desc
            if f.get("datatype"):
                fd["datatype"] = f["datatype"]
            if f.get("is_time"):
                fd["dimension"] = {"is_time": True}
            ai = _ai(f.get("synonyms"))
            if ai:
                fd["ai_context"] = ai
            props = {"expression": _prov(f["expression"]), "description": _prov(f.get("description"))}
            fd["nonportable_extensions"] = _ext({
                "role": f.get("role"), "bo_object": f.get("bo_object"), "folder": f.get("folder"),
                "scope": f.get("scope"), "hidden": f.get("hidden") or None, "format": f.get("format"),
                "original": f["expression"].get("original"), "provenance": props,
                "proposals": {k: p for k, p in (("description", _proposal(f.get("description"))),
                                                ("synonyms", _proposal(f.get("synonyms")))) if p},
                "trace": (f.get("trace") or {}) | {"ossie": f"{d['name']}.{f['name']}"} if f.get("trace") else None})
            fields.append(fd)
        ds = {"name": d["name"], "source": d["source"]["value"]}
        pk = [next((fn for fn, f in d["fields"].items() if f["expression"]["value"] == k), None)
              for k in d["primary_key"]]
        if pk and all(pk):
            ds["primary_key"] = pk
        desc = pv.approved_value(d.get("description"))
        if desc:
            ds["description"] = desc
        ds["fields"] = fields
        ds["nonportable_extensions"] = _ext({
            "role": d["role"]["value"] if d.get("role") else None, "bo_table": d["bo_table"], "kind": d["kind"],
            "alias_of": d.get("alias_of"),
            "provenance": {"source": _prov(d["source"]), "role": _prov(d.get("role")),
                           "description": _prov(d.get("description"))},
            "proposals": {"description": p} if (p := _proposal(d.get("description"))) else None,
            "trace": d["trace"] | {"ossie": d["name"]}})
        datasets.append(ds)

    rels = []
    for r in c["relationships"]:
        rels.append({"name": r["name"], "from": r["from"], "to": r["to"], "from_columns": r["from_columns"],
                     "to_columns": r["to_columns"],
                     "nonportable_extensions": _ext({"cardinality": r["cardinality"]["value"],
                                                     "contexts": r["contexts"],
                                                     "provenance": {"cardinality": _prov(r["cardinality"])},
                                                     "trace": r["trace"] | {"ossie": r["name"]}})})

    metrics = []
    for m in c["metrics"].values():
        expr = m["expression"]["value"]
        if m.get("over_window"):
            e = {"dialects": [{"dialect": MV_DIALECT, "expression": expr}]}
        else:
            e = {"sql": expr}
            if m.get("dialects"):
                e["dialects"] = [{"dialect": k, "expression": v} for k, v in m["dialects"].items()]
        md = {"name": m["name"], "expression": e}
        desc = pv.approved_value(m.get("description"))
        if desc:
            md["description"] = desc
        if m.get("datatype"):
            md["datatype"] = m["datatype"]
        ai = _ai(m.get("synonyms"))
        if ai:
            md["ai_context"] = ai
        md["nonportable_extensions"] = _ext({
            "label": m["label"], "scope": m["scope"], "kind": m["kind"], "components": m.get("components"),
            "mv_expression": m.get("mv_expression"), "window": m.get("window"), "filter": m.get("filter"),
            "datasets": m["datasets"], "format": m.get("format"), "projection": m.get("projection"),
            "reports": m.get("reports"), "bo_object": m.get("bo_object"), "folder": m.get("folder"),
            "original": m["expression"].get("original"),
            "provenance": {"expression": _prov(m["expression"]), "description": _prov(m.get("description"))},
            "proposals": {k: p for k, p in (("description", _proposal(m.get("description"))),
                                            ("synonyms", _proposal(m.get("synonyms")))) if p},
            "trace": (m.get("trace") or {}) | {"ossie": m["name"]}})
        metrics.append(md)

    sec = [f for f in c["findings"] if f["kind"] == "security"]
    doc = {
        "version": VERSION,
        "name": name or (u["name"] or "bo_model").lower().replace(" ", "_"),
        "description": (u.get("description") or "") + f" Generated from SAP BusinessObjects Universe "
                                                         f"'{u['name']}' by Ontology Studio.",
        "datasets": datasets, "relationships": rels, "metrics": metrics,
        "nonportable_extensions": _ext({
            "universe": {"id": u["id"], "cuid": u["cuid"], "name": u["name"], "type": u["type"],
                         "source_dialect": u["dialect"]},
            "extraction_completeness": _completeness(u.get("extraction")),
            "hierarchies": c["hierarchies"], "parameters": c["parameters"],
            "filters": [{"name": f["name"], "label": f["label"], "expression": f["expression"]["value"],
                         "parameters": f["parameters"], "description": pv.approved_value(f["description"])}
                        for f in c["filters"].values()],
            "report_calculations": [x for x in c["report_calcs"] if not x.get("metric") and not x.get("field")],
            "variants": c["variants"],
            "security_inventory": [f["message"] for f in sec],
            "findings": {"total": len(c["findings"]),
                         "by_kind": {k: sum(1 for f in c["findings"] if f["kind"] == k)
                                     for k in dict.fromkeys(f["kind"] for f in c["findings"])}},
        }),
    }
    note = completeness_note(u.get("extraction"))
    if note:
        doc["ai_context"] = {"instructions": note}
    return doc


def _completeness(status: dict | None) -> dict | None:
    """Universe document import status (which layers came in, what is missing) for the SAP_BO extension."""
    if not status:
        return None
    return {"tool": status.get("tool"), "complete": status.get("complete"),
            "layers_found": status.get("layers_found"), "layers_missing": status.get("layers_missing"),
            "files": status.get("files"),
            "warnings": [f"{w['severity']}: {w['message']}" for w in status.get("warnings", [])]}


def conversion_map(sir: dict, concepts: dict, doc: dict) -> dict:
    """Describe where extracted SAP BO artifacts land in the generated Ossie document."""
    rows = []
    datasets = {d["name"]: d for d in doc["datasets"]}
    metrics = {m["name"]: m for m in doc["metrics"]}
    relationships = {r["name"]: r for r in doc["relationships"]}
    extension = doc["nonportable_extensions"][0]["data"]
    extension_filters = {f["name"]: f for f in extension.get("filters", [])}
    extension_calcs = {calc["sir"]: calc for calc in extension.get("report_calculations", [])}
    findings_by_ref: dict[str, list[dict]] = {}
    for finding in concepts["findings"]:
        for ref in finding["subject_refs"]:
            findings_by_ref.setdefault(ref, []).append(finding)

    def add(category, source, normalized, target, status, detail=""):
        rows.append({"category": category, "source": source, "normalized concept": normalized,
                     "Ossie destination": target, "status": status, "detail": detail})

    def gap(ref, fallback):
        findings = findings_by_ref.get(ref, [])
        if not findings:
            return "Manual review", fallback
        status = "Unsupported" if any(f["class"].startswith("Unsupported") for f in findings) else "Manual review"
        detail = " · ".join(dict.fromkeys(f["message"] for f in findings))
        return status, detail

    for table in sir["physical"]["tables"]:
        dataset = next((d for d in concepts["datasets"].values() if d["bo_table"] == table["name"]), None)
        if dataset and dataset["name"] in datasets:
            add("Universe table", f"{table['name']} · {table['sir_id']}", dataset["name"],
                f"datasets.{dataset['name']}", "Canonical",
                f"Source: {dataset['source']['value']}")
        else:
            status, detail = gap(table["sir_id"], "No normalized dataset was produced.")
            add("Universe table", f"{table['name']} · {table['sir_id']}", "—", "—", status, detail)

    for obj in sir["semantic"]["objects"]:
        ref = obj["sir_id"]
        if obj["kind"] in ("dimension", "attribute") and obj.get("field"):
            normalized = obj["field"]
            status, detail = "Canonical", ""
            ds_name, field_name = normalized.split(".", 1)
            if ds_name not in datasets or field_name not in {f["name"] for f in datasets[ds_name]["fields"]}:
                status, detail = gap(ref, "The normalized field is absent from the generated Ossie document.")
            add("Universe object", f"{obj['name']} · {ref}", normalized,
                f"datasets.{ds_name}.fields[{field_name}]", status, detail)
        elif obj["kind"] == "measure" and obj.get("metric"):
            name = obj["metric"]
            status, detail = ("Canonical", "") if name in metrics else gap(
                ref, "The normalized metric is absent from the generated Ossie document.")
            add("Universe object", f"{obj['name']} · {ref}", name, f"metrics[{name}]", status, detail)
        elif obj["kind"] == "filter":
            filter_ = next((f for f in concepts["filters"].values() if f["bo_object"] == ref), None)
            if filter_ and filter_["name"] in extension_filters:
                expression = filter_["expression"]
                if expression.get("state") in (pv.NEEDS_HUMAN, pv.UNSUPPORTED):
                    status = "Manual review"
                    detail = "Preserved as a BO-specific filter, but its expression needs review."
                else:
                    status = "SAP_BO extension"
                    detail = "Preserved as a BO-specific filter; not a canonical Ossie filter."
                target = f"nonportable_extensions.SAP_BO.filters[{filter_['name']}]"
                normalized = filter_["name"]
            else:
                status, detail = gap(ref, "No normalized filter was produced.")
                target, normalized = "—", "—"
            add("Universe object", f"{obj['name']} · {ref}", normalized, target, status, detail)
        else:
            status, detail = gap(ref, "No canonical Ossie element was produced.")
            add("Universe object", f"{obj['name']} · {ref}", "—", "—", status, detail)

    for join in sir["physical"]["joins"]:
        relationship = next((r for r in concepts["relationships"] if r["bo_join"] == join["sir_id"]), None)
        if relationship and relationship["name"] in relationships:
            add("Universe join", f"{join['bo_id']} · {join['sir_id']}", relationship["name"],
                f"relationships[{relationship['name']}]", "Canonical",
                f"Cardinality: {relationship['cardinality']['value']}")
        else:
            status, detail = gap(join["sir_id"], "No Ossie relationship was produced.")
            add("Universe join", f"{join['bo_id']} · {join['sir_id']}", "—", "—", status, detail)

    calcs_by_ref = {calc["sir"]: calc for calc in concepts["report_calcs"]}
    for report in sir["reports"]:
        for variable in report["variables"]:
            calc = calcs_by_ref.get(variable["sir_id"])
            if calc and calc.get("metric"):
                name = calc["metric"]
                status, detail = ("Canonical", "") if name in metrics else gap(
                    variable["sir_id"], "The normalized metric is absent from the generated Ossie document.")
                add("Webi variable", f"{report['bo_id']}/{variable['name']} · {variable['sir_id']}", name,
                    f"metrics[{name}]", status, detail)
            elif calc and calc.get("field"):
                normalized = calc["field"]
                ds_name, field_name = normalized.split(".", 1)
                status = "Canonical"
                detail = ""
                if ds_name not in datasets or field_name not in {
                        f["name"] for f in datasets[ds_name]["fields"]}:
                    status, detail = gap(variable["sir_id"], "The normalized field is absent from Ossie.")
                add("Webi variable", f"{report['bo_id']}/{variable['name']} · {variable['sir_id']}", normalized,
                    f"datasets.{ds_name}.fields[{field_name}]", status, detail)
            elif calc and calc["sir"] in extension_calcs:
                status = "Unsupported" if calc["status"] == "Consumer specific" else "Manual review"
                add("Webi variable", f"{report['bo_id']}/{variable['name']} · {variable['sir_id']}", "—",
                    f"nonportable_extensions.SAP_BO.report_calculations[{calc['name']}]", status,
                    calc.get("reason") or calc["status"])
            else:
                status, detail = gap(variable["sir_id"], "No Ossie element or retained report calculation was produced.")
                add("Webi variable", f"{report['bo_id']}/{variable['name']} · {variable['sir_id']}",
                    "—", "—", status, detail)
        for dp in report["data_providers"]:
            for index, statement in enumerate(dp["statements"], start=1):
                add("Webi SQL", f"{report['bo_id']}/{dp['id']} · statement {index} · {statement['sir_id']}",
                    "Reconciliation input", "Not in Ossie semantic model", "Not converted",
                    "The captured SQL is used as a reconciliation baseline, not exported as an Ossie definition.")

    for prompt in sir["semantic"]["prompts"]:
        normalized = next((p for p in concepts["parameters"] if p["bo_prompt"] == prompt["sir_id"]), None)
        if normalized:
            add("Universe prompt", f"{prompt['name']} · {prompt['sir_id']}", normalized["name"],
                f"nonportable_extensions.SAP_BO.parameters[{normalized['name']}]", "SAP_BO extension",
                "Preserved as a BO-specific parameter.")
        else:
            status, detail = gap(prompt["sir_id"], "No normalized parameter was produced for this extracted prompt.")
            add("Universe prompt", f"{prompt['name']} · {prompt['sir_id']}", "—", "—", status, detail)

    for hierarchy in sir["semantic"]["hierarchies"]:
        normalized = next((h for h in concepts["hierarchies"] if h["sir"] == hierarchy["sir_id"]), None)
        if normalized:
            add("Universe hierarchy", f"{hierarchy['name']} · {hierarchy['sir_id']}", normalized["name"],
                f"nonportable_extensions.SAP_BO.hierarchies[{normalized['name']}]", "SAP_BO extension",
                "Preserved in the vendor extension; not a canonical Ossie hierarchy.")
        else:
            status, detail = gap(hierarchy["sir_id"], "No normalized hierarchy was produced for this extracted item.")
            add("Universe hierarchy", f"{hierarchy['name']} · {hierarchy['sir_id']}", "—", "—", status, detail)

    for security in sir["semantic"]["security"]:
        add("Security profile", f"{security['name']} · {security['sir_id']}", "Inventory only",
            "nonportable_extensions.SAP_BO.security_inventory", "Unsupported",
            "Inventory is preserved, but security enforcement remains a Unity Catalog policy decision.")

    return {"rows": rows, "findings": concepts["findings"]}


def to_yaml(doc: dict) -> str:
    head = ("# Apache Ossie model generated from an SAP BusinessObjects Universe by Ontology Studio.\n"
            "# BO-specific details (provenance, windows, composition, hierarchies, prompts) ride in SAP_BO "
            "nonportable_extensions.\n")
    return head + yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=120)


def validate(doc: dict):
    from modules.ossie import validate_text
    return validate_text(to_yaml(doc), "generated.ossie.yaml")
