"""
Streamlit views for the ideas taken from Ontology Anything:

  export_tab      📤 Export: what each export format keeps (loss report), graph files (Mermaid, GraphML,
                  Neo4j CSV), the AI evidence summary and the AI answer cache
  describe_tab    📝 Describe in English: sentences -> Apache Ossie skeleton -> open in the studio
"""
from __future__ import annotations

import hashlib
import json

import pandas as pd
import streamlit as st

from . import graph_export as ge
from . import grounding
from . import llm_cache
from . import loss_report as lr
from . import plain_schema as ps

ss = st.session_state


def _fingerprint(onto: dict) -> str:
    return hashlib.sha1(json.dumps({k: v for k, v in onto.items() if k not in ("layout", "changes")},
                                   sort_keys=True, default=str).encode()).hexdigest()[:12]


def _model_name(onto: dict) -> str:
    return ps.snake((onto.get("ontology") or {}).get("name") or "ontology") or "ontology"


# --------------------------------------------------------------------------- #
# 📤 Export
# --------------------------------------------------------------------------- #
def export_tab(onto: dict) -> None:
    name = _model_name(onto)
    st.subheader("What each export keeps")
    st.caption("Every format is written, read back and counted, so you can see what a hand-off to another tool "
               "gives up before you make it. ✓ all = nothing lost; — = the model has none to lose.")
    fp = _fingerprint(onto)
    rep = ss.get("loss_rep") if ss.get("loss_fp") == fp else None
    if rep is None:
        with st.spinner("Writing and reading back every format…"):
            rep = lr.report(onto)
        ss.loss_rep, ss.loss_fp = rep, fp
    src = rep["source"]
    best = sorted(((lr.score(t, src), t["label"]) for t in rep["targets"] if t["kept"]), reverse=True)
    cols = st.columns(min(4, len(best)) or 1)
    for col, (sc, label) in zip(cols, best[:4]):
        col.metric(label, f"{sc:.0%}", help="Share of the model's items this format keeps")
    rows = [r for r in lr.table(rep) if r["In the model"]]
    hidden = len(lr.table(rep)) - len(rows)

    def colour(v):
        s = str(v)
        if s.startswith("✓"):
            return "color: #1e8449"
        if " of " in s:
            kept, total = s.split(" of ")
            return "color: #c0392b; font-weight: 600" if kept == "0" else "color: #b9770e"
        return ""

    df = pd.DataFrame(rows)
    st.dataframe(df.style.map(colour, subset=[c for c in df.columns if c not in ("What", "In the model")]),
                 hide_index=True, width="stretch")
    if hidden:
        st.caption(f"{hidden} kind(s) of item the model does not have yet are hidden.")
    notes = [(t["label"], n) for t in rep["targets"] for n in t["notes"]] + \
        [(t["label"], f"could not be measured: {t['error']}") for t in rep["targets"] if t["error"]]
    if notes:
        with st.expander(f"Notes ({len(notes)})"):
            for label, n in notes:
                st.markdown(f"- **{label}**: {n}")
    st.download_button("⬇️ Loss report (Markdown)", lr.markdown(rep), f"{name}.loss-report.md", "text/markdown")

    st.divider()
    st.subheader("Graph files")
    st.caption("The concepts, relationships and metrics as a graph for other tools. Columns travel as properties.")
    c1, c2, c3 = st.columns(3)
    with c1:
        st.markdown("**Mermaid**  \nDrawn by GitHub, GitLab, Confluence and most Markdown viewers.")
        style = st.radio("Diagram", ["ER diagram", "Flowchart with metrics"], key="ex_mm_style", horizontal=True,
                         label_visibility="collapsed")
        mm = ge.to_mermaid(onto, "er" if style == "ER diagram" else "flow")
        st.download_button("⬇️ diagram.mmd", mm, f"{name}.mmd", "text/plain", use_container_width=True)
        st.download_button("⬇️ diagram.md (fenced)", f"```mermaid\n{mm}```\n", f"{name}.mermaid.md",
                           "text/markdown", use_container_width=True)
    with c2:
        st.markdown("**GraphML**  \nFor yEd, Gephi, Cytoscape and NetworkX.")
        st.download_button("⬇️ model.graphml", ge.to_graphml(onto), f"{name}.graphml", "application/xml",
                           use_container_width=True)
    with c3:
        st.markdown("**Neo4j**  \n`nodes.csv` + `relationships.csv` for neo4j-admin import, with an "
                    "`import.cypher` for LOAD CSV.")
        from .unity.interchange import zip_files
        st.download_button("⬇️ neo4j-import.zip", zip_files(ge.to_neo4j_csv(onto), "neo4j-import"),
                           f"{name}.neo4j-import.zip", "application/zip", use_container_width=True)
    with st.expander("Preview the Mermaid text"):
        st.code(mm, language="text")

    st.divider()
    st.subheader("AI evidence")
    sm = grounding.summary(onto)
    last = (onto.get("ontology") or {}).get("last_enrichment") or {}
    e1, e2, e3, e4 = st.columns(4)
    e1.metric("Proven by a document", sm["proven"], help="AI items whose quoted sentence was found in an uploaded "
                                                         "document; each keeps its file, line and quote.")
    e2.metric("Held for review", sm["held"], help="AI proposals that could not be proven. Accept or dismiss them "
                                                  "in ✅ Review queue.")
    e3.metric("Last enrichment added", last.get("merged", 0))
    e4.metric("Cached AI answers", llm_cache.size(), help="Repeat enrichment of unchanged input is answered from "
                                                         "this cache, with no serving-endpoint call.")
    if sm["reasons"]:
        st.caption("Held because: " + " · ".join(f"{grounding.SHORT.get(r, r)} ({n})"
                                                for r, n in sorted(sm["reasons"].items(), key=lambda x: -x[1])))
    proven = _proven_rows(onto)
    if proven:
        with st.expander(f"Where the proven items come from ({len(proven)})"):
            st.dataframe(pd.DataFrame(proven), hide_index=True, width="stretch")
    if st.button("Clear the AI answer cache", help="The next enrichment calls the model again for every batch."):
        n = llm_cache.clear()
        st.toast(f"Cleared {n} cached answer(s)")


