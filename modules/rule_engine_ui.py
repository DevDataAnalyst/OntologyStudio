"""
⚙️ Rule Engine tab (Streamlit): pick input metadata, see how the YAML rule set adapts to it, switch rules on and
off, edit them one at a time or as a whole file, take suggested rules, and preview the Apache Ossie model the
rules produce (validated live). The engine itself is modules/rules.
"""
from __future__ import annotations

import hashlib
import json
import pathlib

import pandas as pd
import streamlit as st
import yaml

from modules import ossie
from modules.rules import adapt, engine
from modules.rules import metadata as md

K = "re_"                        # session-state / widget key prefix
VIEWS = ["Rules", "Rule editor", "Variables & types", "Suggestions", "Ossie preview", "Trace", "Rule set YAML"]
STATUS_ICON = {"active": "🟢", "no match": "⚪", "not applicable": "➖", "disabled": "⏸️", "error": "⛔"}
SEV_ICON = {"error": "⛔", "warning": "⚠️", "info": "ℹ️"}
ROOT = pathlib.Path(__file__).resolve().parents[1]
TEMPLATES = {
    "table": {"id": "my-table-rule", "title": "Describe what this rule does", "for": "table",
              "when": {"name": {"matches": "^FACT_"}},
              "then": {"dataset": {"description": "Fact table {{ table.name | words }}"}}},
    "column": {"id": "my-column-rule", "title": "Describe what this rule does", "for": "column",
               "when": {"name": {"ends_with": "_AMT"}},
               "then": {"field": {"datatype": "Decimal", "description": "Amount in C$"}}},
    "join": {"id": "my-join-rule", "title": "Describe what this rule does", "for": "join",
             "when": {"to_table": {"matches": "CALENDAR"}},
             "then": {"relationship": {"name": "{{ join.from_dataset }}_on_date"}}},
    "object": {"id": "my-object-rule", "title": "Describe what this rule does", "for": "object",
               "when": {"kind": "measure", "folder": {"matches": "Revenue"}},
               "then": {"metric": {"name": "{{ object.name | snake }}",
                                   "expression": "{{ object.select | filtered(object.where) | sql }}",
                                   "synonyms": ["{{ object.name }}", "{{ object.folder }}"]}}},
    "model": {"id": "my-model-rule", "title": "Describe what this rule does", "for": "model",
              "then": {"model": {"description": "{{ meta.name }} semantic model"}}},
}


# =========================================================================== state
def _ss():
    return st.session_state


def _text() -> str:
    ss = _ss()
    if K + "text" not in ss:
        ss[K + "text"] = engine.default_text()
    return ss[K + "text"]


def _set_text(text: str, note: str | None = None) -> None:
    ss = _ss()
    ss[K + "text"] = text
    ss[K + "ver"] = ss.get(K + "ver", 0) + 1          # fresh widgets that show the rules
    if note:
        ss[K + "note"] = note


def _set_doc(doc: dict, note: str | None = None) -> None:
    clean = json.loads(json.dumps(doc, default=str))
    _set_text(engine.dump_rules(clean), note)


def _parsed():
    try:
        doc, warns = engine.load_rules(_text())
        return doc, warns, None
    except engine.RuleSetError as e:
        return None, [], e.problems


# =========================================================================== inputs
def _samples() -> list[dict]:
    out = [{"label": "Sample · CNR Finance SAP BO universe (10 reports)", "key": "sample_bo",
            "load": lambda: md.from_bundle(__import__("modules.sapbo.bundle", fromlist=["sample"]).sample())}]
    p = ROOT / "samples" / "retail_star.ontology.yaml"
    if p.exists():
        out.append({"label": "Sample · Retail star schema (catalog model)", "key": "sample_retail",
                    "load": lambda: md.from_ontology(yaml.safe_load(p.read_text(encoding="utf-8")))})
    return out


