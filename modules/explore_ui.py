"""Business glossary and Quick Insights pages (Explore group). The logic lives in modules/explore.py."""
from __future__ import annotations

import datetime as dt

import altair as alt
import pandas as pd
import streamlit as st

from . import explore as ex
from . import theme
from .workbench_ui import make_run

ss = st.session_state
ICON = {"ok": ":green[:material/check_circle:]", "warn": ":orange[:material/error:]",
        "info": ":blue[:material/info:]"}
BADGE = {"ok": "green", "warn": "orange", "info": "blue"}


# --------------------------------------------------------------------------- shared helpers
def _opt(name: str, fallback: str) -> str:
    mode = theme.colors()["mode"]
    for key in (f"theme.{mode}.{name}", f"theme.{name}"):
        try:
            v = st.get_option(key)
        except Exception:  # noqa: BLE001
            v = None
        if v:
            return v
    return fallback


def _palette() -> dict:
    c = theme.colors()
    return {"bar": _opt("blueColor", "#0088a8"), "warn": _opt("orangeColor", "#b08137"),
            "text": c["textColor"], "grid": c["borderColor"], "font": "Roboto, Arial, sans-serif"}


def _runner(runner: dict, uc_runner, on_databricks: bool):
    return make_run(runner or {}, uc_runner if on_databricks else None), (runner or {}).get("dialect") or "databricks"


def _query(run, sql: str) -> pd.DataFrame:
    """Run a query once per model and SQL text; the Refresh button empties the cache."""
    cache = ss.setdefault("ex_cache", {})
    key = (id(ss.get("onto")), sql)
    if key not in cache:
        df = run(sql)
        cache[key] = df if isinstance(df, pd.DataFrame) else pd.DataFrame(df)
    return cache[key]


def checks_list(items: list[dict]) -> None:
    for c in items:
        st.markdown(f"{ICON[c['level']]} {c['text']} :{BADGE[c['level']]}-badge[{c['tag']}]")


def _title(text: str) -> None:
    st.markdown(f'<p class="os-step" style="margin-top:0">{text}</p>', unsafe_allow_html=True)


def _label(text: str) -> None:
    st.markdown(f'<p class="os-ex-label">{text}</p>', unsafe_allow_html=True)


CSS = """<style>
.os-ex-label { font-size: .75rem; font-weight: 600; letter-spacing: .06em; text-transform: uppercase;
  opacity: .72; margin: .5rem 0 .2rem 0; }
.os-ex-big { font-family: Raleway, Roboto, Arial, sans-serif; font-weight: 700; font-size: 2rem;
  line-height: 1.1; margin: 0; font-variant-numeric: lining-nums; }
.os-ex-path { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; font-size: .85rem; margin: 2px 0 6px 0; }
.os-ex-node { border: 1px solid VAR_BORDER; border-radius: 6px; padding: 2px 9px; }
.os-ex-rel { opacity: .7; }
[class*="st-key-gl_lk_"] button { justify-content: flex-start; text-align: left; min-height: 1.6rem; padding: 0; }
[class*="st-key-gl_lk_"] button p { text-align: left; }
</style>"""


def _css(selected_key: str | None = None) -> None:
    c = theme.colors()
    extra = (f"<style>.st-key-{selected_key} {{ border: 2px solid {c['primaryColor']} !important; }}</style>"
             if selected_key else "")
    st.markdown(CSS.replace("VAR_BORDER", c["borderColor"]) + extra, unsafe_allow_html=True)


def _path_html(parts: list[str]) -> str:
    out = []
    for i, p in enumerate(parts):
        out.append(f'<span class="os-ex-node">{p}</span>' if i % 2 == 0 else f'<span class="os-ex-rel">→ {p} →</span>')
    return '<div class="os-ex-path">' + "".join(out) + "</div>"


