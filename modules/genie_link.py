"""Genie pop-up: a small ✨ icon in the sidebar opens Databricks AI/BI Genie in a dialog on the same page.

The dialog is a chat over the Genie Conversation API (databricks-sdk `w.genie`): ask a question, see Genie's
answer, the SQL it wrote and the result table, then ask follow-ups in the same conversation.

Configuration (app.yaml):
  * GENIE_SPACE_ID  : the Genie space to talk to. Empty = pick one of the spaces you can see in the dialog.
  * DATABRICKS_HOST : set by the Databricks Apps runtime; used for the API and the "Open in Databricks" link.
  * DATABRICKS_WORKSPACE_ID (or GENIE_WORKSPACE_ID): adds ?o=<id> to that link.

Auth: the viewer's forwarded token (on-behalf-of-user) when present, so Genie answers with the viewer's
permissions. That needs the app's user-authorization scope `genie`. Without a forwarded token the
app's own service principal is used (it then needs CAN RUN on the space).
"""
from __future__ import annotations

import html
import os
import re
from datetime import timedelta

import pandas as pd
import streamlit as st

ss = st.session_state
_TIMEOUT = timedelta(minutes=3)


# --------------------------------------------------------------------------- #
# Links
# --------------------------------------------------------------------------- #
def _host() -> str:
    host = (os.getenv("DATABRICKS_HOST") or "").strip().rstrip("/")
    if host and not re.match(r"^https?://", host):
        host = "https://" + host
    return host


def space_id_env() -> str:
    return (os.getenv("GENIE_SPACE_ID") or "").strip()


def genie_url(space_id: str | None = None) -> str | None:
    """URL of a Genie space (or the Genie spaces list) in the workspace; None when no host is known."""
    host = _host()
    if not host:
        return None
    space = space_id if space_id is not None else space_id_env()
    url = f"{host}/genie/rooms/{space}" if space else f"{host}/genie"
    ws = (os.getenv("GENIE_WORKSPACE_ID") or os.getenv("DATABRICKS_WORKSPACE_ID") or "").strip()
    if ws.isdigit():
        url += f"?o={ws}"
    return url


# --------------------------------------------------------------------------- #
# Genie API
# --------------------------------------------------------------------------- #
def _client():
    from databricks.sdk import WorkspaceClient

    token = None
    try:
        token = st.context.headers.get("X-Forwarded-Access-Token")
    except Exception:  # noqa: BLE001
        pass
    if token and _host():
        return WorkspaceClient(host=_host(), token=token, auth_type="pat")
    return WorkspaceClient()


def list_spaces(w) -> list[tuple[str, str]]:
    """(space_id, title) for every Genie space the caller can see."""
    out, token = [], None
    for _ in range(20):
        resp = w.genie.list_spaces(page_size=100, page_token=token)
        out += [(s.space_id, s.title or s.space_id) for s in (resp.spaces or [])]
        token = getattr(resp, "next_page_token", None)
        if not token:
            break
    return sorted(out, key=lambda t: t[1].lower())


def result_frame(statement_response) -> pd.DataFrame | None:
    """Turn a Statement Execution response into a DataFrame (None when there is no result)."""
    if statement_response is None:
        return None
    cols = []
    manifest = getattr(statement_response, "manifest", None)
    schema = getattr(manifest, "schema", None) if manifest else None
    if schema and getattr(schema, "columns", None):
        cols = [c.name for c in schema.columns]
    result = getattr(statement_response, "result", None)
    rows = (getattr(result, "data_array", None) or []) if result else []
    if not cols and not rows:
        return None
    if not cols:
        cols = [f"col_{i + 1}" for i in range(len(rows[0]))]
    df = pd.DataFrame(rows, columns=cols)
    for c in df.columns:                       # the API returns every value as a string
        conv = pd.to_numeric(df[c], errors="coerce")
        if conv.notna().sum() == df[c].notna().sum():
            df[c] = conv
    return df


