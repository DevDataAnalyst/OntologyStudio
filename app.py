"""
Ontology Studio — Databricks App (Streamlit)

Navigation: a grouped sidebar (st.navigation) — Build · Explore · Define · Govern · Publish — with one page
per view, so only the open view runs and every view has its own URL. The lifecycle it covers:
  New model               : pick a source type (Databricks / Non-Databricks), then the flow below; publish
                            the Ossie YAML to the Volume store
  Open saved model        : open an Ossie model from the versioned Volume store (ONTOLOGY_STORE),
                            an upload or pasted YAML; edit it; save it back as a new version (Versions page)
  Deploy to Databricks    : put the model next to its tables (volume in their schema + comments, tags,
                            metric views, keys) — modules/deploy.py

1. Connect   : pick up to 100 tables/views anywhere in Unity Catalog (or upload a SQLite / .sql file,
               or an Apache Ossie semantic model, which is validated against the official spec)
2. Analyze   : declared keys + discovered joins (naming, value overlap, query history), lineage,
               fact/dimension and measure/dimension classification, base metrics
3. Edit      : interactive D3.js network diagram — drag, connect, repoint, delete, accept/reject
               suggestions; inspector for classes, columns, metrics and joins
   Form editor: a guided, step-by-step form for business users to edit an Apache Ossie YAML
               (model info, datasets, fields, relationships, metrics, review & submit)
4. Export    : ontology YAML, Apache Ossie YAML and Databricks metric view YAML (download or deploy
               to Unity Catalog)
"""
import hashlib
import io
import json
import os
import re
import sqlite3
import tempfile
import zipfile

import pandas as pd
import streamlit as st
import yaml

from modules import (
    discovery, governance as gv, governance_ui as gui, guide_ui, ontology_edit as ed, ossie, ossie_form, ossie_ui,
)
from modules.dictionary_ui import dictionary_tab
from modules import lifecycle_ui as lc, semantics, store, theme
from modules import sources as src
from modules import sapbo_ui
from modules import rule_engine_ui
from modules import export_ui
from modules import unity_ui
from modules import genie_link
from modules import explore_ui
from modules import answering as an
from modules import metric_views as mv
from modules import mv_builder_ui as mvb
from modules import workbench_ui as wb
from modules import modeling as md, modeling_ui as mu
from modules.extractors import from_sql_script, from_sqlite_file, is_sqlite_bytes
from modules.lineage_ui import lineage_tab
from modules.graph_component import diagram_engine, handle_event, network
from modules.ontology_builder import (BuildOptions, attach_lineage, attach_suggestions,
                                      build_ontology, refresh_index, to_yaml, validate)

ON_DATABRICKS = bool(os.getenv("DATABRICKS_APP_NAME") or os.getenv("DATABRICKS_HOST"))
DEFAULT_CATALOG = os.getenv("TARGET_CATALOG", "")
DEFAULT_SCHEMA = os.getenv("TARGET_SCHEMA", "")
MAX_TABLES = 100
BASE_IRI, PREFIX = "http://example.org/ontology/", "ex"
DIALECTS = ["auto", "sqlite", "mysql", "postgres", "tsql", "oracle", "snowflake",
            "databricks", "bigquery", "redshift", "duckdb", "teradata"]
ROLES = ["fact", "dimension", "entity", "bridge"]
PROP_ROLES = ["dimension", "measure", "time", "key"]
AGGS = ["SUM", "AVG", "MIN", "MAX", "COUNT_DISTINCT"]
CARDS = ["many-to-one", "one-to-one", "many-to-many"]

st.set_page_config(page_title="Ontology Studio", page_icon="🕸️", layout="wide")
ss = st.session_state
ss.setdefault("onto", None)
ss.setdefault("selection", {"kind": None})
ss.setdefault("last_nonce", None)
ss.setdefault("graph_msg", None)
ss.setdefault("graph_key", 0)
ss.setdefault("uc_cache", {})


def tab_css(c: dict) -> str:
    """Chromium-style tab strip for every st.tabs: separate rounded tabs on a bar; the active tab joins the
    panel below it with the curved 'flares' Chrome draws at its bottom corners. Colours come from the active
    light/dark theme in .streamlit/config.toml (see modules/theme.py)."""
    bg, txt = c["backgroundColor"], c["textColor"]
    strip, active = c["secondaryBackgroundColor"], bg
    hover = f"color-mix(in srgb, {txt} 7%, {strip})"
    sep = f"color-mix(in srgb, {txt} 28%, {strip})"
    border = f"color-mix(in srgb, {c['borderColor']} 70%, {bg})"
    muted = f"color-mix(in srgb, {txt} 72%, {bg})"
    tl, tab = '.stTabs [role="tablist"]', '.stTabs [role="tab"]'   # react-aria (1.5x+) and baseweb DOMs
    red = c.get("primaryColor", "#ed1c24")
    return f"""<style>
{tl} {{
  gap: 0; background: {strip}; padding: 7px 14px 0 14px; border-radius: 12px 12px 0 0;
  border: 1px solid {border}; border-bottom: none; box-shadow: none; overflow-x: auto; overflow-y: hidden;
  scrollbar-width: thin; }}
.stTabs [data-baseweb="tab-border"], .stTabs [data-baseweb="tab-highlight"],
.stTabs .react-aria-SelectionIndicator {{ display: none !important; }}
{tab} {{
  position: relative; height: 38px; margin: 0; padding: 0 15px; flex: 0 0 auto; display: flex;
  align-items: center; background: transparent; border: none; border-radius: 10px 10px 0 0; color: {muted};
  transition: background .12s ease; }}
{tab} p {{ font-size: .9rem; white-space: nowrap; margin: 0; }}
{tab}:not(:first-of-type)::before {{
  content: ""; position: absolute; left: 0; top: 11px; bottom: 11px; width: 1px; background: {sep}; }}
{tab}:hover {{ background: {hover}; color: {txt}; }}
{tab}[aria-selected="true"] {{
  background: {active}; color: {txt}; z-index: 1; box-shadow: 0 -1px 3px rgba(0,0,0,.10); }}
{tab}[aria-selected="true"] p {{ font-weight: 650; }}
{tab}[aria-selected="true"]::before, {tab}[aria-selected="true"] + [role="tab"]::before,
{tab}:hover::before, {tab}:hover + [role="tab"]::before {{ opacity: 0; }}
{tab}[aria-selected="true"]::after {{
  content: ""; position: absolute; bottom: 0; left: -10px; right: -10px; height: 10px; pointer-events: none;
  background:
    radial-gradient(circle at 0 0, transparent 9.5px, {active} 10px) left bottom / 10px 10px no-repeat,
    radial-gradient(circle at 100% 0, transparent 9.5px, {active} 10px) right bottom / 10px 10px no-repeat; }}
.st-key-theme_watcher {{ display: none; }}
h1, h2, h3, h4, h5, h6 {{ font-variant-numeric: lining-nums; }}  /* Raleway defaults to old-style figures */
.os-chips {{ display: flex; flex-wrap: wrap; gap: 8px; margin: 2px 0 14px 0; }}
.os-chip {{
  display: inline-flex; align-items: center; gap: 6px; padding: 3px 12px; border-radius: 999px;
  border: 1px solid {border}; font-size: .85rem; color: {muted}; white-space: nowrap; }}
.os-chip b {{ color: {txt}; font-size: .95rem; }}
[data-testid="stMainBlockContainer"] {{ padding-top: 2.5rem; }}
.os-step {{ font-family: Raleway, Roboto, Arial, sans-serif; font-weight: 700; font-size: 1.15rem; margin: .9rem 0 .1rem 0; }}
[data-testid="stSidebarContent"] {{ display: flex; flex-direction: column; }}   /* model card above the pages */
[data-testid="stSidebarUserContent"] {{ order: 1; padding-bottom: 0; }}
[data-testid="stSidebarNav"] {{ order: 2; }}
[data-testid="stSidebarNav"] [data-testid="stNavSectionHeader"] {{
  letter-spacing: .08em; text-transform: uppercase; font-size: .72rem; margin-top: .6rem; }}
[data-testid="stSidebarNav"] a[data-testid="stSidebarNavLink"] {{ min-height: 1.9rem; padding-top: 0; padding-bottom: 0; }}
[data-testid="stSidebarNav"] a[data-testid="stSidebarNavLink"][aria-current="page"] {{ box-shadow: inset 3px 0 0 {red}; }}
.stTabs [role="tabpanel"] {{
  background: {active}; border: 1px solid {border}; border-top: none; border-radius: 0 0 12px 12px;
  padding: 18px 18px 14px 18px; margin-top: 0; }}
</style>"""


st.markdown(tab_css(theme.colors()), unsafe_allow_html=True)
theme.watch()