def chart(df: pd.DataFrame, split: dict, metric_name: str, flagged: set | None = None, top: int | None = None,
          height: int = 320) -> alt.Chart:
    """Vertical bars over time; ranked horizontal bars otherwise. Flagged and blank groups get a dashed outline."""
    pal = _palette()
    d = df.copy()
    d["group"] = d["grp"].map(lambda g: "(blank)" if g is None or (isinstance(g, float) and pd.isna(g))
                              or (isinstance(g, str) and not g.strip()) else str(g))
    d["value"] = pd.to_numeric(d["value"], errors="coerce").fillna(0)
    d["flag"] = d["group"].isin((flagged or set()) | {"(blank)"})
    tip = [alt.Tooltip("group:N", title=split["label"]), alt.Tooltip("value:Q", title=metric_name, format=",.2f")]
    enc = {"fill": alt.condition("datum.flag", alt.value("transparent"), alt.value(pal["bar"])),
           "stroke": alt.condition("datum.flag", alt.value(pal["warn"]), alt.value(pal["bar"])),
           "strokeWidth": alt.condition("datum.flag", alt.value(2), alt.value(0)),
           "strokeDash": alt.condition("datum.flag", alt.value([4, 3]), alt.value([1, 0]))}
    if split.get("time"):
        d = d.sort_values("group")
        base = alt.Chart(d).encode(
            x=alt.X("group:O", title=None, sort=None, axis=alt.Axis(labelAngle=0, labelOverlap="greedy")),
            y=alt.Y("value:Q", title=None, axis=alt.Axis(format="~s", tickCount=4)), tooltip=tip)
        bars = base.mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4).encode(**enc)
        ch = bars
    else:
        d = d.sort_values("value", ascending=False)
        if top:
            d = d.head(top)
        base = alt.Chart(d).encode(
            y=alt.Y("group:N", title=None, sort=list(d["group"]), axis=alt.Axis(labelLimit=220)),
            x=alt.X("value:Q", title=None, axis=alt.Axis(format="~s", tickCount=4)), tooltip=tip)
        bars = base.mark_bar(cornerRadiusTopRight=4, cornerRadiusBottomRight=4).encode(**enc)
        labels = base.mark_text(align="left", dx=6, color=pal["text"], font=pal["font"], fontSize=12).encode(
            text=alt.Text("value:Q", format=",.0f"))
        ch = bars + labels
        height = max(160, 30 * len(d) + 20)
    return ch.properties(height=height).configure_axis(
        grid=True, gridColor=pal["grid"], gridOpacity=.5, domain=False, ticks=False, labelFont=pal["font"],
        labelFontSize=12).configure_view(strokeWidth=0)


def _flag(onto: dict, commit, key: str, subject: str) -> None:
    """Send a doubt about a number or a concept to the Review queue."""
    with st.popover("Flag for review", icon=":material/flag:"):
        note = st.text_area("What looks wrong?", key=f"{key}_note",
                            placeholder="For example: May is far too low, or this should exclude returns.")
        if st.button("Send to the Review queue", key=f"xb_{key}_send", type="primary", disabled=not note.strip()):
            from .lifecycle_ui import current_user
            onto.setdefault("flags", []).append({
                "id": f"{dt.datetime.now(dt.timezone.utc):%Y%m%d%H%M%S}-{len(onto.get('flags', []))}",
                "subject": subject, "note": note.strip(), "by": current_user(),
                "at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")})
            commit(f"Flagged for review: {subject}")