def _proven_rows(onto: dict) -> list[dict]:
    rows = []

    def add(what, ev):
        if isinstance(ev, dict):
            rows.append({"Item": what, "Document": ev.get("file"), "Line": ev.get("line"),
                         "Match": ev.get("match"), "Quote": ev.get("quote")})
    for cid, c in (onto.get("classes") or {}).items():
        add(cid, c.get("evidence"))
        for pid, p in (c.get("data_properties") or {}).items():
            add(f"{cid}.{pid}", p.get("evidence"))
    for k, label in (("metrics", "metric"), ("rules", "rule")):
        for x in onto.get(k) or []:
            add(f"{label} {x.get('name')}", x.get("evidence"))
    for v in onto.get("value_meanings") or []:
        add(f"codes of {v.get('class')}.{v.get('property')}", v.get("evidence"))
    return rows


# --------------------------------------------------------------------------- #
# 📝 Describe in English
# --------------------------------------------------------------------------- #
def describe_tab(open_model) -> None:
    """`open_model(doc, file_name)` loads an Ossie document as the studio model."""
    st.markdown("Write what your business has, one sentence per line. The studio turns it into an Apache Ossie "
                "model with no AI call, and lists any sentence it could not read.")
    with st.expander("What it understands"):
        st.markdown(
            "- **Fields**: *A Customer has a name, an email (key) and a tier (one of gold, silver or bronze).*  \n"
            "  Hints in brackets: `key`, `required`, `number`, `integer`, `text`, `date`, `datetime`, `boolean`, "
            "`in USD`, `one of a, b or c`.\n"
            "- **Links**: *An Order is placed by one Customer.* · *A Customer has many Orders.* · "
            "*Many Orders contain many Products* (adds a bridge table).\n"
            "- **Descriptions**: *A Customer is a person or company that buys from us.*\n"
            "- **Sub-types**: *A Wholesale Customer is a kind of Customer.*\n"
            "- **Synonyms**: *Customers are also called clients or buyers.*\n"
            "- **Metrics**: *Revenue is the sum of Order total.* · *Order count is the number of Orders.* · "
            "*Average order value is Revenue divided by Order count.*")
    c1, c2 = st.columns([1.3, 1])
    text = c1.text_area("Describe the model", ss.get("pe_text", ps.EXAMPLE), height=300, key="pe_text")
    name = c2.text_input("Model name", ss.get("pe_name", "sales"), key="pe_name")
    prefix = c2.text_input("Catalog.schema of the tables", ss.get("pe_prefix", "main.default"), key="pe_prefix",
                           help="Each concept becomes a table named after it here, e.g. main.default.orders. "
                                "Change the sources later in the studio if your tables are named differently.")
    doc, notes = ps.parse(text, prefix, name)
    from . import ossie
    rep = ossie.validate_document(doc, f"{name}.ossie.yaml")
    n_ds, n_rel, n_m = len(doc["datasets"]), len(doc.get("relationships") or []), len(doc.get("metrics") or [])
    c2.metric("Concepts · links · metrics", f"{n_ds} · {n_rel} · {n_m}")
    errors = [f for f in rep.findings if f.severity == "error"]
    if notes:
        c2.warning("\n".join(f"- {n}" for n in notes))
    for f in errors[:5]:
        c2.error(f.message)
    for f in [f for f in rep.findings if f.severity == "warning"][:3]:
        c2.caption(f"⚠️ {f.message}")
    yml = ossie.dump_yaml(doc)
    b1, b2 = c2.columns(2)
    b1.download_button("⬇️ Ossie YAML", yml, f"{ps.snake(name) or 'model'}.ossie.yaml", "text/yaml",
                       use_container_width=True, disabled=not n_ds)
    if b2.button("Open in the studio", type="primary", use_container_width=True, disabled=bool(errors) or not n_ds):
        open_model(doc, f"{ps.snake(name) or 'model'}.ossie.yaml")
        st.rerun()
    with st.expander("Ossie YAML", expanded=False):
        st.code(yml, language="yaml")
