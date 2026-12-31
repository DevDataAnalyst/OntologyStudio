"""
📚 Repository (Streamlit): complete SAP BusinessObjects metadata, not only one universe. The sidebar panel scans
the whole BO repository over REST (CMS inventory in batches, resumable) and optionally extracts every universe with
its Web Intelligence documents; the tab shows the inventory, the lineage edges and a completeness matrix that names
every layer still missing and how to get it. Files the REST API can't produce (Audit DB usage, security rights,
.unv and Crystal Reports definitions from tools/sapbo-sl-extractor) are added on the tab. Logic lives in
modules/sapbo/repository.py.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

from modules.sapbo import live
from modules.sapbo import repository as repo

KEY = "sapbo_repo"
SOURCES_KEY = "repo"
VIEWS = ["Completeness", "Folders", "Universes", "Connections", "Documents", "Users & groups", "Security",
         "Schedules & instances", "Usage", "Crystal Reports", "Lineage edges"]


def inventory() -> dict | None:
    return st.session_state.get(KEY)


def sources() -> list[dict]:
    """Universe bundles from the scan, for 🔎 Analyze Metadata and ⚙️ Rule Engine."""
    inv = inventory()
    if not inv:
        return []
    sig = ("repo", inv.get("started_at"), len(inv.get("deep") or {}),
           len((inv.get("supplements") or {}).get("universes", [])))
    return [{"name": b["name"], "bundle": b["bundle"], "sig": sig} for b in repo.bundles(inv)]


def _store(inv: dict) -> None:
    ss = st.session_state
    repo.attach_usage_to_bundles(inv)
    repo.finish(inv)
    ss[KEY] = inv
    ss.pop("sapbo_an_cache", None)


# --------------------------------------------------------------------------- #
# sidebar
# --------------------------------------------------------------------------- #
def sidebar_panel(url: str, user: str, pwd: str, auth: str, verify: bool, on_databricks: bool,
                  read_sdk=None, env=None) -> None:
    ss = st.session_state
    env = env or (lambda n, d="": d)
    with st.expander("📚 Complete repository scan (all metadata)", expanded=bool(inventory())):
        st.caption("Reads the whole BO repository, not one universe: folders, universes, connections, documents, "
                   "users, groups, schedules, then every universe with its Webi documents. Each part is read in "
                   "batches and can be resumed. The 📚 Repository tab lists what is still missing.")
        labels = {k: v["label"] for k, v in repo.PARTITIONS.items()}
        parts = st.multiselect("Object types", list(labels), default=repo.DEFAULT_PARTITIONS,
                               format_func=labels.get, key="sapbo_repo_parts",
                               help="Instances (run history) are off by default: they can run to millions.")
        c1, c2, c3 = st.columns(3)
        batch = c1.number_input("Batch", 50, 5000, repo.BATCH, 50, key="sapbo_repo_batch",
                                help="Rows per CMS query (SELECT TOP n … WHERE SI_ID > last).")
        cap = c2.number_input("Max rows per type", 100, 2_000_000, 50_000, 1000, key="sapbo_repo_cap",
                              help="Per run. A capped type shows as partial and resumes from where it stopped.")
        pause = c3.number_input("Pause (s)", 0.0, 10.0, 0.0, 0.1, key="sapbo_repo_pause",
                                help="Wait between CMS calls to go easy on a busy server.")
        deep = st.checkbox("Also extract every universe and its Web Intelligence documents", value=True,
                           key="sapbo_repo_deep")
        c1, c2 = st.columns(2)
        max_u = c1.number_input("Max universes", 1, 1000, 50, key="sapbo_repo_maxu", disabled=not deep)
        max_d = c2.number_input("Documents per universe", 0, 2000, 100, key="sapbo_repo_maxd", disabled=not deep)
        sdk_dir = st.text_input("SDK extracts folder (optional)", value=env("BO_SDK_EXTRACT"), key="sapbo_repo_sdk",
                                placeholder="/Volumes/main/sapbo/extracts", disabled=not deep,
                                help="<folder>/<universe>/universe.json from tools/sapbo-sl-extractor (.unx) or "
                                     "unv_extract.ps1 (.unv): adds the Data Foundation and object SQL.")
        inv = inventory()
        resumable = bool(inv) and any(not s.get("done") for s in inv["state"]["partitions"].values())
        c1, c2 = st.columns(2)
        go = c1.button("Scan the repository", type="primary", use_container_width=True, key="sapbo_repo_go",
                       disabled=not (url and user and pwd and parts))
        again = c2.button("Resume scan", use_container_width=True, key="sapbo_repo_resume",
                          disabled=not resumable)
        if go or again:
            box = st.status("Scanning the BusinessObjects repository…", expanded=False)
            try:
                c = live.Client(url, verify=verify)
                c.logon(user, pwd, auth)
                try:
                    cur = inv if again else None
                    cur = repo.scan(c, parts, inv=cur, batch=int(batch), cap=int(cap), pause=float(pause),
                                    progress=box.write)
                    if deep:
                        def sdk_for(u):
                            if not sdk_dir.strip() or read_sdk is None:
                                return None
                            try:
                                return read_sdk(sdk_dir, u["name"], on_databricks)
                            except Exception:  # noqa: BLE001
                                return None
                        repo.deep(c, cur, max_universes=int(max_u), max_docs=int(max_d), sdk_for=sdk_for,
                                  progress=box.write)
                finally:
                    c.logoff()
                _store(cur)
                s = cur["summary"]
                box.update(label=f"Scanned: {s['counts']['documents']:,} documents, {s['counts']['universes']:,} "
                                 f"universes, completeness {s['score']}%", state="complete")
            except Exception as e:  # noqa: BLE001
                box.update(label="Scan failed", state="error")
                st.error(f"Repository scan failed: {e}")
        up = st.file_uploader("…or open a saved scan (repository_scan.zip)", type=["zip"], key="sapbo_repo_zip",
                              help="Written by `python -m modules.sapbo repo` or the Download button on the "
                                   "📚 Repository tab.")
        if up is not None and ss.get("sapbo_repo_zip_sig") != (up.name, up.size):
            try:
                _store(repo.from_zip(up.getvalue()))
                ss["sapbo_repo_zip_sig"] = (up.name, up.size)
            except Exception as e:  # noqa: BLE001
                st.error(f"Couldn't open the scan: {e}")
        if inventory():
            s = inventory()["summary"]
            st.caption(f"Scan loaded: completeness {s['score']}%. "
                       + ("Every layer captured." if s["complete"] else
                          f"{len(s['missing'])} layer(s) partial or missing; see the 📚 Repository tab."))


# --------------------------------------------------------------------------- #
# tab
# --------------------------------------------------------------------------- #
def _table(rows, cols=None, key=None):
    df = pd.DataFrame([repo._flat(r) for r in rows])
    if cols and not df.empty:
        df = df[[c for c in cols if c in df.columns]]
    if df.empty:
        st.caption("Nothing of this kind in the scan.")
        return
    st.dataframe(df, hide_index=True, width="stretch", key=key)


def repo_tab(run_sql=None) -> None:
    inv = inventory()
    if not inv:
        st.info("Run **📚 Complete repository scan** in the sidebar (BO server option), or open a saved scan.")
        return
    s = inv.get("summary") or repo.summary(inv)
    n = s["counts"]
    m = st.columns(6)
    m[0].metric("Completeness", f"{s['score']}%", help="Captured layers count 1, partial ½, missing 0.")
    m[1].metric("Universes", f"{n['universes']:,}")
    m[2].metric("Documents", f"{n['documents']:,}")
    m[3].metric("Connections", f"{n['connections']:,}")
    m[4].metric("Users", f"{n['users']:,}")
    m[5].metric("Lineage edges", f"{n['edges']:,}")
    if s["complete"]:
        st.success("Every metadata layer is captured.")
    else:
        st.warning(f"Not complete yet: {len(s['missing'])} layer(s) are partial, missing or skipped. The table "
                   "below says how to get each one.", icon="⚠️")
    if inv.get("errors"):
        with st.expander(f"{len(inv['errors'])} error(s) during the scan"):
            for e in inv["errors"]:
                st.write(f"**{e['partition']}**: {e['error']}")
    view = st.radio("Show", VIEWS, horizontal=True, key="sapbo_repo_view", label_visibility="collapsed")
    t = repo.tables(inv)
    if view == "Completeness":
        _table(repo.completeness(inv), ["icon", "area", "layer", "status", "count", "source", "how_to_complete"],
               key="sapbo_repo_comp")
        _supplements(inv)
        _audit(inv, run_sql)
    elif view == "Folders":
        _table(t["folders"], ["si_id", "name", "path", "area", "owner", "updated"])
    elif view == "Universes":
        rows = []
        deep = inv.get("deep") or {}
        for u in t["universes"]:
            d = deep.get(u["si_id"]) or {}
            c = ((d.get("bundle") or {}).get("manifest") or {}).get("counts") or {}
            rows.append({**u, "objects": c.get("items"), "tables": c.get("tables"), "joins": c.get("joins"),
                         "documents read": c.get("reports"), "deep extract": "✅" if d.get("bundle") else
                         (f"⛔ {d['error'][:80]}" if d.get("error") else "")})
        _table(rows, ["si_id", "name", "type", "folder_path", "connection_ids", "deep extract", "objects", "tables",
                      "joins", "documents read", "usage_events", "usage_users", "owner", "updated"])
    elif view == "Connections":
        _table(t["connections"], ["si_id", "name", "kind", "database", "network_layer", "folder_path", "owner"])
    elif view == "Documents":
        kinds = sorted({d["kind"] for d in t["documents"]})
        pick = st.multiselect("Kinds", kinds, default=kinds, key="sapbo_repo_kinds")
        _table([d for d in t["documents"] if d["kind"] in pick],
               ["si_id", "name", "kind", "folder_path", "universe_ids", "last_run", "instances", "usage_events",
                "usage_users", "usage_last", "owner", "updated"])
    elif view == "Users & groups":
        c1, c2 = st.columns(2)
        with c1:
            st.markdown("**Users**")
            _table(t["users"], ["si_id", "name", "full_name", "email", "group_ids", "last_logon", "disabled"])
        with c2:
            st.markdown("**Groups**")
            _table(t["groups"], ["si_id", "name", "description", "parent_group_ids"])
    elif view == "Security":
        if not t["security"]:
            st.info("Access rights aren't exposed by the REST API. Run `extract.bat --security` "
                    "(tools/sapbo-sl-extractor) and add security.csv under Completeness.")
        _table(t["security"])
    elif view == "Schedules & instances":
        _table(t["schedules"], ["si_id", "name", "document_id", "status", "next_run", "owner"])
        st.markdown("**Instances**")
        _table(t["instances"], ["si_id", "name", "document_id", "status", "start", "end", "owner"])
    elif view == "Usage":
        if not t["usage"]:
            st.info("No Audit DB usage yet: run the audit query under Completeness and add the CSV.")
        _table(t["usage"], ["name", "type", "folder_path", "events", "views", "refreshes", "users", "last_event",
                            "cuid"])
        unused = [d for d in t["documents"] if t["usage"] and d.get("usage_events") is None]
        if unused:
            st.caption(f"{len(unused):,} documents had no activity in the audit window: candidates to skip.")
    elif view == "Crystal Reports":
        st.markdown("**Tables**")
        _table(t["crystal_tables"])
        st.markdown("**Formulas**")
        _table(t["crystal_formulas"])
        st.markdown("**Parameters**")
        _table(t["crystal_parameters"])
    elif view == "Lineage edges":
        rels = sorted({e["rel"] for e in t["edges"]})
        pick = st.multiselect("Relations", rels, default=[r for r in rels if r != "IN_FOLDER"],
                              key="sapbo_repo_rels")
        _table([e for e in t["edges"] if e["rel"] in pick])
    st.divider()
    c = st.columns(3)
    c[0].download_button("Download staging tables + report (.zip)", repo.staging_zip(inv), "repository_scan.zip",
                         "application/zip", use_container_width=True,
                         help="CSV per object type (Parquet too when pyarrow is installed), lineage edges, "
                              "completeness, a Unity Catalog load script and one bundle per universe.")
    c[1].download_button("Completeness report (.md)", repo.to_markdown(inv), "repository_completeness.md",
                         "text/markdown", use_container_width=True)
    c[2].download_button("Inventory (.json)", repo.to_json(inv), "inventory.json", "application/json",
                         use_container_width=True)


def _supplements(inv: dict) -> None:
    st.markdown("#### Add what the server's REST API can't give")
    st.caption("Audit DB usage (CSV), security rights (security.csv), .unv / .unx universes (universe.json) and "
               "Crystal Reports definitions (crystal.json) from tools/sapbo-sl-extractor, or a zip of them.")
    ups = st.file_uploader("Files", type=["csv", "json", "zip", "txt"], accept_multiple_files=True,
                           key="sapbo_repo_sup", label_visibility="collapsed")
    if ups and st.button("Add to the scan", key="sapbo_repo_sup_go"):
        notes = repo.add_supplements(inv, [(u.name, u.getvalue()) for u in ups])
        _store(inv)
        for nt in notes:
            msg = nt["error"] or f"{nt['kind']}, {nt['rows']} row(s)"
            (st.error if nt["error"] else st.success)(f"{nt['file']}: {msg}")
        st.rerun()


def _audit(inv: dict, run_sql) -> None:
    with st.expander("Usage from the Audit database"):
        c1, c2 = st.columns(2)
        prefix = c1.text_input("ADS_* table prefix", key="sapbo_repo_aprefix", placeholder="bo_audit.dbo",
                               help="Schema of the Audit DB tables, or a Lakehouse Federation catalog.schema.")
        days = c2.number_input("Days", 1, 3650, 90, key="sapbo_repo_adays")
        st.code(repo.audit_sql(int(days), prefix), language="sql")
        if run_sql is not None and st.button("Run it on the SQL warehouse", key="sapbo_repo_arun",
                                             help="Works when the Audit DB is reachable from Databricks, e.g. "
                                                  "through Lakehouse Federation."):
            try:
                inv["supplements"]["usage"] = repo._merge_usage(inv["supplements"]["usage"],
                                                                repo.usage_from_sql(run_sql, int(days), prefix))
                _store(inv)
                st.rerun()
            except Exception as e:  # noqa: BLE001
                st.error(f"Audit query failed: {e}")
