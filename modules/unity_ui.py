"""
🧭 Ontology Manager tab: the Unity Ontology control plane inside Ontology Studio.

  🗺️ Explore       domain view: governed and learned knowledge side by side, with sources; unassigned knowledge
  🔎 Search        OntoRank search, exactly what agents get from ontology_search
  💓 Health        conversations that needed / cited the ontology, per domain, most cited, top contributors
  💡 Insights      domains to create, assets to add, assets to share more widely, knowledge gaps
  🔌 Sources       every source feeding the ontology and its runs; learn from documents
  🛡️ Stewardship   stewards per domain, curators, enforcement
  🤖 Agents        MCP server connection, agent-drafted pages to review, feedback, agent usage
  ✍️ Authoring     agent-assisted: propose domains from a brief, draft pages from text
  ⚡ Actions       business operations registered next to the knowledge
  📏 Drift         golden questions, benchmark runs, accuracy over time
  🔁 Interchange   RDF / OWL / OKF / glossary / ontology-as-code import and export
  ☁️ Unity sync    push and pull Pages with Databricks Unity Ontology
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from . import governance as gv
from . import governance_ui as gui
from .unity import authoring as au
from .unity import benchmarks as bm
from .unity import documents as docs
from .unity import ensure
from .unity import interchange as ix
from .unity import knowledge as kn
from .unity import manager as mg

ss = st.session_state
TIER_ICON = {"governed": "🏛️", "learned": "🌱"}
KIND_LABEL = {"page": "Page", "metric": "Metric", "class": "Table", "rule": "Rule", "action": "Action",
              "snippet": "Query snippet", "doc_snippet": "Document snippet"}


def _items_df(items: list[dict], show_score: bool = False) -> pd.DataFrame:
    rows = []
    for i in items:
        p = i.get("provenance") or {}
        rows.append({"": TIER_ICON.get(i["tier"], ""), "kind": KIND_LABEL.get(i["kind"], i["kind"]),
                     "title": i["title"][:80], "status": i["status"], "authority": i["authority"],
                     **({"score": i.get("score")} if show_score else {}),
                     "domains": ", ".join(i.get("domains") or []), "source": str(p.get("source") or "")[:60],
                     "by": str(p.get("by") or "")[:40], "ref": i["ref"]})
    return pd.DataFrame(rows)


def _model_name(onto: dict) -> str:
    from . import lifecycle_ui as lc
    return lc.default_model_name(onto)


def manager_tab(onto: dict, runner: dict, uc_runner, on_databricks: bool, user_token=None):
    ensure(onto)
    gui._flash()
    st.markdown("The **Ontology Manager** is the control plane for the ontology, modelled on Databricks "
                "**Unity Ontology**: governed knowledge (pages, metrics, certified tables) and learned knowledge "
                "(query and document snippets) in one place, ranked by **OntoRank**, open to any agent over **MCP**, "
                "and portable as **RDF, OWL, OKF and Apache Ossie**.")
    tabs = st.tabs(["🗺️ Explore", "🔎 Search", "💓 Health", "💡 Insights", "🔌 Sources", "🛡️ Stewardship",
                    "🤖 Agents", "✍️ Authoring", "⚡ Actions", "📏 Drift", "🔁 Interchange", "☁️ Unity sync"])
    with tabs[0]:
        _explore(onto)
    with tabs[1]:
        _search(onto)
    with tabs[2]:
        _health(onto)
    with tabs[3]:
        _insights(onto)
    with tabs[4]:
        _sources(onto)
    with tabs[5]:
        _stewardship(onto)
    with tabs[6]:
        _agents(onto, user_token)
    with tabs[7]:
        _authoring(onto, on_databricks)
    with tabs[8]:
        _actions(onto)
    with tabs[9]:
        _drift(onto, runner, uc_runner, on_databricks)
    with tabs[10]:
        _interchange(onto)
    with tabs[11]:
        _unity_sync(onto, on_databricks)


# --------------------------------------------------------------------------- Explore
def _explore(onto):
    tree = mg.domain_tree(onto)
    if tree:
        st.dataframe(pd.DataFrame([{**r, "domain": "　" * r["depth"] + r["domain"]} for r in tree])
                     .drop(columns=["depth", "path"]), hide_index=True, width="stretch")
    else:
        st.info("No domains yet. Create them in **🏠 Domains**, accept a **💡 Insight**, or let **✍️ Authoring** "
                "propose a structure.")
    opts = [None] + gv.domain_names(onto)
    dom = st.selectbox("Domain", opts, key="um_explore_dom",
                       format_func=lambda d: "Not in any domain yet" if d is None else gv.domain_path(onto, d))
    view = mg.domain_view(onto, dom)
    if dom:
        st.caption("Stewards: " + (", ".join(view["stewards"]) or "none (set them in 🛡️ Stewardship)"))
    c1, c2 = st.columns(2)
    with c1:
        st.markdown(f"**🏛️ Modeled knowledge** ({len(view['governed'])})")
        if view["governed"]:
            st.dataframe(_items_df(view["governed"]).drop(columns=[""]), hide_index=True, width="stretch", height=380)
    with c2:
        st.markdown(f"**🌱 Learned knowledge** ({len(view['learned'])})")
        if view["learned"]:
            st.dataframe(_items_df(view["learned"]).drop(columns=[""]), hide_index=True, width="stretch", height=380)
    refs = [i["ref"] for i in view["governed"] + view["learned"]]
    if refs:
        ref = st.selectbox("Trace an item to its source", refs, key="um_trace")
        it = kn.by_ref(onto, ref)
        if it:
            st.json(kn.brief(it, full=True), expanded=False)
        if dom is None and gv.domain_names(onto):
            to = st.selectbox("Assign to domain", gv.domain_names(onto), key="um_assign_to")
            if st.button("Assign", key="um_assign"):
                mg.assign_ref(onto, ref, [to])
                gui._commit(onto, f"{ref} → {to}")


# --------------------------------------------------------------------------- Search
def _search(onto):
    st.caption("**OntoRank** ranks governed definitions above learned ones and picks what is relevant to the question: "
               "score = relevance × (0.5 + authority). This is what agents receive from `ontology_search`.")
    c1, c2, c3 = st.columns([3, 1.4, 1])
    q = c1.text_input("Question or term", key="um_q", placeholder="e.g. net revenue by region")
    dom = c2.selectbox("Domain", ["All"] + gv.domain_names(onto), key="um_q_dom")
    as_user = c3.text_input("As user", key="um_q_user", help="Drafts owned by someone else are hidden from this user.")
    if q:
        res = kn.search(onto, q, None if dom == "All" else dom, limit=20, user=as_user or None)
        if not res:
            st.warning("Nothing in the ontology matches. An agent is told to say so, or to draft a page.")
        else:
            st.dataframe(_items_df(res, show_score=True), hide_index=True, width="stretch")
            with st.expander("What an agent gets (JSON)"):
                st.json([kn.brief(r) for r in res[:8]])


# --------------------------------------------------------------------------- Health
def _health(onto):
    tr = gui.traces()
    days = st.select_slider("Window", [7, 30, 90, 365, 0], value=30, key="um_h_days",
                            format_func=lambda d: "All time" if d == 0 else f"Last {d} days")
    h = mg.health(onto, tr, days or None)
    m = st.columns(5)
    m[0].metric("Conversations", h["conversations"])
    m[1].metric("Needed the ontology", h["needed_ontology"])
    m[2].metric("Cited the ontology", h["cited_ontology"])
    m[3].metric("Citation rate", f"{h['citation_rate']:.0%}")
    m[4].metric("Marked helpful", "–" if h["helpful_rate"] is None else f"{h['helpful_rate']:.0%}")
    if not h["conversations"]:
        st.info("No conversations yet. Questions in **💬 Ask** and calls from agents over MCP (merge them in **🤖 Agents**) "
                "show up here.")
        return
    st.caption("Channels: " + ", ".join(f"{k} {v}" for k, v in h["by_channel"].items()))
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Most-cited knowledge**")
        st.dataframe(pd.DataFrame(h["most_cited"]), hide_index=True, width="stretch")
    with c2:
        st.markdown("**Top contributors**")
        st.dataframe(pd.DataFrame(h["contributors"]), hide_index=True, width="stretch")
    st.markdown("**Per domain**")
    st.dataframe(pd.DataFrame(h["per_domain"]), hide_index=True, width="stretch")


# --------------------------------------------------------------------------- Insights
def _insights(onto):
    ins = mg.insights(onto, gui.traces())
    st.caption("Recommendations ranked by estimated conversations per month they affect. Accept applies the change "
               "(you can still edit it afterwards); dismiss hides it.")
    if not ins:
        st.success("No recommendations right now.")
        return
    kinds = sorted({i["type"] for i in ins})
    pick = st.multiselect("Show", kinds, default=kinds, key="um_ins_kinds")
    for i in [x for x in ins if x["type"] in pick][:40]:
        with st.container(border=True):
            c1, c2, c3 = st.columns([6, 1, 1])
            c1.markdown(f"**{i['title']}** · _{i['type']}_ · ≈{i['impact']} conversations / month")
            c1.caption(i["why"])
            if i["action"].get("op") not in ("none", "grant_hint") and c2.button("Accept", key=f"acc_{i['id']}"):
                try:
                    gui._commit(onto, mg.accept_insight(onto, i, by=gui.current_user()))
                except ValueError as e:
                    st.error(str(e))
            if i["action"].get("op") == "grant_hint":
                c1.code("\n".join(f"GRANT SELECT ON TABLE {t} TO `<group>`;" for t in i["action"]["tables"]),
                        language="sql")
            if c3.button("Dismiss", key=f"dis_{i['id']}"):
                mg.dismiss_insight(onto, i["id"])
                gui._commit(onto, "Insight dismissed")


# --------------------------------------------------------------------------- Sources
def _sources(onto):
    rows = mg.sources_table(onto)
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    else:
        st.caption("No ingestion runs yet.")
    with st.expander("Recent runs"):
        if onto.get("ingest_runs"):
            st.dataframe(pd.DataFrame(onto["ingest_runs"][:50]), hide_index=True, width="stretch")
    st.markdown("**Learn from documents**")
    st.caption("Markdown, text, PDF or a CSV glossary. Definitions become **document snippets** (learned, raw "
               "knowledge) that stewards promote into governed Pages. Query history and query logs are learned in "
               "**📚 Knowledge**; Power BI and SAP BusinessObjects come in through the sidebar sources.")
    files = st.file_uploader("Documents", type=["md", "txt", "pdf", "csv"], accept_multiple_files=True,
                             key="um_docs")
    dom = st.selectbox("Put new snippets in domain", ["(from matching tables)"] + gv.domain_names(onto), key="um_docs_dom")
    c1, c2 = st.columns(2)
    if files and c1.button("🧠 Learn from documents", type="primary", key="um_learn_docs"):
        r = docs.learn(onto, [(f.name, f.getvalue()) for f in files], author=gui.current_user(),
                       domain=None if dom.startswith("(") else dom)
        for name in [f.name for f in files]:
            skipped = [s for s in r["skipped"] if s[0] == name]
            mg.record_run(onto, "glossary" if name.lower().endswith(".csv") else "documents", name,
                          processed=0 if skipped else 1, failed=1 if skipped and "no " not in skipped[0][1] else 0,
                          skipped=1 if skipped and "no " in skipped[0][1] else 0,
                          notes=skipped[0][1] if skipped else "", by=gui.current_user())
        gui._commit(onto, f"{r['added']} new, {r['updated']} updated document snippets")
    if c2.button("Load the Northwind sample glossary", key="um_docs_sample"):
        import pathlib
        p = pathlib.Path(__file__).resolve().parents[1] / "samples" / "unity" / "northwind_business_glossary.md"
        r = docs.learn(onto, [(p.name, p.read_bytes())], author=gui.current_user())
        mg.record_run(onto, "documents", p.name, processed=1, notes=f"{r['added']} snippets", by=gui.current_user())
        gui._commit(onto, f"{r['added']} new document snippets")
    snips = [s for s in onto.get("doc_snippets", []) if s.get("status") not in ("dismissed", "promoted")]
    if snips:
        st.markdown(f"**Document snippets to review** ({len(snips)})")
        for s in snips[:30]:
            with st.container(border=True):
                c1, c2, c3 = st.columns([6, 1.2, 1])
                c1.markdown(f"**{s['term']}** · {s['source']} {s.get('location') or ''} · confidence {s['confidence']:.2f}")
                c1.caption(s["text"][:400])
                if c2.button("→ Page", key=f"dp_{s['id']}", help="Promote to a draft governed Page"):
                    pid = docs.promote_to_page(onto, s["id"], by=gui.current_user())
                    gui._commit(onto, f"Promoted '{s['term']}' to page {pid}")
                if c3.button("Dismiss", key=f"dd_{s['id']}"):
                    docs.dismiss(onto, s["id"])
                    gui._commit(onto, f"Dismissed '{s['term']}'")


# --------------------------------------------------------------------------- Stewardship
def _stewardship(onto):
    st.caption("Stewardship is delegated by domain: a domain's stewards (and those of its parent domains) curate its "
               "pages, metrics and certifications. **Curators** can act on every domain. Until you enforce it, "
               "anyone can publish.")
    if not gv.domain_names(onto):
        st.info("Create domains first.")
        return
    df = pd.DataFrame([{"domain": d, "stewards": ", ".join((onto.get("stewards") or {}).get(d) or []),
                        "inherited": ", ".join(x for x in mg.stewards_of(onto, d)
                                               if x not in ((onto.get("stewards") or {}).get(d) or []))}
                       for d in gv.domain_names(onto)])
    ed = st.data_editor(df, hide_index=True, width="stretch", disabled=["domain", "inherited"], key="um_stew_ed")
    cur = st.text_input("Curators (comma separated)", ", ".join(onto.get("curators") or []), key="um_curators")
    enf = st.toggle("Enforce: only stewards and curators can certify or publish", bool(onto.get("stewardship_enforced")),
                    key="um_enforce")
    manage = mg.can_manage_stewardship(onto, gui.current_user())
    if not manage:
        st.caption("Stewardship is enforced: only curators can change it.")
    if st.button("Save stewardship", type="primary", key="um_stew_save", disabled=not manage):
        if enf and not gui._split(cur):
            st.error("Name at least one curator before you enforce stewardship, or nobody can change it.")
            st.stop()
        for r in ed.itertuples(index=False):
            mg.set_stewards(onto, r.domain, gui._split(r.stewards))
        onto["curators"] = gui._split(cur)
        onto["stewardship_enforced"] = bool(enf)
        gui._commit(onto, "Stewardship saved")
    me = gui.current_user()
    mine = [d for d in gv.domain_names(onto) if me in mg.stewards_of(onto, d)]
    st.caption(f"You ({me}) steward: " + (", ".join(mine) or "no domains") +
               (" · curator" if me in (onto.get("curators") or []) else ""))


# --------------------------------------------------------------------------- Agents (MCP)
def _agents(onto, user_token):
    from . import store
    st.markdown("**Connect agents over MCP.** Deploy the `mcp_server/` app (see *docs/unity/deploy-plan.md*); any "
                "MCP client (Claude, ChatGPT, Cursor, Genie, custom agents) then connects to "
                "`https://<mcp-app-url>/mcp` and gets `ontology_search`, `ontology_get_asset_info`, "
                "`ontology_list_domains`, `ontology_list_actions`, `ontology_create_page` and "
                "`ontology_submit_feedback`. Every call runs as the signed-in user and is audited.")
    model = _model_name(onto)
    c1, c2 = st.columns([2, 1])
    c1.caption(f"Agent inbox: `{store.inbox_dir(model)}`" if store.enabled() else
               "Set ONTOLOGY_STORE to receive agent contributions.")
    if store.enabled() and c2.button("📥 Merge agent inbox", key="um_merge_inbox"):
        recs = store.inbox_read(model, user_token)
        n = mg.merge_contributions(onto, recs)
        gui._commit(onto, "Agent inbox: " + (", ".join(f"{v} {k}" for k, v in n.items()) or "nothing new"))
    drafts = mg.agent_drafts(onto)
    st.markdown(f"**Pages drafted by agents** ({len(drafts)})")
    me = gui.current_user()
    for p in drafts:
        with st.container(border=True):
            st.markdown(f"**{p['title']}** · {p.get('provenance')} · for {p.get('owner') or 'unknown'} · "
                        f"{', '.join(p.get('domains') or []) or 'no domain'}")
            body = st.text_area("Body", p.get("body") or "", key=f"ab_{p['id']}", height=140)
            doms = st.multiselect("Domains", gv.domain_names(onto), default=[d for d in p.get("domains") or []
                                                                             if d in gv.domain_names(onto)],
                                  key=f"ad_{p['id']}")
            allowed = mg.can_publish(onto, me, doms)
            c1, c2, c3 = st.columns(3)
            if c1.button("✅ Certify & publish", key=f"ac_{p['id']}", disabled=not allowed,
                         help=None if allowed else "Only this domain's stewards or a curator can publish."):
                gv.upsert_page(onto, p["title"], body, doms, p.get("owner") or "", "certified", p.get("links"),
                               p.get("provenance"), p["id"], p.get("synonyms"), by=me)
                gui._commit(onto, f"Published agent page '{p['title']}'")
            if c2.button("💾 Keep as draft", key=f"ak_{p['id']}"):
                gv.upsert_page(onto, p["title"], body, doms, p.get("owner") or "", "draft", p.get("links"),
                               p.get("provenance"), p["id"], p.get("synonyms"))
                gui._commit(onto, "Saved")
            if c3.button("🗑️ Reject", key=f"ar_{p['id']}"):
                gv.delete_page(onto, p["id"])
                gui._commit(onto, f"Rejected '{p['title']}'")
    fb = onto.get("agent_feedback") or []
    if fb:
        st.markdown(f"**Feedback from agents** ({len(fb)})")
        st.dataframe(pd.DataFrame([{**f, "used": ", ".join(f.get("used") or [])} for f in fb[-200:]][::-1]),
                     hide_index=True, width="stretch")
    usage = mg.agent_usage(onto)
    if usage:
        st.markdown("**Agent access** (from the audit trail)")
        st.dataframe(pd.DataFrame(usage), hide_index=True, width="stretch")


# --------------------------------------------------------------------------- Authoring
def _chat(on_databricks):
    if not on_databricks:
        return None
    from .llm_enrich import chat
    return chat


def _authoring(onto, on_databricks):
    st.caption("The Foundation Model proposes, you decide: nothing changes until you apply it. Without a model "
               "endpoint a keyword heuristic and a template are used.")
    st.markdown("**Propose a domain structure**")
    brief = st.text_area("Business brief", key="um_brief", height=80,
                         placeholder="e.g. Wholesale food distributor: orders, customers, suppliers, shipping, staff")
    if st.button("Propose domains", key="um_prop_btn"):
        with st.spinner("Thinking…"):
            ss.um_prop = au.propose_domains(onto, brief, _chat(on_databricks))
    if ss.get("um_prop"):
        df = pd.DataFrame([{"name": d["name"], "parent": d.get("parent") or "", "description": d.get("description") or "",
                            "classes": ", ".join(d.get("classes") or [])} for d in ss.um_prop])
        ed = st.data_editor(df, hide_index=True, width="stretch", num_rows="dynamic", key="um_prop_ed")
        if st.button("Apply domains", type="primary", key="um_prop_apply"):
            prop = [{"name": r.name, "parent": r.parent or None, "description": r.description,
                     "classes": [c for c in gui._split(r.classes) if c in onto["classes"]]}
                    for r in ed.itertuples(index=False) if str(r.name).strip()]
            n = au.apply_domains(onto, prop, by=gui.current_user())
            ss.pop("um_prop", None)
            gui._commit(onto, f"Applied {n} domains")
    st.divider()
    st.markdown("**Draft a page from text or a document**")
    title = st.text_input("Page title", key="um_pt")
    up = st.file_uploader("Source document (optional)", type=["md", "txt", "pdf"], key="um_pdoc")
    text = st.text_area("Source text", key="um_ptext", height=120)
    dom = st.selectbox("Domain", ["(none)"] + gv.domain_names(onto), key="um_pdom")
    if title and (text or up) and st.button("Draft page", key="um_pdraft"):
        src = text
        if up is not None:
            src = "\n".join(t for _, t in docs.text_of(up.name, up.getvalue())) + "\n" + text
        with st.spinner("Drafting…"):
            ss.um_draft = (title, au.draft_page_from_text(onto, title, src, None if dom == "(none)" else dom,
                                                          _chat(on_databricks)), dom)
    if ss.get("um_draft"):
        t, body, dom = ss.um_draft
        body = st.text_area("Draft", body, height=260, key="um_draft_body")
        if st.button("Save as draft page", type="primary", key="um_draft_save"):
            pid = gv.upsert_page(onto, t, body, [] if dom == "(none)" else [dom], gui.current_user(),
                                 provenance="agent:authoring")
            ss.pop("um_draft", None)
            gui._commit(onto, f"Draft page '{pid}' saved; review it in 🤖 Agents or 📚 Knowledge")


# --------------------------------------------------------------------------- Actions
def _actions(onto):
    st.caption("Register business operations (approve a refund, re-run a pricing job, open a case) next to domains, "
               "pages and metrics, so agents can find them with `ontology_list_actions`. Actions are proposals: a "
               "person approves and runs them.")
    acts = onto.get("actions") or []
    if acts:
        st.dataframe(pd.DataFrame([{k: (", ".join(v) if isinstance(v, list) else v) for k, v in a.items()
                                    if k not in ("created_at",)} for a in acts]), hide_index=True, width="stretch")
    names = ["(new)"] + [a["name"] for a in acts]
    pick = st.selectbox("Edit", names, key="um_act_pick")
    a = next((x for x in acts if x["name"] == pick), {})
    with st.form("um_act_form"):
        name = st.text_input("Name", a.get("label") or "")
        desc = st.text_area("What it does", a.get("description") or "", height=70)
        c1, c2 = st.columns(2)
        kind = c1.selectbox("Kind", mg.ACTION_KINDS, index=mg.ACTION_KINDS.index(a.get("kind", "manual")))
        target = c2.text_input("Target (job id, endpoint, URL or SQL)", a.get("target") or "")
        inputs = st.text_input("Inputs (comma separated)", ", ".join(a.get("inputs") or []))
        doms = st.multiselect("Domains", gv.domain_names(onto), default=[d for d in a.get("domains") or []
                                                                        if d in gv.domain_names(onto)])
        cls = st.multiselect("Tables it acts on", list(onto.get("classes", {})),
                             default=[c for c in a.get("classes") or [] if c in onto.get("classes", {})])
        c3, c4 = st.columns(2)
        status = c3.selectbox("Status", gv.STATUSES, index=gv.STATUSES.index(a.get("status", "draft")))
        appr = c4.checkbox("Requires approval", a.get("requires_approval", True))
        b1, b2 = st.columns(2)
        save = b1.form_submit_button("Save action", type="primary")
        delete = b2.form_submit_button("Delete") if a else False
    if (save or delete) and onto.get("stewardship_enforced") and not mg.can_publish(onto, gui.current_user(), doms):
        st.error("Stewardship is enforced: only the stewards of these domains or a curator can change actions.")
        save = delete = False
    if save:
        try:
            key = mg.upsert_action(onto, name, desc, kind, target, gui._split(inputs), doms, cls, appr,
                                   gui.current_user(), status)
            gui._commit(onto, f"Saved action {key}")
        except ValueError as e:
            st.error(str(e))
    if delete:
        mg.delete_action(onto, a["name"])
        gui._commit(onto, f"Deleted action {a['name']}")


# --------------------------------------------------------------------------- Drift
def _drift(onto, runner, uc_runner, on_databricks):
    b = onto["benchmarks"]
    st.caption("Golden questions with the SQL that answers them correctly. Each run asks them all through the same "
               "engine as Ask and compares results, so you see whether a model change made answers better or worse.")
    qs = b["questions"]
    if qs:
        st.dataframe(pd.DataFrame(qs)[["id", "question", "expected_sql", "domain"]], hide_index=True, width="stretch")
    with st.form("um_bq"):
        q = st.text_input("Question")
        sql = st.text_area("Expected SQL", height=80)
        dom = st.selectbox("Domain", ["(all)"] + gv.domain_names(onto))
        if st.form_submit_button("Add question") and q:
            bm.add_question(onto, q, sql, domain=None if dom == "(all)" else dom, by=gui.current_user())
            gui._commit(onto, "Benchmark question added")
    c1, c2, c3 = st.columns(3)
    if c1.button("Add verified examples", key="um_bq_seed", help="Thumbs-up answers saved as verified examples"):
        gui._commit(onto, f"{bm.from_examples(onto)} questions added from verified examples")
    if qs and c2.selectbox("Remove", ["—"] + [x["id"] for x in qs], key="um_bq_del") != "—" and \
            c2.button("Remove question", key="um_bq_rm"):
        bm.delete_question(onto, ss.um_bq_del)
        gui._commit(onto, "Removed")
    label = c3.text_input("Run label", key="um_run_label", placeholder="e.g. after v12")
    if qs and st.button("▶ Run benchmark", type="primary", disabled=not on_databricks, key="um_run",
                        help=None if on_databricks else "Needs the Foundation Model endpoint (Databricks)."):
        from . import workbench_ui as wb
        from .ask import answer
        from .llm_enrich import chat
        execute = wb.make_run(runner, uc_runner)
        dialect = wb.dialect_of(runner)

        def ans(question, domain):
            scoped = gv.scope(onto, domain) if domain else onto
            return answer(question, scoped, "ontology", dialect, execute=execute, chat_fn=chat)
        with st.spinner(f"Asking {len(qs)} questions…"):
            r = bm.run(onto, ans, execute, label, gui.current_user())
        gui._commit(onto, f"Benchmark: {r['accuracy']:.0%} correct")
    if b["runs"]:
        d = bm.drift(onto)
        m = st.columns(3)
        m[0].metric("Latest accuracy", f"{b['runs'][-1]['accuracy'] or 0:.0%}",
                    None if d["delta"] is None else f"{d['delta']:+.0%}")
        m[1].metric("Regressed", len(d["regressed"]))
        m[2].metric("Fixed", len(d["fixed"]))
        st.line_chart(pd.DataFrame([{"run": r["at"], "accuracy": r["accuracy"]} for r in b["runs"]]).set_index("run"))
        for q in d["regressed"]:
            st.error(f"Regressed: {q}")
        with st.expander("Latest run"):
            st.dataframe(pd.DataFrame(b["runs"][-1]["results"]), hide_index=True, width="stretch")


# --------------------------------------------------------------------------- Interchange
def _interchange(onto):
    name = onto.get("name") or "ontology"
    st.markdown("**Export**")
    c = st.columns(5)
    c[0].download_button("RDF (Turtle)", ix.export_rdf(onto, "turtle"), f"{name}.ttl", "text/turtle", key="um_x_ttl")
    c[1].download_button("OWL (RDF/XML)", ix.export_rdf(onto, "xml"), f"{name}.owl", "application/rdf+xml",
                         key="um_x_owl")
    c[2].download_button("JSON-LD", ix.export_rdf(onto, "json-ld"), f"{name}.jsonld", "application/ld+json",
                         key="um_x_jsonld")
    c[3].download_button("OKF 0.3 bundle", ix.zip_files(ix.export_okf(onto), f"{name}-okf"), f"{name}-okf.zip",
                         "application/zip", key="um_x_okf")
    c[4].download_button("Ontology as code", ix.zip_files(ix.export_bundle(onto), f"{name}-ontology"),
                         f"{name}-ontology-as-code.zip", "application/zip", key="um_x_code",
                         help="domains.yaml, stewards.yaml, actions.yaml, benchmarks.yaml, assignments.yaml, "
                              "pages/*.md — keep it in git, review changes in pull requests, deploy with cli.py.")
    st.caption("Apache Ossie export is in the **🧩 Apache Ossie** tab (the whole model, governance included).")
    errs = ix.validate_bundle(onto)
    if errs:
        with st.expander(f"⚠️ {len(errs)} issue(s) a CI check would flag"):
            for e in errs:
                st.write("- " + e)
    st.markdown("**Import**")
    kind = st.radio("Format", ["RDF / OWL / JSON-LD", "OKF bundle (.zip)", "Glossary CSV", "Ontology as code (.zip)"],
                    horizontal=True, key="um_imp_kind")
    types = {"RDF / OWL / JSON-LD": ["ttl", "owl", "rdf", "xml", "jsonld", "json", "nt"], "OKF bundle (.zip)": ["zip"],
             "Glossary CSV": ["csv"], "Ontology as code (.zip)": ["zip"]}[kind]
    f = st.file_uploader("File", type=types, key=f"um_imp_{kind}")
    if f is not None and st.button("Import", type="primary", key="um_imp_go"):
        me = gui.current_user()
        try:
            if kind.startswith("RDF"):
                n = ix.import_rdf(onto, f.getvalue().decode("utf-8-sig", "replace"), by=me)
                src = "rdf_owl"
            elif kind.startswith("OKF"):
                files = ix.unzip_files(f.getvalue())
                probs = ix.validate_okf(files)
                n = ix.import_okf(onto, files, by=me)
                n["warnings"] = len(probs)
                src = "okf"
            elif kind.startswith("Glossary"):
                n = ix.import_glossary(onto, f.getvalue().decode("utf-8-sig", "replace"), by=me)
                src = "glossary"
            else:
                files = ix.unzip_files(f.getvalue())
                errs = ix.validate_bundle(onto, files)
                if errs:
                    st.error("Not imported:\n\n" + "\n".join(f"- {e}" for e in errs))
                    return
                n = ix.import_bundle(onto, files, by=me)
                src = "ossie"
            mg.record_run(onto, src, f.name, processed=sum(v for v in n.values() if isinstance(v, int)),
                          notes=", ".join(f"{v} {k}" for k, v in n.items()), by=me)
            gui._commit(onto, f"Imported {f.name}: " + ", ".join(f"{v} {k}" for k, v in n.items()))
        except Exception as e:  # noqa: BLE001
            mg.record_run(onto, "rdf_owl" if kind.startswith("RDF") else "okf", f.name, failed=1, notes=str(e), by=me)
            st.error(f"Import failed: {e}")


# --------------------------------------------------------------------------- Unity sync
def _unity_sync(onto, on_databricks):
    from .unity import databricks as dbx
    st.caption("Push governed Pages to **Databricks Unity Ontology** (Ontology Management API, "
               "`/api/2.0/knowledge/pages`) or pull them in. Certified pages go up as PUBLISHED, drafts as DRAFT. "
               "Map each domain to its Databricks domain id first (Ontology Manager in Databricks shows it).")
    doms = gv.domain_names(onto)
    if not doms:
        st.info("Create domains first.")
        return
    df = pd.DataFrame([{"domain": d, "databricks domain id": (onto.get("databricks_domains") or {}).get(d, "")}
                       for d in doms])
    ed = st.data_editor(df, hide_index=True, width="stretch", disabled=["domain"], key="um_dbx_map")
    if st.button("Save mapping", key="um_dbx_save"):
        onto["databricks_domains"] = {r.domain: str(r[1]).strip() for r in ed.itertuples(index=False) if str(r[1]).strip()}
        gui._commit(onto, "Saved the Databricks domain mapping")
    rows = dbx.push_pages(onto, dry_run=True)
    st.dataframe(pd.DataFrame([{**r, "result": r["result"] if isinstance(r["result"], str) else
                                f"{r['result']['state']} in {r['result']['domain']}"} for r in rows]),
                 hide_index=True, width="stretch")
    c1, c2 = st.columns(2)
    if c1.button("⬆️ Push pages", type="primary", disabled=not on_databricks, key="um_dbx_push"):
        with st.spinner("Pushing…"):
            res = dbx.push_pages(onto)
        errs = [r for r in res if r["action"] == "error"]
        mg.record_run(onto, "databricks_pages", "push", processed=sum(r["action"] in ("created", "updated") for r in res),
                      skipped=sum(r["action"] == "skipped" for r in res), failed=len(errs),
                      notes=errs[0]["result"] if errs else "", by=gui.current_user())
        gui._commit(onto, f"Pushed pages: {sum(r['action'] in ('created', 'updated') for r in res)} ok, {len(errs)} failed")
    if c2.button("⬇️ Pull pages", disabled=not on_databricks, key="um_dbx_pull"):
        try:
            n = dbx.pull_pages(onto, dbx.list_remote(), by=gui.current_user())
            mg.record_run(onto, "databricks_pages", "pull", processed=n["created"] + n["updated"], by=gui.current_user())
            gui._commit(onto, f"Pulled pages: {n['created']} new, {n['updated']} updated")
        except Exception as e:  # noqa: BLE001
            st.error(f"Pull failed: {e}")
    if not on_databricks:
        st.caption("Push and pull run on Databricks (the app's identity needs MANAGE PAGES on the domains).")
