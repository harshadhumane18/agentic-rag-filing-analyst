import httpx
import pytest

from tests.conftest import DbUrls
from tests.helpers import client_for
from tests.integration.conftest import LOGIN, SeedUser, build_app

KEYS = "/api/v1/api-keys"


async def login(c: httpx.AsyncClient, u: SeedUser, team: str | None = None) -> None:
    body = {"email": u.email, "password": u.password} | ({"team": team} if team else {})
    assert (await c.post(LOGIN, json=body)).status_code == 200


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


async def test_admin_creates_key_and_uses_it(
    api: httpx.AsyncClient, single: SeedUser, migrated_db: DbUrls
) -> None:
    await login(api, single)
    r = await api.post(KEYS, json={"name": "mcp"})
    assert r.status_code == 201
    k = r.json()
    assert k["key"].startswith(f"fa_{k['prefix']}_") and len(k["prefix"]) == 8
    async with client_for(build_app(migrated_db)) as anon:
        me = await anon.get("/api/v1/auth/me", headers=bearer(k["key"]))
    assert me.status_code == 200
    assert me.json()["role"] == "analyst" and me.json()["via"] == "api_key"
    assert me.json()["team"]["slug"] == "northwind"


async def test_list_never_returns_secret(api: httpx.AsyncClient, single: SeedUser) -> None:
    await login(api, single)
    full = (await api.post(KEYS, json={"name": "k1"})).json()["key"]
    r = await api.get(KEYS)
    assert r.status_code == 200 and len(r.json()) == 1
    assert full not in r.text and "hash" not in r.text
    assert set(r.json()[0]) == {
        "id",
        "name",
        "prefix",
        "created_at",
        "last_used_at",
        "revoked",
        "scopes",
        "expires_at",
    }


async def test_revoked_key_rejected(
    api: httpx.AsyncClient, single: SeedUser, migrated_db: DbUrls
) -> None:
    await login(api, single)
    k = (await api.post(KEYS, json={"name": "k"})).json()
    assert (await api.delete(f"{KEYS}/{k['id']}")).status_code == 204
    async with client_for(build_app(migrated_db)) as anon:
        assert (await anon.get("/api/v1/auth/me", headers=bearer(k["key"]))).status_code == 401
    assert (await api.get(KEYS)).json()[0]["revoked"] is True


async def test_analyst_cannot_manage_keys(api: httpx.AsyncClient, multi: SeedUser) -> None:
    await login(api, multi, team="contoso")
    r = await api.post(KEYS, json={"name": "x"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"


async def test_api_key_cannot_manage_keys(
    api: httpx.AsyncClient, single: SeedUser, migrated_db: DbUrls
) -> None:
    await login(api, single)
    key = (await api.post(KEYS, json={"name": "k"})).json()["key"]
    async with client_for(build_app(migrated_db)) as anon:
        assert (await anon.post(KEYS, json={"name": "y"}, headers=bearer(key))).status_code == 403


async def test_key_is_scoped_to_its_team(
    api: httpx.AsyncClient, single: SeedUser, migrated_db: DbUrls
) -> None:
    await login(api, single)
    key = (await api.post(KEYS, json={"name": "k"})).json()["key"]
    async with client_for(build_app(migrated_db)) as anon:
        r = await anon.get("/api/v1/auth/me", headers=bearer(key))
        other = await anon.get("/probe/tenants", headers=bearer(key))
    assert r.json()["team"]["slug"] == "northwind"
    assert other.status_code == 403  # keys reach only MCP, /ask and /auth/me (M10)


async def test_cannot_revoke_other_teams_key(
    migrated_db: DbUrls, single: SeedUser, contoso_admin: SeedUser
) -> None:
    async with client_for(build_app(migrated_db)) as a, client_for(build_app(migrated_db)) as b:
        await login(a, single)
        await login(b, contoso_admin)
        kid = (await a.post(KEYS, json={"name": "k"})).json()["id"]
        r = await b.delete(f"{KEYS}/{kid}")
        assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
        assert (await a.get(KEYS)).json()[0]["revoked"] is False


@pytest.mark.parametrize("header", ["Bearer garbage", "Bearer ", "Basic abc", "Bearer fa_x_y"])
async def test_malformed_bearer_is_401(api: httpx.AsyncClient, header: str) -> None:
    r = await api.get("/api/v1/auth/me", headers={"Authorization": header})
    assert r.status_code == 401 and r.json()["error"]["code"] == "not_authenticated"


async def test_key_stops_working_when_creator_leaves_team(
    api: httpx.AsyncClient, single: SeedUser, migrated_db: DbUrls, owner_engine
) -> None:  # type: ignore[no-untyped-def]  # review I4
    from sqlalchemy import text

    await login(api, single)
    key = (await api.post(KEYS, json={"name": "k"})).json()["key"]
    async with owner_engine.begin() as c:
        await c.execute(text("delete from memberships where user_id = :u"), {"u": single.user_id})
    async with client_for(build_app(migrated_db)) as anon:
        assert (await anon.get("/api/v1/auth/me", headers=bearer(key))).status_code == 401
