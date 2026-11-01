"""Rate limits per user and per team (spec 11.1), enforced in Postgres (migration 0011)."""

from collections.abc import Awaitable, Callable

from fastapi import Depends, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.api.errors import ApiError
from filing_analyst.auth.principal import Principal, get_principal
from filing_analyst.config import Settings
from filing_analyst.db.tenant import tenant_session

WINDOW_S = 60


async def check_rate(
    sm: async_sessionmaker[AsyncSession], p: Principal, scope: str, *, per_user: int, per_team: int
) -> int:
    """Count one hit; return the seconds to wait (0 when allowed)."""
    async with tenant_session(sm, tenant_id=p.tenant_id, user_id=p.user_id) as s:
        wait = await s.scalar(
            text("select auth.hit_rate_limit(:s, :u, :t, :w)"),
            {"s": scope, "u": per_user, "t": per_team, "w": WINDOW_S},
        )
    return int(wait or 0)


def too_many(wait: int) -> ApiError:
    return ApiError(
        429,
        "rate_limited",
        f"Too many questions right now. Try again in {wait} seconds.",
        headers={"Retry-After": str(wait)},
    )


def ask_limit() -> Callable[..., Awaitable[Principal]]:
    async def dependency(
        request: Request, principal: Principal = Depends(get_principal)
    ) -> Principal:
        settings: Settings = request.app.state.settings
        wait = await check_rate(
            request.app.state.sessionmaker,
            principal,
            "ask",
            per_user=settings.rate_ask_per_user_per_min,
            per_team=settings.rate_ask_per_team_per_min,
        )
        if wait:
            raise too_many(wait)
        return principal

    return dependency