def _inputs(onto: dict | None, sapbo_sources: list[dict] | None) -> list[dict]:
    ss, items = _ss(), []
    for i, m in enumerate(ss.get(K + "uploads", [])):
        items.append({"label": f"Upload · {m['name']} ({md.KINDS[m['kind']]})", "key": f"up_{i}_{m['name']}",
                      "load": (lambda m=m: m)})
    for s in sapbo_sources or []:
        items.append({"label": f"SAP BO upload · {s['name']}", "key": f"bo_{s.get('sig')}_{s['name']}",
                      "load": (lambda s=s: md.from_bundle(s["bundle"]))})
    if onto is not None:
        name = onto.get("ontology", {}).get("name") or "model"
        sig = hashlib.sha1(json.dumps(sorted(onto.get("classes", {})), default=str).encode()).hexdigest()[:8]
        items.append({"label": f"Open model · {name}", "key": f"onto_{sig}", "load": lambda: md.from_ontology(onto)})
    return items + _samples()


def _upload_box() -> None:
    with st.expander("Upload metadata", expanded=False):
        st.caption("SAP BO extract bundle (.zip) or universe documents (.zip / .pdf), an information_schema.columns "
                   "export (.csv), a studio ontology (.yaml) or metadata JSON in the engine's shape "
                   "(see docs/rules/rule-engine.md).")
        up = st.file_uploader("Metadata file", type=["zip", "pdf", "csv", "json", "yaml", "yml"], key=K + "upfile",
                              label_visibility="collapsed")
        if up is not None and st.button("Read it", key=K + "upread"):
            try:
                metas = md.load_upload(up.name, up.getvalue())
            except Exception as e:  # noqa: BLE001
                st.error(f"Could not read {up.name}: {e}")
                return
            ups = _ss().setdefault(K + "uploads", [])
            ups[:0] = metas
            _ss()[K + "pick"] = 0
            st.rerun()


def _meta(items: list[dict]) -> dict | None:
    ss = _ss()
    labels = [i["label"] for i in items]
    idx = min(ss.get(K + "pick", 0), len(labels) - 1)
    c1, c2 = st.columns([3, 2])
    pick = c1.selectbox("Input metadata", range(len(labels)), index=idx, format_func=labels.__getitem__,
                        key=f"{K}input_{len(labels)}",
                        help="The rules adapt to whatever is picked here: what it holds decides which rules apply.")
    ss[K + "pick"] = pick
    with c2:
        _upload_box()
    item = items[pick]
    cache = ss.setdefault(K + "meta_cache", {})
    if item["key"] not in cache:
        try:
            with st.spinner("Reading metadata …"):
                cache.clear()
                cache[item["key"]] = item["load"]()
        except Exception as e:  # noqa: BLE001
            st.error(f"Could not read this input: {e}")
            return None
    return cache[item["key"]]


