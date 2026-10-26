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


class Role(StrEnum):
    ADMIN = "admin"
    ANALYST = "analyst"


@dataclass(frozen=True)
class Principal:
    user_id: UUID
    tenant_id: UUID
    role: Role
    via: Literal["session", "api_key"]


async def resolve_session_token(request: Request, token: str) -> Principal | None:
    async with tenant_session(request.app.state.sessionmaker, tenant_id=None, user_id=None) as s:
        row = (
            await s.execute(
                text("select user_id, tenant_id, role from auth.resolve_session(:h)"),
                {"h": token_hash(token)},
            )
        ).first()
    if row is None:
        return None
    return Principal(UUID(str(row.user_id)), UUID(str(row.tenant_id)), Role(row.role), "session")


async def resolve_api_key(request: Request, key: str) -> Principal | None:
    """API keys act as an analyst of their team (never admin), on behalf of their creator."""
    async with tenant_session(request.app.state.sessionmaker, tenant_id=None, user_id=None) as s:
        row = (
            await s.execute(
                text("select api_key_id, tenant_id, created_by from auth.resolve_api_key(:h)"),
                {"h": token_hash(key)},
            )
        ).first()
    if row is None:
        return None
    principal = Principal(
        UUID(str(row.created_by)), UUID(str(row.tenant_id)), Role.ANALYST, "api_key"
    )
    async with principal_session(request, principal) as s:
        await s.execute(
            text("update api_keys set last_used_at = now() where id = :id"), {"id": row.api_key_id}
        )
    return principal


async def get_principal(request: Request) -> Principal:
    token = request.cookies.get(SESSION_COOKIE)
    if token and (principal := await resolve_session_token(request, token)) is not None:
        return principal
    scheme, _, credential = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and credential.startswith("fa_"):
        if (principal := await resolve_api_key(request, credential.strip())) is not None:
            return principal
    raise ApiError(401, "not_authenticated", "Authentication required.")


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
