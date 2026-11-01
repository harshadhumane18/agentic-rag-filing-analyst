"""Sessions (roadmap M10 10.8): cross-site requests refused, idle timeout, sign out everywhere,
and a __Host- cookie when cookies are Secure."""

import httpx
from sqlalchemy import text

from tests.conftest import DbUrls
from tests.helpers import client_for
from tests.integration.conftest import LOGIN, SeedUser, build_app

MEMORIES = "/api/v1/memories"


async def login(c: httpx.AsyncClient, u: SeedUser) -> None:
    assert (await c.post(LOGIN, json={"email": u.email, "password": u.password})).status_code == 200


async def test_cross_site_post_with_cookie_is_refused(
    api: httpx.AsyncClient, single: SeedUser
) -> None:
    await login(api, single)
    evil = {"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"}
    r = await api.post("/api/v1/auth/logout", headers=evil)
    assert r.status_code == 403 and r.json()["error"]["code"] == "cross_site_request"
    r = await api.post("/api/v1/auth/logout", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403  # an old browser without Fetch Metadata: Origin decides
    assert (await api.get("/api/v1/auth/me")).status_code == 200  # still signed in


async def test_same_origin_and_non_browser_posts_work(
    api: httpx.AsyncClient, single: SeedUser
) -> None:
    same = {"Origin": "http://localhost:3000", "Sec-Fetch-Site": "same-origin"}
    for headers in (same, {}):  # the app's own page, then a client with no Origin (curl, MCP)
        await login(api, single)
        assert (await api.post("/api/v1/auth/logout", headers=headers)).status_code == 204
        assert (await api.get("/api/v1/auth/me")).status_code == 401  # it really went through


async def test_idle_session_expires(api: httpx.AsyncClient, single: SeedUser, owner_engine) -> None:  # type: ignore[no-untyped-def]
    await login(api, single)
    async with owner_engine.begin() as c:
        await c.execute(text("update sessions set last_seen_at = now() - interval '5 hours'"))
    assert (await api.get("/api/v1/auth/me")).status_code == 401


async def test_activity_keeps_a_session_alive(
    api: httpx.AsyncClient, single: SeedUser, owner_engine
) -> None:  # type: ignore[no-untyped-def]
    await login(api, single)
    async with owner_engine.begin() as c:
        await c.execute(text("update sessions set last_seen_at = now() - interval '3 hours'"))
    assert (await api.get("/api/v1/auth/me")).status_code == 200
    async with owner_engine.connect() as c:
        recent = (
            await c.execute(
                text("select bool_and(last_seen_at > now() - interval '1 minute') from sessions")
            )
        ).scalar_one()
    assert recent


async def test_sign_out_everywhere(migrated_db: DbUrls, single: SeedUser) -> None:
    async with client_for(build_app(migrated_db)) as a, client_for(build_app(migrated_db)) as b:
        await login(a, single)
        await login(b, single)
        assert (await a.post("/api/v1/auth/logout-all")).status_code == 204
        assert (await a.get("/api/v1/auth/me")).status_code == 401
        assert (await b.get("/api/v1/auth/me")).status_code == 401


async def test_secure_cookies_use_the_host_prefix(migrated_db: DbUrls, single: SeedUser) -> None:
    app = build_app(migrated_db)
    app.state.settings = app.state.settings.model_copy(update={"cookie_secure": True})
    async with client_for(app) as c:
        r = await c.post(LOGIN, json={"email": single.email, "password": single.password})
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("__Host-fa_session=") and "Secure" in cookie and "Path=/" in cookie
    assert "Domain" not in cookie


async def test_purge_uses_the_configured_idle_window(
    api: httpx.AsyncClient, single: SeedUser, owner_engine, worker_sessionmaker
) -> None:  # type: ignore[no-untyped-def]
    """Review M10: the worker purged with the default 4 h, signing people out early when the
    idle window was configured longer."""
    from filing_analyst.jobs.queue import JobQueue

    await login(api, single)
    async with owner_engine.begin() as c:
        await c.execute(text("update sessions set last_seen_at = now() - interval '5 hours'"))
    assert await JobQueue(worker_sessionmaker).purge_sessions(idle_s=8 * 3600) == 0
    assert await JobQueue(worker_sessionmaker).purge_sessions(idle_s=4 * 3600) == 1