# --------------------------------------------------------------------------- navigation
# Every view is a page in a grouped sidebar. The page callables are no-ops: this script renders the open view
# itself (below), so the build pipeline and the helpers stay in one place.
#   key: (group, title, icon, needs an open model)
VIEWS = {
    "new": ("Build", "New model", ":material/add_circle:", False),
    "open": ("Build", "Open saved model", ":material/folder_open:", False),
    "describe": ("Build", "Describe in English", ":material/edit_note:", False),
    "form": ("Build", "YAML form editor", ":material/dynamic_form:", False),
    "rules": ("Build", "Rule Engine", ":material/rule:", False),
    "glossary": ("Explore", "Business glossary", ":material/import_contacts:", True),
    "insights": ("Explore", "Quick Insights", ":material/query_stats:", True),
    "network": ("Explore", "Network", ":material/hub:", True),
    "lineage": ("Explore", "Lineage", ":material/account_tree:", True),
    "tables": ("Explore", "Tables", ":material/table_chart:", True),
    "domains": ("Explore", "Domains", ":material/home_work:", True),
    "ask": ("Explore", "Ask (Text-to-SQL)", ":material/chat:", True),
    "manager": ("Define", "Ontology Manager", ":material/explore:", True),
    "dictionary": ("Define", "Data dictionary", ":material/menu_book:", True),
    "metric_views": ("Define", "Metric views", ":material/bar_chart:", True),
    "semantic": ("Define", "Semantic layer", ":material/layers:", True),
    "knowledge": ("Define", "Knowledge", ":material/psychology:", True),
    "ontology_yaml": ("Define", "Ontology YAML", ":material/data_object:", True),
    "review": ("Govern", "Review queue", ":material/fact_check:", True),
    "versions": ("Govern", "Versions", ":material/history:", True),
    "monitor": ("Govern", "Monitor", ":material/monitoring:", True),
    "ossie": ("Publish", "Apache Ossie", ":material/description:", True),
    "export": ("Publish", "Export", ":material/download:", True),
    "deploy": ("Publish", "Deploy to Databricks", ":material/rocket_launch:", False),
}
HOME = "new"       # fixed: Streamlit serves the default page at "/" only, so a moving default breaks links


def _noop() -> None:
    """Page body placeholder: the script below draws the open view."""


PAGES = {k: st.Page(_noop, title=t, icon=i, url_path=k, default=(k == HOME)) for k, (_, t, i, _) in VIEWS.items()}
_groups: dict[str, list] = {}
for _k, (_g, *_rest) in VIEWS.items():
    _groups.setdefault(_g, []).append(PAGES[_k])
_page = st.navigation(_groups, position="sidebar", expanded=True)
_page.run()
view = next(k for k, (_, t, _i, _m) in VIEWS.items() if t == _page.title)
if ss.get("_goto"):            # a model was just opened from a page that draws after this point
    st.switch_page(PAGES[ss.pop("_goto")])
if st.query_params.get("diagram"):     # changing page clears the URL parameters, so keep the choice
    ss.diagram = st.query_params["diagram"]
section = {"new": "create", "open": "update", "deploy": "deploy"}.get(view, "model")

# Keep the source choices when the user leaves the connect page and comes back (Streamlit drops the state of
# widgets that are not drawn on a run).
for _k in [k for k in ss.keys() if isinstance(k, str) and (k.startswith(("src_", "cx_", "sv_ver_", "qc_", "gl_")) or k in (
        "open_from", "uc_pick", "sv_model", "sv_force", "sb_paste", "paste_force", "sapbo_mode", "sapbo_catalog", "sapbo_schema", "sapbo_rm",
        "sapbo_view"))]:
    ss[_k] = ss[_k]
ARRIVED = ss.get("_view") != view          # first run after a page change
ss["_view"] = view


def keep_upload(key: str, now):
    """Remember an uploaded file across page changes: Streamlit empties the upload box, and its state can't be
    restored. Removing the file in the box forgets it, as usual."""
    if now:
        ss[key], ss[key + "_shown"] = now, True
        return now
    if ss.get(key + "_shown") and not ARRIVED:
        ss.pop(key, None)
    ss[key + "_shown"] = False
    kept = ss.get(key)
    if kept:
        names = ", ".join(f.name for f in (kept if isinstance(kept, list) else [kept]))
        with st.container(horizontal=True, vertical_alignment="center"):
            st.caption(f"Still using **{names}**")
            if st.button("Remove", key=key + "_clear"):
                ss.pop(key, None)
                st.rerun()
    return kept or now


def step_label(text: str) -> None:
    """A small heading for a group of inputs on the New model / Open saved model pages."""
    st.markdown(f'<p class="os-step">{text}</p>', unsafe_allow_html=True)


def goto(key: str) -> None:
    st.switch_page(PAGES[key])


def user_token() -> str | None:
    if not ON_DATABRICKS:
        return None
    from modules.db_connection import get_user_token
    return get_user_token()


def commit(msg: str | None = None, rerun: bool = True):
    """Persist a mutation of ss.onto, log it in the model's change log, and redraw."""
    refresh_index(ss.onto)
    if msg:
        ss.graph_msg = msg
        md.log_change(ss.onto, msg, lc.current_user())
    if rerun:
        st.rerun()


def uc_runner():
    from modules.db_connection import make_runner
    return make_runner()


def cached(key, fn):
    if key not in ss.uc_cache:
        ss.uc_cache[key] = fn()
    return ss.uc_cache[key]


# =========================================================================== #
# Sidebar: the open model, Genie and help, above the pages (placed there by the CSS in tab_css)
# =========================================================================== #
CONNECT = view in ("new", "open")
VIEW_GROUP, VIEW_TITLE = VIEWS[view][0], VIEWS[view][1]


def source_summary() -> str:
    """One line on where the open model came from."""
    if ss.get("model_source"):
        return ss.model_source
    loaded = ss.get("ossie_loaded") or {}
    ref = ss.get("model_ref") or {}
    return loaded.get("file") or (f"version {ref['version']}" if ref.get("version") else "") or "built in the studio"


with st.sidebar:
    if ss.onto is not None:
        with st.container(border=True):
            st.markdown(f"**{(ss.onto.get('ontology') or {}).get('name') or 'Untitled model'}**")
            st.caption(source_summary())
            st.page_link(PAGES["new"], label="Change source", icon=":material/swap_horiz:")
    with st.container(horizontal=True):
        genie_link.sidebar_icon()
    guide_ui.sidebar_button()

# =========================================================================== #
# Connect / open form (New model and Open saved model pages)
# =========================================================================== #
family, source, planned, paste_text, force_open = (src.DATABRICKS if ON_DATABRICKS else src.NON_DATABRICKS,
                                                   None, None, "", False)
