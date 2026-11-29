"""🧬 Lineage tab: explore what feeds a table and what it feeds, without leaving the app.

The diagram is components/lineage_graph (React Flow + dagre, built from frontend/lineage_graph).
Data comes from modules/lineage.py: live Unity Catalog lineage when the app runs in Databricks Apps,
otherwise the lineage saved in the model when it was built.
"""
from __future__ import annotations

import os

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from . import lineage as lin

_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "components", "lineage_graph")
_component = components.declare_component("lineage_graph", path=_DIR)

LIVE, SAVED = "Unity Catalog (live)", "Saved with the model"
OTHER = "Other table…"


def _diagram(graph: dict, height: int, message: str | None, key: str):
    return _component(graph=graph, height=height, message=message, key=key, default=None)


def lineage_tab(onto: dict, uc_runner, on_databricks: bool, height: int = 720) -> None:
    ss = st.session_state
    state = ss.setdefault("lin_state", {"root": None, "expanded": {}})
    tables = lin.model_tables(onto)
    options = sorted(tables) + [OTHER]

    # a "start here" from the diagram picks that table in the controls before they are drawn
    pending = ss.pop("lin_pending_root", None)
    if pending:
        if pending in tables:
            ss.lin_pick = pending
        else:
            ss.lin_pick, ss.lin_other = OTHER, pending

    c1, c2, c3, c4, c5 = st.columns([2.4, 1.1, 0.8, 1.1, 1.4])
    pick = c1.selectbox("Start from", options, key="lin_pick",
                        format_func=lambda t: t if t == OTHER else f"{t}  ·  {tables[t]}",
                        help="A table of this model, or any other Unity Catalog table or view.")
    root = pick
    if pick == OTHER:
        root = c1.text_input("catalog.schema.table", key="lin_other", placeholder="catalog.schema.table").strip()
    direction = c2.selectbox("Direction", lin.DIRECTIONS, key="lin_dir")
    depth = c3.number_input("Depth", 1, 4, 1, key="lin_depth", help="Hops to follow from the start table.")
    trange = c4.selectbox("Time range", list(lin.TIME_RANGES), index=3, key="lin_days",
                          help="Lineage events seen in this window (system tables keep one year).")
    sources = [LIVE, SAVED] if on_databricks else [SAVED]
    source = c5.selectbox("Source", sources, key="lin_source",
                          help="Live reads system.access.table_lineage / column_lineage with your permissions. "
                               "Saved uses the lineage read when the model was built.")
    if not on_databricks:
        st.caption("Live Unity Catalog lineage is available when the app runs in Databricks Apps; "
                   "this shows the lineage saved in the model.")
    if not root:
        st.info("Pick a table to start from.")
        return

    # starting point or settings changed: forget the cards expanded with ⊕
    base = (root.lower(), direction, int(depth), trange, source)
    if state.get("base") != base:
        state.update(base=base, root=root.lower(), expanded={})

    key = (base, tuple(sorted((k, tuple(sorted(v))) for k, v in state["expanded"].items())))
    cache = ss.setdefault("lin_cache", {})
    if key not in cache:
        with st.spinner("Reading lineage …"):
            if source == LIVE:
                cache[key] = lin.explore_uc(uc_runner(), root, direction, int(depth), lin.TIME_RANGES[trange],
                                            state["expanded"], tables)
            else:
                cache[key] = lin.from_model(onto, root, direction, int(depth), state["expanded"])
    res = cache[key]
    for w in res.get("warnings", []):
        st.warning(w)
    graph = res["graph"]
    n_up = sum(1 for e in graph["edges"] if e["target"] == res["root"])
    n_down = sum(1 for e in graph["edges"] if e["source"] == res["root"])
    msg = (f"{len(graph['nodes'])} tables · {len(graph['edges'])} links · {len(graph['col_edges'])} column links"
           f" · {n_up} direct upstream, {n_down} direct downstream")
    if len(graph["nodes"]) == 1:
        msg = "No lineage found for this table in the selected window."
    evt = _diagram(graph, height, msg, key="lineage_graph")
    if evt and evt.get("nonce") != ss.get("lin_nonce"):
        ss.lin_nonce = evt["nonce"]
        if evt.get("type") == "root":
            ss.lin_pending_root = str(evt.get("table") or "").lower()
            st.rerun()
        if lin.handle_event(state, evt):
            st.rerun()

    with st.expander("Lineage as a table", expanded=False):
        te = pd.DataFrame(graph["edges"], columns=["source", "target", "events", "last"])
        st.dataframe(te.rename(columns={"source": "Source", "target": "Target", "events": "Events",
                                        "last": "Last seen"}), hide_index=True, width="stretch")
        if graph["col_edges"]:
            ce = pd.DataFrame(graph["col_edges"])
            st.dataframe(ce.rename(columns={"source": "Source table", "scol": "Source column",
                                            "target": "Target table", "tcol": "Target column",
                                            "events": "Events"}),
                         hide_index=True, width="stretch")
            st.download_button("Download column lineage (CSV)", ce.to_csv(index=False).encode(),
                               file_name=f"lineage_{res['root']}.csv", mime="text/csv")