# =========================================================================== main
def rule_engine_tab(onto: dict | None = None, sapbo_sources: list[dict] | None = None, open_model=None) -> None:
    """open_model(yaml_text, file_name) -> error or None loads the generated Ossie model into the studio."""
    ss = _ss()
    st.markdown("A **YAML rule set** turns metadata into an **Apache Ossie** model. The rules adapt to the input: "
                "`auto` variables are detected from it, rules for things the input lacks step aside, and rules for "
                "patterns the set misses are suggested. Change anything and the Ossie preview updates.")
    meta = _meta(_inputs(onto, sapbo_sources))
    if meta is None:
        return
    s = md.summary(meta)
    m = st.columns(6)
    m[0].metric("Input", {"sap_bo": "SAP BO", "catalog": "Catalog", "columns_csv": "Columns CSV",
                          "json": "JSON"}[meta["kind"]], help=s["source"])
    m[1].metric("Tables", s["tables"])
    m[2].metric("Columns", s["columns"])
    m[3].metric("Joins", s["joins"])
    m[4].metric("Business objects", s["dimensions"] + s["attributes"] + s["measures"] + s["filters"],
                help=f"{s['dimensions']} dimensions · {s['attributes']} details · {s['measures']} measures · "
                     f"{s['filters']} filters")
    doc, warns, problems = _parsed()
    if problems:
        st.error("The rule set has problems, so nothing was converted. Fix them in **Rule set YAML** or "
                 "**Rule editor**:\n\n" + "\n".join(f"- {p}" for p in problems))
        _yaml_view(None)
        return
    res = engine.run(doc, meta)
    rep = ossie.validate_document(res.ossie)
    fit = adapt.report(doc, meta, res)
    m[5].metric("Ossie", "valid" if rep.ok else f"{len(rep.errors)} errors",
                help="Checked against the official Apache Ossie schema and semantic checks")
    n_act = sum(r["status"] == "active" for r in fit["status"])
    n_na = sum(r["status"] == "not applicable" for r in fit["status"])
    o = res.ossie
    n_metrics = len(o.get("metrics") or []) + sum(len(d.get("metrics") or []) for d in o["datasets"])
    st.caption(f"**{doc['name']}** · {len(doc['rules'])} rules: {n_act} active, {n_na} not applicable to this "
               f"input · output: {len(o['datasets'])} datasets, {sum(len(d['fields']) for d in o['datasets'])} "
               f"fields, {len(o.get('relationships') or [])} relationships, {n_metrics} metrics · "
               f"{len(fit['suggestions'])} suggestion(s)")
    if ss.get(K + "note"):
        st.success(ss.pop(K + "note"))
    for w in warns:
        st.warning(w)
    view = st.segmented_control("View", VIEWS, default="Rules", key=K + "view", label_visibility="collapsed") \
        or "Rules"
    if view == "Rules":
        _rules_view(doc, fit)
    elif view == "Rule editor":
        _editor_view(doc, res, fit)
    elif view == "Variables & types":
        _vars_view(doc, meta, res, fit)
    elif view == "Suggestions":
        _suggest_view(doc, fit)
    elif view == "Ossie preview":
        _preview_view(res, rep, meta, open_model)
    elif view == "Trace":
        _trace_view(res)
    else:
        _yaml_view(doc)


# =========================================================================== views
def _rules_view(doc: dict, fit: dict) -> None:
    st.caption("Tick **on** to switch a rule on or off. Rules run top to bottom per element; a later rule overrides "
               "what an earlier one set. Status shows how each rule fits the input picked above.")
    status = {r["id"]: r for r in fit["status"]}
    rows = [{"on": r.get("enabled", True), "id": r["id"], "for": r["for"], "title": r.get("title", ""),
             "status": f"{STATUS_ICON.get(status[r['id']]['status'], '')} {status[r['id']]['status']}",
             "matched": status[r["id"]]["matched"], "why": status[r["id"]]["why"],
             "only for": ", ".join(r.get("applies_to") or [])} for r in doc["rules"]]
    df = pd.DataFrame(rows)
    ed = st.data_editor(df, hide_index=True, width="stretch", key=f"{K}grid_{_ss().get(K + 'ver', 0)}",
                        disabled=[c for c in df.columns if c != "on"], height=min(38 * (len(rows) + 1), 720),
                        column_config={"on": st.column_config.CheckboxColumn(width="small"),
                                       "matched": st.column_config.NumberColumn(width="small"),
                                       "id": st.column_config.TextColumn(width="medium"),
                                       "title": st.column_config.TextColumn(width="medium"),
                                       "why": st.column_config.TextColumn(width="large")})
    changed = [r for r, on in zip(doc["rules"], ed["on"].tolist()) if bool(on) != bool(r.get("enabled", True))]
    if changed:
        for r in changed:
            r["enabled"] = not r.get("enabled", True)
        _set_doc(doc, "Switched " + ", ".join(f"`{r['id']}` {'on' if r['enabled'] else 'off'}" for r in changed))
        st.rerun()
    by_el = {}
    for r in doc["rules"]:
        by_el.setdefault(r["for"], []).append(r)
    st.caption("Per element kind: " + " · ".join(f"{k}: {len(v)}" for k, v in by_el.items()))


