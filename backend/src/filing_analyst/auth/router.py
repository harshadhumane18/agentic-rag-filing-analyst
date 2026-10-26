"""Password login, logout, and identity endpoints (server-side sessions)."""

from datetime import timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from filing_analyst.api.errors import ApiError
from filing_analyst.auth.passwords import DUMMY_HASH, verify_password
from filing_analyst.auth.principal import (
    SESSION_COOKIE,
    Principal,
    get_principal,
    principal_session,
    resolve_session_token,
)
from filing_analyst.auth.tokens import new_token, token_hash
from filing_analyst.config import Settings
from filing_analyst.db.tenant import tenant_session

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

INVALID = ApiError(401, "invalid_credentials", "Email or password is incorrect.")


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)
    team: str | None = Field(default=None, max_length=100)


@router.post("/login")
async def login(body: LoginIn, request: Request, response: Response) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    sm = request.app.state.sessionmaker
    async with tenant_session(sm, tenant_id=None, user_id=None) as s:
        row = (
            await s.execute(
                text("select user_id, password_hash from auth.login_lookup(:e)"), {"e": body.email}
            )
        ).first()
    if not verify_password(row.password_hash if row else DUMMY_HASH, body.password) or row is None:
        raise INVALID
    user_id = UUID(str(row.user_id))

    async with tenant_session(sm, tenant_id=None, user_id=user_id) as s:
        teams = (
            await s.execute(
                text("select tenant_id, slug, role from auth.user_teams(:u)"), {"u": user_id}
            )
        ).all()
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

    token = new_token()
    ttl = timedelta(hours=settings.session_ttl_hours)
    tenant_id = UUID(str(team.tenant_id))
    async with tenant_session(sm, tenant_id=tenant_id, user_id=user_id) as s:
        await s.execute(
            text(
                "insert into sessions (token_hash, user_id, tenant_id, expires_at) "
                "values (:h, :u, :t, now() + :ttl)"
            ),
            {"h": token_hash(token), "u": user_id, "t": tenant_id, "ttl": ttl},
        )
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(ttl.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )
    return {
        "user_id": str(user_id),
        "team": {"id": str(tenant_id), "slug": str(team.slug)},
        "role": team.role,
    }


@router.post("/logout", status_code=204)
async def logout(request: Request) -> Response:
    token = request.cookies.get(SESSION_COOKIE)
    if token and (principal := await resolve_session_token(request, token)) is not None:
        async with principal_session(request, principal) as s:
            await s.execute(
                text("delete from sessions where token_hash = :h"), {"h": token_hash(token)}
            )
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE, path="/")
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