# =========================================================================== Quick Insights
def quick_insights_page(onto: dict, runner: dict, uc_runner, on_databricks: bool, goto, commit) -> None:
    _css()
    st.caption("Pick a number and how to split it. Studio draws the chart and checks it against the model, so you "
               "can see at a glance whether the definitions look right.")
    ms = ex.measures(onto)
    if not ms:
        st.info("This model has no numbers (metrics) yet. Add one on the **Metric views** or **Semantic layer** "
                "page, then come back.")
        return
    run, dialect = _runner(runner, uc_runner, on_databricks)
    names = [m["name"] for m in ms]
    if ss.get("qc_metric") not in names:
        ss["qc_metric"] = names[0]
    left, right = st.columns([1, 2.3], gap="medium")
    with left:
        with st.container(border=True):
            _label("1 · What number?")
            mname = st.pills("What number?", names, key="qc_metric", label_visibility="collapsed",
                             format_func=lambda n: ex.metric_label(ex.find_metric(onto, n), onto)) or names[0]
            m = ex.find_metric(onto, mname)
            sp = ex.splits(onto, m["base_class"])
            if not sp:
                st.warning(f"Nothing to split {ex.metric_label(m, onto).lower()} by: "
                           f"{ex.plural(ex.class_label(onto, m['base_class']).lower())} have no descriptive fields "
                           "or links.")
                return
            ids = [s["id"] for s in sp]
            if ss.get("qc_split") not in ids:
                ss["qc_split"] = ids[0]
            first_time = next((s for s in sp if s["time"]), None)
            times = [s["id"] for s in sp if first_time and s["time"] and s["class"] == first_time["class"]
                     and s["prop"] == first_time["prop"]]
            main = times + [s["id"] for s in sp if not s["time"] and not s.get("noise")][:6]
            if ss["qc_split"] not in main:
                main = main + [ss["qc_split"]]
            lab_of = {s["id"]: s["label"] for s in sp}
            _label("2 · Split it by")
            sid = st.pills("Split it by", main, key="qc_split", label_visibility="collapsed",
                           format_func=lab_of.get) or main[0]
            more = [i for i in ids if i not in main]
            if more:
                def _more(k=f"xq_more_{sid}"):
                    if ss.get(k):
                        ss["qc_split"] = ss[k]
                st.selectbox("More fields", [None] + more, key=f"xq_more_{sid}", on_change=_more,
                             format_func=lambda i: "More fields…" if i is None else lab_of[i],
                             label_visibility="collapsed")
            split = next(s for s in sp if s["id"] == sid)
            _label("3 · Only for")
            fids = ["(everything)"] + [s["id"] for s in sp]
            if ss.get("qc_filter") not in fids:
                ss["qc_filter"] = "(everything)"
            fid = st.selectbox("Only for", fids, key="qc_filter", label_visibility="collapsed",
                               format_func=lambda i: "Everything" if i == "(everything)"
                               else next(s["label"] for s in sp if s["id"] == i))
            filt = None
            if fid != "(everything)" and run is not None:
                fs = next(s for s in sp if s["id"] == fid)
                try:
                    opts = _query(run, ex.values_sql(onto, m["base_class"], fs, dialect))["v"].tolist()
                except Exception as e:  # noqa: BLE001
                    opts = []
                    st.caption(f"Can't list the values: {e}")
                picked = st.multiselect(fs["label"], opts, key=f"qc_fv_{fid}",
                                        format_func=lambda v: "(blank)" if v is None else str(v))
                filt = {"split": fs, "values": picked} if picked else None
            expected = st.number_input("Expected total (optional)", value=None, key="qc_expected",
                                       placeholder="from a report you trust",
                                       help="Studio compares the total with this number.")
        with st.container(border=True):
            _label(f"What “{ex.metric_label(m, onto)}” means")
            st.markdown(f"{m.get('description') or ''}".strip() + ("  \n" if m.get("description") else "")
                        + f"**{ex.metric_formula(onto, m)}**")
            st.code(m["sql"], language="sql", wrap_lines=True)
            meta = [f"Base: {ex.class_label(onto, m['base_class'])}"]
            if m.get("owner"):
                meta.append(f"owner: {m['owner']}")
            meta.append({"certified": "certified ✓", "draft": "draft"}.get(m.get("status"), "not certified yet"))
            st.caption(" · ".join(meta))
            if m.get("synonyms"):
                st.caption("Also called: " + ", ".join(map(str, m["synonyms"])))
            if st.button(f"See {ex.class_label(onto, m['base_class']).lower()} in the glossary",
                         icon=":material/import_contacts:", key="xb_qc_to_gl", type="tertiary"):
                ss["gl_pick"] = m["base_class"]
                goto("glossary")

    q = ex.build(onto, m, split, dialect, filt)
    with right:
        with st.container(border=True):
            st.markdown(f"#### {ex.metric_label(m, onto)} by {split['label'][:1].lower() + split['label'][1:]}")
            if run is None:
                st.info("Live data isn't connected, so there is no chart. Build the model from Unity Catalog "
                        "(in Databricks Apps) or from an uploaded SQLite file to see the numbers.")
                with st.expander("The SQL Studio would run"):
                    st.code(q["sql"], language="sql")
                return
            try:
                df = _query(run, q["sql"])
                total = _query(run, q["total_sql"]).iloc[0, 0] if q["total_sql"] else None
            except Exception as e:  # noqa: BLE001
                st.error(f"The query failed: {e}")
                st.code(q["sql"], language="sql")
                return
            df.columns = ["grp", "value"][:len(df.columns)]
            rows = list(df.itertuples(index=False, name=None))
            checks = ex.check(onto, m, split, rows, total, expected, truncated=len(rows) >= ex.MAX_GROUPS)
            shown_total = total if total is not None else pd.to_numeric(df["value"], errors="coerce").sum()
            head, tools = st.columns([1, 1.6], vertical_alignment="bottom")
            head.markdown(f'<p class="os-ex-big">{ex.fmt(shown_total)}</p>', unsafe_allow_html=True)
            span = ""
            if split.get("time") and len(df):
                g = sorted(str(x) for x in df["grp"].dropna())
                span = f"{g[0]} – {g[-1]} · " if g else ""
            head.caption(f"{span}{len(df)} group(s)" + (" · filtered" if filt else ""))
            with tools.container(horizontal=True, horizontal_alignment="right", vertical_alignment="center"):
                as_table = st.toggle("Table", key="qc_table")
                with st.popover("SQL", icon=":material/code:"):
                    st.code(q["sql"], language="sql")
                    if q["total_sql"]:
                        st.caption("Total, straight from the metric's own table:")
                        st.code(q["total_sql"], language="sql")
                if st.button("Refresh", icon=":material/refresh:", key="xb_qc_refresh"):
                    ss.pop("ex_cache", None)
                    st.rerun()
            flagged = {c["group"] for c in checks if c.get("group")}
            top = None
            if not split.get("time") and len(df) > 10:
                top = st.segmented_control("Show", [10, 25, 0], default=10, key="qc_top",
                                           format_func=lambda n: f"Top {n}" if n else "All") or None
            if as_table:
                st.dataframe(df.rename(columns={"grp": split["label"], "value": ex.metric_label(m, onto)}),
                             hide_index=True, width="stretch")
            else:
                st.altair_chart(chart(df, split, ex.metric_label(m, onto), flagged, top), width="stretch")
            if q["hops"]:
                st.markdown(_path_html(ex.path_words(onto, m["base_class"], q["hops"])), unsafe_allow_html=True)
        with st.container(border=True):
            _title("Checks")
            checks_list(checks)
            with st.container(horizontal=True):
                _flag(onto, commit, "qc_flag", f"{ex.metric_label(m, onto)} by {split['label'].lower()}")


