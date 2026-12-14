"""
🔎 Analyze Metadata (Streamlit): everything an SAP BO extract bundle or universe document set holds, on one tab,
before anything is converted. Data comes from modules/sapbo/analyze.py; the lineage diagram reuses the
🧬 Lineage tab's React Flow component.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from modules import lineage_ui
from modules.sapbo import analyze as an

ALL = "__all__"
SEV_ICON = {"error": "⛔", "warning": "⚠️", "info": "ℹ️"}
VIEWS = ["Overview", "Data Foundation", "Business Layer", "Reports", "Calculations", "Lineage", "Findings"]
# extended palette from .streamlit/config.toml (red stays the single accent)
TYPE_COLORS = {"Dimension": "#2B415C", "Detail / attribute": "#0088A8", "Measure": "#ED1C24", "Filter": "#D89F3A"}


def _df(rows, cols=None) -> pd.DataFrame:
    df = pd.DataFrame(rows)
    if cols and not df.empty:
        df = df[[c for c in cols if c in df.columns]]
    return df


def _table(rows, cols=None, height=None, key=None, **kw):
    df = _df(rows, cols)
    if df.empty:
        st.caption("Nothing of this kind in the upload.")
        return
    st.dataframe(df, hide_index=True, width="stretch", height=height or "auto", key=key, **kw)


def _get(sources: list[dict]) -> dict | None:
    """The analysis of the picked universe, cached per upload."""
    ss = st.session_state
    if not sources:
        return None
    names = [s["name"] for s in sources]
    pick = names[0]
    if len(names) > 1:
        pick = st.selectbox("Universe", names, key="sapbo_an_pick",
                            help="This upload holds several universes; each is analysed on its own.")
    src = next(s for s in sources if s["name"] == pick)
    cache = ss.setdefault("sapbo_an_cache", {})
    key = (src.get("sig"), pick)
    if key not in cache:
        with st.spinner("Reading every piece of metadata …"):
            cache.clear()
            cache[key] = an.analyze(src["bundle"])
    return cache[key]


def analyze_tab(sources: list[dict]) -> None:
    a = _get(sources)
    if a is None:
        st.info("Load an extract bundle or universe documents in the sidebar to analyse their metadata.")
        return
    _header(a)
    view = st.segmented_control("View", VIEWS, default="Overview", key="sapbo_an_view",
                                label_visibility="collapsed") or "Overview"
    {"Overview": _overview, "Data Foundation": _foundation, "Business Layer": _business, "Reports": _reports,
     "Calculations": _calculations, "Lineage": _lineage, "Findings": _findings}[view](a)
    st.divider()
    c1, c2, c3 = st.columns(3)
    stem = (a["universe"]["name"] or "universe").lower().replace(" ", "_")
    c1.download_button("Download metadata (CSV per section, .zip)", an.to_csv_zip(a), f"{stem}_metadata.zip",
                       "application/zip", width="stretch")
    c2.download_button("Download metadata (JSON)", an.to_json(a), f"{stem}_metadata.json", "application/json",
                       width="stretch")
    c3.download_button("Download summary (Markdown)", an.to_markdown(a), f"{stem}_metadata_summary.md",
                       "text/markdown", width="stretch")


def _header(a: dict) -> None:
    u, s, c, h = a["universe"], a["source"], a["counts"], a["health"]
    tool = s["tool"] or ("IDT (.unx)" if u["type"] == "UNX" else "Designer (.unv)" if u["type"] == "UNV" else "")
    st.subheader(f"{u['name']}")
    bits = [x for x in (tool and f"Built in {tool}", u["connection"] and f"Connection {u['connection']}",
                        u["engine"], u["dialect"] and f"Dialect {u['dialect']}",
                        u["qualifier"] and f"Owner {u['qualifier']}") if x]
    st.caption(" · ".join(bits))
    if s["layers_missing"]:
        st.error(f"Only part of this universe was supplied: **{', '.join(s['layers_missing'])}** missing. "
                 "What depends on it (joins, contexts, column types) is empty or inferred below.", icon="⛔")
    sev = {k: sum(1 for f in a["findings"] if f["severity"] == k) for k in SEV_ICON}
    m = st.columns(7)
    m[0].metric("Metadata health", f"{h['score']}/100", h["grade"], delta_color="off", delta_arrow="off",
                help="Average of the checks in Overview.")
    m[1].metric("Tables", c["tables"] + c["aliases"] + c["derived tables"],
                help=f"{c['tables']} tables, {c['aliases']} aliases, {c['derived tables']} derived tables")
    m[2].metric("Joins · contexts", f"{c['joins']} · {c['contexts']}")
    m[3].metric("Business objects", c["dimensions"] + c["details"] + c["measures"] + c["filters"],
                help=f"{c['dimensions']} dimensions, {c['details']} details, {c['measures']} measures, "
                     f"{c['filters']} filters in {c['classes']} classes")
    m[4].metric("Measures", c["measures"])
    m[5].metric("Reports", c["reports"], help=f"{c['data providers']} data providers, {c['report variables']} "
                                              f"variables, {c['report blocks']} blocks")
    m[6].metric("Issues", sev["error"] + sev["warning"], f"{an._n(sev['error'], 'error')} · {an._n(sev['warning'], 'warning')}",
                delta_color="off", delta_arrow="off", help=f"Plus {sev['info']} notes. Details under Findings.")


# --------------------------------------------------------------------------- #
def _overview(a: dict) -> None:
    u, s, c, h = a["universe"], a["source"], a["counts"], a["health"]
    left, right = st.columns([1.1, 1])
    with left:
        with st.container(border=True):
            st.markdown("**Highlights**")
            st.markdown("\n".join(f"- {x}" for x in a["insights"]))
        with st.container(border=True):
            st.markdown(f"**Metadata health · {h['score']}/100 ({h['grade']})**")
            for x in h["checks"]:
                st.progress(x["pct"] / 100, text=f"{x['check']}: {x['passed']} of {x['total']} ({x['pct']}%)")
                st.caption(x["why"])
    with right:
        with st.container(border=True):
            st.markdown("**Universe**")
            rows = [("Name", u["name"]), ("ID / CUID", " · ".join(x for x in (u["id"], u["cuid"]) if x)),
                    ("Type", u["type"]), ("Description", u["description"]), ("Connection", u["connection"]),
                    ("Database", u["engine"]), ("SQL dialect", u["dialect"]), ("Owner / qualifier", u["qualifier"]),
                    ("Source system", s["system"]), ("Extracted by", s["extractor"]),
                    ("Extracted at", s["extracted_at"]),
                    ("Documents", ", ".join(s["files"])),
                    ("Layers found", ", ".join(s["layers_found"] or []) if s["layers_found"] is not None else "")]
            rows += [(f"Method · {k}", v) for k, v in s["methods"].items()]
            props = pd.DataFrame([(k, v) for k, v in rows if v], columns=["Property", "Value"])
            st.dataframe(props, hide_index=True, width="stretch", height=35 * (len(props) + 1) + 3,
                         column_config={"Value": st.column_config.TextColumn(width="large")})
        with st.container(border=True):
            st.markdown("**Inventory**")
            inv = pd.DataFrame([{"Item": k, "Count": v} for k, v in c.items()])
            half = (len(inv) + 1) // 2
            i1, i2 = st.columns(2)
            i1.dataframe(inv.iloc[:half], hide_index=True, width="stretch")
            i2.dataframe(inv.iloc[half:], hide_index=True, width="stretch")
    if a["classes"]:
        st.markdown("**Business objects by class**")
        df = _df(a["classes"]).set_index("class")
        cols = [k for k in TYPE_COLORS if k in df.columns]
        if cols:
            st.bar_chart(df[cols].fillna(0), color=[TYPE_COLORS[k] for k in cols], horizontal=True,
                         height=max(220, 26 * len(df)), x_label="objects", y_label="")


def _foundation(a: dict) -> None:
    if not a["joins"] and a["source"]["layers_missing"]:
        st.warning("No Data Foundation in this upload: tables and columns below were inferred from object SQL; "
                   "there are no joins, cardinalities or contexts.")
    sub = st.radio("Show", ["Tables", "Columns", "Joins", "Contexts"], horizontal=True, key="sapbo_an_df",
                   label_visibility="collapsed")
    if sub == "Tables":
        _table(a["tables"], height=420, column_config={
            "derived SQL": st.column_config.TextColumn(width="large"),
            "objects": st.column_config.NumberColumn(help="Business objects whose SQL reads this table"),
            "reports": st.column_config.NumberColumn(help="Reports that read it, through objects or their SQL")})
        derived = [t for t in a["tables"] if t["derived SQL"]]
        for t in derived:
            with st.expander(f"Derived table {t['table']}"):
                st.code(t["derived SQL"], language="sql")
    elif sub == "Columns":
        names = sorted({c["table"] for c in a["columns"]})
        if not names:
            st.caption("No columns captured.")
            return
        pick = st.selectbox("Table", ["All tables"] + names, key="sapbo_an_coltab")
        rows = [c for c in a["columns"] if pick == "All tables" or c["table"] == pick]
        _table(rows, height=420)
    elif sub == "Joins":
        _table(a["joins"], height=420, column_config={"expression": st.column_config.TextColumn(width="large")})
    else:
        _table(a["contexts"], column_config={"tables": st.column_config.TextColumn(width="large")})


def _business(a: dict) -> None:
    sub = st.radio("Show", ["Objects", "Classes", "Measures", "Filters", "LOVs", "Prompts", "Hierarchies",
                            "Security", "@Functions"], horizontal=True, key="sapbo_an_bl",
                   label_visibility="collapsed")
    if sub == "Objects":
        c1, c2, c3 = st.columns([1.4, 1.2, 1.4])
        types = sorted({o["type"] for o in a["objects"]})
        pick_t = c1.pills("Type", types, default=types, selection_mode="multi", key="sapbo_an_types")
        classes = sorted({o["class"] for o in a["objects"]})
        pick_c = c2.selectbox("Class", ["All classes"] + classes, key="sapbo_an_class")
        q = c3.text_input("Search", key="sapbo_an_q", placeholder="name, SQL or description").strip().lower()
        rows = [o for o in a["objects"] if o["type"] in (pick_t or types)
                and (pick_c == "All classes" or o["class"] == pick_c)
                and (not q or q in " ".join(str(v) for v in o.values()).lower())]
        st.caption(f"{len(rows)} of {len(a['objects'])} objects")
        _table(rows, ["class", "object", "type", "data type", "select", "where", "aggregation", "tables", "LOV",
                      "parent", "hidden", "state", "used by reports", "reports", "description", "id"], height=460,
               column_config={"select": st.column_config.TextColumn(width="large"),
                              "description": st.column_config.TextColumn(width="large")})
    elif sub == "Classes":
        _table(a["classes"])
    elif sub == "Measures":
        _table(a["measures"], height=420, column_config={"select": st.column_config.TextColumn(width="large")})
    elif sub == "Filters":
        _table(a["filters"])
    elif sub == "LOVs":
        _table(a["lovs"])
        if not a["lovs"]:
            st.caption("Universe documents only list LOVs when the print included them.")
    elif sub == "Prompts":
        _table(a["prompts"])
    elif sub == "Hierarchies":
        _table(a["hierarchies"])
    elif sub == "Security":
        _table(a["security"])
    else:
        st.caption("BusinessObjects @functions in object SQL and how the pipeline resolves them.")
        _table(a["functions"], column_config={"detail": st.column_config.TextColumn(width="large")})


def _reports(a: dict) -> None:
    if not a["reports"]:
        st.info("No Web Intelligence reports in this upload. Universe documents describe the universe only; an "
                "extract bundle adds reports, their queries, variables and usage.")
        return
    sub = st.radio("Show", ["Reports", "Data providers", "Query filters", "Blocks", "Object usage", "SQL"],
                   horizontal=True, key="sapbo_an_rp", label_visibility="collapsed")
    if sub == "Reports":
        _table(a["reports"], height=400, column_config={
            "refreshes (90d)": st.column_config.ProgressColumn(
                format="%d", min_value=0, max_value=max((r["refreshes (90d)"] or 0) for r in a["reports"]) or 1)})
    elif sub == "Data providers":
        _table(a["data_providers"], height=420, column_config={"objects": st.column_config.TextColumn(width="large")})
    elif sub == "Query filters":
        _table(a["conditions"], height=420)
    elif sub == "Blocks":
        _table(a["blocks"], height=420)
    elif sub == "Object usage":
        st.caption("● = the report uses the object (result object, query filter or predefined filter).")
        _table(a["usage_matrix"], height=480)
    else:
        rid = st.selectbox("Report", [r["report"] for r in a["reports"]], key="sapbo_an_sqlr",
                           format_func=lambda x: next(r["name"] for r in a["reports"] if r["report"] == x))
        for s in [x for x in a["statements"] if x["report"] == rid]:
            st.caption(f"{s['data provider']} · statement {s['statement']} · tables {s['tables']}"
                       + ("" if s["parses"] else " · ⚠️ doesn't parse"))
            st.code(s["sql"], language="sql")


def _calculations(a: dict) -> None:
    sub = st.radio("Show", ["Universe measures", "Report variables", "Derived tables", "@Functions"],
                   horizontal=True, key="sapbo_an_calc", label_visibility="collapsed")
    if sub == "Universe measures":
        st.caption("How each measure is calculated in the universe: SQL aggregate, its own filter and the "
                   "projection function used when a report aggregates further.")
        _table(a["measures"], height=440, column_config={"select": st.column_config.TextColumn(width="large")})
    elif sub == "Report variables":
        if not a["variables"]:
            st.caption("No report variables in this upload.")
            return
        st.caption("Web Intelligence formulas, what they reference and whether they convert to a governed metric.")
        _table(a["variables"], height=440, column_config={"formula": st.column_config.TextColumn(width="large"),
                                                          "note": st.column_config.TextColumn(width="large")})
    elif sub == "Derived tables":
        rows = [t for t in a["tables"] if t["derived SQL"]]
        if not rows:
            st.caption("No derived tables.")
        for t in rows:
            st.markdown(f"**{t['table']}** · {t['columns']} columns · used by {t['objects']} objects")
            st.code(t["derived SQL"], language="sql")
    else:
        _table(a["functions"], column_config={"detail": st.column_config.TextColumn(width="large")})


def _lineage(a: dict) -> None:
    ss = st.session_state
    opts = an.focus_options(a)
    ids = [ALL] + [i for i, _ in opts]
    labels = dict(opts) | {ALL: "Whole universe"}
    pending = ss.pop("sapbo_an_focus_pending", None)
    if pending in ids:
        ss["sapbo_an_focus"] = pending
    default = next((i for i in ids if i.startswith("rpt:")), ALL)
    if "sapbo_an_focus" not in ss or ss["sapbo_an_focus"] not in ids:
        ss["sapbo_an_focus"] = default
    c1, c2 = st.columns([2, 1])
    focus = c1.selectbox("Centre on", ids, key="sapbo_an_focus",
                         format_func=labels.get,
                         help="Shows everything upstream and downstream of one report, class or table.")
    c2.caption("Unity Catalog → Data Foundation → Business Layer classes → reports. Click a column to trace it, "
               "ⓘ shows how an object or variable is calculated, double-click a card to centre on it.")
    res = an.lineage_graph(a, None if focus == ALL else focus)
    g = res["graph"]
    msg = f"{len(g['nodes'])} cards · {len(g['col_edges'])} column links"
    if res["truncated"]:
        msg += " · trimmed to 60 cards, centre on one item to see all of it"
    evt = lineage_ui._diagram(g, 720, msg, key="sapbo_an_graph")
    if evt and evt.get("nonce") != ss.get("sapbo_an_nonce"):
        ss["sapbo_an_nonce"] = evt["nonce"]
        if evt.get("type") == "root" and evt.get("table"):
            ss["sapbo_an_focus_pending"] = evt["table"]
            st.rerun()
    with st.expander("Column lineage as a table"):
        _table(a["lineage"], height=380)


def _findings(a: dict) -> None:
    if not a["findings"]:
        st.success("No design issues found.")
        return
    sev = [s for s in SEV_ICON if any(f["severity"] == s for f in a["findings"])]
    c1, c2 = st.columns([1.2, 2])
    pick = c1.pills("Severity", sev, default=sev, selection_mode="multi", key="sapbo_an_sev",
                    format_func=lambda s: f"{SEV_ICON[s]} {s}")
    areas = sorted({f["area"] for f in a["findings"]})
    pick_a = c2.pills("Area", areas, default=areas, selection_mode="multi", key="sapbo_an_area")
    rows = [{"": SEV_ICON[f["severity"]], **{k: v for k, v in f.items() if k != "severity"}} for f in a["findings"]
            if f["severity"] in (pick or sev) and f["area"] in (pick_a or areas)]
    st.caption("Checks a BO developer would run by hand: completeness, descriptions, duplicate names and "
               "definitions, unjoined or unused tables, joins without cardinality or context, loops, chasm and fan "
               "trap candidates, custom SQL, stale reports and Webi formulas that need a person.")
    _table(rows, height=520, column_config={"": st.column_config.TextColumn(width=30),
                                            "message": st.column_config.TextColumn(width="large"),
                                            "action": st.column_config.TextColumn(width="medium")})