def _editor_view(doc: dict, res, fit: dict) -> None:
    ss = _ss()
    ids = [r["id"] for r in doc["rules"]]
    c1, c2 = st.columns([3, 2])
    sel = c1.selectbox("Rule", ids, index=min(ss.get(K + "edit_idx", 0), len(ids) - 1) if ids else None,
                       format_func=lambda i: f"{i} — {next(r for r in doc['rules'] if r['id'] == i).get('title', '')}",
                       key=f"{K}edit_sel_{ss.get(K + 'ver', 0)}")
    with c2.popover("➕ New rule", use_container_width=True):
        kind = st.selectbox("For", list(TEMPLATES), key=K + "new_kind",
                            help="table · column · join · object (SAP BO business object) · model")
        if st.button("Add a rule from the template", key=K + "new_add", type="primary"):
            r = json.loads(json.dumps(TEMPLATES[kind]))
            base, n = r["id"], 2
            while r["id"] in ids:
                r["id"] = f"{base}-{n}"
                n += 1
            doc["rules"].append(r)
            ss[K + "edit_idx"] = len(doc["rules"]) - 1
            _set_doc(doc, f"Added `{r['id']}` at the end; edit it below.")
            st.rerun()
    if sel is None:
        st.info("The rule set has no rules yet. Add one from a template.")
        return
    i = ids.index(sel)
    ss[K + "edit_idx"] = i
    rule = doc["rules"][i]
    stat = next(r for r in fit["status"] if r["id"] == sel)
    st.markdown(f"{STATUS_ICON.get(stat['status'], '')} **{stat['status']}** · {stat['why']}")
    left, right = st.columns([1.1, 1], gap="medium")
    with left:
        text = st.text_area("Rule YAML", engine.dump_rules(rule), height=360, key=f"{K}rule_{sel}_{ss.get(K + 'ver', 0)}",
                            help="Keys: id, title, enabled, for, applies_to, when, then. See the cheat sheet below.")
        b = st.columns(5)
        if b[0].button("Save", type="primary", key=K + "save", use_container_width=True):
            try:
                new = yaml.safe_load(text)
                if not isinstance(new, dict):
                    raise ValueError("a rule is a YAML mapping")
                trial = dict(doc, rules=doc["rules"][:i] + [new] + doc["rules"][i + 1:])
                engine.load_rules(trial)
            except (ValueError, yaml.YAMLError) as e:
                st.error(f"Not saved: {e}")
            else:
                _set_doc(trial, f"Saved `{new.get('id')}`.")
                st.rerun()
        if b[1].button("⬆ Up", key=K + "up", disabled=i == 0, use_container_width=True):
            doc["rules"][i - 1], doc["rules"][i] = doc["rules"][i], doc["rules"][i - 1]
            ss[K + "edit_idx"] = i - 1
            _set_doc(doc)
            st.rerun()
        if b[2].button("⬇ Down", key=K + "down", disabled=i == len(ids) - 1, use_container_width=True):
            doc["rules"][i + 1], doc["rules"][i] = doc["rules"][i], doc["rules"][i + 1]
            ss[K + "edit_idx"] = i + 1
            _set_doc(doc)
            st.rerun()
        if b[3].button("Copy", key=K + "dup", use_container_width=True):
            r = json.loads(json.dumps(rule))
            r["id"] = f"{rule['id']}-copy"
            while r["id"] in ids:
                r["id"] += "-1"
            doc["rules"].insert(i + 1, r)
            ss[K + "edit_idx"] = i + 1
            _set_doc(doc, f"Copied to `{r['id']}`.")
            st.rerun()
        if b[4].button("Delete", key=K + "del", use_container_width=True):
            doc["rules"].pop(i)
            ss[K + "edit_idx"] = max(0, i - 1)
            _set_doc(doc, f"Deleted `{sel}`.")
            st.rerun()
    with right:
        st.markdown("**What it did to this input**")
        hits = [t for t in res.trace if sel in t["rules"]]
        flags = [f for f in res.findings if f.get("rule") == sel]
        if hits:
            st.dataframe(pd.DataFrame([{"element": f"{t['kind']} {t['element']}", "output": t["output"]}
                                       for t in hits]), hide_index=True, width="stretch", height=300)
        elif not flags:
            st.caption("Nothing yet: it matched no element of this input.")
        for f in flags[:20]:
            st.markdown(f"{SEV_ICON.get(f['severity'], '')} {f['element']}: {f['message']}")
    with st.expander("Cheat sheet: conditions, actions, templates and filters"):
        st.markdown(CHEATSHEET)


