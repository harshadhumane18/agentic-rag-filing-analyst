"""Admin-managed team API keys."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from filing_analyst.api.errors import ApiError
from filing_analyst.auth.api_keys import generate_api_key
from filing_analyst.auth.principal import Principal, Role, principal_session, require_role
from filing_analyst.auth.tokens import token_hash

router = APIRouter(prefix="/api/v1/api-keys", tags=["api-keys"])
admin_only = require_role(Role.ADMIN)


class CreateKeyIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)


@router.post("", status_code=201)
async def create_key(
    body: CreateKeyIn, request: Request, principal: Principal = Depends(admin_only)
) -> dict[str, Any]:
    full, prefix = generate_api_key()
    async with principal_session(request, principal) as s:
        key_id = (
            await s.execute(
                text(
                    "insert into api_keys (tenant_id, created_by, name, prefix, key_hash) "
                    "values (:t, :u, :n, :p, :h) returning id"
                ),
                {
                    "t": principal.tenant_id,
                    "u": principal.user_id,
                    "n": body.name,
                    "p": prefix,
                    "h": token_hash(full),
                },
            )
        ).scalar_one()
    return {"id": str(key_id), "name": body.name, "prefix": prefix, "key": full}


@router.get("")
async def list_keys(
    request: Request, principal: Principal = Depends(admin_only)
) -> list[dict[str, Any]]:
    async with principal_session(request, principal) as s:
        rows = (
            await s.execute(
                text(
                    "select id, name, prefix, created_at, last_used_at, revoked_at "
                    "from api_keys order by created_at"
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
    if hit is None:
        raise ApiError(404, "not_found", "API key not found.")
    return Response(status_code=204)
