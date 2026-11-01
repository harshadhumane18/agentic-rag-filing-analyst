"""Admin-managed team API keys."""

from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from filing_analyst import audit
from filing_analyst.api.errors import ApiError
from filing_analyst.audit import client_ip
from filing_analyst.auth.api_keys import generate_api_key
from filing_analyst.auth.principal import Principal, Role, principal_session, require_role
from filing_analyst.auth.tokens import token_hash

router = APIRouter(prefix="/api/v1/api-keys", tags=["api-keys"])
admin_only = require_role(Role.ADMIN)


class CreateKeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    scopes: list[Literal["read", "ask"]] = Field(default=["read", "ask"], min_length=1)
    expires_in_days: int | None = Field(default=None, ge=1, le=365)


@router.post("", status_code=201)
async def create_key(
    body: CreateKeyIn, request: Request, principal: Principal = Depends(admin_only)
) -> dict[str, Any]:
    full, prefix = generate_api_key()
    scopes = sorted(set(body.scopes))
    expires_at = (
        datetime.now(UTC) + timedelta(days=body.expires_in_days) if body.expires_in_days else None
    )
    async with principal_session(request, principal) as s:
        key_id = (
            await s.execute(
                text("select id from auth.create_api_key(:n, :p, :h, :sc, :x)"),
                {"n": body.name, "p": prefix, "h": token_hash(full), "sc": scopes, "x": expires_at},
            )
        ).scalar_one()
        await audit.record(
            s, "api_key.create", tenant_id=principal.tenant_id, actor=principal.user_id,
            target=str(key_id), ip=client_ip(request), detail={"scopes": scopes},
        )  # fmt: skip
    return {
        "id": str(key_id),
        "name": body.name,
        "prefix": prefix,
        "key": full,
        "scopes": scopes,
        "expires_at": expires_at.isoformat() if expires_at else None,
    }


@router.get("")
async def list_keys(
    request: Request, principal: Principal = Depends(admin_only)
) -> list[dict[str, Any]]:
    async with principal_session(request, principal) as s:
        rows = (
            await s.execute(
                text(
                    "select id, name, prefix, created_at, last_used_at, revoked_at, scopes, "
                    "expires_at from api_keys order by created_at"
                )
            )
        ).all()
    return [
        {
            "id": str(r.id),
            "name": r.name,
            "prefix": r.prefix,
            "created_at": r.created_at.isoformat(),
            "last_used_at": r.last_used_at.isoformat() if r.last_used_at else None,
            "revoked": r.revoked_at is not None,
            "scopes": list(r.scopes),
            "expires_at": r.expires_at.isoformat() if r.expires_at else None,
        }
        for r in rows
    ]


@router.delete("/{key_id}", status_code=204)
async def revoke_key(
    key_id: UUID, request: Request, principal: Principal = Depends(admin_only)
) -> Response:
    async with principal_session(request, principal) as s:
        hit = (
            await s.execute(
                text(
                    "update api_keys set revoked_at = coalesce(revoked_at, now()) "
                    "where id = :id returning id"
                ),
                {"id": key_id},
            )
        ).first()
        if hit is not None:
            await audit.record(
                s, "api_key.revoke", tenant_id=principal.tenant_id, actor=principal.user_id,
                target=str(key_id), ip=client_ip(request),
            )  # fmt: skip
    if hit is None:
        raise ApiError(404, "not_found", "API key not found.")
    return Response(status_code=204)