def _vars_view(doc: dict, meta: dict, res, fit: dict) -> None:
    st.markdown("**Variables.** `auto` is detected from the input each time it changes. Type a value to pin it "
                "(a list as `A, B`); type `auto` to go back to detection.")
    rows = [{"name": v["name"], "setting": "auto" if v["how"] == "auto" else _fmt(doc["vars"].get(v["name"])),
             "value now": _fmt(v["value"]), "why": v["why"]} for v in fit["vars"]]
    ed = st.data_editor(pd.DataFrame(rows), hide_index=True, width="stretch", num_rows="dynamic",
                        key=f"{K}vars_{_ss().get(K + 'ver', 0)}", disabled=["value now", "why"])
    c = st.columns(2)
    if c[0].button("Apply variables", key=K + "vars_apply", type="primary", use_container_width=True):
        new = {}
        for r in ed.to_dict("records"):
            if not r.get("name") or pd.isna(r.get("name")):
                continue
            val = r.get("setting")
            val = "auto" if val is None or (isinstance(val, float) and pd.isna(val)) else str(val).strip()
            new[str(r["name"]).strip()] = val if val == "auto" else _parse(val)
        doc["vars"] = new
        _set_doc(doc, "Variables updated.")
        st.rerun()
    if c[1].button("Pin what was detected", key=K + "vars_pin", use_container_width=True,
                   help="Freeze the detected values into the rule set, e.g. before sharing it for this source."):
        _set_doc(adapt.pin_vars(doc, meta), "Detected values pinned into the rule set.")
        st.rerun()
    st.divider()
    st.markdown("**Type map.** Raw source type → Ossie DataType. Regular expressions, case-insensitive, first match "
                "wins. `same` keeps a type that is already an Ossie DataType.")
    raw = {}
    for t in meta["tables"]:
        for col in t["columns"]:
            rt = col.get("uc_type") or col.get("type") or "—"
            raw.setdefault(rt, [0, None])
            raw[rt][0] += 1
    tm = pd.DataFrame(doc.get("type_map") or [], columns=["match", "datatype"])
    ted = st.data_editor(tm, hide_index=True, width="stretch", num_rows="dynamic",
                         key=f"{K}types_{_ss().get(K + 'ver', 0)}",
                         column_config={"datatype": st.column_config.SelectboxColumn(
                             options=list(engine.DATATYPES) + ["same"], required=True),
                             "match": st.column_config.TextColumn(width="large", required=True)})
    if st.button("Apply type map", key=K + "types_apply", type="primary"):
        doc["type_map"] = [{"match": str(r["match"]), "datatype": r["datatype"]} for r in ted.to_dict("records")
                           if r.get("match") and not pd.isna(r.get("match"))]
        try:
            engine.load_rules(doc)
        except engine.RuleSetError as e:
            st.error("Not applied: " + "; ".join(e.problems))
        else:
            _set_doc(doc, "Type map updated.")
            st.rerun()
    eng = engine.Engine(doc, {**meta, "tables": [], "objects": [], "joins": []})
    st.markdown("**Raw types in this input**")
    st.dataframe(pd.DataFrame([{"raw type": k, "columns": v[0], "Ossie type": eng.map_type(k) or "— none —"}
                               for k, v in sorted(raw.items(), key=lambda x: -x[1][0])]),
                 hide_index=True, width="stretch")


def _fmt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, list):
        return ", ".join(str(x) for x in v)
    return str(v)


def _parse(s: str):
    if "," in s:
        return [x.strip() for x in s.split(",") if x.strip()]
    if s.lower() in ("true", "false"):
        return s.lower() == "true"
    return s


