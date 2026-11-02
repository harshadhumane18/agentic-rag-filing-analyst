"""MCP server (spec 15): search_documents, get_financial_fact and ask_analyst for MCP clients.

Authenticated by a team API key (`Authorization: Bearer <key>`), resolved by an ASGI middleware
before the MCP layer runs; every tool then acts as that key's team through the same RLS path as
the HTTP API. Stateless streamable HTTP: each request carries its own identity.
"""

import contextvars
import json
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any, Literal

from fastapi import FastAPI
from mcp.server.mcpserver import MCPServer
from starlette.requests import Request

from filing_analyst.agent.tools.registry import ToolContext
from filing_analyst.api.rate_limit import check_rate
from filing_analyst.auth.principal import Principal, resolve_api_key

CURRENT: contextvars.ContextVar[Principal | None] = contextvars.ContextVar(
    "mcp_principal", default=None
)
Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]


def _principal() -> Principal:
    p = CURRENT.get()
    if p is None:  # the middleware guarantees one; this is defence in depth
        raise PermissionError("no authenticated team")
    return p


def build_mcp(app: FastAPI) -> MCPServer:
    mcp = MCPServer(
        name="filing-analyst",
        instructions="Research US public companies' SEC filings, exact XBRL figures, and your "
        "team's private notes. Answers are verified and cited.",
    )

    def ctx() -> ToolContext:
        deps = getattr(app.state, "agent_deps", None)
        if deps is None:
            raise RuntimeError("the research agent is not running")
        return ToolContext(_principal(), {}, deps)

    async def guard(scope: str) -> str | None:
        """The key's scope, then the per-key MCP rate limit; an error string, or None."""
        p = _principal()
        if p.via == "api_key" and scope not in p.scopes:
            return f"error: missing scope {scope}"
        s = app.state.settings
        wait = await check_rate(
            app.state.sessionmaker,
            p,
            "mcp",
            per_user=s.rate_mcp_per_key_per_min,
            per_team=s.rate_mcp_per_team_per_min,
        )
        return f"error: rate limited, try again in {wait} seconds" if wait else None

    async def call(name: str, args: dict[str, Any]) -> str:
        if (refused := await guard("read")) is not None:
            return refused
        c = ctx()
        result = await c.deps.registry.call(name, args, c)
        if not result.ok:
            return f"error: {result.error}"
        items = [
            {"source": e.source_kind, "text": e.text, "ref": e.ref.model_dump(mode="json")}
            for e in result.evidence
        ]
        return json.dumps({"summary": result.summary, "evidence": items}, default=str)

    @mcp.tool(description="Search SEC filings and your team's notes; returns cited passages.")
    async def search_documents(
        query: str, tickers: list[str] | None = None, fiscal_years: list[int] | None = None
    ) -> str:
        return await call(
            "search_documents",
            {"query": query, "tickers": tickers or [], "fiscal_years": fiscal_years or []},
        )

    @mcp.tool(description="Exact reported financial value (XBRL) for a company, metric and period.")
    async def get_financial_fact(
        ticker: str,
        metric: str,
        fiscal_year: int,
        fiscal_period: Literal["FY", "Q1", "Q2", "Q3", "Q4"] = "FY",
    ) -> str:
        return await call(
            "get_financial_fact",
            {
                "ticker": ticker,
                "metric": metric,
                "fiscal_year": fiscal_year,
                "fiscal_period": fiscal_period,
            },
        )

    @mcp.tool(description="Ask the research analyst; returns a verified, cited answer or abstains.")
    async def ask_analyst(question: str) -> str:
        if (refused := await guard("ask")) is not None:
            return refused
        runner = getattr(app.state, "agent_runner", None)
        if runner is None:
            return "error: the research agent is not running"
        settings = app.state.settings
        wait = await check_rate(
            app.state.sessionmaker,
            _principal(),
            "ask",
            per_user=settings.rate_ask_per_user_per_min,
            per_team=settings.rate_ask_per_team_per_min,
        )
        if wait:
            return f"error: rate limited, try again in {wait} seconds"
        from filing_analyst.agent.router import _check_capacity, caps  # same caps as /ask
        from filing_analyst.agent.runner import AtCapacity
        from filing_analyst.api.errors import ApiError

        req = Request({"type": "http", "app": app, "headers": []})
        try:
            await _check_capacity(req, _principal())
        except ApiError as exc:
            return f"error: {exc.code}, try again in a few seconds"
        answer: dict[str, Any] | None = None
        # eval_mode: side effects (ingestion) are never triggered from an MCP client
        events = runner.start(_principal(), question, eval_mode=True, caps=caps(req))
        try:
            await anext(events)  # run_started: admitted
        except AtCapacity as exc:
            return f"error: {exc.code}, try again in a few seconds"
        async for ev in events:
            if ev.type == "answer":
                answer = ev.answer.model_dump(mode="json")
            elif ev.type == "abstain":
                answer = {"answer_markdown": f"Abstained: {ev.reason}", "claims": []}
        return json.dumps(answer or {"answer_markdown": "No answer", "claims": []}, default=str)

    return mcp


class ApiKeyAuth:
    """Resolve the team API key, or answer 401 before the MCP layer sees the request."""

    def __init__(self, inner: ASGIApp, app: FastAPI) -> None:
        self._inner, self._app = inner, app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._inner(scope, receive, send)
            return
        request = Request(scope)
        request.scope["app"] = self._app  # resolve_api_key reads app.state
        auth = request.headers.get("authorization", "")
        principal = None
        if auth.lower().startswith("bearer "):
            principal = await resolve_api_key(request, auth[7:].strip())
        if principal is None:
            body = b'{"error": {"code": "unauthorized", "message": "team API key required"}}'
            await send(
                {
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [(b"content-type", b"application/json")],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        token = CURRENT.set(principal)
        try:
            await self._inner(scope, receive, send)
        finally:
            CURRENT.reset(token)
