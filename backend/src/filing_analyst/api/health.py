"""Liveness and readiness probes."""

import asyncio
import logging

from fastapi import APIRouter, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from filing_analyst.api.errors import ApiError

router = APIRouter(prefix="/health", tags=["health"])
log = logging.getLogger(__name__)


@router.get("/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
async def ready(request: Request) -> dict[str, str]:
    engine: AsyncEngine = request.app.state.app_engine
    try:
        async with asyncio.timeout(5):
            async with engine.connect() as conn:
                await conn.execute(text("select 1"))
    except Exception as exc:
        log.warning("readiness check failed: %s", type(exc).__name__)
        raise ApiError(503, "db_unavailable", "Database is not reachable.") from exc
    return {"status": "ok"}