selected_fqns, uploaded, dialect, version_path = [], None, "auto", None
ossie_rep, ossie_ready, ossie_model = None, False, 0
profile, verify, use_history, history_days, use_lineage, lineage_days = True, True, False, 90, False, 180
threshold, enum_max, onto_name = 0.75, 12, "MyOntology"
base_iri, prefix = ss.get("cx_base_iri", BASE_IRI), ss.get("cx_prefix", PREFIX)     # used by every "open" action
naming, strip, collapse, include_views = "semantic", True, True, True
sapbo, enrich, docs_files, go = False, False, None, False
if CONNECT:
    st.caption(f"{VIEW_GROUP} › {VIEW_TITLE}")
    st.header(VIEW_TITLE)
    st.caption("Build a model from your tables or files." if view == "new" else
               "Open an Apache Ossie model saved in the Volume store, an uploaded file or pasted YAML. It is "
               "checked against the official specification, then opens in the same editors as a new model.")
    with st.container(width=760):
        step_label("Source type")
        ss.setdefault("src_family", family)
        family = st.radio("Source type", src.FAMILIES, horizontal=True,
                          key="src_family", label_visibility="collapsed",
                          help="Databricks: tables and views in Unity Catalog. Non-Databricks: files today; "
                               "Snowflake, PostgreSQL and Informatica CDGC connectors are planned.")
        if family == src.DATABRICKS and not ON_DATABRICKS:
            st.caption("Unity Catalog is available when the app runs in Databricks Apps.")

        source, planned, paste_text, force_open = None, None, "", False
        if section == "update":
            step_label("Open from")
            source = st.radio("Open from", ["Saved version", "Ossie YAML", "Paste YAML"], horizontal=True,
                              format_func={"Saved version": "Volume store", "Ossie YAML": "Upload",
                                           "Paste YAML": "Paste"}.get, key="open_from", label_visibility="collapsed")
        elif section == "create":
            step_label("Connect")
            fam = [s_ for s_ in src.for_family(family) if s_.available and (s_.key != "Unity Catalog" or ON_DATABRICKS)]
            soon = [s_.label for s_ in src.for_family(family) if not s_.available]
            if fam:
                source = st.radio("Source", [s_.key for s_ in fam], format_func=src.label, key=f"src_{family}",
                                  label_visibility="collapsed")
                info = src.get(source)
                if info and not info.available:
                    planned = info
            if soon:
                st.caption("Coming soon: " + ", ".join(soon) + ".")

        selected_fqns, uploaded, dialect, version_path = [], None, "auto", None
        ossie_rep, ossie_ready, ossie_model = None, False, 0
        if source == "Unity Catalog":
            from modules import uc
            run = uc_runner()
            try:
                catalogs = cached("catalogs", lambda: uc.list_catalogs(run))
            except Exception as e:  # noqa: BLE001
                st.error(f"Cannot list catalogs: {e}")
                catalogs = []
            cat = st.selectbox("Catalog", catalogs,
                               index=catalogs.index(DEFAULT_CATALOG) if DEFAULT_CATALOG in catalogs else 0)
            schemas = cached(f"schemas:{cat}", lambda: uc.list_schemas(run, cat)) if cat else []
            default_s = [DEFAULT_SCHEMA] if DEFAULT_SCHEMA in schemas else []
            chosen = st.multiselect("Schemas", schemas, default=default_s)
            options = []
            for s in chosen:
                df = cached(f"tables:{cat}.{s}", lambda s=s: uc.list_tables(run, cat, s))
                options += [f"{cat}.{s}.{r.table_name}" for r in df.itertuples(index=False)]
            ss.setdefault("uc_pick", [])
            ss.uc_pick = [x for x in ss.uc_pick if x in options] if options else ss.uc_pick
            c1, c2 = st.columns(2)
            if c1.button("Select all", disabled=not options, use_container_width=True):
                ss.uc_pick = options[:MAX_TABLES]
            if c2.button("Clear", disabled=not ss.uc_pick, use_container_width=True):
                ss.uc_pick = []
            selected_fqns = st.multiselect(
                f"Tables & views (max {MAX_TABLES})", options, key="uc_pick",
                format_func=lambda x: ".".join(x.split(".")[1:]), max_selections=MAX_TABLES)
            st.caption(f"{len(selected_fqns)} selected · runs with your Unity Catalog permissions")
        elif source == "Upload file":
            uploaded = st.file_uploader("SQLite database or .sql script",
                                        type=["db", "sqlite", "sqlite3", "sql", "ddl", "txt"])
            uploaded = keep_upload("kept_db", uploaded)
            dialect = st.selectbox("SQL dialect (scripts)", DIALECTS, key="cx_dialect")
        elif source == "Ossie YAML":
            ossie_file = st.file_uploader(
                "Apache Ossie semantic model (.yaml, .yml or .json)", type=["yaml", "yml", "json"],
                help="One semantic model per file (version, name, datasets …). It is checked against the official "
                     "Apache Ossie JSON Schema for the version it declares, then with the semantic checks of the "
                     "reference validator (names, references, keys, metric scoping, SQL, dialect drift).")
            ss.setdefault("cx_strict", False)
            strict = st.checkbox(f"Require the current spec version ({ossie.CURRENT_VERSION})", key="cx_strict",
                                 help="Off: a 0.2.0.dev0 or 0.1.1 file is checked against its own version and gets "
                                      "a warning plus an upgrade. On: any other version is an error.")
            ossie_file = keep_upload("kept_ossie", ossie_file)
            if ossie_file is not None:
                raw = ossie_file.getvalue()
                okey = (ossie_file.name, hashlib.sha1(raw).hexdigest(), strict)
                if ss.get("ossie_key") != okey:
                    ss.ossie_key = okey
                    ss.ossie_report = ossie.validate_text(raw.decode("utf-8-sig", errors="replace"),
                                                          ossie_file.name, strict=strict)
                ossie_rep = ss.ossie_report
                ossie_ui.sidebar_badge(ossie_rep)
                if len(ossie_rep.models) > 1:
                    ossie_model = st.selectbox("Model to load", range(len(ossie_rep.models)),
                                               format_func=lambda i: ossie_rep.model_names()[i])
                load_anyway = False
                if ossie_rep.errors and ossie_rep.convertible:
                    ss.setdefault("cx_load_anyway", False)
                    load_anyway = st.checkbox("Load it even though it has errors", key="cx_load_anyway",
                                              help="Draws what can be read; fix the errors before exchanging it.")
                ossie_ready = ossie_rep.convertible and (not ossie_rep.errors or load_anyway)
                st.caption("The full report is below." if ss.onto is None
                           else "The full report is on the **Apache Ossie** page.")
            else:
                ss.pop("ossie_key", None)
                ss.pop("ossie_report", None)
        elif source == "Saved version":
            if store.enabled():
                token = user_token()
                models = cached("store_models", lambda: store.list_models(token))
                smodel = st.selectbox("Model", models, key="sv_model")
                hist = cached(f"hist:{smodel}", lambda: store.history(smodel, token)) if smodel else []
                hlabels = {v.path: v.label() for v in hist}
                version_path = st.selectbox("Version", list(hlabels), format_func=hlabels.get,
                                            key=f"sv_ver_{smodel}_{len(hist)}")
                if not models:
                    st.caption(f"No models in `{store.root()}` yet. Save one from the **Versions** or "
                               "**Apache Ossie** page.")
                force_open = st.checkbox("Open even if it has validation errors", key="sv_force")
                if st.button("Refresh list"):
                    for k in [k for k in ss.uc_cache if k in ("store_models", "versions") or k.startswith("hist:")]:
                        ss.uc_cache.pop(k, None)
                    st.rerun()
            else:
                st.caption("Set ONTOLOGY_STORE in app.yaml to a /Volumes/... path to keep versions. "
                           "You can also paste a YAML here or on the Ontology YAML page.")
        elif source == "Paste YAML":
            paste_text = st.text_area("Apache Ossie model or studio ontology YAML", height=240, key="sb_paste",
                                      placeholder="version: 0.3.0.dev0\nname: sales\ndatasets:\n  - name: orders\n"
                                                  "    source: main.sales.orders")
            force_open = st.checkbox("Open even if it has validation errors", key="paste_force")
        elif source == "SAP BusinessObjects":
            sapbo_ui.sidebar(ON_DATABRICKS)
        elif planned is not None:
            st.info(f"**{planned.label}** is coming soon. {planned.note}")
        elif section == "create" and source is None:
            st.info("Switch the source type to **Non-Databricks** to upload a file, or open the app in "
                    "Databricks Apps to read Unity Catalog.")

        sapbo = source == "SAP BusinessObjects"
        if section == "create" and not sapbo:
            step_label("Analysis options")
            with st.expander("Discovery & lineage", expanded=False):
                ss.setdefault("cx_profile", True)
                profile = st.checkbox("Profile data (row counts, samples, enumerations)", key="cx_profile")
                ss.setdefault("cx_verify", True)
                verify = st.checkbox("Verify joins by value overlap", key="cx_verify",
                                     help="Runs a sampled DISTINCT/LEFT JOIN check per candidate join.")
                ss.setdefault("cx_use_history", ON_DATABRICKS)
                use_history = st.checkbox("Mine joins from query history", key="cx_use_history",
                                          disabled=not ON_DATABRICKS,
                                          help="Reads system.query.history (needs SELECT; text is redacted "
                                               "unless you are in databricks_pii_access).")
                ss.setdefault("cx_history_days", 90)
                history_days = st.slider("Query history window (days)", 7, 365, key="cx_history_days", disabled=not use_history)
                ss.setdefault("cx_use_lineage", ON_DATABRICKS)
                use_lineage = st.checkbox("Include lineage", key="cx_use_lineage", disabled=not ON_DATABRICKS,
                                          help="Reads system.access.table_lineage / column_lineage.")
                ss.setdefault("cx_lineage_days", 180)
                lineage_days = st.slider("Lineage window (days)", 7, 365, key="cx_lineage_days", disabled=not use_lineage)
                ss.setdefault("cx_threshold", 0.75)
                threshold = st.slider("Auto-accept joins with confidence ≥", 0.5, 0.99, step=0.01, key="cx_threshold",
                                      help="Lower-confidence joins become suggestions in the diagram.")
                ss.setdefault("cx_enum_max", 12)
                enum_max = st.slider("Max distinct values for an enumeration", 2, 50, key="cx_enum_max")
            with st.expander("Ontology naming", expanded=False):
                ss.setdefault("cx_name", "MyOntology")
                onto_name = st.text_input("Ontology name", key="cx_name")
                ss.setdefault("cx_base_iri", BASE_IRI)
                base_iri = st.text_input("Base IRI", key="cx_base_iri")
                ss.setdefault("cx_prefix", PREFIX)
                prefix = st.text_input("Prefix", key="cx_prefix")
                naming = st.radio("Naming", ["semantic", "raw"], horizontal=True, key="cx_naming")
                ss.setdefault("cx_strip", True)
                strip = st.checkbox("Strip dim_/fact_ prefixes from class names", key="cx_strip")
                ss.setdefault("cx_collapse", True)
                collapse = st.checkbox("Collapse bridge tables into many-to-many", key="cx_collapse")
                ss.setdefault("cx_include_views", True)
                include_views = st.checkbox("Include views", key="cx_include_views")

        enrich, docs_files = False, None
        if section != "deploy" and not sapbo:
            step_label("Semantic layer (optional)")
            ss.setdefault("cx_enrich", False)
            enrich = st.checkbox("LLM: descriptions, synonyms, code meanings, rules, metrics",
                                 key="cx_enrich", disabled=not ON_DATABRICKS)
            docs_files = st.file_uploader("Business docs to ground it",
                                          type=["md", "txt", "csv", "json", "yaml", "yml"],
                                          accept_multiple_files=True, disabled=not enrich)
            docs_files = keep_upload("kept_docs", docs_files) if enrich else docs_files

        go = False
        if section != "deploy" and not sapbo:
            can_go = planned is None and bool(selected_fqns or uploaded or version_path or ossie_ready
                                              or paste_text.strip())
            go = st.button({"Saved version": "Open version", "Ossie YAML": "Load Ossie model",
                            "Paste YAML": "Open pasted YAML"}.get(source, "Analyze & build"),
                           type="primary", use_container_width=True, disabled=not can_go)



