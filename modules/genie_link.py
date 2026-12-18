"""Small Genie shortcut icon for the app sidebar.

The icon opens Databricks AI/BI Genie in a new browser tab:
  * GENIE_SPACE_ID set  -> that Genie space  (<host>/genie/rooms/<id>)
  * otherwise           -> the workspace's Genie spaces list (<host>/genie)

The host comes from DATABRICKS_HOST, which the Databricks Apps runtime sets. DATABRICKS_WORKSPACE_ID (or
GENIE_WORKSPACE_ID) adds ?o=<id> so the link opens the right workspace for people with several.
Outside Databricks, with no host, the icon is shown greyed out with a tooltip saying why.
"""
from __future__ import annotations

import html
import os
import re

import streamlit as st

# Genie's lamp-and-sparkle style mark, drawn inline so it needs no asset and follows the theme colour.
_ICON = (
    '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M12 3l1.6 4.4L18 9l-4.4 1.6L12 15l-1.6-4.4L6 9l4.4-1.6z"/>'
    '<path d="M19 14l.8 2.2L22 17l-2.2.8L19 20l-.8-2.2L16 17l2.2-.8z"/>'
    '<path d="M5 15l.6 1.4L7 17l-1.4.6L5 19l-.6-1.4L3 17l1.4-.6z"/>'
    "</svg>"
)

_CSS = """
<style>
.os-genie-row{display:flex;align-items:center;gap:.45rem;margin:-.25rem 0 .35rem 0}
.os-genie{display:inline-flex;align-items:center;justify-content:center;width:30px;height:30px;
  border-radius:8px;border:1px solid rgba(128,128,128,.35);color:var(--primary-color,#ff4b4b) !important;
  text-decoration:none !important;transition:background .15s,transform .15s}
.os-genie:hover{background:rgba(128,128,128,.14);transform:translateY(-1px)}
.os-genie.off{opacity:.4;cursor:not-allowed}
.os-genie-label{font-size:.8rem;opacity:.7}
</style>
"""


def _host() -> str:
    host = (os.getenv("DATABRICKS_HOST") or "").strip().rstrip("/")
    if host and not re.match(r"^https?://", host):
        host = "https://" + host
    return host


def genie_url() -> str | None:
    """URL of the configured Genie space, or the Genie spaces list; None when no workspace host is known."""
    host = _host()
    if not host:
        return None
    space = (os.getenv("GENIE_SPACE_ID") or "").strip()
    url = f"{host}/genie/rooms/{space}" if space else f"{host}/genie"
    ws = (os.getenv("GENIE_WORKSPACE_ID") or os.getenv("DATABRICKS_WORKSPACE_ID") or "").strip()
    if ws.isdigit():
        url += f"?o={ws}"
    return url


def icon_html(url: str | None) -> str:
    """HTML for the icon: a link that opens Genie in a new tab, or a greyed-out icon when there is no URL."""
    if url:
        tip = "Open the Genie space" if os.getenv("GENIE_SPACE_ID") else "Open Genie"
        return (f'<a class="os-genie" href="{html.escape(url, quote=True)}" target="_blank" '
                f'rel="noopener noreferrer" title="{tip}" aria-label="{tip}">{_ICON}</a>')
    tip = "Genie opens from the app once it runs in Databricks Apps (DATABRICKS_HOST is not set)"
    return f'<span class="os-genie off" title="{tip}" aria-label="{tip}">{_ICON}</span>'


def sidebar_icon() -> None:
    """Render the small Genie shortcut in the sidebar."""
    url = genie_url()
    st.markdown(_CSS + '<div class="os-genie-row">' + icon_html(url) + '<span class="os-genie-label">Genie</span></div>',
                unsafe_allow_html=True)
