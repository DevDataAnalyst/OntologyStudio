"""
Ontology Studio MCP server: the governed ontology as tools any MCP-compatible agent can use
(Claude, ChatGPT, Genie, Cursor, custom agents), modelled on Unity Ontology's MCP tools.

Tools
  ontology_search            ranked knowledge (OntoRank) for a question, with provenance
  ontology_get_asset_info    full content of a page / metric / table / rule / action / snippet
  ontology_list_domains      domains the caller can see
  ontology_list_actions      business actions registered in the ontology
  ontology_create_page       draft a page for steward review (never published directly)
  ontology_submit_feedback   report which results were used and how useful they were

Runs as its own Databricks App (see mcp_server/README.md). It reads the newest Apache Ossie version
of ONTOLOGY_MODEL from the Volume store, answers as the calling user (results are filtered to the
tables their forwarded token can read), and writes drafts, feedback and an audit record per call
to <store>/<model>/agent_inbox/, which Ontology Studio merges into its review queue.
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
from typing import Any, Callable

HERE = os.path.dirname(os.path.abspath(__file__))
for p in (HERE, os.path.dirname(HERE)):           # works staged (modules/ next to it) or from the repo
    if os.path.isdir(os.path.join(p, "modules")) and p not in sys.path:
        sys.path.insert(0, p)

from mcp.server.fastmcp import Context, FastMCP  # noqa: E402

from modules.unity.service import OntologyService  # noqa: E402

log = logging.getLogger("ontology-mcp")

INSTRUCTIONS = """Governed business knowledge (an enterprise ontology) for answering data questions.
Before writing SQL or explaining a business term, call ontology_search. Prefer results with tier=governed and
status=certified; learned snippets show how colleagues query the data but are not definitions. Cite the refs you
use, and call ontology_submit_feedback with them afterwards. If nothing matches, say so instead of guessing.
When you learn a definition the ontology lacks, propose it with ontology_create_page (a steward reviews it)."""


class ModelCache:
    """Loads the ontology through `loader()` and reloads it every `ttl` seconds."""

    def __init__(self, loader: Callable[[], dict], ttl: int = 300):
        self.loader, self.ttl = loader, ttl
        self._onto: dict | None = None
        self._at = 0.0
        self._lock = threading.Lock()

    def get(self) -> dict:
        with self._lock:
            if self._onto is None or time.time() - self._at > self.ttl:
                try:
                    self._onto = self.loader()
                    self._at = time.time()
                except Exception as e:  # noqa: BLE001
                    if self._onto is None:
                        raise
                    log.warning("Model reload failed, keeping the cached model: %s", e)
                    self._at = time.time()
            return self._onto


class AccessChecker:
    """fqn -> can the caller read it? Uses the caller's forwarded token (Unity Catalog decides); cached."""

    def __init__(self, ttl: int = 600):
        self.ttl = ttl
        self._cache: dict[tuple[str, str], tuple[bool, float]] = {}

    def for_token(self, token: str | None) -> Callable[[str], bool] | None:
        if not token:
            return None
        from databricks.sdk import WorkspaceClient
        from databricks.sdk.core import Config
        w = WorkspaceClient(host=Config().host, token=token, auth_type="pat")
        key = token[-16:]

        def can_read(fqn: str) -> bool:
            hit = self._cache.get((key, fqn))
            if hit and time.time() - hit[1] < self.ttl:
                return hit[0]
            try:
                w.tables.get(fqn)
                ok = True
            except Exception:  # noqa: BLE001 — fail closed: anything but a successful lookup hides the item
                ok = False
            self._cache[(key, fqn)] = (ok, time.time())
            return ok
        return can_read