def parse_message(msg) -> dict:
    """Pull the parts the dialog shows out of a GenieMessage."""
    out = {"text": [], "sql": None, "sql_title": None, "attachment_id": None, "suggested": [], "error": None}
    status = str(getattr(msg, "status", "") or "")
    err = getattr(msg, "error", None)
    if err or status.endswith("FAILED") or status.endswith("CANCELLED"):
        out["error"] = (getattr(err, "error", None) or str(err)) if err else f"Genie stopped with status {status}."
    for a in getattr(msg, "attachments", None) or []:
        if getattr(a, "text", None) and a.text.content:
            out["text"].append(a.text.content)
        q = getattr(a, "query", None)
        if q and q.query and not out["sql"]:
            out["sql"], out["sql_title"] = q.query, q.title or q.description
            out["attachment_id"] = a.attachment_id
            if q.description and q.description not in out["text"]:
                out["text"].append(q.description)
        sq = getattr(a, "suggested_questions", None)
        if sq and getattr(sq, "questions", None):
            out["suggested"] += list(sq.questions)
    return out


def ask(w, space_id: str, conversation_id: str | None, question: str) -> tuple[str, dict]:
    """Send a question (new conversation or follow-up); return (conversation_id, turn)."""
    if conversation_id:
        msg = w.genie.create_message_and_wait(space_id, conversation_id, question, timeout=_TIMEOUT)
    else:
        msg = w.genie.start_conversation_and_wait(space_id, question, timeout=_TIMEOUT)
    conv = msg.conversation_id or conversation_id
    turn = {"question": question, **parse_message(msg), "df": None}
    if turn["attachment_id"] and not turn["error"]:
        try:
            res = w.genie.get_message_attachment_query_result(space_id, conv, msg.message_id or msg.id,
                                                              turn["attachment_id"])
            turn["df"] = result_frame(res.statement_response)
        except Exception as e:  # noqa: BLE001
            turn["text"].append(f"(Could not load the result table: {e})")
    return conv, turn


# --------------------------------------------------------------------------- #
# UI
# --------------------------------------------------------------------------- #
def _chat_state(space_id: str) -> dict:
    chats = ss.setdefault("genie_chats", {})
    return chats.setdefault(space_id, {"conversation_id": None, "turns": []})


def _render_turn(turn: dict) -> None:
    with st.chat_message("user"):
        st.markdown(turn["question"])
    with st.chat_message("assistant", avatar="✨"):
        if turn.get("error"):
            st.error(turn["error"])
        for t in turn.get("text") or []:
            st.markdown(t)
        if turn.get("df") is not None:
            st.dataframe(turn["df"], use_container_width=True, hide_index=True)
        if turn.get("sql"):
            with st.expander("Show the SQL Genie ran"):
                st.code(turn["sql"], language="sql")
        if not (turn.get("error") or turn.get("text") or turn.get("sql")):
            st.caption("Genie returned no answer for this question.")


def explain_error(err: Exception | str) -> str:
    """The error plus what to do about it, in plain words."""
    msg = str(err)
    low = msg.lower()
    if "scope" in low:
        return (msg + "\n\nAdd the user-authorization scope **`genie`** to the app (Compute > Apps > the app > "
                "Edit > User authorization; `dashboards.genie` is the old name), then reload the app and accept "
                "the permission prompt again.")
    if "permission" in low or "403" in low or "forbidden" in low or "not authorized" in low:
        return msg + "\n\nYou need at least **CAN VIEW** on the Genie space (CAN RUN to ask questions)."
    if "not enabled" in low or "feature" in low:
        return msg + "\n\nAI/BI Genie may not be enabled in this workspace. Ask a workspace admin to turn it on."
    return msg


def space_id_from(text: str) -> str:
    """Accept a bare space ID or a pasted Genie URL (…/genie/rooms/<id>…)."""
    text = (text or "").strip()
    m = re.search(r"/genie/rooms/([0-9A-Za-z_-]+)", text)
    return m.group(1) if m else re.sub(r"[^0-9A-Za-z_-]", "", text)


