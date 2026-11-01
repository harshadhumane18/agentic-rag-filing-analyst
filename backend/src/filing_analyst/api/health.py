"""Liveness and readiness probes."""

import asyncio
import logging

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


@router.get("/ready")
async def ready(request: Request) -> dict[str, str]:
    engine: AsyncEngine = request.app.state.probe_engine
    try:
        async with asyncio.timeout(5):
            async with engine.connect() as conn:
                await conn.execute(text("select 1"))
    except Exception as exc:
        log.warning("readiness check failed: %s", type(exc).__name__)
        raise ApiError(503, "db_unavailable", "Database is not reachable.") from exc
    return {"status": "ok"}


metrics_router = APIRouter(tags=["health"])


@metrics_router.get("/metrics", include_in_schema=False)
async def metrics() -> Response:
    """Prometheus scrape target. Served on the API port only: the web proxy forwards /api/*,
    so it isn't reachable from the browser-facing origin."""
    return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)
