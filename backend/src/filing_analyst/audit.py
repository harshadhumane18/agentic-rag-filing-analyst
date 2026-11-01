"""The audit log (M10 10.9): who did what, written through auth.audit (the app can't insert or
edit rows itself) and readable by the team's admins. Never put a raw email in `detail`."""

import json
from typing import Any
from uuid import UUID

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


async def record(
    s: AsyncSession,
    action: str,
    *,
    tenant_id: UUID | None,
    actor: UUID | None,
    target: str | None = None,
    ip: str | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    await s.execute(
        text("select auth.audit(:t, :a, :ac, :tg, :ip, cast(:d as jsonb))"),
        {
            "t": tenant_id,
            "a": actor,
            "ac": action,
            "tg": target,
            "ip": ip,
            "d": json.dumps(detail or {}),
        },
    )
