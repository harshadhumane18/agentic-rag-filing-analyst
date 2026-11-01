"""Team members (spec 6): any member lists; admins add, change roles and remove.

Writes go through definer functions (migration 0010) that re-check admin rights in the database
and protect the team's last admin.
"""

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from filing_analyst.api.errors import ApiError
from filing_analyst.auth.principal import (
    Principal,
    Role,
    get_principal,
    principal_session,
    require_role,
)

router = APIRouter(prefix="/api/v1/team/members", tags=["team"])
_ERRORS = {
    "42501": (403, "forbidden", "Only a team admin can change members."),
    "P0001": (409, "last_admin", "A team needs at least one admin."),
    "P0002": (404, "not_found", "No such user or member."),
}


class AddMember(BaseModel):
    email: str = Field(min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+$")
    role: Literal["admin", "analyst"] = "analyst"


class SetRole(BaseModel):
    role: Literal["admin", "analyst"]


def _mapped(exc: DBAPIError) -> ApiError:
    state = getattr(exc.orig, "sqlstate", None)
    status, code, message = _ERRORS.get(state or "", (500, "internal", "Unexpected error."))
    if state == "P0002" and "user_not_found" in str(exc.orig):
        code, message = "user_not_found", "No user with that email. They must sign up first."
    return ApiError(status, code, message)


@router.get("")
async def list_members(
    request: Request, principal: Principal = Depends(get_principal)
) -> list[dict[str, Any]]:
    async with principal_session(request, principal) as s:
        rows = await s.execute(
            text(
                "select m.user_id, u.email, m.role, m.created_at from memberships m "
                "join users u on u.id = m.user_id where m.tenant_id = :t and u.kind = 'human' "
                "order by u.email"
            ),
            {"t": principal.tenant_id},
        )
        return [
            {
                "user_id": str(r.user_id),
                "email": str(r.email),
                "role": r.role,
                "joined_at": r.created_at.isoformat(),
            }
            for r in rows
        ]


@router.post("", status_code=201)
async def add_member(
    body: AddMember, request: Request, principal: Principal = Depends(require_role(Role.ADMIN))
) -> dict[str, str]:
    try:
        async with principal_session(request, principal) as s:
            uid = await s.scalar(
                text("select auth.add_member(:e, :r)"), {"e": body.email, "r": body.role}
            )
    except DBAPIError as exc:
        raise _mapped(exc) from exc
    return {"user_id": str(uid), "role": body.role}


@router.patch("/{user_id}")
async def set_role(
    user_id: UUID,
    body: SetRole,
    request: Request,
    principal: Principal = Depends(require_role(Role.ADMIN)),
) -> dict[str, str]:
    try:
        async with principal_session(request, principal) as s:
            await s.execute(
                text("select auth.set_member_role(:u, :r)"), {"u": user_id, "r": body.role}
            )
    except DBAPIError as exc:
        raise _mapped(exc) from exc
    return {"user_id": str(user_id), "role": body.role}


@router.delete("/{user_id}", status_code=204)
async def remove_member(
    user_id: UUID, request: Request, principal: Principal = Depends(require_role(Role.ADMIN))
) -> Response:
    try:
        async with principal_session(request, principal) as s:
            await s.execute(text("select auth.remove_member(:u)"), {"u": user_id})
    except DBAPIError as exc:
        raise _mapped(exc) from exc
    return Response(status_code=204)