# =========================================================================== Business glossary
def _cards(onto: dict, shown: list[str], cids: list[str], per_row: int = 6) -> None:
    for r in range(0, len(shown), per_row):
        cols = st.columns(per_row)
        for col, cid in zip(cols, shown[r:r + per_row]):
            n = onto["classes"][cid].get("instance_count")
            with col.container(border=True, key=f"gl_card_{cids.index(cid)}", gap="small"):
                st.markdown(f"**{ex.class_label(onto, cid)}**")
                st.caption(ex.short(onto, cid))
                if st.button(f"{ex.fmt(n)} records" if n is not None else "Open", key=f"xb_gl_open_{cid}",
                             type="tertiary", icon=":material/arrow_forward:"):
                    ss["gl_pick"] = cid
                    st.rerun()


def glossary_page(onto: dict, runner: dict, uc_runner, on_databricks: bool, goto, commit) -> None:
    cids = ex.concepts(onto)
    if not cids:
        st.info("The model has no concepts yet.")
        return
    if ss.get("gl_pick") not in cids:
        ss["gl_pick"] = ex.central(onto)
    pick = ss["gl_pick"]
    _css(f"gl_card_{cids.index(pick)}")
    st.caption("Every concept in the model, in plain words. Open one to see what it means, what it connects to "
               "and what the data says about it.")
    find = st.text_input("Find a concept", key="gl_find", placeholder="Find a concept…",
                         label_visibility="collapsed", icon=":material/search:")
    shown = [c for c in cids if not find or find.lower() in (ex.class_label(onto, c) + " "
                                                               + ex.describe(onto, c)).lower()]
    core = [c for c in shown if not ex.is_view(onto, c)]
    views = [c for c in shown if ex.is_view(onto, c)]
    _cards(onto, core, cids)
    if views:
        with st.expander(f"Saved views ({len(views)})", expanded=pick in views):
            _cards(onto, views, cids)

    run, dialect = _runner(runner, uc_runner, on_databricks)
    cid, lab = pick, ex.class_label(onto, pick)
    left, right = st.columns([1, 1.9], gap="medium")
    with left:
        with st.container(border=True):
            st.markdown(f"#### {lab}")
            st.info(ex.describe(onto, cid, with_links=False), icon=":material/menu_book:")
            ls = ex.links(onto, cid)
            if ls:
                _label("Connected to")
            for i, link in enumerate(ls):
                with st.container(key=f"gl_lk_{i}"):
                    if st.button(link["text"], key=f"xb_gl_link_{cid}_{i}", type="tertiary",
                                 icon=":material/arrow_outward:"):
                        ss["gl_pick"] = link["other"]
                        st.rerun()
            rm = ex.related_metrics(onto, cid)
            if rm:
                _label(f"Numbers about {ex.plural(lab.lower())}")
                st.markdown(" · ".join(ex.metric_label(m, onto) for m in rm[:8]))
            _label("Data health")
            if run is None:
                checks_list(ex.static_health(onto, cid))
                st.caption("Connect live data to check ids, links and empty fields.")
            else:
                results = []
                for qd in ex.health_queries(onto, cid, dialect):
                    try:
                        df = _query(run, qd["sql"])
                        row = df.iloc[0].to_dict() if len(df) else None
                        exs = _query(run, qd["examples_sql"])["v"].tolist() if qd.get("examples_sql") else None
                    except Exception:  # noqa: BLE001
                        row, exs = None, None
                    results.append((qd, row, exs))
                checks_list(ex.health(onto, cid, results))
            with st.container(horizontal=True):
                _flag(onto, commit, f"gl_flag_{cid}", f"Concept {lab}")
    with right:
        m, split = ex.auto_chart(onto, cid)
        with st.container(border=True):
            if not m or not split:
                st.markdown("#### No chart yet")
                st.caption(f"No number in the model can be split by {lab.lower()}. Add a metric to see one.")
            else:
                head, act = st.columns([3, 1.3], vertical_alignment="center")
                head.markdown(f"#### {ex.metric_label(m, onto)} by {split['label'][:1].lower() + split['label'][1:]}")
                if act.button("Open in Quick Insights", icon=":material/query_stats:", key="xb_gl_to_qc"):
                    ss["qc_metric"], ss["qc_split"], ss["qc_filter"] = m["name"], split["id"], "(everything)"
                    goto("insights")
                if run is None:
                    st.caption("Connect live data to see the chart.")
                else:
                    try:
                        df = _query(run, ex.build(onto, m, split, dialect)["sql"])
                        df.columns = ["grp", "value"][:len(df.columns)]
                        st.altair_chart(chart(df, split, ex.metric_label(m, onto), top=10, height=260), width="stretch")
                    except Exception as e:  # noqa: BLE001
                        st.error(f"The query failed: {e}")
        if run is not None:
            _tiles(onto, cid, run, dialect)


