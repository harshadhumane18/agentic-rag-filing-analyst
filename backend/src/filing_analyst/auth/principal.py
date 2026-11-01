"""Authenticated principal resolution and authorization dependencies."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from filing_analyst.api.errors import ApiError
from filing_analyst.auth.tokens import token_hash
from filing_analyst.db.tenant import tenant_session

SESSION_COOKIE = "fa_session"
# With Secure cookies the name carries the __Host- prefix: the browser then refuses it unless it
# is Secure, Path=/ and has no Domain, so no subdomain or plain-http page can set or shadow it.
SECURE_SESSION_COOKIE = "__Host-fa_session"
SESSION_COOKIES = {SESSION_COOKIE, SECURE_SESSION_COOKIE}


def session_cookie_name(secure: bool) -> str:
    return SECURE_SESSION_COOKIE if secure else SESSION_COOKIE


# A team API key is for machines: MCP and the ask endpoint (plus /auth/me to check a key).
# Everything owned by a person (conversations, memories, notes, keys, team) is session-only.
API_KEY_ROUTES = ("/mcp", "/api/v1/ask", "/api/v1/auth/me")


class Role(StrEnum):
    ADMIN = "admin"
    ANALYST = "analyst"


@dataclass(frozen=True)
class Principal:
    user_id: UUID
    tenant_id: UUID
    role: Role
    via: Literal["session", "api_key"]
    scopes: frozenset[str] = frozenset()  # an API key's scopes ("read", "ask"); empty for a person
    api_key_id: UUID | None = None


async def resolve_session_token(request: Request, token: str) -> Principal | None:
    async with tenant_session(request.app.state.sessionmaker, tenant_id=None, user_id=None) as s:
        row = (
            await s.execute(
                text("select user_id, tenant_id, role from auth.resolve_session(:h, :idle)"),
                {"h": token_hash(token), "idle": request.app.state.settings.session_idle_s},
            )
        ).first()
    if row is None:
        return None
    return Principal(UUID(str(row.user_id)), UUID(str(row.tenant_id)), Role(row.role), "session")


async def resolve_api_key(request: Request, key: str) -> Principal | None:
    """A key acts as its own service user: an analyst of its team, never its creator, so nothing
    a person owns is reachable with it (M10)."""
    async with tenant_session(request.app.state.sessionmaker, tenant_id=None, user_id=None) as s:
        row = (
            await s.execute(
                text(
                    "select api_key_id, tenant_id, principal_user_id, scopes "
                    "from auth.resolve_api_key(:h)"
                ),
                {"h": token_hash(key)},
            )
        ).first()
    if row is None:
        return None
    principal = Principal(
        UUID(str(row.principal_user_id)),
        UUID(str(row.tenant_id)),
        Role.ANALYST,
        "api_key",
        frozenset(row.scopes),
        UUID(str(row.api_key_id)),
    )
    async with principal_session(request, principal) as s:
        await s.execute(
            text("update api_keys set last_used_at = now() where id = :id"), {"id": row.api_key_id}
        )
    return principal


async def get_principal(request: Request) -> Principal:
    token = request.cookies.get(session_cookie_name(request.app.state.settings.cookie_secure))
    if token and (principal := await resolve_session_token(request, token)) is not None:
        return principal
    scheme, _, credential = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and credential.startswith("fa_"):
        if (principal := await resolve_api_key(request, credential.strip())) is not None:
            if not _key_route(request.url.path):
                raise ApiError(
                    403, "api_key_not_allowed", "API keys can only be used with MCP and /ask."
                )
            return principal
    raise ApiError(401, "not_authenticated", "Authentication required.")


def _key_route(path: str) -> bool:
    """Whole path segments: '/mcp' and '/mcp/...' but not '/mcpx' or '/api/v1/asking'."""
    return any(path == r or path.startswith(r + "/") for r in API_KEY_ROUTES)


def require_scope(principal: Principal, scope: str) -> None:
    """People have every scope; a key only the ones it was created with."""
    if principal.via == "api_key" and scope not in principal.scopes:
        raise ApiError(403, "missing_scope", f"This API key lacks the {scope!r} scope.")


def require_role(role: Role) -> Callable[..., Awaitable[Principal]]:
    async def dependency(principal: Principal = Depends(get_principal)) -> Principal:
        if principal.role != role:
            raise ApiError(403, "forbidden", "You do not have permission for this action.")
        return principal

    return dependency


@asynccontextmanager
async def principal_session(request: Request, principal: Principal) -> AsyncIterator[AsyncSession]:
    async with tenant_session(
        request.app.state.sessionmaker, tenant_id=principal.tenant_id, user_id=principal.user_id
    ) as session:
        yield session
