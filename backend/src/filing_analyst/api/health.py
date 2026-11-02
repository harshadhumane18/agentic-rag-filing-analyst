"""Liveness and readiness probes."""

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from filing_analyst.api.errors import ApiError
from filing_analyst.metrics import REGISTRY

router = APIRouter(prefix="/health", tags=["health"])
log = logging.getLogger(__name__)


@router.get("/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


async def _db_ok(request: Request) -> bool:
    engine: AsyncEngine = request.app.state.probe_engine
    try:
        async with asyncio.timeout(5):
            async with engine.connect() as conn:
                await conn.execute(text("select 1"))
    except Exception as exc:
        log.warning("readiness check failed: %s", type(exc).__name__)
        return False
    return True


@router.get("/ready")
async def ready(request: Request) -> dict[str, str]:
    """Take traffic? Not while shutting down (runs are being handed to other processes), and
    not without the database. Uvicorn serves nothing before startup, so the runner exists."""
    runner = getattr(request.app.state, "agent_runner", None)
    if runner is not None and runner.draining:
        raise ApiError(503, "draining", "This instance is shutting down.")
    if not await _db_ok(request):
        raise ApiError(503, "db_unavailable", "Database is not reachable.")
    return {"status": "ok"}


@router.get("/deps")
async def deps(request: Request) -> dict[str, Any]:
    """Each dependency's state, for operators: `down` without the database, `degraded` when
    something the agent can live without is failing (an open breaker, a switched-off provider,
    the calculator, the injection classifier). Served on the API port only, like /metrics."""
    checks: dict[str, Any] = {"db": "ok" if await _db_ok(request) else "down"}
    llm_states, off = await request.app.state.llm.health()
    checks["llm"] = llm_states
    checks["llm_switched_off"] = sorted(off)
    agent = getattr(request.app.state, "agent_deps", None)
    if agent is not None:
        checks["calc"] = "ok" if await agent.calc.healthy() else "down"
        checks["injection_classifier"] = "ok" if agent.injection_classifier else "patterns_only"
    degraded = (
        any(s in ("open", "half_open") for s in llm_states.values())
        or bool(off)
        or checks.get("calc") == "down"
        or checks.get("injection_classifier") == "patterns_only"
    )
    status = "down" if checks["db"] == "down" else "degraded" if degraded else "ok"
    return {"status": status, "checks": checks}


metrics_router = APIRouter(tags=["health"])


@metrics_router.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    """Prometheus scrape target. Served on the API port only: the web proxy forwards /api/*,
    so it isn't reachable from the browser-facing origin."""
    return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)
