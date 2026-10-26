import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.conftest import DbUrls
from tests.factories import make_tenant
from tests.helpers import client_for
from tests.integration.conftest import LOGIN, SeedUser, build_app


async def test_login_success_sets_hardened_cookie(api: httpx.AsyncClient, single: SeedUser) -> None:
    r = await api.post(LOGIN, json={"email": single.email, "password": single.password})
    assert r.status_code == 200
    assert r.json()["team"]["slug"] == "northwind" and r.json()["role"] == "admin"
    c = r.headers["set-cookie"].lower()
    assert "fa_session=" in c and "httponly" in c and "samesite=lax" in c and "max-age=43200" in c


async def test_cookie_secure_flag_when_enabled(migrated_db: DbUrls, single: SeedUser) -> None:
    async with client_for(build_app(migrated_db, cookie_secure=True)) as c:
        r = await c.post(LOGIN, json={"email": single.email, "password": single.password})
    assert "secure" in r.headers["set-cookie"].lower()


async def test_login_wrong_password_and_unknown_email_identical(
    api: httpx.AsyncClient, single: SeedUser
) -> None:
    r1 = await api.post(LOGIN, json={"email": single.email, "password": "nope"})
    r2 = await api.post(LOGIN, json={"email": "ghost@x.test", "password": "nope"})
    assert r1.status_code == r2.status_code == 401 and r1.json() == r2.json()
    assert r1.json()["error"]["code"] == "invalid_credentials"


async def test_login_email_is_case_insensitive(api: httpx.AsyncClient, single: SeedUser) -> None:
    r = await api.post(LOGIN, json={"email": single.email.upper(), "password": single.password})
    assert r.status_code == 200


async def test_login_multi_team_requires_team_and_scopes_session(
    api: httpx.AsyncClient, multi: SeedUser
) -> None:
    r = await api.post(LOGIN, json={"email": multi.email, "password": multi.password})
    assert r.status_code == 400 and r.json()["error"]["code"] == "team_required"
    assert sorted(r.json()["error"]["teams"]) == ["contoso", "northwind"]
    r = await api.post(
        LOGIN, json={"email": multi.email, "password": multi.password, "team": "northwind"}
    )
    assert r.status_code == 200
    assert (await api.get("/api/v1/auth/me")).json()["team"]["slug"] == "northwind"
    assert (await api.get("/probe/tenants")).json() == ["northwind"]


async def test_login_team_not_a_member_forbidden(
    api: httpx.AsyncClient, single: SeedUser, owner_engine: AsyncEngine
) -> None:
    await make_tenant(owner_engine, "contoso")
    r = await api.post(
        LOGIN, json={"email": single.email, "password": single.password, "team": "contoso"}
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"


async def test_me_requires_auth(api: httpx.AsyncClient) -> None:
    r = await api.get("/api/v1/auth/me")
    assert r.status_code == 401 and r.json()["error"]["code"] == "not_authenticated"


async def test_me_returns_identity(api: httpx.AsyncClient, single: SeedUser) -> None:
    await api.post(LOGIN, json={"email": single.email, "password": single.password})
    me = (await api.get("/api/v1/auth/me")).json()
    assert (
        me["email"] == single.email
        and me["role"] == "admin"
        and me["user_id"] == str(single.user_id)
    )


async def test_logout_invalidates_session(api: httpx.AsyncClient, single: SeedUser) -> None:
    await api.post(LOGIN, json={"email": single.email, "password": single.password})
    token = api.cookies["fa_session"]
    assert (await api.post("/api/v1/auth/logout")).status_code == 204
    api.cookies.set("fa_session", token)  # replaying the old token must not work
    assert (await api.get("/api/v1/auth/me")).status_code == 401


async def test_expired_session_rejected(
    api: httpx.AsyncClient, single: SeedUser, owner_engine: AsyncEngine
) -> None:
    await api.post(LOGIN, json={"email": single.email, "password": single.password})
    async with owner_engine.begin() as c:
        await c.execute(text("update sessions set expires_at = now() - interval '1 minute'"))
    assert (await api.get("/api/v1/auth/me")).status_code == 401


async def test_require_role_admin_forbids_analyst(api: httpx.AsyncClient, multi: SeedUser) -> None:
    await api.post(
        LOGIN, json={"email": multi.email, "password": multi.password, "team": "contoso"}
    )
    r = await api.get("/probe/admin")
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"


async def test_require_role_admin_allows_admin(api: httpx.AsyncClient, single: SeedUser) -> None:
    await api.post(LOGIN, json={"email": single.email, "password": single.password})
    assert (await api.get("/probe/admin")).status_code == 200