# =========================================================================== #
# Build pipeline
# =========================================================================== #
def sqlite_runner(path):
    def run_sql(q):
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            return pd.read_sql_query(q, conn)
        finally:
            conn.close()
    return run_sql


status_area = st.empty()     # fixed slot so the page structure is identical on every run


def build():
    box = status_area.container()
    status = box.status("Building ontology…", expanded=True)
    bar = box.progress(0.0)
    lineage, joins, run_sql, table_ref, quote = None, None, None, None, None
    if source == "Unity Catalog":
        from modules import uc
        run = uc_runner()
        status.write(f"Reading {len(selected_fqns)} objects from Unity Catalog…")
        ds = uc.extract_objects(run, selected_fqns, profile=profile, enum_max=enum_max,
                                progress=lambda f, m: bar.progress(f * 0.6, m))
        if use_lineage:
            status.write("Reading lineage…")
            lineage = uc.read_lineage(run, selected_fqns, lineage_days)
            ds.warnings += lineage.pop("warnings", [])
        if use_history:
            status.write("Mining joins from query history…")
            qh = uc.read_query_joins(run, selected_fqns, history_days)
            joins = qh["joins"]
            ds.warnings += qh["warnings"]
            if qh["queries"]:
                status.write(f"Parsed {qh['queries']} queries, {len(joins)} distinct join pairs.")
        run_sql = run
        table_ref = lambda t: uc.bq(*t.full_name.split("."))  # noqa: E731
        quote = lambda c: f"`{c}`"  # noqa: E731
        ss.runner = {"kind": "uc", "dialect": "databricks"}
    else:
        data = uploaded.getvalue()
        name = re.sub(r"\.[^.]+$", "", uploaded.name)
        path = os.path.join(tempfile.gettempdir(), f"onto_{abs(hash(data))}.db")
        if is_sqlite_bytes(data):
            open(path, "wb").write(data)
            ds = from_sqlite_file(data, name, profile=profile, enum_max=enum_max)
            sqlite_ok = True
        else:
            text = data.decode("utf-8-sig", errors="replace")
            ds = from_sql_script(text, name, dialect=dialect, profile=profile, enum_max=enum_max)
            sqlite_ok = ds.dialect == "sqlite"
            if sqlite_ok:
                if os.path.exists(path):
                    os.remove(path)
                conn = sqlite3.connect(path)
                conn.executescript(text)
                conn.close()
        if sqlite_ok:
            run_sql = sqlite_runner(path)
            table_ref = lambda t: '"' + t.name.replace('"', '""') + '"'  # noqa: E731
            quote = lambda c: '"' + c.replace('"', '""') + '"'  # noqa: E731
            ss.runner = {"kind": "sqlite", "path": path, "dialect": "sqlite"}
        else:
            ss.runner = {"kind": None, "dialect": ds.dialect}
    bar.progress(0.65, "Discovering relationships…")
    status.write("Discovering relationships…")
    suggestions, notes = discovery.discover(ds, run_sql=run_sql, table_ref=table_ref, quote=quote,
                                            joins=joins, verify=verify and run_sql is not None,
                                            threshold=threshold)
    ds.warnings += [n for n in notes if "failed" in n]
    opts = BuildOptions(ontology_name=onto_name, base_iri=base_iri, prefix=prefix, naming=naming,
                        strip_prefixes=strip, collapse_junction_tables=collapse,
                        include_views=include_views, enum_detection=profile, enum_max=enum_max)
    onto = build_ontology(ds, opts)
    attach_suggestions(onto, suggestions)
    if lineage:
        attach_lineage(onto, lineage)
    semantics.classify(onto)
    onto.setdefault("ontology", {})["discovery_notes"] = notes or None
    gv.ensure(onto)
    if source == "Unity Catalog":               # domains / certification already tagged in UC
        status.write("Reading ontology tags…")
        n_tagged = gv.apply_uc_tags(onto, gv.read_uc_tags(run, selected_fqns))
        if n_tagged:
            status.write(f"{n_tagged} table(s) carry domain / certification tags.")
    if enrich:
        bar.progress(0.8, "LLM enrichment…")
        docs = {f.name: f.getvalue().decode("utf-8-sig", errors="replace") for f in docs_files or []}
        try:
            from modules.llm_enrich import enrich as llm_enrich
            onto = llm_enrich(onto, docs, progress=lambda f, m: bar.progress(0.8 + 0.2 * f, m))
        except Exception as e:  # noqa: BLE001
            onto.setdefault("warnings", []).append(f"LLM enrichment skipped: {e}")
        else:
            onto.setdefault("warnings", []).extend(enrichment_notes(onto))
    refresh_index(onto)
    status_area.empty()
    return onto


def enrichment_notes(o: dict) -> list[str]:
    """One line on what the evidence check did with the LLM's proposals."""
    c = (o.get("ontology") or {}).get("last_enrichment") or {}
    if not c.get("held"):
        return []
    return [f"LLM enrichment added {c.get('merged', 0)} item(s), {c.get('proven', 0)} proven by your documents. "
            f"{c['held']} proposal(s) could not be proven and wait in ✅ Review queue (🔒 Unproven AI proposal)."]


def load_ossie(rep: ossie.Report, model_index: int) -> dict:
    """Validated Ossie model -> ontology (0.1.1 files are unwrapped first)."""
    doc, notes = rep.document, []
    if rep.profile is not None and rep.profile.wrapped:
        docs, notes = ossie.upgrade(doc)
        doc = docs[min(model_index, len(docs) - 1)]
    new = ossie.to_ontology(doc, rep.file_name, base_iri=base_iri, prefix=prefix)
    if enrich:
        box = status_area.container()
        bar = box.progress(0.0, "LLM enrichment…")
        docs_text = {f.name: f.getvalue().decode("utf-8-sig", errors="replace") for f in docs_files or []}
        try:
            from modules.llm_enrich import enrich as llm_enrich
            new = llm_enrich(new, docs_text, progress=lambda f, m: bar.progress(f, m))
        except Exception as e:  # noqa: BLE001
            new.setdefault("warnings", []).append(f"LLM enrichment skipped: {e}")
        else:
            new.setdefault("warnings", []).extend(enrichment_notes(new))
        status_area.empty()
    three_part = all(str(c.get("source_fqn") or "").count(".") == 2 for c in new["classes"].values())
    ss.runner = {"kind": "uc" if ON_DATABRICKS and three_part else None, "dialect": "databricks"}
    ss.ossie_loaded = {"key": ss.get("ossie_key"), "file": rep.file_name, "notes": notes}
    return refresh_index(new)


def submit_form_model(doc: dict, file_name: str) -> None:
    """The form editor's Submit: load its (validated) Ossie model as the studio ontology."""
    new = ossie.to_ontology(doc, file_name, base_iri=base_iri, prefix=prefix)
    three_part = all(str(c.get("source_fqn") or "").count(".") == 2 for c in new["classes"].values())
    ss.runner = {"kind": "uc" if ON_DATABRICKS and three_part else None, "dialect": "databricks"}
    ss.ossie_loaded = {"key": None, "file": file_name, "notes": ["Loaded from the YAML form editor."]}
    ss.pop("model_source", None)
    ss.onto = refresh_index(new)
    ss.selection, ss.last_nonce, ss.graph_msg = {"kind": None}, None, f"Loaded {file_name} from the form editor"
    ss.graph_key += 1


def open_described_model(doc: dict, file_name: str) -> None:
    """📝 Describe in English: open the generated Ossie model in the studio."""
    submit_form_model(doc, file_name)
    ss.ossie_loaded["notes"] = ["Written from a plain-English description."]
    ss.graph_msg = f"Opened {file_name}, written from your description"


def remember_model(path: str | None = None, model: str | None = None) -> None:
    """What the open model was loaded from, so saves go to its folder and changes can be diffed."""
    m = re.match(r".*/(\d{8}T\d+Z)\.[a-z.]*yaml$", path or "")
    ss.model_ref = {"model": store.slug(model or ss.onto.get("ontology", {}).get("name") or "model"),
                    "version": m[1] if m else "", "path": path or "", "text": lc.ossie_text(ss.onto)[0]}


def open_text(text: str, file_name: str, path: str | None = None, force: bool = False) -> str | None:
    """Open a stored or pasted YAML: a studio ontology as is, an Apache Ossie model after validation.
    Returns an error message (and leaves the open model alone) when it cannot be opened."""
    model = path.split("/")[-3] if path and "/versions/" in path else (path.split("/")[-2] if path else None)
    if store.kind_of_text(text) == store.ONTOLOGY:
        new = yaml.safe_load(text)
        new.setdefault("layout", {})
        ss.onto = refresh_index(new)
        ss.pop("ossie_loaded", None)
    else:
        rep = ossie.validate_text(text, file_name)
        ss.ossie_report = rep
        ss.ossie_key = ("text", file_name, hashlib.sha1(text.encode("utf-8")).hexdigest())
        if not rep.convertible:
            return f"{file_name} cannot be read as an Apache Ossie model: {rep.headline()}"
        if rep.errors and not force:
            return (f"{file_name} has {len(rep.errors)} validation error(s). Tick **Open even if it has "
                    "validation errors** to open it anyway, or see the report.")
        ss.onto = load_ossie(rep, 0)
    gv.ensure(ss.onto)
    ss.model_source = file_name if not path else None
    remember_model(path, model)
    ss.selection, ss.last_nonce, ss.graph_msg = {"kind": None}, None, f"Opened {file_name}"
    ss.graph_key += 1
    return None


