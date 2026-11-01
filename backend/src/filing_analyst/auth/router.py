"""Password login, logout, and identity endpoints (server-side sessions)."""

import asyncio
import hashlib
from datetime import timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from filing_analyst import audit
from filing_analyst.api.errors import ApiError
from filing_analyst.audit import client_ip
from filing_analyst.auth.passwords import DUMMY_HASH, verify_password_async
from filing_analyst.auth.principal import (
    Principal,
    get_principal,
    principal_session,
    resolve_session_token,
    session_cookie_name,
)
from filing_analyst.auth.tokens import new_token, token_hash
from filing_analyst.config import Settings
from filing_analyst.db.tenant import tenant_session

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def invalid_credentials() -> ApiError:
    return ApiError(401, "invalid_credentials", "Email or password is incorrect.")


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)
    team: str | None = Field(default=None, max_length=100)


def _login_slots(request: Request) -> asyncio.Semaphore:
    state = request.app.state
    if getattr(state, "login_slots", None) is None:
        state.login_slots = asyncio.Semaphore(state.settings.login_hash_concurrency)
    slots: asyncio.Semaphore = state.login_slots
    return slots


def email_hash(email: str) -> bytes:
    """Failed sign-ins are counted per email without storing the email."""
    return hashlib.sha256(email.strip().lower().encode()).digest()


async def _verified_user(request: Request, email: str, password: str) -> UUID:
    """The user id behind an email + password, through the sign-in limits; every outcome is
    audited (failures by email hash, never the email)."""
    settings: Settings = request.app.state.settings
    sm = request.app.state.sessionmaker
    ip = client_ip(request)
    eh = email_hash(email)
    async with tenant_session(sm, tenant_id=None, user_id=None) as s:
        # atomic per email and IP: decides the wait and, if allowed, counts this attempt now
        wait = await s.scalar(
            text("select auth.login_attempt(:ip, :eh, :pm, :em, :im)"),
            {
                "ip": ip,
                "eh": eh,
                "pm": settings.login_email_max_failures,
                "em": settings.login_email_global_max_failures,
                "im": settings.login_ip_max_failures,
            },
        )
        row = (
            await s.execute(
                text("select user_id, password_hash from auth.login_lookup(:e)"), {"e": email}
            )
        ).first()
    if wait:
        async with tenant_session(sm, tenant_id=None, user_id=None) as s:
            await audit.record(
                s, "login.locked", tenant_id=None, actor=None, ip=ip,
                detail={"email_hash": eh.hex()[:16]},
            )  # fmt: skip
        raise ApiError(
            429,
            "too_many_attempts",
            f"Too many failed sign-ins. Try again in {wait} seconds.",
            headers={"Retry-After": str(wait)},
        )
    stored = row.password_hash if row else DUMMY_HASH
    ok = await verify_password_async(stored, password, _login_slots(request))
    async with tenant_session(sm, tenant_id=None, user_id=None) as s:
        if not ok or row is None:  # the attempt is already counted
            await audit.record(
                s, "login.failure", tenant_id=None, actor=None, ip=ip,
                detail={"email_hash": eh.hex()[:16]},
            )  # fmt: skip
        else:
            await s.execute(
                text("select auth.clear_login_failures(:eh, :ip)"), {"eh": eh, "ip": ip}
            )
    if not ok or row is None:
        raise invalid_credentials()
    return UUID(str(row.user_id))