def _suggest_view(doc: dict, fit: dict) -> None:
    sug = fit["suggestions"]
    if not sug:
        st.success("Nothing to suggest: the rule set covers the patterns found in this input.")
        return
    st.caption("Patterns in this input that the rule set does not handle yet. Add a suggestion to put it in the "
               "rule set (you can edit it afterwards in the Rule editor).")
    if st.button(f"Add all {len(sug)}", key=K + "sug_all"):
        for s in sug:
            _add_suggestion(doc, s)
        _set_doc(doc, f"Added {len(sug)} suggestion(s).")
        st.rerun()
    for s in sug:
        with st.container(border=True):
            c1, c2 = st.columns([4, 1])
            c1.markdown(f"**{s['title']}**  \n{s['reason']}")
            c1.caption("Seen in: " + ", ".join(map(str, s["evidence"])) + (" …" if s["count"] > len(s["evidence"])
                                                                          else ""))
            if c2.button("Add", key=f"{K}sug_{s['id']}", type="primary", use_container_width=True):
                _add_suggestion(doc, s)
                _set_doc(doc, f"Added `{s['id']}`.")
                st.rerun()
            with c1.expander("YAML"):
                st.code(engine.dump_rules(s["rule"] if s.get("rule") else {"type_map": [s["type_map"]]}),
                        language="yaml")


def _add_suggestion(doc: dict, s: dict) -> None:
    if s.get("type_map"):
        doc.setdefault("type_map", []).insert(0, s["type_map"])
    if s.get("rule"):
        doc["rules"].append(dict(s["rule"], suggested=True))


def _preview_view(res, rep, meta: dict, open_model) -> None:
    text = res.yaml
    stem = engine.snake(res.ossie["name"]) or "model"
    c = st.columns(3)
    c[0].download_button("Download Ossie YAML", text, f"{stem}.ossie.yaml", "text/yaml", use_container_width=True,
                         key=K + "dl_ossie")
    if open_model is not None and c[1].button("Open in Ontology Studio", type="primary", use_container_width=True,
                                             key=K + "open", help="Load this model into the network and editors"):
        err = open_model(text, f"{stem}.ossie.yaml")
        if err:
            st.error(err)
        else:
            _ss()["sapbo_hide"] = True
            st.rerun()
    c[2].download_button("Download rule set", _text(), "rules.yaml", "text/yaml", use_container_width=True,
                         key=K + "dl_rules")
    st.markdown(f"**Apache Ossie check:** {'✅ valid' if rep.ok else '⛔ ' + rep.headline()} · "
                f"**rule findings:** {len(res.findings)}")
    rows = [{"": SEV_ICON.get(f.severity, ""), "from": "Ossie check", "where": f.path, "message": f.message}
            for f in rep.findings] + \
           [{"": SEV_ICON.get(f["severity"], ""), "from": f"rule {f.get('rule')}" if f.get("rule") else "engine",
             "where": f["element"], "message": f["message"]} for f in res.findings]
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=min(36 * (len(rows) + 1), 290),
                     column_config={"": st.column_config.TextColumn(width=40),
                                    "message": st.column_config.TextColumn(width="large")})
    st.code(text[:80000], language="yaml")


def _trace_view(res) -> None:
    st.caption("Every input element, what it became and which rules shaped it.")
    df = pd.DataFrame(res.trace)
    if df.empty:
        st.caption("Nothing was converted.")
        return
    kinds = sorted(df["kind"].unique())
    pick = st.multiselect("Kinds", kinds, default=kinds, key=K + "trace_kinds")
    q = st.text_input("Filter", key=K + "trace_q", placeholder="element, output or rule id")
    df = df[df["kind"].isin(pick)]
    df["rules"] = df["rules"].apply(lambda x: ", ".join(x))
    if q:
        mask = df.apply(lambda r: q.lower() in " ".join(map(str, r.values)).lower(), axis=1)
        df = df[mask]
    st.dataframe(df[["kind", "element", "output", "rules"]], hide_index=True, width="stretch", height=520)