def then_network(open_model):
    """Wrap an "open this model" callback: when it succeeds, the rerun its page asks for lands on Network."""
    def opened(*args, **kwargs):
        err = open_model(*args, **kwargs)
        if not err:
            ss["_goto"] = "network"
        return err
    return opened


def open_rules_model(text: str, file_name: str) -> str | None:
    """The Rule Engine's "Open in Ontology Studio": load its Ossie output like a pasted model."""
    err = open_text(text, file_name, None, force=True)
    if not err:
        ss.ossie_loaded = {"key": None, "file": file_name, "notes": ["Generated by the rule engine."]}
    return err


open_error = None
if go:
    if source == "Saved version":
        try:
            open_error = open_text(store.load(version_path, user_token()), version_path.rsplit("/", 1)[-1],
                                   version_path, force=force_open)
        except Exception as e:  # noqa: BLE001
            open_error = str(e)
    elif source == "Paste YAML":
        open_error = open_text(paste_text, "pasted.yaml", None, force=force_open)
    elif source == "Ossie YAML":
        ss.onto = load_ossie(ossie_rep, ossie_model)
        gv.ensure(ss.onto)
        remember_model(None, ossie_rep.model_names()[ossie_model] if ossie_rep.models else None)
    else:
        ss.onto = build()
        ss.pop("ossie_loaded", None)
        ss.pop("model_ref", None)            # a brand-new model
    if not open_error:
        ss.selection, ss.last_nonce, ss.graph_msg = {"kind": None}, None, ss.graph_msg if source in (
            "Saved version", "Paste YAML") else None
        ss.graph_key += 1           # fresh diagram for a fresh ontology
        ss.model_source = {"Unity Catalog": f"{len(selected_fqns)} Unity Catalog object(s)",
                           "Upload file": getattr(uploaded, "name", None)}.get(source) or None
        if ss.onto is not None:
            goto("network")

onto = ss.onto
if onto is not None:
    gv.ensure(onto)
if open_error:
    st.error(open_error)

if view == "deploy":
    lc.deploy_page(onto, user_token(), uc_runner if ON_DATABRICKS else None, ON_DATABRICKS)
    st.stop()

if view == "new" and source == "SAP BusinessObjects" and ss.get("sapbo_view", True):
    sapbo_ui.workspace(then_network(open_text), uc_runner() if ON_DATABRICKS else None, ON_DATABRICKS,
                       then_network(open_rules_model))
    st.stop()


def model_open_note() -> None:
    if onto is not None:
        st.success(f"**{(onto.get('ontology') or {}).get('name') or 'A model'}** is open.")
        st.page_link(PAGES["network"], label="Go to the network", icon=":material/hub:")


if view == "open":
    if source in ("Ossie YAML", "Paste YAML", "Saved version") and ss.get("ossie_report") is not None \
            and (source != "Ossie YAML" or ossie_rep is not None) and onto is None:
        st.caption(f"File: **{ss.ossie_report.file_name}**")
        ossie_ui.report_view(ss.ossie_report, key="landing")
        st.stop()
    model_open_note()
    if onto is None:
        st.subheader("Saved versions")
        if store.enabled():
            st.caption(f"Store: `{store.root()}`")
            rows = [v.as_row() | {"model": v.model} for v in store.all_versions(user_token())[:200]]
            if rows:
                st.dataframe(pd.DataFrame(rows)[["model", "version", "kind", "saved by", "note", "errors"]],
                             hide_index=True, use_container_width=True)
            else:
                st.caption("No versions saved yet.")
        else:
            lc._store_missing()
    st.stop()

if view == "new":
    model_open_note()
    if onto is None:
        st.caption("You get a network of classes and relationships you can edit, plus exports as ontology YAML, "
                   "Apache Ossie YAML and Databricks metric views. Already have an Apache Ossie model? Use "
                   "**Open saved model**. Prefer forms or plain English? Try **YAML form editor** or "
                   "**Describe in English**.")
    st.stop()

if view == "describe":
    st.caption(f"{VIEW_GROUP} › {VIEW_TITLE}")
    export_ui.describe_tab(then_network(open_described_model))
    st.stop()
if view == "form":
    st.caption(f"{VIEW_GROUP} › {VIEW_TITLE}")
    ossie_form.editor_tab(onto, submit_form_model)
    st.stop()
if view == "rules":
    st.caption(f"{VIEW_GROUP} › {VIEW_TITLE}")
    rule_engine_ui.rule_engine_tab(onto, sapbo_ui.loaded_sources(), then_network(open_rules_model))
    st.stop()

if onto is None:
    st.caption(f"{VIEW_GROUP} › {VIEW_TITLE}")
    st.header(VIEW_TITLE)
    st.info("No model is open yet. Build one from your tables, or open a saved Apache Ossie model.")
    with st.container(horizontal=True):
        st.page_link(PAGES["new"], label="New model", icon=":material/add_circle:")
        st.page_link(PAGES["open"], label="Open saved model", icon=":material/folder_open:")
    st.stop()

# =========================================================================== #
# Header metrics
# =========================================================================== #
classes, ops = onto["classes"], onto["object_properties"]
n_rel = sum(1 for p in ops.values() if p.get("join") and p["cardinality"] != "one-to-many") \
    - sum(1 for p in ops.values() if p["cardinality"] == "many-to-many") // 2
pending = [s for s in onto.get("suggested_relationships", []) if s.get("status") == "proposed"]
roles = pd.Series([c.get("role", "entity") for c in classes.values()]).value_counts().to_dict()
_ready = an.readiness(onto, ss.get("runner", {}).get("kind"))
_chips = [(len(classes), "classes"), (f"{roles.get('fact', 0)} / {roles.get('dimension', 0)}", "facts / dims"),
          (n_rel, "relationships"), (len(onto.get("metrics", [])), "metrics")]
if pending:
    _chips.append((len(pending), "suggestions"))
if onto.get("domains"):
    _chips.append((len(onto["domains"]), "domains"))
_chip_html = "".join(f'<span class="os-chip"><b>{v}</b> {lbl}</span>' for v, lbl in _chips)
_notes = onto.get("warnings", [])
h_left, h_right = st.columns([2.2, 1.8], vertical_alignment="bottom")
with h_left:
    st.caption(f"{VIEW_GROUP} › {VIEW_TITLE}")
    st.header(VIEW_TITLE)
    st.markdown(f'<div class="os-chips">{_chip_html}</div>', unsafe_allow_html=True)
with h_right:
    with st.container(horizontal=True, horizontal_alignment="right"):
        with st.popover(f"{'✅' if _ready['ready'] else '🟡'} {_ready['verdict'].capitalize()}"
                        + (f" · {len(_notes)} note(s)" if _notes else ""),
                        help="How ready the model is for questions, and notes from the build"):
            st.markdown(f"**Readiness: {_ready['verdict']}.** {_ready['next_step']}  \n{_ready['facts']}")
            for w in _notes[:8]:
                st.warning(w)
        if view != "versions" and st.button("Save version", icon=":material/save:", key="hdr_save"):
            goto("versions")
        if st.button("Deploy", icon=":material/rocket_launch:", type="primary", key="hdr_deploy"):
            goto("deploy")

# =========================================================================== #
# Export: loss report, graph files, AI evidence (ideas from Ontology Anything)
# =========================================================================== #
if view == "export":
    export_ui.export_tab(onto)