def _space_picker(w) -> str | None:
    env = space_id_env()
    if env:
        return env
    spaces = ss.get("genie_spaces")
    errors = []
    if spaces is None:
        try:
            spaces = list_spaces(w)
        except Exception as e:  # noqa: BLE001
            errors.append(e)
            try:                                # the app's own identity may be allowed to list them
                from databricks.sdk import WorkspaceClient
                spaces = list_spaces(WorkspaceClient())
            except Exception as e2:  # noqa: BLE001
                errors.append(e2)
                spaces = None
        if spaces is not None:
            ss["genie_spaces"] = spaces
    if spaces:
        ids = [s for s, _ in spaces]
        names = dict(spaces)
        return st.selectbox("Genie space", ids, format_func=names.get, key="genie_space_pick")

    if errors:
        st.warning("Could not list your Genie spaces, so paste the one you want below.")
        with st.expander("Why the list failed"):
            st.markdown(explain_error(errors[0]))
        if st.button("Try listing again", key="genie_relist"):
            ss.pop("genie_spaces", None)
            st.rerun(scope="fragment")
    else:
        st.info("No Genie spaces are shared with you yet. Paste a space link or ID below, or set "
                "`GENIE_SPACE_ID` in app.yaml.")
    raw = st.text_input("Genie space link or ID", key="genie_space_manual",
                        placeholder="https://<workspace>/genie/rooms/01ef…  or  01ef…",
                        help="Open the space in Databricks and copy its address; the ID follows /genie/rooms/.")
    return space_id_from(raw) or None


@st.dialog("✨ Genie", width="large")
def _show_genie() -> None:
    if not _host() and not os.getenv("DATABRICKS_CONFIG_PROFILE"):
        st.info("Genie is available when the app runs in Databricks Apps.")
        return
    try:
        w = _client()
    except Exception as e:  # noqa: BLE001
        st.error(f"Could not connect to Databricks: {e}")
        return
    space_id = _space_picker(w)
    if not space_id:
        return
    chat = _chat_state(space_id)

    top_l, top_r = st.columns([3, 1])
    url = genie_url(space_id)
    if url:
        top_l.markdown(f'<a href="{html.escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">'
                       "Open this space in Databricks ↗</a>", unsafe_allow_html=True)
    if top_r.button("New chat", key="genie_new_chat", use_container_width=True, disabled=not chat["turns"]):
        chat["conversation_id"], chat["turns"] = None, []

    for turn in chat["turns"]:
        _render_turn(turn)
    if not chat["turns"]:
        st.caption("Ask a question about your data in plain words. Genie answers with text, the SQL it wrote "
                   "and the result. Follow-up questions keep the context.")

    suggested = chat["turns"][-1].get("suggested", []) if chat["turns"] else []
    picked = None
    if suggested:
        cols = st.columns(min(len(suggested), 3))
        for i, q in enumerate(suggested[:3]):
            if cols[i].button(q, key=f"genie_sugg_{len(chat['turns'])}_{i}", use_container_width=True):
                picked = q

    with st.form("genie_ask", clear_on_submit=True, border=False):
        c1, c2 = st.columns([5, 1])
        q = c1.text_input("Question", placeholder="e.g. What were total sales by month last year?",
                          label_visibility="collapsed")
        sent = c2.form_submit_button("Ask", type="primary", use_container_width=True)
    question = picked or (q.strip() if sent else "")
    if question:
        with st.spinner("Genie is thinking…"):
            try:
                conv, turn = ask(w, space_id, chat["conversation_id"], question)
                chat["conversation_id"] = conv
            except Exception as e:  # noqa: BLE001
                turn = {"question": question, "error": explain_error(e)}
        chat["turns"].append(turn)
        st.rerun(scope="fragment")


def sidebar_icon() -> None:
    """Small ✨ Genie button in the sidebar; opens Genie in a pop-up on the same page."""
    if st.button("✨ Genie", key="genie_open", help="Ask Genie about your data in a pop-up"):
        _show_genie()
