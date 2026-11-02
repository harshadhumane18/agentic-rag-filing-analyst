"""Prometheus metrics (spec 14), served at /metrics.

Request rate, errors and latency per route; LLM calls, tokens, as-if-paid cost, cache hits and
provider fallbacks; guardrail blocks; agent runs by outcome. Cache hit rate is
`fa_llm_calls_total{status="cache_hit"}` over all calls. Labels are bounded (route templates,
configured providers/models, guard reasons), never user data.
"""

import time

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from filing_analyst.llm.accounting import CallRecord

REGISTRY = CollectorRegistry()

HTTP_REQUESTS = Counter(
    "fa_http_requests", "HTTP requests", ["method", "route", "status"], registry=REGISTRY
)
HTTP_SECONDS = Histogram(
    "fa_http_request_seconds", "HTTP request latency", ["method", "route"], registry=REGISTRY
)
LLM_CALLS = Counter(
    "fa_llm_calls",
    "LLM calls by outcome",
    ["role", "provider", "model", "status"],
    registry=REGISTRY,
)
LLM_TOKENS = Counter(
    "fa_llm_tokens", "LLM tokens", ["provider", "model", "direction"], registry=REGISTRY
)
LLM_COST = Counter(
    "fa_llm_cost_usd", "As-if-paid LLM cost (list prices)", ["provider", "model"], registry=REGISTRY
)
LLM_SECONDS = Histogram(
    "fa_llm_call_seconds", "LLM call latency", ["provider", "model"], registry=REGISTRY
)
LLM_FALLBACKS = Counter(
    "fa_llm_fallbacks", "Answers served by a fallback provider", ["role"], registry=REGISTRY
)
LLM_SWITCHES = Counter(
    "fa_llm_model_switches",
    "Runs moved to another model mid-run (they then stay on it)",
    ["role"],
    registry=REGISTRY,
)
ANSWER_FEEDBACK = Counter(
    "fa_answer_feedback",
    "Votes on answers (M12 12.7)",
    ["rating", "reason"],
    registry=REGISTRY,
)
GUARD_BLOCKS = Counter(
    "fa_guard_blocks", "Questions refused by a guard", ["reason"], registry=REGISTRY
)
AGENT_RUNS = Counter("fa_agent_runs", "Agent runs by final status", ["status"], registry=REGISTRY)
RUNS_IN_FLIGHT = Gauge(
    "fa_runs_in_flight", "Agent runs this process is driving right now", registry=REGISTRY
)
STREAM_SECONDS = Histogram(
    "fa_stream_seconds",
    "How long a client stayed on an agent event stream",
    buckets=(1, 5, 15, 30, 60, 120, 300, 600),
    registry=REGISTRY,
)
AGENT_SECONDS = Histogram(
    "fa_agent_run_seconds",
    "Agent run wall time",
    buckets=(1, 2, 5, 10, 20, 40, 90, 180),
    registry=REGISTRY,
)


def observe_llm(rec: CallRecord) -> None:
    LLM_CALLS.labels(rec.role, rec.provider, rec.model, rec.status).inc()
    if rec.status == "cache_hit":
        return
    LLM_SECONDS.labels(rec.provider, rec.model).observe(rec.latency_ms / 1000)
    if rec.input_tokens:
        LLM_TOKENS.labels(rec.provider, rec.model, "input").inc(rec.input_tokens)
    if rec.output_tokens:
        LLM_TOKENS.labels(rec.provider, rec.model, "output").inc(rec.output_tokens)
    if rec.cost_usd:
        LLM_COST.labels(rec.provider, rec.model).inc(float(rec.cost_usd))


class MetricsMiddleware:
    """Counts and times every HTTP request by its route template (never the raw path)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started, status = time.perf_counter(), 500

        async def send_status(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_status)
        finally:
            route = getattr(scope.get("route"), "path", None)
            if route is None:
                route = "/mcp" if scope["path"].startswith("/mcp") else "unmatched"
            HTTP_REQUESTS.labels(scope["method"], route, str(status)).inc()
            HTTP_SECONDS.labels(scope["method"], route).observe(time.perf_counter() - started)
