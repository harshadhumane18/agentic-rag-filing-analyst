"""Database hygiene (M11 11.6): no transaction spans an LLM call, the app roles carry
timeouts, and readiness doesn't share the app's connection pool."""

import asyncio
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from filing_analyst.db.tenant import tenant_session
from filing_analyst.memory.context import ConversationContext
from tests.integration.agent.test_api import clients, reply  # noqa: F401  # fixture
from tests.integration.agent.test_followups import _setup
from tests.integration.conftest import build_app


async def test_no_transaction_is_open_while_the_summary_is_written(
    clients: dict[str, Any], app_sessionmaker: Any
) -> None:
    owner: AsyncEngine = clients["owner"]
    p, conv = await _setup(owner, app_sessionmaker, 6)
    seen: list[int] = []

    class Watching:
        async def chat(self, req: Any, **kw: Any) -> Any:
            async with owner.connect() as c:
                seen.append(
                    await c.scalar(
                        text(
                            "select count(*) from pg_stat_activity where usename = 'fa_app' "
                            "and datname = current_database() "
                            "and state like 'idle in transaction%'"
                        )
                    )
                )
            return reply("summary")

    h = await ConversationContext(Watching(), 250).history(app_sessionmaker, p, conv)
    assert h[0]["content"] == "summary" and seen == [0]


async def test_the_roles_have_timeouts(clients: dict[str, Any], app_sessionmaker: Any) -> None:
    async with tenant_session(app_sessionmaker, tenant_id=None, user_id=None) as s:
        got = [
            await s.scalar(text(f"show {n}"))
            for n in ("statement_timeout", "idle_in_transaction_session_timeout", "lock_timeout")
        ]
    assert got == ["15s", "30s", "5s"]
    async with clients["owner"].connect() as c:
        worker = await c.scalar(
            text(
                "select setconfig from pg_db_role_setting s join pg_roles r on r.oid = s.setrole "
                "join pg_database d on d.oid = s.setdatabase "
                "where r.rolname = 'fa_worker' and d.datname = current_database()"
            )
        )
    assert "statement_timeout=5min" in worker


async def test_readiness_answers_while_the_app_pool_is_exhausted(migrated_db: Any) -> None:
    app = build_app(migrated_db)
    engine: AsyncEngine = app.state.app_engine
    held = [await engine.connect() for _ in range(15)]  # pool 5 + overflow 10: all taken
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
            r = await asyncio.wait_for(client.get("/health/ready"), 4)
        assert r.status_code == 200
    finally:
        for c in held:
            await c.close()
        await engine.dispose()
        await app.state.probe_engine.dispose()