# =========================================================================== #
# Network + inspector
# =========================================================================== #
if view == "network":
    left, right = st.columns([2.6, 1.2], gap="medium")
    with left:
        evt = network(onto, height=660, dark=theme.is_dark(), message=ss.graph_msg, selected=ss.selection,
                      key=f"graph_{ss.graph_key}", engine=ss.get("diagram"))
        _eng = diagram_engine(ss.get("diagram"))
        if _eng == "unity":
            st.caption("Concepts (yellow), their source tables (lavender) and metrics (rose) as in the Unity Ontology "
                       "graph view · tick types on and off in the checklist · **Filter** highlights matches · drag to "
                       "arrange · scroll to zoom · **＋ Connect**: drag from the concept holding the key to the concept "
                       "it points to · click a relationship to **Repoint** or **Delete** it · dashed orange = "
                       "suggestion (Accept/Reject) · dotted green = lineage · hover for details.")
        elif _eng == "svelvet":
            st.caption("Drag to arrange · scroll to zoom · **＋ Connect**: click the class holding the key, then "
                       "the class it points to · select a relationship to **Repoint** or **Delete** · crow's feet "
                       "mark the many side · dashed orange = suggestion (Accept/Reject) · dotted green = lineage · "
                       "hover for details · **Re-layout** runs the automatic layout again.")
        else:
            st.caption("Drag to arrange · scroll to zoom · double-click a class to focus · **＋ Connect**: drag from "
                       "the class holding the key to the class it points to · select a relationship to **Repoint** "
                       "or **Delete** · crow's feet mark the many side · dashed orange = suggestion (Accept/Reject) "
                       "· dotted green = lineage · hover for details.")
    if evt and evt.get("nonce") != ss.last_nonce:
        ss.last_nonce = evt["nonce"]
        try:
            msg, sel = handle_event(onto, evt)
        except Exception as e:  # noqa: BLE001
            msg, sel = f"Edit failed: {e}", None
        if sel is not None:
            ss.selection = sel
        if evt["type"] not in ("positions",):
            ss.graph_msg = msg
            md.log_change(onto, msg, lc.current_user())
            st.rerun()

    with right:
        sel = ss.selection or {"kind": None}
        # ---------------- class inspector ----------------
        if sel.get("kind") == "node" and sel.get("id") in classes:
            cid = sel["id"]
            c = classes[cid]
            st.subheader(cid)
            st.caption(f'{c.get("source_fqn") or c.get("source_table", "")} · '
                       f'{c.get("instance_count", "?")} rows')
            with st.form(f"cls_{cid}"):
                new_name = st.text_input("Class name", cid)
                role = st.selectbox("Role", ROLES, index=ROLES.index(c.get("role", "entity"))
                                    if c.get("role", "entity") in ROLES else 2)
                desc = st.text_area("Description", c.get("description", "") or "", height=70)
                syn = st.text_input("Synonyms (comma separated)", ", ".join(c.get("synonyms", [])))
                doms = st.text_input("Domains (comma separated)", ", ".join(c.get("domains") or []))
                cert = c.get("certification") or {}
                g1, g2 = st.columns(2)
                cstatus = g1.selectbox("Status", gv.STATUSES, index=gv.STATUSES.index(cert.get("status", "draft")))
                cowner = g2.text_input("Owner", cert.get("owner") or "")
                cnote = st.text_input("Reviewer note", c.get("review_note") or "",
                                      placeholder="What a reviewer should know or check")
                if st.form_submit_button("Apply", type="primary"):
                    redo = cert.get("status") == "certified" and cstatus == "certified" and (
                        new_name != cid or desc.strip() != (c.get("description") or "").strip())
                    if redo:                           # a certified definition that changed needs a new review
                        cstatus = "draft"
                    try:                               # stewardship: check before anything changes
                        if cstatus != cert.get("status", "draft"):
                            gv.check_publish(onto, gui.current_user(), [d for d in doms.split(",") if d.strip()]
                                             or c.get("domains") or [], cstatus, cert.get("status", "draft"))
                    except PermissionError as e:
                        st.error(str(e))
                        st.stop()
                    ed.update_class(onto, cid, role=role, description=desc,
                                    synonyms=syn.split(",") if syn else [])
                    if cnote.strip():
                        c["review_note"] = cnote.strip()
                    else:
                        c.pop("review_note", None)
                    try:
                        gv.certify(onto, "class", cid, cstatus, owner=cowner or None, by=gui.current_user(),
                                   domains=[d for d in doms.split(",") if d.strip()])
                    except PermissionError as e:
                        st.error(str(e))
                        st.stop()
                    if new_name != cid:
                        try:
                            new = ed.rename_class(onto, cid, new_name)
                            ss.selection = {"kind": "node", "id": new}
                        except ValueError as e:
                            st.error(str(e))
                            st.stop()
                    commit(f"Updated {new_name}" + (": its certified definition changed, so it is back to draft"
                                                    if redo else ""))
            st.markdown("**Columns** — role & aggregation")
            rows = [{"property": pid, "column": p.get("source_column", pid), "type": p.get("range"),
                     "role": p.get("semantic_role", "dimension"), "aggregation": p.get("aggregation"),
                     "description": p.get("description") or ""}
                    for pid, p in c["data_properties"].items()]
            edited = st.data_editor(
                pd.DataFrame(rows), hide_index=True, width="stretch", key=f"props_{cid}",
                disabled=["property", "column", "type"],
                column_config={"role": st.column_config.SelectboxColumn(options=PROP_ROLES),
                               "aggregation": st.column_config.SelectboxColumn(options=AGGS)})
            if st.button("Apply column changes", key=f"apply_props_{cid}"):
                for r in edited.itertuples(index=False):
                    ed.update_property(onto, cid, r.property, semantic_role=r.role,
                                       aggregation=r.aggregation if isinstance(r.aggregation, str) else None,
                                       description=r.description)
                commit(f"Updated columns of {cid}")
            st.markdown("**Metrics**")
            mine = [x for x in onto.get("metrics", []) if x.get("base_class") == cid]
            for x in mine:
                a, b = st.columns([5, 1])
                a.markdown(f"`{x['name']}` = `{x['sql']}`")
                if b.button("✕", key=f"delm_{cid}_{x['name']}", help="Delete metric"):
                    ed.delete_metric(onto, x["name"])
                    commit(f"Deleted metric {x['name']}")
            with st.form(f"addm_{cid}", clear_on_submit=True):
                st.caption("Add / replace a metric (SQL over this class's columns). With live data it is run "
                           "read-only first, and nothing is saved if the database rejects it.")
                mn = st.text_input("Name", placeholder="gross_margin")
                msql = st.text_input("SQL", placeholder="SUM(net_amount) - SUM(cost)")
                mdesc = st.text_input("Description")
                if st.form_submit_button("Save metric") and mn and msql:
                    run_ = wb.make_run(ss.get("runner", {}), uc_runner)
                    err = md.test_expression(run_, onto, cid, msql, "measure",
                                             wb.dialect_of(ss.get("runner", {}))) if run_ else None
                    if err:
                        st.error(f"Not saved, the database rejected it: {err}")
                    else:
                        ed.upsert_metric(onto, mn, cid, msql, mdesc)
                        commit(f"Saved metric {mn}" + ("" if run_ else " (not tested: no live data)"))

        # ---------------- relationship inspector ----------------
        elif sel.get("kind") == "edge" and sel.get("edge_kind") == "rel" and sel.get("pid") in ops:
            pid = ed.forward_pid(onto, sel["pid"])
            p = ops[pid]
            st.subheader(pid)
            st.caption(f'{p["domain"]} → {p["range"]} · provenance: {p.get("provenance", "?")}'
                       + (f' · confidence {p["confidence"]:.0%}' if p.get("confidence") else ""))
            dcols, rcols = ed.class_columns(onto, p["domain"]), ed.class_columns(onto, p["range"])
            cur_from = [x.rpartition(".")[2] for x in p["join"]["from"]]
            cur_to = [x.rpartition(".")[2] for x in p["join"]["to"]]
            siblings = [q for q, x in ops.items() if x.get("join") and x.get("domain") == p["domain"]
                        and x.get("range") == p["range"] and x.get("cardinality") in ("many-to-one", "one-to-one")]
            with st.form(f"rel_{pid}"):
                name = st.text_input("Name", pid)
                card = st.selectbox("Cardinality", CARDS, index=CARDS.index(p["cardinality"])
                                    if p["cardinality"] in CARDS else 0)
                fcols = st.multiselect(f"{p['domain']} columns (key side)", dcols,
                                       default=[x for x in cur_from if x in dcols])
                tcols = st.multiselect(f"{p['range']} columns (referenced)", rcols,
                                       default=[x for x in cur_to if x in rcols])
                rrole = st.text_input("Role", p.get("role") or "", placeholder="e.g. billing, delivery",
                                      help="The business role when several columns join the same two classes.")
                rdesc = st.text_input("Description", p.get("description") or "")
                rdef = st.checkbox("Default join between these two classes", value=bool(p.get("default")),
                                   disabled=len(siblings) < 2,
                                   help="Used by Ask, join paths and the SQL checker when a question does not say "
                                        "which role it means.")
                c1, c2 = st.columns(2)
                apply_ = c1.form_submit_button("Apply", type="primary")
                delete_ = c2.form_submit_button("Delete")
            if apply_:
                if len(fcols) != len(tcols) or not fcols:
                    st.error("Pick the same number of columns on both sides.")
                else:
                    new = ed.update_relationship(onto, pid, fcols, tcols, card, new_name=name)
                    for k, v in (("role", rrole.strip()), ("description", rdesc.strip())):
                        if v:
                            ops[new][k] = v
                        else:
                            ops[new].pop(k, None)
                    if len(siblings) > 1 and rdef:
                        md.set_default(onto, new)
                    elif not rdef:
                        ops[new].pop("default", None)
                    ss.selection = {"kind": "edge", "edge_kind": "rel", "pid": new, "id": f"rel:{new}"}
                    commit(f"Updated {new}")
            if delete_:
                ed.delete_relationship(onto, pid)
                ss.selection = {"kind": None}
                commit(f"Deleted {pid}")
            st.caption("Repoint either end from the diagram toolbar.")

        # ---------------- suggestion inspector ----------------
        elif sel.get("kind") == "edge" and sel.get("edge_kind") == "sug":
            s = next((x for x in onto.get("suggested_relationships", []) if x["id"] == sel.get("sid")), None)
            if s:
                st.subheader("Suggested relationship")
                st.markdown(f"**{s['domain']}**.`{s['from_cols'][0]}` → **{s['range']}**.`{s['to_cols'][0]}`")
                st.progress(float(s["confidence"]), f"confidence {s['confidence']:.0%}")
                for e in s.get("evidence", []):
                    st.write("•", e)
                c1, c2 = st.columns(2)
                if c1.button("✓ Accept", type="primary", use_container_width=True):
                    pid = ed.accept_suggestion(onto, s["id"])
                    ss.selection = {"kind": "edge", "edge_kind": "rel", "pid": pid, "id": f"rel:{pid}"}
                    commit(f"Accepted → {pid}")
                if c2.button("✕ Reject", use_container_width=True):
                    ed.reject_suggestion(onto, s["id"])
                    ss.selection = {"kind": None}
                    commit("Suggestion rejected")

        # ---------------- lineage inspector ----------------
        elif sel.get("kind") == "edge" and sel.get("edge_kind") == "lin":
            idx = int(str(sel.get("id", "lin:0")).split(":")[1])
            lin = onto.get("lineage", {}).get("tables", [])
            if idx < len(lin):
                e = lin[idx]
                st.subheader("Lineage")
                st.markdown(f"**{e['source']}** feeds **{e['target']}**")
                st.caption(f"{e.get('events', 0)} events · last seen {e.get('last_seen', '?')}")
                colmap = [c for c in onto["lineage"].get("columns", [])
                          if c["source"].rsplit(".", 1)[0] == e["source"]
                          and c["target"].rsplit(".", 1)[0] == e["target"]]
                if colmap:
                    st.dataframe(pd.DataFrame([{"from": c["source"].rsplit(".", 1)[1],
                                                "to": c["target"].rsplit(".", 1)[1],
                                                "events": c["events"]} for c in colmap]),
                                 hide_index=True, width="stretch")

        # ---------------- nothing selected ----------------
        else:
            st.subheader("Inspector")
            st.caption("Click a class or a relationship in the diagram to edit it.")
            with st.form("add_rel"):
                st.markdown("**Add a relationship**")
                names = list(classes)
                d = st.selectbox("From (holds the key)", names)
                r = st.selectbox("To (referenced)", names, index=min(1, len(names) - 1))
                card = st.selectbox("Cardinality", CARDS)
                if st.form_submit_button("Add", type="primary"):
                    pid = ed.add_relationship(onto, d, r, cardinality=card)
                    ss.selection = {"kind": "edge", "edge_kind": "rel", "pid": pid, "id": f"rel:{pid}"}
                    commit(f"Added {pid}")
            if pending:
                st.markdown(f"**{len(pending)} suggestions** waiting")
                c1, c2 = st.columns(2)
                if c1.button("Accept all ≥ 60%", use_container_width=True):
                    for s in list(pending):
                        if s["confidence"] >= 0.6:
                            ed.accept_suggestion(onto, s["id"])
                    commit("Accepted suggestions ≥ 60%")
                if c2.button("Reject all", use_container_width=True):
                    for s in pending:
                        ed.reject_suggestion(onto, s["id"])
                    commit("Rejected all suggestions")
            if st.button("Re-classify facts / dimensions / measures"):
                semantics.classify(onto, overwrite=True)
                commit("Re-classified")

