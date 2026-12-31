"""
SAP BusinessObjects workspace (Streamlit): the POC flow from an extract bundle to metric views, Power BI
helpers and reconciliation. Rendered by app.py when the source is "SAP BusinessObjects".

Tabs follow the roadmap's workstreams: Extract · Normalize · Enrich · Ossie · Metric views · Power BI · Reconcile.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from modules import rule_engine_ui, sapbo_analyze_ui, sapbo_repo_ui
from modules.sapbo import bundle as bnd
from modules.sapbo import consume, enrich, live, pdf_import, pipeline, recon, to_mv, to_ossie
from modules.sapbo import provenance as pv

KEY = "sapbo"


def sidebar(on_databricks: bool) -> dict:
    """Sidebar inputs for the SAP BO source. Returns the selection; runs the pipeline on click."""
    ss = st.session_state
    mode = st.radio("Extract bundle", ["Synthetic CNR Finance sample", "Upload a bundle (.zip)",
                                       DOCS_MODE, LIVE_MODE],
                    key="sapbo_mode", help="A bundle is what the extractor captured from BusinessObjects: Universe, "
                                           "10 reports with their SQL, and the BO → Unity Catalog table mapping. "
                                           "Universe documents are the PDF/TXT prints of UDT or IDT universes.")
    up = None
    if mode == DOCS_MODE:
        return _docs_sidebar(mode)
    if mode == LIVE_MODE:
        return _live_sidebar(mode, on_databricks)
    if mode == "Upload a bundle (.zip)":
        up = st.file_uploader("Extract bundle", type=["zip"], key="sapbo_zip")
    c1, c2 = st.columns(2)
    st.session_state.setdefault("sapbo_catalog", "cnfinance")     # not value=: the app restores these keys
    st.session_state.setdefault("sapbo_schema", "semantic")
    catalog = c1.text_input("Target catalog", key="sapbo_catalog")
    schema = c2.text_input("Target schema", key="sapbo_schema")
    ss.setdefault("sapbo_rm", True)
    report_metrics = st.checkbox("Include report-level calculations in the metric views",
                                 key="sapbo_rm", help="Off: only Universe measures become governed metrics; "
                                                      "report variables stay in the gap report.")
    loaded = _load_upload(up) if up is not None else []
    if mode == "Upload a bundle (.zip)" and up is None:
        ss.pop("sapbo_zip_sig", None)
    if ss.get("sapbo_zip_note") and up is not None:
        st.info(ss["sapbo_zip_note"])
    pick = None
    if len(loaded) > 1:
        pick = st.selectbox("Universe to convert", [x["name"] for x in loaded], key="sapbo_zip_pick")
    can = mode == "Synthetic CNR Finance sample" or bool(loaded)
    if st.button("Run SAP BO pipeline", type="primary", use_container_width=True, disabled=not can):
        try:
            if mode.startswith("Synthetic"):
                b = bnd.sample()
                _set_sources(mode, [{"name": b["universe"].get("name") or "CNR Finance", "bundle": b,
                                     "sig": "sample"}])
            else:
                b = next(x["bundle"] for x in loaded if pick is None or x["name"] == pick)
            ss[KEY] = pipeline.run(b, catalog, schema, report_metrics)
            ss["sapbo_view"] = True
            ss.pop("sapbo_recon", None)
        except Exception as e:  # noqa: BLE001
            st.error(f"Pipeline failed: {e}")
    if ss.get(KEY) is not None:
        if ss.pop("sapbo_hide", False):
            ss["sapbo_view"] = False
        ss.setdefault("sapbo_view", True)
        st.toggle("Show the SAP BO workspace", key="sapbo_view")
    return {"mode": mode}


AN_SOURCES = "sapbo_an_sources"


def _load_upload(up) -> list[dict]:
    """Read an uploaded .zip once: an extract bundle, or (detected) a zip of universe documents. The result feeds
    🔎 Analyze Metadata straight away, before the pipeline runs."""
    ss = st.session_state
    sig = ("zip", up.name, up.size)
    if ss.get("sapbo_zip_sig") == sig:
        return _sources()
    ss["sapbo_zip_sig"] = sig
    ss["sapbo_zip_note"] = None
    data = up.getvalue()
    out = []
    try:
        b = bnd.load(data)
        out = [{"name": b["universe"].get("name") or up.name, "bundle": b, "sig": sig}]
    except Exception as e:  # noqa: BLE001
        imp = pdf_import.from_files([(up.name, data)])
        out = [{"name": u["name"], "bundle": u["bundle"], "sig": sig} for u in imp["universes"] if u["layers"]]
        if out:
            ss["sapbo_zip_note"] = (f"This zip holds universe documents, not an extract bundle: {len(out)} "
                                    "universe(s) recognised. They are analysed and converted like the Universe "
                                    "documents option.")
        else:
            st.error(f"Not an extract bundle ({e}) and no universe documents recognised.")
    _set_sources("Upload a bundle (.zip)", out)
    ss.pop(KEY, None)
    ss["sapbo_view"] = True
    return out


def _set_sources(mode: str, sources: list[dict]) -> None:
    st.session_state.setdefault(AN_SOURCES, {})[mode] = sources


def loaded_sources() -> list[dict]:
    """Every SAP BO upload currently loaded (any sidebar option), for the ⚙️ Rule Engine input picker."""
    seen, out = set(), []
    for lst in (st.session_state.get(AN_SOURCES) or {}).values():
        for s in lst or []:
            k = (s.get("sig"), s["name"])
            if k not in seen:
                seen.add(k)
                out.append(s)
    return out


def _sources() -> list[dict]:
    """What 🔎 Analyze Metadata shows: the upload of the extract-bundle option picked in the sidebar (for the BO
    server option, the one-universe extract plus every universe of a 📚 repository scan)."""
    ss = st.session_state
    out = list((ss.get(AN_SOURCES) or {}).get(ss.get("sapbo_mode"), []))
    if ss.get("sapbo_mode") == LIVE_MODE:
        names = {s["name"] for s in out}
        out += [s for s in (ss.get(AN_SOURCES) or {}).get(sapbo_repo_ui.SOURCES_KEY, []) if s["name"] not in names]
    return out


DOCS_MODE = "Universe documents (PDF: UDT / IDT)"
LIVE_MODE = "BO server (live, no upload)"
LAYER_ICON = {True: "✅", False: "⛔"}
SHORT = {"missing_data_foundation": "Data Foundation PDF missing: no joins or table definitions, so no "
                                    "relationships. Add it, or convert anyway (details in 1 · Extract).",
         "missing_business_layer": "Business Layer PDF missing: no dimensions, measures or filters. Add it, or "
                                   "convert anyway (details in 1 · Extract).",
         "udt_no_tables": "This UDT print has no Tables/Joins section: reprint with them included.",
         "nothing_found": "No universe content recognised."}


def _targets():
    c1, c2 = st.columns(2)
    st.session_state.setdefault("sapbo_catalog", "cnfinance")     # not value=: the app restores these keys
    st.session_state.setdefault("sapbo_schema", "semantic")
    catalog = c1.text_input("Target catalog", key="sapbo_catalog")
    schema = c2.text_input("Target schema", key="sapbo_schema")
    return catalog, schema


def _docs_sidebar(mode: str) -> dict:
    """Universe PDFs/TXT from Designer (UDT, one document) or IDT (Business Layer + Data Foundation per universe)."""
    ss = st.session_state
    files = st.file_uploader("Universe documents", type=["pdf", "txt", "html", "htm", "zip"],
                             accept_multiple_files=True,
                             key="sapbo_docs",
                             help="UDT (.unv): one Designer print per universe with classes/objects and "
                                  "tables/joins. IDT (.unx): two documents per universe, the Business Layer and "
                                  "the Data Foundation ('Save As' PDF in IDT). Drop all of them at once; they are "
                                  "grouped by universe automatically.")
    map_up = st.file_uploader("Optional: BO table → Unity Catalog mapping (CSV: bo_table,uc_table)", type=["csv"],
                              key="sapbo_docs_map")
    catalog, schema = _targets()
    if not files:
        _set_sources(mode, [])
        st.caption("Tip: the repo has synthetic examples in samples/sapbo/universe_docs (UDT, IDT pair, and a "
                   "Business-Layer-only PDF with two universes).")
        return {"mode": mode}
    sig = tuple((f.name, f.size) for f in files) + ((map_up.name, map_up.size) if map_up else ())
    overrides = ss.setdefault("sapbo_docs_overrides", {})
    if ss.get("sapbo_docs_sig") != sig:
        ss["sapbo_docs_sig"], ss["sapbo_docs_overrides"] = sig, {}
        overrides = ss["sapbo_docs_overrides"]
    mapping = pdf_import.read_mapping_csv(map_up.getvalue().decode("utf-8-sig")) if map_up else None
    imp = pdf_import.from_files([(f.name, f.getvalue()) for f in files], overrides, mapping)
    ss["sapbo_doc_import"] = imp
    for e in imp["errors"]:
        st.error(f"{e['file']}: {e['error']}")
    for u in imp["universes"]:
        bl, dfl = pdf_import.BUSINESS in u["layers"], pdf_import.FOUNDATION in u["layers"]
        st.markdown(f"**{u['name']}** · {u['tool']} · {LAYER_ICON[bl]} Business Layer · {LAYER_ICON[dfl]} "
                    f"Data Foundation")
        for w in u["warnings"]:
            if w["severity"] == "error":
                st.error(SHORT.get(w["code"], w["message"]), icon="⛔")
    with st.expander("Documents and grouping", expanded=any(not u["complete"] for u in imp["universes"])):
        df = pd.DataFrame([{"file": r["file"], "part": f"{r['part']}/{r['parts_in_file']}",
                            "tool": r["tool"], "layers": ", ".join(r["layers"]) or "none",
                            "universe": r["universe"], "paired by": r["paired_by"]} for r in imp["documents"]])
        if not df.empty:
            edited = st.data_editor(df, hide_index=True, use_container_width=True, key="sapbo_docs_editor",
                                    disabled=["file", "part", "tool", "layers", "paired by"])
            st.caption("Edit **universe** to regroup documents, e.g. to pair a Data Foundation with its Business "
                       "Layer by hand.")
            new = {f"{r['file']}#{r['part']}": e for r, e in zip(imp["documents"], edited["universe"])
                   if e and e != r["universe"]}
            if new:
                overrides.update(new)
                st.rerun()
        st.download_button("Download import report (Markdown)", pdf_import.report_md(imp),
                           "universe_import_report.md", "text/markdown", use_container_width=True)
    names = [u["name"] for u in imp["universes"] if u["layers"]]
    _set_sources(mode, [{"name": u["name"], "bundle": u["bundle"],
                         "sig": ("docs", sig, tuple(sorted(overrides.items())))}
                        for u in imp["universes"] if u["layers"]])
    if not names:
        st.warning("No universe content was recognised in these documents.")
        return {"mode": mode}
    pick = st.selectbox("Universe to convert", names, key="sapbo_docs_pick")
    if st.button("Run SAP BO pipeline", type="primary", use_container_width=True):
        u = next(x for x in imp["universes"] if x["name"] == pick)
        try:
            ss[KEY] = pipeline.run(u["bundle"], catalog, schema, True)
            ss["sapbo_view"] = True
            ss.pop("sapbo_recon", None)
        except Exception as e:  # noqa: BLE001
            st.error(f"Pipeline failed: {e}")
    if len(names) > 1:
        st.download_button("Download every universe as Ossie YAML (.zip)", _all_ossie_zip(imp, catalog, schema),
                           "universes_ossie.zip", "application/zip", use_container_width=True)
    if ss.get(KEY) is not None:
        ss.setdefault("sapbo_view", True)
        st.toggle("Show the SAP BO workspace", key="sapbo_view")
    return {"mode": mode}


def _env(name: str, default: str = "") -> str:
    import os
    return os.getenv(name, default)


def _live_sidebar(mode: str, on_databricks: bool) -> dict:
    """Pull a universe and its Webi documents straight from the BO server (REST), optionally adding the Semantic
    Layer SDK extract (Data Foundation + object SQL) from a Unity Catalog Volume or folder. No zip to upload."""
    ss = st.session_state
    url = st.text_input("BO RESTful web services URL", value=_env("BO_REST_URL"), key="sapbo_live_url",
                        placeholder="https://bo.example.com:6405/biprws",
                        help="The app must reach this host. In Databricks Apps that usually needs the "
                             "workspace's network egress to allow it.")
    c1, c2 = st.columns(2)
    user = c1.text_input("BO user", value=_env("BO_USER"), key="sapbo_live_user")
    pwd = c2.text_input("Password", value=_env("BO_PASSWORD"), type="password", key="sapbo_live_pwd",
                        help="Or set BO_PASSWORD from a Databricks secret in app.yaml.")
    c1, c2 = st.columns(2)
    env_auth = _env("BO_AUTH", "secEnterprise")
    auth = c1.selectbox("Authentication", live.AUTH_TYPES, key="sapbo_live_auth",
                        index=live.AUTH_TYPES.index(env_auth) if env_auth in live.AUTH_TYPES else 0)
    verify = c2.checkbox("Verify TLS", value=_env("BO_VERIFY_TLS", "true").lower() != "false",
                         key="sapbo_live_verify")
    if st.button("Connect and list universes", use_container_width=True, key="sapbo_live_connect"):
        try:
            c = live.Client(url, verify=verify)
            c.logon(user, pwd, auth)
            ss["sapbo_live_unis"] = c.universes()
            c.logoff()
            if not ss["sapbo_live_unis"]:
                st.warning("Connected, but this user sees no universes.")
        except Exception as e:  # noqa: BLE001
            ss.pop("sapbo_live_unis", None)
            st.error(f"Couldn't connect: {e}")
    sapbo_repo_ui.sidebar_panel(url, user, pwd, auth, verify, on_databricks, read_sdk=_read_sdk, env=_env)
    repo_srcs = sapbo_repo_ui.sources()
    _set_sources(sapbo_repo_ui.SOURCES_KEY, repo_srcs)
    if repo_srcs:
        pick_r = st.selectbox("Convert a universe from the scan", [x["name"] for x in repo_srcs],
                              key="sapbo_repo_convert")
        cat_r, sch_r = ss.get("sapbo_catalog") or "cnfinance", ss.get("sapbo_schema") or "semantic"
        st.caption(f"Converts into {cat_r}.{sch_r} (change the target catalog and schema below).")
        if st.button("Run SAP BO pipeline on it", use_container_width=True, key="sapbo_repo_run"):
            try:
                ss[KEY] = pipeline.run(next(x["bundle"] for x in repo_srcs if x["name"] == pick_r), cat_r, sch_r,
                                       True)
                ss["sapbo_view"] = True
                ss.pop("sapbo_recon", None)
            except Exception as e:  # noqa: BLE001
                st.error(f"Pipeline failed: {e}")
    unis = ss.get("sapbo_live_unis") or []
    if not unis:
        _set_sources(mode, [])
        st.caption("Needs BI 4.2 SP5+ or 4.3 (RESTful web services on, usually port 6405 or 8080). See "
                   "docs/sapbo/live-extraction.md.")
        if repo_srcs:
            _targets()
        if ss.get(KEY) is not None:
            ss.setdefault("sapbo_view", True)
            st.toggle("Show the SAP BO workspace", key="sapbo_view")
        return {"mode": mode}
    labels = {f"{u['name']} ({u['type']}, id {u['id']})": u for u in unis}
    pick = labels[st.selectbox("Universe", list(labels), key="sapbo_live_pick")]
    with st.expander("Extraction options", expanded=False):
        inc = st.checkbox("Include Web Intelligence documents built on it", value=True, key="sapbo_live_reps")
        c1, c2 = st.columns(2)
        max_r = c1.number_input("Max documents", 1, 500, 25, key="sapbo_live_maxr", disabled=not inc)
        rfilter = c2.text_input("Name contains", key="sapbo_live_rfilter", disabled=not inc)
        sdk_path = st.text_input("Semantic Layer SDK extract (optional)", value=_env("BO_SDK_EXTRACT"),
                                 key="sapbo_live_sdk",
                                 placeholder="/Volumes/main/sapbo/extracts/CNR_Finance/universe.json",
                                 help="universe.json written by tools/sapbo-sl-extractor (Data Foundation + "
                                      "object SQL), or the Starschema extractor's JSON. A folder is read as "
                                      "<folder>/<universe name>/universe.json.")
        c1, c2 = st.columns(2)
        dialect = c1.selectbox("Source SQL dialect", ["", "oracle", "tsql", "teradata", "postgres", "mysql",
                                                      "snowflake", "bigquery", "hana"], key="sapbo_live_dialect",
                               help="Empty: from the SDK extract, else Oracle.")
        target = c2.text_input("Map BO tables to schema", key="sapbo_live_target", placeholder="cnfinance.silver",
                               help="Each BO table becomes <this schema>.<table name in lower case>. Empty: "
                                    "placeholder sources you can fix later.")
    catalog, schema = _targets()
    if st.button("Extract from BO", use_container_width=True, key="sapbo_live_extract"):
        try:
            sdk = _read_sdk(sdk_path, pick["name"], on_databricks) if sdk_path.strip() else None
            c = live.Client(url, verify=verify)
            c.logon(user, pwd, auth)
            box = st.status("Extracting from BusinessObjects…", expanded=False)
            try:
                b = live.extract(c, pick, include_reports=inc, max_reports=int(max_r), report_filter=rfilter,
                                 sdk=sdk, dialect=dialect, target_schema=target.strip() or None,
                                 progress=lambda m: box.write(m))
            finally:
                c.logoff()
            box.update(label=f"Extracted {b['universe']['name']}: {len(b['universe']['businessLayer']['items'])} "
                             f"objects, {len(b['universe']['dataFoundation'].get('tables', []))} tables, "
                             f"{len(b['reports'])} documents", state="complete")
            ss["sapbo_live_bundle"] = b
            ss.pop(KEY, None)
        except Exception as e:  # noqa: BLE001
            st.error(f"Extraction failed: {e}")
    b = ss.get("sapbo_live_bundle")
    if not b:
        _set_sources(mode, [])
        return {"mode": mode}
    sig = ("live", b["manifest"]["extracted_at"], b["universe"]["id"])
    _set_sources(mode, [{"name": b["universe"]["name"], "bundle": b, "sig": sig}])
    for w in b["manifest"]["document_import"]["warnings"]:
        if w["severity"] == "error":
            st.warning(SHORT_LIVE.get(w["code"], w["message"]), icon="⚠️")
    st.download_button("Download this extract as a bundle (.zip)", bnd.to_zip(b),
                       f"{b['universe']['name']}_bundle.zip", "application/zip", use_container_width=True,
                       help="For audit or to rerun offline; not needed to continue.")
    if st.button("Run SAP BO pipeline", type="primary", use_container_width=True, key="sapbo_live_run"):
        try:
            ss[KEY] = pipeline.run(b, catalog, schema, True)
            ss["sapbo_view"] = True
            ss.pop("sapbo_recon", None)
        except Exception as e:  # noqa: BLE001
            st.error(f"Pipeline failed: {e}")
    if ss.get(KEY) is not None:
        ss.setdefault("sapbo_view", True)
        st.toggle("Show the SAP BO workspace", key="sapbo_view")
    return {"mode": mode}


SHORT_LIVE = {"missing_data_foundation": "No Data Foundation: BO REST doesn't expose tables and joins. Add the "
                                         "SDK extract under Extraction options for relationships."}


def _read_sdk(path: str, universe_name: str, on_databricks: bool) -> dict:
    """SDK extract from a /Volumes path or a local path; a folder means <folder>/<universe>/universe.json."""
    from modules import store
    p = path.strip().rstrip("/")
    token = None
    if on_databricks:
        from modules.db_connection import get_user_token
        token = get_user_token()
    cands = [p] if p.lower().endswith(".json") else \
        [f"{p}/{live._display_name(universe_name)}/universe.json", f"{p}/universe.json"]
    for c in cands:
        text = store.read_or_none(c, token)
        if text:
            return live.read_sdk(text)
    raise live.BOError(f"No SDK extract at {' or '.join(cands)}.")


def _all_ossie_zip(imp: dict, catalog: str, schema: str) -> bytes:
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for u in imp["universes"]:
            if not u["layers"]:
                continue
            res = pipeline.run(u["bundle"], catalog, schema, True)
            stem = res["ossie"]["name"]
            z.writestr(f"{stem}.ossie.yaml", res["ossie_yaml"])
            z.writestr(f"{stem}_gap_report.md", res["gap_report"])
        z.writestr("import_report.md", pdf_import.report_md(imp))
    return buf.getvalue()


def _doc_import_panel(sir: dict) -> None:
    ext = sir["universe"].get("extraction")
    if not ext:
        return
    if ext.get("source") == "live":
        st.markdown(f"**Extracted live from {ext.get('server') or 'the BO server'}**")
    else:
        st.markdown(f"**Built from {ext['tool']} universe documents:** {', '.join(ext['files'])}")
    c = st.columns(2)
    c[0].markdown("Layers found: " + (", ".join(ext["layers_found"]) or "none"))
    c[1].markdown("Missing: " + (", ".join(ext["layers_missing"]) or "nothing"))
    show = {"error": st.error, "warning": st.warning, "info": st.info}
    for w in ext["warnings"]:
        show.get(w["severity"], st.info)(w["message"])
    if ext.get("source") != "live":
        st.caption("No Web Intelligence reports come with universe documents, so report coverage, report "
                   "calculations and reconciliation stay empty.")


def _df(rows, cols=None):
    df = pd.DataFrame(rows)
    if cols and not df.empty:
        df = df[[c for c in cols if c in df.columns]]
    return df


def _state(rec):
    return (rec or {}).get("state", "")


def workspace(open_in_studio, run_sql=None, on_databricks: bool = False, open_rules_model=None) -> None:
    ss = st.session_state
    res = ss.get(KEY)
    st.title("SAP BusinessObjects → Ossie → Metric views")
    sources = _sources()
    has_repo = ss.get("sapbo_mode") == LIVE_MODE and sapbo_repo_ui.inventory() is not None
    if res is None and (sources or has_repo):
        st.caption("Your BO metadata is loaded. Explore its metadata below, then **Run SAP BO pipeline** above "
                   "for the conversion steps (Extract · Normalize · Enrich · Ossie · Metric views · Power BI · "
                   "Reconcile).")
        names = (["📚 Repository"] if has_repo else []) + ["🔎 Analyze Metadata", "⚙️ Rule Engine"]
        tabs = st.tabs(names)
        if has_repo:
            with tabs[0]:
                sapbo_repo_ui.repo_tab(run_sql)
            tabs = tabs[1:]
        with tabs[0]:
            sapbo_analyze_ui.analyze_tab(sources)
        with tabs[1]:
            rule_engine_ui.rule_engine_tab(None, sources, open_rules_model)
        st.stop()
    if res is None:
        tab_start, tab_rules = st.tabs(["🏠 Get started", "⚙️ Rule Engine"])
        with tab_rules:
            rule_engine_ui.rule_engine_tab(None, None, open_rules_model)
        tab_start.markdown(
            "Pick an **extract bundle** above and **Run SAP BO pipeline**. The synthetic *CNR Finance* "
            "Universe (10 Web Intelligence reports over the `cnfinance` catalog) is built in, so every step works "
            "without a BusinessObjects server.\n\n"
            "The pipeline parses the Universe and the report SQL, normalizes them into datasets, relationships, "
            "fields and metrics, reports every gap instead of guessing, lets an LLM *propose* missing descriptions "
            "for human review, generates a canonical **Apache Ossie** model and converts it into **Databricks "
            "metric views**, with Power BI helpers and reconciliation queries.")
        st.stop()
    sir, c, cov, mvr = res["sir"], res["concepts"], res["coverage"], res["mv"]
    m = st.columns(6)
    m[0].metric("Extraction coverage", f"{cov['pct']}%" if sir["reports"] else "n/a",
                help="Required artifacts captured (target ≥95%)" if sir["reports"] else
                "Coverage is measured against what the reports need; this bundle has no reports.")
    m[1].metric("Datasets", len(c["datasets"]))
    m[2].metric("Metrics", len(c["metrics"]))
    m[3].metric("Findings", len(c["findings"]))
    m[4].metric("Ossie", "valid" if res["ossie_validation"]["ok"] else "errors")
    m[5].metric("Metric views", len(mvr["views"]))
    tabs = st.tabs(["🔎 Analyze Metadata", "⚙️ Rule Engine", "1 · Extract", "2 · Normalize", "3 · Enrich",
                    "4 · Ossie", "5 · Metric views", "6 · Power BI", "7 · Reconcile"]
                   + (["📚 Repository"] if has_repo else []))
    if has_repo:
        with tabs[-1]:
            sapbo_repo_ui.repo_tab(run_sql)
    with tabs[0]:
        sapbo_analyze_ui.analyze_tab(sources)
    with tabs[1]:
        rule_engine_ui.rule_engine_tab(None, sources, open_rules_model)
    tabs = [tabs[0], *tabs[2:]]
    with tabs[1]:
        _extract_tab(res)
    with tabs[2]:
        _normalize_tab(res)
    with tabs[3]:
        _enrich_tab(res, on_databricks)
    with tabs[4]:
        _ossie_tab(res, open_in_studio)
    with tabs[5]:
        _mv_tab(res)
    with tabs[6]:
        _pbi_tab(res)
    with tabs[7]:
        _recon_tab(res, run_sql)


def _extract_tab(res):
    sir, cov = res["sir"], res["coverage"]
    u = sir["universe"]
    st.subheader(f"Universe {u['name']} ({u['type']}, source dialect {u['dialect'] or 'generic SQL'})")
    _doc_import_panel(sir)
    st.caption(" · ".join(f"{k}: {v}" for k, v in (sir.get("extraction_methods") or {}).items()))
    if not sir["reports"]:
        st.markdown("**Business objects as extracted**")
        st.dataframe(_df([{"id": o["bo_id"], "type": o["kind"], "folder": o["folder"], "name": o["name"],
                           "select": o["select"], "where": o.get("where")} for o in sir["semantic"]["objects"]]),
                     hide_index=True, use_container_width=True, height=300)
        st.markdown("**BO table → Ossie source**")
        st.dataframe(_df([{"bo_table": k, "source": v.get("uc_table") or "— not mapped —"}
                          for k, v in sir["mapping"].items()]), hide_index=True, use_container_width=True)
        return
    st.markdown(f"**{cov['captured']} of {cov['required']}** artifacts the selected reports need were captured "
                f"(**{cov['pct']}%**, target ≥95% {'met ✅' if cov['target_met'] else 'not met ⚠️'}). "
                "Coverage counts only what the reports need, not total metadata volume.")
    c1, c2 = st.columns(2)
    c1.dataframe(_df([{"type": k, **v} for k, v in cov["by_type"].items()]), hide_index=True, use_container_width=True)
    c2.dataframe(_df([{"report": k, **v} for k, v in cov["by_report"].items()]), hide_index=True,
                 use_container_width=True)
    st.markdown("**Reports**")
    st.dataframe(_df([{"report": r["bo_id"], "name": r["name"], "refreshes (90d)": r["usage"].get("refreshes_90d"),
                       "data providers": len(r["data_providers"]),
                       "SQL statements": sum(len(d["statements"]) for d in r["data_providers"]),
                       "variables": len(r["variables"]), "constructs": ", ".join(r["constructs_intended"])}
                      for r in sir["reports"]]), hide_index=True, use_container_width=True)
    st.markdown("**Manual comparison checklist** · give it to a BO developer to tick against IDT / Webi")
    rows = res["required"]
    df = _df(rows).assign(matches_in_bo="")
    st.dataframe(df, hide_index=True, use_container_width=True, height=260)
    st.download_button("Download checklist (CSV)", df.to_csv(index=False), "extraction_validation.csv", "text/csv")
    st.markdown("**BO table → Unity Catalog mapping**")
    st.dataframe(_df([{"bo_table": k, "uc_table": v.get("uc_table") or "— not mapped —",
                       "primary key": ", ".join(v.get("uc_primary_key") or [])} for k, v in sir["mapping"].items()]),
                 hide_index=True, use_container_width=True)
    with st.expander("Report SQL as captured", expanded=False) if sir["reports"] else st.container():
        if not sir["reports"]:
            st.caption("No reports in this bundle.")
            return
        rid = st.selectbox("Report", [r["bo_id"] for r in sir["reports"]], key="sapbo_sql_r")
        r = next(x for x in sir["reports"] if x["bo_id"] == rid)
        for dp in r["data_providers"]:
            for st_ in dp["statements"]:
                st.caption(f"{dp['id']} · {dp['name']}" + (" · custom SQL" if dp["custom_sql"] else ""))
                st.code(st_["sql"], language="sql")


def _normalize_tab(res):
    c = res["concepts"]
    st.markdown("Every property is tagged with how it was obtained: **Extracted directly**, **Derived "
                "deterministically** (a named rule), **LLM-enriched** (proposal + human decision), **Requires human "
                "validation** or **Unsupported/unresolved**.")
    st.dataframe(_df([{"class": k, "properties": v} for k, v in res["provenance"].items() if k != "total"]),
                 hide_index=True)
    sub = st.radio("Show", ["Findings", "Metrics", "Datasets & fields", "Relationships", "Report calculations",
                            "Variants"], horizontal=True, key="sapbo_norm_view", label_visibility="collapsed")
    if sub == "Findings":
        st.dataframe(_df(c["findings"], ["kind", "severity", "class", "message"]), hide_index=True,
                     use_container_width=True, height=420)
    elif sub == "Metrics":
        st.dataframe(_df([{"metric": m["name"], "label": m["label"], "scope": m["scope"], "kind": m["kind"],
                           "expression": m["expression"]["value"], "provenance": _state(m["expression"]),
                           "rule": m["expression"].get("rule_id") or "", "BO": m["expression"].get("original"),
                           "description": pv.approved_value(m["description"]) or ""}
                          for m in c["metrics"].values()]), hide_index=True, use_container_width=True, height=420)
    elif sub == "Datasets & fields":
        st.dataframe(_df([{"dataset": d["name"], "role": d["role"]["value"], "kind": d["kind"],
                           "source": d["source"]["value"][:90], "fields": len(d["fields"])}
                          for d in c["datasets"].values()]), hide_index=True, use_container_width=True)
        ds = st.selectbox("Dataset", list(c["datasets"]), key="sapbo_ds")
        st.dataframe(_df([{"field": f["name"], "label": f["label"], "role": f["role"], "time": f["is_time"],
                           "expression": f["expression"]["value"], "provenance": _state(f["expression"]),
                           "rule": f["expression"].get("rule_id") or "", "BO": f["expression"].get("original"),
                           "scope": f.get("scope")} for f in c["datasets"][ds]["fields"].values()]),
                     hide_index=True, use_container_width=True)
    elif sub == "Relationships":
        st.dataframe(_df([{"name": r["name"], "from": r["from"], "to": r["to"],
                           "columns": ", ".join(f"{a}={b}" for a, b in zip(r["from_columns"], r["to_columns"])),
                           "cardinality": r["cardinality"]["value"], "provenance": _state(r["cardinality"]),
                           "contexts": ", ".join(r["contexts"])} for r in c["relationships"]]),
                     hide_index=True, use_container_width=True)
    elif sub == "Report calculations":
        st.dataframe(_df(c["report_calcs"], ["report", "label", "formula", "kind", "status", "reason", "metric",
                                             "field"]), hide_index=True, use_container_width=True)
    else:
        for v in c["variants"]:
            st.markdown(f"**{v['label']}** · {v['reason']}")
            st.dataframe(_df([{"metric": k, "expression": e} for k, e in v["expressions"].items()]), hide_index=True,
                         use_container_width=True)
            if v.get("llm_explanation"):
                st.info(f"LLM (proposal, not approved): {v['llm_explanation']['text']}")
    st.download_button("Download gap report (Markdown)", res["gap_report"], "gap_report.md", "text/markdown")


def _enrich_tab(res, on_databricks):
    ss = st.session_state
    c = res["concepts"]
    tg = enrich.targets(c)
    st.markdown(f"**{len(tg)}** elements have no approved business description. The LLM *proposes* descriptions "
                "and synonyms; nothing is exported as a definition until a reviewer approves or edits it. "
                "Expressions, filters and joins are never touched.")
    c1, c2 = st.columns(2)
    if c1.button("Propose descriptions with the LLM", disabled=not on_databricks or not tg, use_container_width=True,
                 help=None if on_databricks else "Needs the app's Foundation Model endpoint (Databricks Apps)."):
        bar = st.progress(0.0)
        try:
            stats = enrich.propose(c, progress=lambda f, msg: bar.progress(min(f, 1.0), msg))
            pipeline.rebuild(res)
            st.success(f"{stats['proposed']} proposals ({stats['skipped']} skipped).")
        except Exception as e:  # noqa: BLE001
            st.error(f"LLM call failed: {e}")
    if c2.button("Explain same-name variants", disabled=not on_databricks or not c["variants"],
                 use_container_width=True):
        try:
            enrich.explain_variants(c)
        except Exception as e:  # noqa: BLE001
            st.error(f"LLM call failed: {e}")
    acc = enrich.acceptance(c)
    st.caption(f"Proposals: {acc['pending']} pending · {acc['approved']} approved · {acc['edited']} edited · "
               f"{acc['rejected']} rejected")
    props = enrich.proposals(c)
    if not props:
        st.info("No pending proposals.")
        return
    reviewer = st.text_input("Reviewer", value=ss.get("sapbo_reviewer", ""), key="sapbo_reviewer")
    for i, p in enumerate(props[:40]):
        with st.container(border=True):
            st.markdown(f"**{p['name']}** · `{p['id']}` · {p['property']} · confidence {p['confidence']}")
            val = p["proposal"] if isinstance(p["proposal"], str) else ", ".join(p["proposal"] or [])
            edited = st.text_area("Proposal", value=val, key=f"sapbo_prop_{i}_{p['id']}_{p['property']}",
                                  label_visibility="collapsed", height=68)
            b1, b2, b3 = st.columns(3)
            dec = None
            if b1.button("Approve", key=f"sapbo_ok_{i}", disabled=not reviewer):
                dec = "edit" if edited != val else "approve"
            if b2.button("Reject", key=f"sapbo_no_{i}", disabled=not reviewer):
                dec = "reject"
            st.caption(f"evidence: {p['evidence']}")
            if dec:
                new = edited if p["property"] == "description" else [s.strip() for s in edited.split(",") if s.strip()]
                enrich.review(c, p["id"], p["property"], dec, reviewer, new)
                pipeline.rebuild(res)
                st.rerun()


def _ossie_tab(res, open_in_studio):
    v = res["ossie_validation"]
    conversion = res["ossie_conversion"]
    rows = conversion["rows"]
    counts = {status: sum(row["status"] == status for row in rows)
              for status in to_ossie.CONVERSION_STATUSES}
    st.subheader("What this upload becomes")
    st.markdown("Trace each extracted Universe object and Webi variable to its normalized concept and Ossie "
                "destination. Canonical elements are portable; SAP_BO extensions retain BO-specific details. "
                "Report SQL is used for reconciliation, not exported as Ossie definitions.")
    cols = st.columns(5)
    for col, (label, value, help_text) in zip(cols, (
            ("Canonical", counts["Canonical"], "Written as datasets, fields, metrics, or relationships."),
            ("SAP_BO extensions", counts["SAP_BO extension"], "Retained in the SAP_BO nonportable extension."),
            ("Manual review", counts["Manual review"], "Could not be mapped automatically; inspect the finding."),
            ("Unsupported", counts["Unsupported"], "Semantics are not portable; details may remain in an extension."),
            ("Not converted", counts["Not converted"], "Report SQL remains a reconciliation input."))):
        col.metric(label, value, help=help_text)
    view = st.selectbox("Show conversion items", ["All", "Canonical model", "SAP_BO extensions",
                                                  "Needs review or unsupported", "Not converted"],
                        key="sapbo_ossie_map_filter")
    filters = {
        "Canonical model": {"Canonical"},
        "SAP_BO extensions": {"SAP_BO extension"},
        "Needs review or unsupported": {"Manual review", "Unsupported"},
        "Not converted": {"Not converted"},
    }
    visible = [row for row in rows if view == "All" or row["status"] in filters[view]]
    st.dataframe(_df(visible, ["category", "source", "normalized concept", "Ossie destination", "status", "detail"]),
                 hide_index=True, use_container_width=True, height=360)
    if conversion["findings"]:
        with st.expander(f"Conversion findings ({len(conversion['findings'])})"):
            st.dataframe(_df(conversion["findings"], ["severity", "kind", "class", "subject_refs", "message"]),
                         hide_index=True, use_container_width=True)
    (st.success if v["ok"] else st.error)(v["headline"])
    for f in v["findings"][:20]:
        st.caption(f"{f['severity']} · {f['check']} · {f['message']}")
    c1, c2 = st.columns(2)
    c1.download_button("Download Ossie YAML", res["ossie_yaml"], "cnr_finance.ossie.yaml", "text/yaml",
                       use_container_width=True)
    if c2.button("Open in Ontology Studio (network, editors, Ask)", use_container_width=True, type="primary"):
        err = open_in_studio(res["ossie_yaml"], "cnr_finance.ossie.yaml")
        if err:
            st.error(err)
        else:
            st.session_state["sapbo_hide"] = True     # applied before the toggle is drawn
            st.rerun()
    st.code(res["ossie_yaml"][:60000], language="yaml")


def _mv_tab(res):
    mvr = res["mv"]
    counts = pd.DataFrame(to_mv.report_counts(mvr["report"])).T
    st.markdown("Conversion status per element (**Direct · Transformed · Partial · Unsupported · Manual**). "
                "Deployment stays manual in the POC: copy the script into a SQL editor.")
    st.dataframe(counts.fillna(0).astype(int), use_container_width=True)
    st.dataframe(_df(mvr["report"], ["element", "name", "scope", "kind", "view", "status", "reason"]),
                 hide_index=True, use_container_width=True, height=300)
    bad = {n: x for n, x in mvr["checks"].items() if x}
    if bad:
        st.warning("Checks: " + "; ".join(f"{n}: {', '.join(x)}" for n, x in bad.items()))
    c1, c2 = st.columns(2)
    c1.download_button("Download deploy.sql (schema + metric views + Pattern 2 views)", pipeline.deploy_sql(res),
                       "deploy.sql", "text/plain", use_container_width=True)
    c2.download_button("Download conversion report", res["conversion_report"], "conversion_report.md",
                       "text/markdown", use_container_width=True)
    view = st.selectbox("Metric view", list(mvr["views"]), key="sapbo_mv_pick")
    st.code(mvr["ddl"][view], language="sql")


def _pbi_tab(res):
    sub = st.radio("Pattern", ["1 · Replicated semantic model (DAX)", "2 · SQL views over metric views",
                               "3 · Extra DAX: extension or override?", "4 · Publish to Power BI (preview)"],
                   key="sapbo_pbi", horizontal=True, label_visibility="collapsed")
    if sub.startswith("1"):
        rows = res["dax"]
        manual = sum(1 for r in rows if not r.get("dax"))
        st.markdown(f"DAX for **{len(rows)}** metric view measures over a star model of the same tables "
                    f"({manual} need hand-written DAX). Every line here is modelling that Power BI duplicates; "
                    "compare with Pattern 4, where Databricks generates it.")
        st.dataframe(_df(rows, ["view", "measure", "label", "status", "dax", "format"]), hide_index=True,
                     use_container_width=True, height=360)
        st.download_button("Download measures (TMDL)", consume.tmdl_measures(rows), "measures.tmdl", "text/plain")
    elif sub.startswith("2"):
        st.markdown("One plain SQL view per report block: Power BI reads pre-aggregated rows (no MEASURE() needed). "
                    "Set non-additive columns to **Don't summarize**: summing a ratio across rows is wrong.")
        flags = consume.summarize_flags(res["concepts"])
        st.dataframe(_df([{"view": v["name"], "report": v["report"], "block": v["block"],
                           "not converted": ", ".join(v["not_converted"])} for v in res["p2_views"]]),
                     hide_index=True, use_container_width=True)
        pick = st.selectbox("View", [v["name"] for v in res["p2_views"]], key="sapbo_p2")
        if pick:
            st.code(next(v["ddl"] for v in res["p2_views"] if v["name"] == pick), language="sql")
        else:
            st.caption("No report blocks in this bundle, so there are no per-block views.")
        st.dataframe(_df([{"measure": k, "summarize by": v} for k, v in flags.items()]), hide_index=True)
    elif sub.startswith("3"):
        st.markdown("A **presentation extension** only combines governed measures (YoY %, rolling averages, "
                    "formatting). A **semantic override** re-aggregates raw columns, removes filters or reuses a "
                    "governed name with its own logic. **Review** = a new business definition that should probably "
                    "be governed.")
        st.dataframe(_df([{"measure": r["name"], "expected": r["expected"], "classified": r["classification"],
                           "why": "; ".join(r["reasons"]), "dax": r["dax"]} for r in res["pattern3"]]),
                     hide_index=True, use_container_width=True)
        name = st.text_input("Measure name", key="sapbo_dax_name", value="My KPI")
        dax = st.text_area("DAX", key="sapbo_dax_text", value="DIVIDE([freight_revenue], [carloads])")
        governed = {m["name"]: m["label"] for m in res["concepts"]["metrics"].values() if m["scope"] == "universe"}
        r = consume.classify_dax(name, dax, governed)
        st.info(f"**{r['classification']}**: " + "; ".join(r["reasons"]))
    else:
        st.markdown(
            "**Publish to Power BI** from Catalog Explorer is a Databricks **Private Preview** (Nov 2026): each "
            "metric view becomes one table in a Power BI semantic model, dimensions become columns, measures become "
            "DAX, descriptions and formats carry over, **no relationships** are created, DirectQuery is the "
            "default (Import is possible), and sync is one-way (republish or a Power BI task in a Lakeflow Job). "
            "It can't be driven from this app: it needs the preview enabled in the workspace and Power BI "
            "sign-in.\n\nBefore publishing, name every field and add measure inputs as fields. The test plan is in "
            "the roadmap §10.4.")
        st.dataframe(_df([{"metric view": t, "measures": len(res["mv"]["views"][n]["measures"]),
                           "fields": len(res["mv"]["views"][n]["fields"]),
                           "windows (check after publish)": sum(1 for x in res["mv"]["views"][n]["measures"]
                                                               if x.get("window"))}
                          for n, t in res["mv"]["targets"].items()]), hide_index=True, use_container_width=True)


def _recon_tab(res, run_sql):
    ss = st.session_state
    items = res["recon_plan"]
    st.markdown("For every report statement: **L1** = the BO SQL as captured, transpiled and re-pointed at Unity "
                "Catalog; **L3** = the same question asked of the metric view with MEASURE(). The comparison counts "
                "rows and cells that differ. In the synthetic track BO's own SQL is the baseline.")
    st.dataframe(_df(items, ["report", "data_provider", "measures", "view", "status", "reason"]), hide_index=True,
                 use_container_width=True)
    c1, c2 = st.columns(2)
    c2.download_button("Download recon.sql", "\n\n".join((i["compare_sql"] or f"-- {i['reason']}") + ";"
                                                        for i in items), "recon.sql", "text/plain",
                       use_container_width=True)
    if c1.button("Run reconciliation on the warehouse", disabled=run_sql is None, use_container_width=True,
                 help=None if run_sql else "Needs the app in Databricks Apps, with the metric views deployed."):
        with st.spinner("Running comparison queries…"):
            ss["sapbo_recon"] = recon.run(items, run_sql)
    rows = ss.get("sapbo_recon")
    if rows:
        st.json(recon.summary(rows))
        st.dataframe(_df(rows), hide_index=True, use_container_width=True)
    if not items:
        st.caption("No report SQL in this bundle, so there is nothing to reconcile.")
        return
    pick = st.selectbox("Comparison SQL", [f"{i['report']}/{i['data_provider']}" for i in items], key="sapbo_rc")
    it = next(i for i in items if f"{i['report']}/{i['data_provider']}" == pick)
    st.code(it["compare_sql"] or it["reason"], language="sql")
