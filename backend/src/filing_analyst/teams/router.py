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

from filing_analyst import audit
from filing_analyst.api.errors import ApiError
from filing_analyst.audit import client_ip
from filing_analyst.auth.principal import (
    Principal,
    Role,
    get_principal,
    principal_session,
    require_role,
)
from filing_analyst.auth.tokens import new_token, token_hash

router = APIRouter(prefix="/api/v1/team/members", tags=["team"])
_ERRORS = {
    "42501": (403, "forbidden", "Only a team admin can change members."),
    "P0001": (409, "last_admin", "A team needs at least one admin."),
    "P0002": (404, "not_found", "No such user or member."),
    "P0003": (409, "already_member", "That person is already on this team."),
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
async def invite_member(
    body: AddMember, request: Request, principal: Principal = Depends(require_role(Role.ADMIN))
) -> dict[str, str]:
    """An invitation, not a silent add: the person joins only by opening the one-time link and
    confirming with their own password. The link is shown once (only its hash is stored)."""
    token = new_token()
    try:
        async with principal_session(request, principal) as s:
            inv = await s.scalar(
                text("select auth.invite_member(:e, :r, :h)"),
                {"e": body.email, "r": body.role, "h": token_hash(token)},
            )
            await audit.record(
                s, "member.invite", tenant_id=principal.tenant_id, actor=principal.user_id,
                target=str(inv), ip=client_ip(request), detail={"role": body.role},
            )  # fmt: skip
    except DBAPIError as exc:
        raise _mapped(exc) from exc
    return {
        "status": "invited",
        "email": body.email,
        "role": body.role,
        "invite_url": f"/invite/{token}",
    }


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
            await audit.record(
                s, "member.role", tenant_id=principal.tenant_id, actor=principal.user_id,
                target=str(user_id), ip=client_ip(request), detail={"role": body.role},
            )  # fmt: skip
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
            await audit.record(
                s, "member.remove", tenant_id=principal.tenant_id, actor=principal.user_id,
                target=str(user_id), ip=client_ip(request),
            )  # fmt: skip
    except DBAPIError as exc:
        raise _mapped(exc) from exc
    return Response(status_code=204)


team_router = APIRouter(prefix="/api/v1/team", tags=["team"])


@team_router.get("/invitations")
async def list_invitations(
    request: Request, principal: Principal = Depends(require_role(Role.ADMIN))
) -> list[dict[str, Any]]:
    async with principal_session(request, principal) as s:
        rows = await s.execute(
            text(
                "select id, email, role, created_at, expires_at from invitations "
                "where accepted_at is null and revoked_at is null and expires_at > now() "
                "order by created_at desc"
            )
        )
        return [
            {
                "id": str(r.id),
                "email": str(r.email),
                "role": r.role,
                "created_at": r.created_at.isoformat(),
                "expires_at": r.expires_at.isoformat(),
            }
            for r in rows
        ]


@team_router.delete("/invitations/{invitation_id}", status_code=204)
async def revoke_invitation(
    invitation_id: UUID, request: Request, principal: Principal = Depends(require_role(Role.ADMIN))
) -> Response:
    async with principal_session(request, principal) as s:
        hit = (
            await s.execute(
                text(
                    "update invitations set revoked_at = now() where id = :i "
                    "and accepted_at is null and revoked_at is null returning id"
                ),
                {"i": invitation_id},
            )
        ).first()
        if hit is not None:
            await audit.record(
                s, "member.uninvite", tenant_id=principal.tenant_id, actor=principal.user_id,
                target=str(invitation_id), ip=client_ip(request),
            )  # fmt: skip
    if hit is None:
        raise ApiError(404, "not_found", "No pending invitation with that id.")
    return Response(status_code=204)


@team_router.get("/audit")
async def audit_log(
    request: Request, principal: Principal = Depends(require_role(Role.ADMIN))
) -> list[dict[str, Any]]:
    """The team's last 200 audit events (RLS: admins of this team only)."""
    async with principal_session(request, principal) as s:
        rows = await s.execute(
            text(
                "select e.action, e.target, e.ip, e.detail, e.at, u.email as actor "
                "from audit_events e left join users u on u.id = e.actor_user_id "
                "order by e.at desc, e.id desc limit 200"
            )
        )
        return [
            {
                "action": r.action,
                "actor": str(r.actor) if r.actor else None,
                "target": r.target,
                "ip": r.ip,
                "detail": r.detail,
                "at": r.at.isoformat(),
            }
            for r in rows
        ]