# =========================================================================== #
# Ontology YAML
# =========================================================================== #
yaml_text = to_yaml(onto)
if view == "ontology_yaml":
    issues = validate(onto)
    if issues:
        with st.expander(f"⚠️ {len(issues)} validation note(s)"):
            for i in issues:
                st.write("•", i)
    include_layout = st.checkbox("Include diagram layout in the export", value=True)
    export_text = yaml_text if include_layout else to_yaml({k: v for k, v in onto.items() if k != "layout"})
    edited_yaml = st.text_area("Ontology (edit and apply to update the diagram; you can also paste an Apache "
                               "Ossie model here)", export_text, height=480,
                               key=f"yaml_{hash(export_text)}")
    c1, c2, c3 = st.columns(3)
    fname = re.sub(r"\W+", "_", onto["ontology"]["name"]).strip("_").lower() + ".ontology.yaml"
    c1.download_button("⬇️ Download ontology YAML", edited_yaml, file_name=fname,
                       mime="application/x-yaml", type="primary", use_container_width=True)
    if c2.button("Apply YAML edits", use_container_width=True, disabled=edited_yaml == export_text):
        try:
            new = yaml.safe_load(edited_yaml)
            if isinstance(new, dict) and "datasets" in new and "classes" not in new:
                err = open_text(edited_yaml, "pasted.ossie.yaml")      # Apache Ossie: validate, then open
                if err:
                    raise ValueError(err + " The report is on the Apache Ossie page.")
                st.rerun()
            assert isinstance(new, dict) and "classes" in new and "object_properties" in new
            new.setdefault("layout", onto.get("layout", {}))
            ss.onto = refresh_index(new)
            ss.graph_key += 1
            st.rerun()
        except Exception as e:  # noqa: BLE001
            st.error(f"Not a valid ontology: {e}")
    if store.enabled():
        if c3.button("💾 Save version to Volume", use_container_width=True):
            from modules.db_connection import get_user_token
            try:
                v = store.save(yaml_text, lc.default_model_name(onto), get_user_token(), kind=store.ONTOLOGY,
                               author=lc.current_user(), note="studio ontology (Ontology YAML page)")
                st.success(f"Saved {v.path} (as {v.written_as})")
                lc.forget_store_cache()
            except Exception as e:  # noqa: BLE001
                st.error(str(e))
    else:
        c3.caption("Set ONTOLOGY_STORE to save versions to a Volume.")

# =========================================================================== #
# Apache Ossie: validation report, export, validate any document
# =========================================================================== #
if view == "versions":
    lc.versions_tab(onto, user_token(), lambda text, path: open_text(text, path.rsplit("/", 1)[-1], path, force=True))
    mu.changes_view(onto)

if view == "ossie":
    st.markdown(f"[Apache Ossie](https://github.com/apache/ossie) is the vendor-neutral exchange format for "
                f"semantic models. Files are checked against the official JSON Schema of the version they "
                f"declare (current: `{ossie.CURRENT_VERSION}`), then with the reference validator's semantic "
                "checks and a few modelling lints.")
    pending_rep = ss.get("ossie_report")
    loaded = ss.get("ossie_loaded")
    if pending_rep is not None:
        is_loaded = bool(loaded and loaded.get("key") == ss.get("ossie_key"))
        st.subheader(f"📄 {pending_rep.file_name}" + ("" if is_loaded else " (uploaded, not loaded)"))
        for n in (loaded or {}).get("notes", []) if is_loaded else []:
            st.caption(f"Loaded after upgrade: {n}")
        ossie_ui.report_view(pending_rep, key="tab")
        st.divider()

    st.subheader(f"⬇️ Export this ontology as Apache Ossie {ossie.CURRENT_VERSION}")
    oc1, oc2 = st.columns(2)
    keep_studio = oc1.checkbox("Keep studio details as ONTOLOGY_STUDIO extensions", value=True,
                               help="Roles, aggregations, value meanings, rules and provenance travel in "
                                    "nonportable_extensions, so a round trip through Ossie loses nothing. "
                                    "Other tools ignore them.")
    keep_layout = oc2.checkbox("Include the diagram layout", value=False)
    fingerprint = json.dumps({k: v for k, v in onto.items() if keep_layout or k != "layout"},
                             sort_keys=True, default=str)
    xkey = (hashlib.sha1(fingerprint.encode("utf-8")).hexdigest(), keep_studio, keep_layout)
    if ss.get("ossie_export_key") != xkey:
        x_doc, x_notes = ossie.from_ontology(onto, include_studio=keep_studio, include_layout=keep_layout)
        x_text = ossie.dump_yaml(x_doc)
        x_name = ossie_ui.stem(str(x_doc.get("name") or "model")) + ".ossie.yaml"
        ss.ossie_export = {"text": x_text, "notes": x_notes, "name": x_name,
                           "report": ossie.validate_text(x_text, x_name), "doc": x_doc}
        ss.ossie_export_key = xkey
    ex = ss.ossie_export
    ossie_ui.headline(ex["report"])
    for n in ex["notes"]:
        st.caption("• " + n)
    d1, d2, _ = st.columns([1.3, 1.3, 2])
    d1.download_button("⬇️ Ossie YAML", ex["text"], file_name=ex["name"], mime="application/x-yaml",
                       type="primary", use_container_width=True)
    d2.download_button("⬇️ Ossie JSON", json.dumps(ex["doc"], indent=2, default=str),
                       file_name=ex["name"].replace(".yaml", ".json"), mime="application/json",
                       use_container_width=True)
    with st.expander("Preview the exported document"):
        st.code(ex["text"], language="yaml")
    if ex["report"].findings:
        with st.expander(f"Export check details ({len(ex['report'].findings)} finding(s))"):
            ossie_ui.report_view(ex["report"], key="export", show_stats=False, upgrade=False)

    st.divider()
    st.subheader("💾 Publish to the Volume store")
    st.caption("Saves this Ossie export as a new version under ONTOLOGY_STORE (history, compare and restore are "
               "on the Versions page). Deploy it next to its tables with **Deploy to Databricks**.")
    lc.save_box(onto, user_token(), key="ox")

    st.divider()
    st.subheader("🔎 Validate another document")
    v1, v2 = st.columns([2, 1])
    pasted = v1.text_area("Paste Ossie YAML or JSON", height=180, key="ossie_paste",
                          placeholder="version: 0.3.0.dev0\nname: sales\ndatasets:\n  - name: orders\n    "
                                      "source: main.sales.orders")
    v_strict = v2.checkbox("Require the current version", value=False, key="ossie_paste_strict")
    v2.caption("Nothing is loaded or changed; this only checks the text.")
    if v2.button("Validate", type="primary", disabled=not pasted.strip(), use_container_width=True):
        ss.ossie_paste_report = ossie.validate_text(pasted, "pasted.yaml", strict=v_strict)
    if ss.get("ossie_paste_report") is not None and pasted.strip():
        ossie_ui.report_view(ss.ossie_paste_report, key="paste")