def _yaml_view(doc: dict | None) -> None:
    ss = _ss()
    st.caption("The whole rule set. Switching rules on and off or editing them in the other views rewrites this "
               "file (comments are dropped then); download it to keep it, or upload one you saved.")
    text = st.text_area("Rule set YAML", _text(), height=520, key=f"{K}yaml_{ss.get(K + 'ver', 0)}",
                        label_visibility="collapsed")
    c = st.columns(4)
    if c[0].button("Apply", type="primary", key=K + "yaml_apply", use_container_width=True):
        try:
            engine.load_rules(text)
        except engine.RuleSetError as e:
            st.error("Not applied:\n\n" + "\n".join(f"- {p}" for p in e.problems))
        else:
            _set_text(text, "Rule set applied.")
            st.rerun()
    c[1].download_button("Download", _text(), "rules.yaml", "text/yaml", use_container_width=True,
                         key=K + "dl_rules_yaml")
    if c[2].button("Reset to built-in rules", key=K + "reset", use_container_width=True):
        _set_text(engine.default_text(), "Back to the built-in rule set.")
        st.rerun()
    with c[3].popover("Upload rule set", use_container_width=True):
        up = st.file_uploader("Rule set", type=["yaml", "yml"], key=K + "rules_up", label_visibility="collapsed")
        if up is not None and st.button("Use it", key=K + "rules_use"):
            t = up.getvalue().decode("utf-8-sig")
            try:
                engine.load_rules(t)
            except engine.RuleSetError as e:
                st.error("Not loaded:\n\n" + "\n".join(f"- {p}" for p in e.problems))
            else:
                _set_text(t, f"Loaded {up.name}.")
                st.rerun()


CHEATSHEET = """
**Rule** `id` · `title` · `enabled` · `for: table | column | join | object | model` · `applies_to: [sap_bo, catalog,
columns_csv, json]` · `when` · `then`

**when** (all must hold; combine with `any: [...]`, `all: [...]`, `not: {...}`). A key is a property of the element
(`name`, `datatype`, `pk`, `kind` …) or a path (`table.role`, `vars.catalog`). A test is a value (equals), a list
(one of) or a mapping of: `equals` `not_equals` `in` `not_in` `matches` `not_matches` (regex, case-insensitive)
`starts_with` `ends_with` `contains` `exists` `empty` `gt` `gte` `lt` `lte`.

**then** by element:
- table → `dataset {name, source, description, primary_key, synonyms, instructions}`, `metric {scope: dataset, …}`
- column → `field {name, expression, datatype, description, label, is_time, synonyms}`, `primary_key: true`,
  `metric {scope: dataset, …}`
- join → `relationship {name, from, to, from_columns, to_columns}`
- object → `metric {name, expression, description, datatype, synonyms, scope}`, `field {mode: enrich | add | auto,
  …}`, `extension {key, value}`
- model → `model {name, description, instructions, synonyms}`
- any → `flag {severity, message}`, `skip: true`, `stop: true`

**Element properties.** table: `name schema source qualified description kind role mapped primary_key columns
column_count joins_in joins_out dataset` · column: `name type uc_type datatype description pk is_key in_join numeric
position source_name field table` · join: `from_table to_table from_columns to_columns from_dataset to_dataset
cardinality shortcut outer expression` · object: `kind name folder description select where projection aggregation
datatype ossie_type hidden tables table column table_count bare_column bo_functions dataset`.

**Templates** `{{ path | filter | filter(arg) }}`; filters: `lower upper title trim snake camel pascal words
singular strip_prefix(x) strip_suffix(x) replace(a, b) regex_replace(p, r) default(x) join(sep) first last length
list agg datatype dataset filtered(where) sql local_sql`. `sql` rewrites SAP BO `TABLE.COLUMN` references to
`dataset.field` (and resolves @Aggregate_Aware / @Prompt); `local_sql` writes bare field names for a field.
"""
