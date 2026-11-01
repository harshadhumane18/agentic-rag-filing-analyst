"""API keys act as their own service user, not as the admin who created them (roadmap M10 10.1).

Before M10 a team key resolved to its creator's user id, so anything owner-only (conversations,
runs, memories) was reachable with a key. Now a key is a separate, non-loginable user with an
analyst membership, limited to /mcp and /ask, with scopes and an optional expiry.
"""

from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import text

from tests.integration.agent.mcp_helpers import call_tools
from tests.integration.agent.test_api import ask, clients  # noqa: F401 - fixture

KEYS = "/api/v1/api-keys"


def no_lifespan(app: Any) -> httpx.AsyncClient:
    """A client on the fixture's app without re-running its lifespan (which would stop MCP)."""
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


async def make_key(admin: Any, **body: Any) -> dict[str, Any]:
    r = await admin.post(KEYS, json={"name": "k", **body})
    assert r.status_code == 201, r.text
    return dict(r.json())


async def test_key_is_not_its_creator(clients: dict[str, Any]) -> None:  # noqa: F811
    ada = clients["ada"]
    me = (await ada.get("/api/v1/auth/me")).json()
    key = (await make_key(ada))["key"]
    async with no_lifespan(ada._transport.app) as anon:  # no session cookie: the key alone
        as_key = (await anon.get("/api/v1/auth/me", headers=bearer(key))).json()
    assert as_key["via"] == "api_key" and as_key["role"] == "analyst"
    assert as_key["user_id"] != me["user_id"] and as_key["team"]["slug"] == me["team"]["slug"]


async def test_key_cannot_reach_session_routes(clients: dict[str, Any]) -> None:  # noqa: F811
    app = clients["ada"]._transport.app
    key = (await make_key(clients["ada"]))["key"]
    await ask(clients["ada"], "What was Apple's revenue in fiscal 2024?")
    async with no_lifespan(app) as anon:
        for path in ("/api/v1/conversations", "/api/v1/memories", "/api/v1/notes", KEYS):
            r = await anon.get(path, headers=bearer(key))
            assert r.status_code == 403, path
            assert r.json()["error"]["code"] == "api_key_not_allowed"


async def test_key_runs_and_memories_are_its_own(clients: dict[str, Any]) -> None:  # noqa: F811
    ada, app = clients["ada"], clients["ada"]._transport.app
    key = (await make_key(ada))["key"]
    assert (
        await ada.post("/api/v1/memories", json={"content": "I like margins"})
    ).status_code == 201
    async with no_lifespan(app) as anon:
        r, events = await ask_with(anon, key, "What was Apple's revenue in fiscal 2024?")
    assert r.status_code == 200
    run_id = events[0]["run_id"]
    assert (await ada.get(f"/api/v1/runs/{run_id}")).status_code == 404  # not the creator's run
    async with no_lifespan(app) as anon:
        key_user = UUID((await anon.get("/api/v1/auth/me", headers=bearer(key))).json()["user_id"])
    async with clients["owner"].connect() as c:
        owner_of_run = (
            await c.execute(text("select user_id from agent_runs where id = :r"), {"r": run_id})
        ).scalar_one()
    assert owner_of_run == key_user


async def ask_with(c: Any, key: str, question: str) -> tuple[Any, list[dict[str, Any]]]:
    from tests.integration.agent.test_api import sse

    r = await c.post("/api/v1/ask", json={"question": question}, headers=bearer(key))
    return r, sse(r.text)


async def test_read_scope_cannot_ask(clients: dict[str, Any]) -> None:  # noqa: F811
    app = clients["ada"]._transport.app
    key = (await make_key(clients["ada"], scopes=["read"]))["key"]
    async with no_lifespan(app) as anon:
        r, _ = await ask_with(anon, key, "What was Apple's revenue in fiscal 2024?")
    assert r.status_code == 403 and r.json()["error"]["code"] == "missing_scope"
    async with app.state.mcp.session_manager.run():  # the app lifespan isn't running in tests
        _, outputs = await call_tools(
            app, key, [("ask_analyst", {"question": "Apple revenue 2024?"})]
        )
    assert outputs[0].startswith("error: missing scope ask")


async def test_expired_key_rejected(clients: dict[str, Any]) -> None:  # noqa: F811
    ada, app = clients["ada"], clients["ada"]._transport.app
    k = await make_key(ada, expires_in_days=1)
    assert k["expires_at"]
    async with clients["owner"].begin() as c:
        await c.execute(
            text("update api_keys set expires_at = now() - interval '1 minute' where id = :i"),
            {"i": k["id"]},
        )
    async with no_lifespan(app) as anon:
        assert (await anon.get("/api/v1/auth/me", headers=bearer(k["key"]))).status_code == 401


async def test_mcp_tools_are_rate_limited_per_key(clients: dict[str, Any]) -> None:  # noqa: F811
    app = clients["ada"]._transport.app
    app.state.settings = app.state.settings.model_copy(update={"rate_mcp_per_key_per_min": 2})
    key = (await make_key(clients["ada"]))["key"]
    fact = ("get_financial_fact", {"ticker": "AAPL", "metric": "revenue", "fiscal_year": 2024})
    async with app.state.mcp.session_manager.run():
        _, outputs = await call_tools(app, key, [fact, fact, fact])
    assert not outputs[0].startswith("error") and outputs[2].startswith("error: rate limited")


async def test_service_users_are_hidden_and_cannot_log_in(clients: dict[str, Any]) -> None:  # noqa: F811
    ada = clients["ada"]
    await make_key(ada, name="ingest-bot")
    members = (await ada.get("/api/v1/team/members")).json()
    assert not any("keys.invalid" in m["email"] for m in members)
    async with clients["owner"].connect() as c:
        email = (
            await c.execute(text("select email from users where kind = 'service' limit 1"))
        ).scalar_one()
    r = await ada.post("/api/v1/auth/login", json={"email": email, "password": "!"})
    assert r.status_code == 401


def test_route_limit_matches_whole_path_segments() -> None:
    """Prefix matching would let a future '/mcpx' or '/api/v1/asking' route accept keys."""
    from filing_analyst.auth.principal import _key_route

    assert _key_route("/mcp") and _key_route("/mcp/") and _key_route("/api/v1/ask")
    for path in ("/api/v1/asking", "/mcpx", "/api/v1/auth/meta", "/api/v1/ask-admin"):
        assert not _key_route(path), path