# =========================================================================== #
# Metric views
# =========================================================================== #
if view == "metric_views":
    facts = mv.fact_classes(onto)
    custom = onto.get("metric_views") or {}
    mv_mode = st.segmented_control("Metric views", ["📄 Views", "➕ New metric view"], default="📄 Views",
                                   key="mv_mode", label_visibility="collapsed") or "📄 Views"
    if mv_mode == "➕ New metric view":
        mvb.builder(onto, commit,
                    (lambda sql: uc_runner()(sql)) if ss.get("runner", {}).get("kind") == "uc" else None)
    elif not facts and not custom:
        st.info("No fact classes found. Mark a class as **fact** in the inspector (or give it measure "
                "columns) to generate a metric view, or build one in **➕ New metric view**.")
    else:
        views = {f: mv.to_yaml(mv.build_metric_view(onto, f)) for f in facts}
        targets = {f: (".".join(classes[f]["source_fqn"].split(".")[:2]) + "." if classes[f].get("source_fqn")
                       else "") + mv.view_name(onto, f) for f in facts}
        for n, c in custom.items():                     # ★ = made in ➕ New metric view
            views[f"★ {n}"], targets[f"★ {n}"] = mv.to_yaml(c["view"]), c.get("target") or n
        opts, pick = list(views), ss.get("mv_view_pick")
        fsel = st.selectbox("Metric view", opts, index=opts.index(pick) if pick in opts else 0,
                            format_func=lambda f: f if f.startswith("★") else f"{f} ({classes[f].get('source_table')})")
        ss.mv_view_pick = fsel     # widget state is wiped by an st.rerun() earlier in the run (e.g. Refresh list)
        st.code(views[fsel], language="yaml")
        target = st.text_input("Metric view name (catalog.schema.view)", targets[fsel], key=f"mvt_{fsel}")
        ddl = mv.ddl(views[fsel], target)
        with st.expander("Deploy SQL"):
            st.code(ddl, language="sql")
        c1, c2, c3 = st.columns(3)
        c1.download_button("⬇️ This metric view (.yaml)", views[fsel],
                           file_name=f"{targets[fsel].rpartition('.')[2]}.yaml",
                           mime="application/x-yaml", use_container_width=True)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for f, y in views.items():
                n = targets[f].rpartition(".")[2]
                z.writestr(f"{n}.yaml", y)
                z.writestr(f"{n}.sql", mv.ddl(y, targets[f]))
            z.writestr("ontology.yaml", yaml_text)
        c2.download_button("⬇️ All metric views + ontology (.zip)", buf.getvalue(),
                           file_name="metric_views.zip", mime="application/zip", use_container_width=True)
        can_deploy = ss.get("runner", {}).get("kind") == "uc" and target.count(".") == 2
        if c3.button("🚀 Deploy to Unity Catalog", disabled=not can_deploy, use_container_width=True,
                     help="Runs CREATE OR REPLACE VIEW … WITH METRICS with your permissions "
                          "(needs CREATE TABLE on the schema)."):
            try:
                uc_runner()(ddl)
                st.success(f"Created metric view {target}")
            except Exception as e:  # noqa: BLE001
                st.error(f"Deploy failed: {e}")
        if fsel.startswith("★") and st.button("🗑️ Remove this view from the model", key=f"mvrm_{fsel}"):
            onto["metric_views"].pop(fsel[2:], None)
            commit(f"Metric view {fsel[2:]} removed")

# =========================================================================== #
# Semantic layer
# =========================================================================== #
if view == "semantic":
    mu.search_box(onto)
    st.markdown("**Value meanings** — what coded values stand for")
    vms = onto.get("value_meanings", [])
    if vms:
        vm_rows = [{"class": v["class"], "property": v["property"], "code": code, "meaning": meaning,
                    "provenance": v.get("provenance")} for v in vms for code, meaning in v["values"].items()]
        edited_vm = st.data_editor(pd.DataFrame(vm_rows), hide_index=True, width="stretch",
                                   disabled=["class", "property", "code", "provenance"], key="vm_editor")
        if st.button("Apply value meanings"):
            for r in edited_vm.itertuples(index=False):
                for v in vms:
                    if v["class"] == r[0] and v["property"] == r[1] and r.meaning \
                            and v["values"].get(r.code) != r.meaning:
                        v["values"][r.code] = r.meaning
                        v["provenance"] = "manual"
            commit("Value meanings updated")
    else:
        st.caption("No coded columns detected (turn on data profiling to find them).")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Metrics**")
        if onto.get("metrics"):
            st.dataframe(pd.DataFrame(onto["metrics"]), hide_index=True, width="stretch")
    with c2:
        st.markdown("**Business rules**")
        if onto.get("rules"):
            st.dataframe(pd.DataFrame(onto["rules"]), hide_index=True, width="stretch")
        else:
            st.caption("None yet — enable LLM enrichment and upload docs that describe them.")
    wb.glossary_box(onto, commit)
    st.markdown("**Synonyms index**")
    st.dataframe(pd.DataFrame([{"term": k, "maps to": v if isinstance(v, str) else ", ".join(v)}
                               for k, v in onto.get("synonyms_index", {}).items()]),
                 hide_index=True, width="stretch", height=260)

# =========================================================================== #
# Tables
# =========================================================================== #
if view == "tables":
    mu.rescan_box(onto, ss.get("runner", {}), uc_runner, commit)
    st.markdown("**Classes**")
    st.dataframe(pd.DataFrame([{"class": cid, "role": c.get("role"), "table": c.get("source_fqn")
                                or c.get("source_table"), "rows": c.get("instance_count"),
                                "identifier": ", ".join(c.get("identifier", [])),
                                "pk inferred": c.get("identifier_inferred", False),
                                "measures": sum(p.get("semantic_role") == "measure"
                                                for p in c["data_properties"].values()),
                                "unmapped columns": len({x.lower() for x in c.get("source_columns") or []}
                                                        - {str(p.get("source_column") or k).lower()
                                                           for k, p in c["data_properties"].items()}),
                                "new columns": ", ".join(c.get("new_columns") or [])}
                               for cid, c in classes.items()]), hide_index=True, width="stretch")
    st.markdown("**Relationships**")
    st.dataframe(pd.DataFrame([{"property": pid, "domain": p["domain"], "range": p["range"],
                                "cardinality": p["cardinality"], "provenance": p.get("provenance"),
                                "confidence": p.get("confidence"),
                                "join": ", ".join(p["join"]["from"]) + " → " + ", ".join(p["join"]["to"])}
                               for pid, p in ops.items() if p.get("join")]), hide_index=True, width="stretch")
    if onto.get("suggested_relationships"):
        st.markdown("**Suggestions**")
        st.dataframe(pd.DataFrame([{k: (", ".join(v) if isinstance(v, list) else v) for k, v in s.items()}
                                   for s in onto["suggested_relationships"]]), hide_index=True, width="stretch")

# =========================================================================== #
# Governed + learned knowledge, Ask, Monitor
# =========================================================================== #
if view == "glossary":
    explore_ui.glossary_page(onto, ss.get("runner", {}), uc_runner, ON_DATABRICKS, goto, commit)
if view == "insights":
    explore_ui.quick_insights_page(onto, ss.get("runner", {}), uc_runner, ON_DATABRICKS, goto, commit)
if view == "lineage":
    lineage_tab(onto, uc_runner, ON_DATABRICKS)
if view == "domains":
    gui.home_tab(onto, ss.get("runner", {}), uc_runner, ON_DATABRICKS)
if view == "manager":
    unity_ui.manager_tab(onto, ss.get("runner", {}), uc_runner, ON_DATABRICKS, user_token())
if view == "dictionary":
    dictionary_tab(onto, ss.get("runner", {}), uc_runner, ON_DATABRICKS)
if view == "knowledge":
    gui.knowledge_tab(onto, ss.get("runner", {}), uc_runner, ON_DATABRICKS)
if view == "review":
    gui.review_tab(onto, ON_DATABRICKS, ss.get("runner", {}), uc_runner)
if view == "ask":
    gui.ask_tab(onto, ss.get("runner", {}), uc_runner, ON_DATABRICKS)
if view == "monitor":
    gui.monitor_tab(uc_runner, ON_DATABRICKS)