def _tiles(onto: dict, cid: str, run, dialect: str) -> None:
    """Record count, the concept's own numbers, and how many linked records each one has."""
    try:
        n = _query(run, ex.health_queries(onto, cid, dialect)[0]["sql"]).iloc[0, 0]
    except Exception:  # noqa: BLE001
        n = None
    tiles = [("Records", ex.fmt(n))]
    for x in [x for x in ex.measures(onto) if x["base_class"] == cid][:2]:
        try:
            tiles.append((ex.metric_label(x, onto), ex.fmt(_query(run, ex.total_sql(onto, x, dialect)).iloc[0, 0])))
        except Exception:  # noqa: BLE001
            pass
    lab = ex.class_label(onto, cid).lower()
    for link in ex.links(onto, cid):
        if len(tiles) >= 3 or not link["text"].endswith(ex.plural(ex.class_label(onto, link["other"]).lower())):
            continue
        other = onto["classes"][link["other"]].get("instance_count")
        if n and other is not None and " have many " in link["text"]:
            tiles.append((f"{ex.cap(ex.plural(ex.class_label(onto, link['other']).lower()))} per {lab}",
                          ex.fmt(round(other / float(n), 1))))
    cols = st.columns(len(tiles))
    for col, (title, v) in zip(cols, tiles):
        with col.container(border=True):
            st.metric(title, v)