async def _start_session(
    request: Request, response: Response, user_id: UUID, tenant_id: UUID
) -> None:
    settings: Settings = request.app.state.settings
    token = new_token()
    ttl = timedelta(hours=settings.session_ttl_hours)
    async with tenant_session(
        request.app.state.sessionmaker, tenant_id=tenant_id, user_id=user_id
    ) as s:
        await s.execute(
            text(
                "insert into sessions (token_hash, user_id, tenant_id, expires_at) "
                "values (:h, :u, :t, now() + :ttl)"
            ),
            {"h": token_hash(token), "u": user_id, "t": tenant_id, "ttl": ttl},
        )
        await audit.record(
            s, "login.success", tenant_id=tenant_id, actor=user_id, ip=client_ip(request)
        )
    response.set_cookie(
        session_cookie_name(settings.cookie_secure),
        token,
        max_age=int(ttl.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


@router.post("/login")
async def login(body: LoginIn, request: Request, response: Response) -> dict[str, Any]:
    user_id = await _verified_user(request, body.email, body.password)
    async with tenant_session(request.app.state.sessionmaker, tenant_id=None, user_id=user_id) as s:
        teams = (await s.execute(text("select tenant_id, slug, role from auth.user_teams()"))).all()
    if body.team is None:
        if len(teams) != 1:
            raise ApiError(
                400,
                "team_required",
                "Choose a team to sign in to.",
                teams=[str(t.slug) for t in teams],
            )
        team = teams[0]
    else:
        match = [t for t in teams if str(t.slug).lower() == body.team.lower()]
        if not match:
            raise ApiError(403, "forbidden", "You are not a member of that team.")
        team = match[0]
    tenant_id = UUID(str(team.tenant_id))
    await _start_session(request, response, user_id, tenant_id)
    return {
        "user_id": str(user_id),
        "team": {"id": str(tenant_id), "slug": str(team.slug)},
        "role": team.role,
    }


class AcceptInviteIn(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=1, max_length=1024)


async def _invitation(request: Request, token: str) -> Any:
    async with tenant_session(request.app.state.sessionmaker, tenant_id=None, user_id=None) as s:
        inv = (
            await s.execute(
                text("select * from auth.invitation_by_token(:h)"), {"h": token_hash(token)}
            )
        ).first()
    if inv is None:
        raise ApiError(404, "invitation_not_found", "This invitation is used, revoked or expired.")
    return inv


@router.get("/invitations/{token}")
async def invitation(token: str, request: Request) -> dict[str, Any]:
    """What an invite link is for, so its page can say which team and account (no sign-in)."""
    inv = await _invitation(request, token)
    return {"team": str(inv.slug), "email": str(inv.email), "role": inv.role}


@router.post("/accept-invite")
async def accept_invite(
    body: AcceptInviteIn, request: Request, response: Response
) -> dict[str, Any]:
    """The invited person proves who they are with their own password; only then do they join
    (an admin can no longer add someone to a team without their say)."""
    inv = await _invitation(request, body.token)
    user_id = await _verified_user(request, str(inv.email), body.password)
    try:
        async with tenant_session(
            request.app.state.sessionmaker, tenant_id=None, user_id=None
        ) as s:
            tenant_id = await s.scalar(
                text("select auth.accept_invitation(:h, :u)"),
                {"h": token_hash(body.token), "u": user_id},
            )
    except DBAPIError as exc:  # revoked, expired or used between the lookup and now
        raise ApiError(
            404, "invitation_not_found", "This invitation is used, revoked or expired."
        ) from exc
    async with tenant_session(
        request.app.state.sessionmaker, tenant_id=UUID(str(tenant_id)), user_id=user_id
    ) as s:
        await audit.record(
            s, "member.join", tenant_id=tenant_id, actor=user_id, target=str(user_id),
            ip=client_ip(request), detail={"role": inv.role},
        )  # fmt: skip
    await _start_session(request, response, user_id, UUID(str(tenant_id)))
    return {
        "user_id": str(user_id),
        "team": {"id": str(tenant_id), "slug": str(inv.slug)},
        "role": inv.role,
    }


@router.post("/logout", status_code=204)
async def logout(request: Request) -> Response:
    cookie = session_cookie_name(request.app.state.settings.cookie_secure)
    token = request.cookies.get(cookie)
    if token and (principal := await resolve_session_token(request, token)) is not None:
        async with principal_session(request, principal) as s:
            await s.execute(
                text("delete from sessions where token_hash = :h"), {"h": token_hash(token)}
            )
    response = Response(status_code=204)
    response.delete_cookie(cookie, path="/")
    return response


@router.post("/logout-all", status_code=204)
async def logout_everywhere(
    request: Request, principal: Principal = Depends(get_principal)
) -> Response:
    """End every session of this user, on every device (a lost laptop, a shared machine)."""
    if principal.via != "session":
        raise ApiError(403, "forbidden", "Sign out everywhere needs a signed-in session.")
    async with principal_session(request, principal) as s:
        await s.execute(text("select auth.logout_everywhere()"))
        await audit.record(
            s, "session.logout_all", tenant_id=principal.tenant_id, actor=principal.user_id,
            ip=client_ip(request),
        )  # fmt: skip
    response = Response(status_code=204)
    response.delete_cookie(session_cookie_name(request.app.state.settings.cookie_secure), path="/")
    return response


@router.get("/me")
async def me(request: Request, principal: Principal = Depends(get_principal)) -> dict[str, Any]:
    async with principal_session(request, principal) as s:
        email = (
            await s.execute(text("select email from users where id = :u"), {"u": principal.user_id})
        ).scalar_one()
        slug = (
            await s.execute(
                text("select slug from tenants where id = :t"), {"t": principal.tenant_id}
            )
        ).scalar_one()
    return {
        "user_id": str(principal.user_id),
        "email": str(email),
        "team": {"id": str(principal.tenant_id), "slug": str(slug)},
        "role": principal.role.value,
        "via": principal.via,
    }
