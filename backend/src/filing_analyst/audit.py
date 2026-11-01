"""The audit log (M10 10.9): who did what, written through auth.audit (the app can't insert or
edit rows itself) and readable by the team's admins. Never put a raw email in `detail`."""

import json
from functools import lru_cache
from ipaddress import IPv4Network, IPv6Network, ip_address, ip_network
from typing import Any
from uuid import UUID

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


def client_ip(request: Request) -> str:
    """The client's address. Behind a trusted proxy (the Next server proxying /api) the socket
    peer is the proxy, the same for every user; the client is then the right-most address in
    X-Forwarded-For that isn't itself a trusted proxy. Untrusted peers can't spoof it."""
    peer = request.client.host if request.client else "unknown"
    trusted = _trusted(tuple(request.app.state.settings.trusted_proxies))
    if not _in(peer, trusted):
        return peer
    hops = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
    for hop in reversed(hops):
        if not _in(hop, trusted):
            return hop
    return hops[0] if hops else peer  # every hop private (local docker): the original client


@lru_cache(maxsize=8)
def _trusted(cidrs: tuple[str, ...]) -> tuple[IPv4Network | IPv6Network, ...]:
    return tuple(ip_network(c, strict=False) for c in cidrs)


def _in(addr: str, nets: tuple[IPv4Network | IPv6Network, ...]) -> bool:
    try:
        ip = ip_address(addr)
    except ValueError:
        return False
    return any(ip in n for n in nets)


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