def caller(ctx) -> tuple[str | None, str | None, str | None]:
    """(user, agent, token) from the request Databricks Apps forwards."""
    req = None
    try:
        req = ctx.request_context.request
    except Exception:  # noqa: BLE001
        pass
    h = getattr(req, "headers", {}) or {}
    user = h.get("x-forwarded-email") or h.get("x-forwarded-preferred-username") or h.get("x-forwarded-user")
    agent = h.get("x-agent-name")
    if not agent:
        try:
            agent = ctx.session.client_params.clientInfo.name
        except Exception:  # noqa: BLE001
            agent = None
    if not agent:
        agent = (h.get("user-agent") or "mcp").split("/")[0][:60]
    return user, agent, h.get("x-forwarded-access-token")


def build(loader: Callable[[], dict], sink: Callable[[dict], None], read_only: bool = False,
          allowed_agents: list[str] | None = None, check_access: bool = True, ttl: int = 300):
    """The FastMCP server. `loader` returns the ontology dict; `sink` receives contributions."""
    cache = ModelCache(loader, ttl)
    access = AccessChecker()
    mcp = FastMCP("ontology-studio", instructions=INSTRUCTIONS, stateless_http=True, json_response=True)

    def svc() -> OntologyService:
        return OntologyService(cache.get(), sink=sink, read_only=read_only, allowed_agents=allowed_agents)

    def who(ctx):
        user, agent, token = caller(ctx)
        if not check_access:
            return user, agent, None
        if not token:                     # access cannot be verified: hide everything built on a table
            return user, agent, (lambda fqn: False)
        return user, agent, access.for_token(token)

    @mcp.tool()
    def ontology_search(query: str, ctx: Context, domain: str | None = None, limit: int = 8,
                        kinds: list[str] | None = None) -> dict[str, Any]:
        """Find governed definitions (pages, certified metrics and tables, rules, actions) and learned
        snippets relevant to a business question, ranked by authority and relevance. kinds can narrow to
        page, metric, class, rule, action, snippet, doc_snippet. domain narrows to one business domain."""
        user, agent, can_read = who(ctx)
        return svc().search(query, domain, limit, kinds, user=user, agent=agent, can_read=can_read)

    @mcp.tool()
    def ontology_get_asset_info(ref: str, ctx: Context) -> dict[str, Any]:
        """Full content of one knowledge item by the ref ontology_search returned (e.g. page:net-revenue,
        metric:net_revenue, class:Orders): page body, metric SQL, table columns and joins."""
        user, agent, can_read = who(ctx)
        return svc().get_asset_info(ref, user=user, agent=agent, can_read=can_read)

    @mcp.tool()
    def ontology_list_domains(ctx: Context) -> dict[str, Any]:
        """The business domains (and subdomains) of the ontology, with their stewards and how much
        governed and learned knowledge each holds."""
        user, agent, _ = who(ctx)
        return svc().list_domains(user=user, agent=agent)

    @mcp.tool()
    def ontology_list_actions(ctx: Context, domain: str | None = None) -> dict[str, Any]:
        """Business operations registered in the ontology (e.g. approve a refund), with their inputs.
        Actions are proposals: a person approves and runs them."""
        user, agent, _ = who(ctx)
        return svc().list_actions(domain, user=user, agent=agent)

    @mcp.tool()
    def ontology_create_page(title: str, body: str, ctx: Context, domain: str | None = None,
                             synonyms: list[str] | None = None, description: str | None = None) -> dict[str, Any]:
        """Save knowledge you learned (a definition, a rule, an exclusion) as a DRAFT page for a domain
        steward to review. Markdown body: what it means, how to calculate it, watch out for, source."""
        user, agent, _ = who(ctx)
        return svc().create_page(title, body, domain, synonyms, description, user=user, agent=agent)

    @mcp.tool()
    def ontology_submit_feedback(used: list[str], useful: bool, ctx: Context, question: str | None = None,
                                 note: str | None = None, search_id: str | None = None) -> dict[str, Any]:
        """Report which refs from ontology_search you used in your answer and whether they helped.
        This improves ranking and shows stewards which knowledge matters."""
        user, agent, _ = who(ctx)
        return svc().submit_feedback(used, useful, question, note, search_id, user=user, agent=agent)

    return mcp
