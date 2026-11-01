from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from filing_analyst.db.tenant import tenant_session
from tests.conftest import DbUrls
from tests.factories import TenantWorld, add_member, make_user

SM = async_sessionmaker[AsyncSession]
TENANT_TABLES = [
    "conversations",
    "messages",
    "agent_runs",
    "agent_events",
    "agent_llm_responses",
    "approvals",
]


async def test_tables_exist_with_rls_forced(owner_engine: AsyncEngine) -> None:
    async with owner_engine.connect() as c:
        rows = dict(
            (
                await c.execute(
                    text(
                        "select relname, relrowsecurity and relforcerowsecurity from pg_class "
                        "where relname = any(:t)"
                    ),
                    {"t": TENANT_TABLES},
                )
            ).all()
        )
    assert rows == dict.fromkeys(TENANT_TABLES, True)


async def _conversation(sm: SM, tenant: UUID, user: UUID) -> UUID:
    async with tenant_session(sm, tenant_id=tenant, user_id=user) as s:
        cid = (
            await s.execute(
                text(
                    "insert into conversations (tenant_id, user_id, title) "
                    "values (:t, :u, 'q') returning id"
                ),
                {"t": tenant, "u": user},
            )
        ).scalar_one()
        await s.execute(
            text(
                "insert into messages (conversation_id, tenant_id, user_id, role, content) "
                "values (:c, :t, :u, 'user', 'hello')"
            ),
            {"c": cid, "t": tenant, "u": user},
        )
    return UUID(str(cid))


async def test_conversations_isolated_per_user_within_team(
    owner_engine: AsyncEngine, app_sessionmaker: SM, two_tenants: tuple[TenantWorld, TenantWorld]
) -> None:
    a, b = two_tenants
    teammate = await make_user(owner_engine, "analyst@alpha.test")
    await add_member(owner_engine, teammate, a.tenant_id, "analyst")
    await _conversation(app_sessionmaker, a.tenant_id, a.admin_id)

    async def visible(tenant: UUID, user: UUID) -> tuple[int, int]:
        async with tenant_session(app_sessionmaker, tenant_id=tenant, user_id=user) as s:
            conv = (await s.execute(text("select count(*) from conversations"))).scalar_one()
            msgs = (await s.execute(text("select count(*) from messages"))).scalar_one()
        return conv, msgs

    assert await visible(a.tenant_id, a.admin_id) == (1, 1)
    assert await visible(a.tenant_id, teammate) == (0, 0)
    assert await visible(b.tenant_id, b.admin_id) == (0, 0)


async def test_approvals_visible_to_team_not_other_team(
    owner_engine: AsyncEngine, app_sessionmaker: SM, two_tenants: tuple[TenantWorld, TenantWorld]
) -> None:
    a, b = two_tenants
    analyst = await make_user(owner_engine, "analyst2@alpha.test")
    await add_member(owner_engine, analyst, a.tenant_id, "analyst")
    async with tenant_session(app_sessionmaker, tenant_id=a.tenant_id, user_id=analyst) as s:
        run = (
            await s.execute(
                text(
                    "insert into agent_runs (tenant_id, user_id, question, status) "
                    "values (:t, :u, 'q', 'running') returning id"
                ),
                {"t": a.tenant_id, "u": analyst},
            )
        ).scalar_one()
        await s.execute(
            text(
                "insert into approvals (tenant_id, run_id, requested_by, tool, args, status) "
                "values (:t, :r, :u, 'ingest_company', '{\"ticker\": \"F\"}', 'pending')"
            ),
            {"t": a.tenant_id, "r": run, "u": analyst},
        )

    async def count(tenant: UUID, user: UUID) -> int:
        async with tenant_session(app_sessionmaker, tenant_id=tenant, user_id=user) as s:
            return int((await s.execute(text("select count(*) from approvals"))).scalar_one())

    assert await count(a.tenant_id, a.admin_id) == 1  # the team admin sees the analyst's request
    assert await count(b.tenant_id, b.admin_id) == 0


async def test_checkpoints_rls_follows_run_ownership(
    migrated_db: DbUrls,
    owner_engine: AsyncEngine,
    app_sessionmaker: SM,
    two_tenants: tuple[TenantWorld, TenantWorld],
) -> None:
    # The migration owns LangGraph's schema: fa_app has no DDL and never runs setup(). A
    # checkpoint is visible only on a connection acting as the user who owns the run.
    from langgraph.checkpoint.base import empty_checkpoint
    from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
    from psycopg import AsyncConnection
    from psycopg.rows import dict_row

    a, b = two_tenants
    teammate = await make_user(owner_engine, "analyst3@alpha.test")
    await add_member(owner_engine, teammate, a.tenant_id, "analyst")
    async with tenant_session(app_sessionmaker, tenant_id=a.tenant_id, user_id=a.admin_id) as s:
        run = (
            await s.execute(
                text(
                    "insert into agent_runs (tenant_id, user_id, question, status) "
                    "values (:t, :u, 'q', 'running') returning id"
                ),
                {"t": a.tenant_id, "u": a.admin_id},
            )
        ).scalar_one()
    url = migrated_db.app.replace("postgresql+psycopg://", "postgresql://")
    cfg = {"configurable": {"thread_id": str(run), "checkpoint_ns": ""}}

    async def saver_as(tenant: UUID, user: UUID) -> tuple[AsyncConnection, AsyncPostgresSaver]:  # type: ignore[type-arg]
        conn = await AsyncConnection.connect(url, autocommit=True, row_factory=dict_row)
        await conn.execute(
            "select set_config('app.tenant_id', %s, false), set_config('app.user_id', %s, false)",
            (str(tenant), str(user)),
        )
        return conn, AsyncPostgresSaver(conn)  # type: ignore[arg-type]

    conn, saver = await saver_as(a.tenant_id, a.admin_id)
    cp = empty_checkpoint()
    await saver.aput(cfg, cp, {"source": "input", "step": -1}, {})  # type: ignore[arg-type,typeddict-item]
    got = await saver.aget_tuple(cfg)  # type: ignore[arg-type]
    assert got is not None and got.checkpoint["id"] == cp["id"]
    with pytest.raises(Exception, match="permission denied"):
        await conn.execute("create table not_allowed (x int)")
    await conn.close()
    for tenant, user in ((a.tenant_id, teammate), (b.tenant_id, b.admin_id)):
        other, other_saver = await saver_as(tenant, user)
        assert await other_saver.aget_tuple(cfg) is None  # type: ignore[arg-type]
        with pytest.raises(Exception, match="row-level security"):
            await other_saver.aput(cfg, empty_checkpoint(), {"source": "input", "step": -1}, {})  # type: ignore[arg-type,typeddict-item]
        await other.close()
