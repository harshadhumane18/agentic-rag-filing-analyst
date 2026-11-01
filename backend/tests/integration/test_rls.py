from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.db.engine import make_engine, make_sessionmaker
from filing_analyst.db.tenant import tenant_session
from tests.conftest import DbUrls
from tests.factories import TenantWorld, add_api_key, add_session, owner_col

TABLES = ["tenants", "users", "memberships", "sessions", "api_keys"]
Worlds = tuple[TenantWorld, TenantWorld]
SM = async_sessionmaker[AsyncSession]


@pytest.mark.parametrize("table", TABLES)
async def test_tenant_a_cannot_see_tenant_b_rows(
    app_sessionmaker: SM, two_tenants_with_rows: Worlds, table: str
) -> None:
    a, b = two_tenants_with_rows
    async with tenant_session(app_sessionmaker, tenant_id=a.tenant_id, user_id=a.admin_id) as s:
        ids = {
            UUID(str(r))
            for r in (await s.execute(text(f"select {owner_col(table)} from {table}"))).scalars()
        }
    assert ids, f"tenant A should see its own {table} rows"
    assert b.tenant_id not in ids and b.admin_id not in ids


@pytest.mark.parametrize("table", TABLES)
async def test_no_context_sees_zero_rows(
    app_sessionmaker: SM, two_tenants_with_rows: Worlds, table: str
) -> None:
    async with tenant_session(app_sessionmaker, tenant_id=None, user_id=None) as s:
        assert (await s.execute(text(f"select count(*) from {table}"))).scalar() == 0


async def test_cannot_insert_row_for_other_tenant(
    app_sessionmaker: SM, two_tenants_with_rows: Worlds
) -> None:
    a, b = two_tenants_with_rows
    with pytest.raises(DBAPIError, match="row-level security"):
        async with tenant_session(app_sessionmaker, tenant_id=a.tenant_id, user_id=a.admin_id) as s:
            await s.execute(
                text(
                    "insert into sessions (token_hash, user_id, tenant_id, expires_at) "
                    "values (:h, :u, :t, now() + interval '1 hour')"
                ),
                {"h": b"x" * 32, "u": b.admin_id, "t": b.tenant_id},
            )


async def test_tenant_context_does_not_leak_across_transactions(
    migrated_db: DbUrls, two_tenants_with_rows: Worlds
) -> None:
    engine = make_engine(migrated_db.app, pool_size=1)
    sm = make_sessionmaker(engine)
    a, _ = two_tenants_with_rows
    try:
        async with tenant_session(sm, tenant_id=a.tenant_id, user_id=a.admin_id) as s:
            assert (await s.execute(text("select count(*) from tenants"))).scalar() == 1
        async with sm() as s2:
            assert (await s2.execute(text("select count(*) from tenants"))).scalar() == 0
    finally:
        await engine.dispose()


async def test_context_reset_after_rollback(
    app_sessionmaker: SM, two_tenants_with_rows: Worlds
) -> None:
    a, _ = two_tenants_with_rows
    with pytest.raises(RuntimeError):
        async with tenant_session(app_sessionmaker, tenant_id=a.tenant_id, user_id=a.admin_id):
            raise RuntimeError("boom")
    async with tenant_session(app_sessionmaker, tenant_id=None, user_id=None) as s:
        assert (await s.execute(text("select count(*) from tenants"))).scalar() == 0


async def test_app_role_cannot_write_tenants_or_users(
    app_sessionmaker: SM, two_tenants_with_rows: Worlds
) -> None:
    a, _ = two_tenants_with_rows
    for stmt in ("update tenants set name = 'x'", "update users set display_name = 'x'"):
        with pytest.raises(DBAPIError, match="permission denied"):
            async with tenant_session(
                app_sessionmaker, tenant_id=a.tenant_id, user_id=a.admin_id
            ) as s:
                await s.execute(text(stmt))


async def test_definer_functions_expose_minimum(
    app_sessionmaker: SM, two_tenants_with_rows: Worlds
) -> None:
    a, _ = two_tenants_with_rows
    async with tenant_session(app_sessionmaker, tenant_id=None, user_id=None) as s:
        rows = (
            await s.execute(
                text("select * from auth.login_lookup(:e)"), {"e": a.admin_email.upper()}
            )
        ).all()
    assert len(rows) == 1 and set(rows[0]._fields) == {"user_id", "password_hash"}


async def test_resolve_session_ignores_expired(
    app_sessionmaker: SM, owner_engine, two_tenants: Worlds
) -> None:  # type: ignore[no-untyped-def]
    a, _ = two_tenants
    live = await add_session(owner_engine, a.admin_id, a.tenant_id)
    dead = await add_session(owner_engine, a.admin_id, a.tenant_id, expired=True)
    async with tenant_session(app_sessionmaker, tenant_id=None, user_id=None) as s:
        got = (await s.execute(text("select * from auth.resolve_session(:h)"), {"h": live})).all()
        none = (await s.execute(text("select * from auth.resolve_session(:h)"), {"h": dead})).all()
    assert [(r.user_id, r.tenant_id, r.role) for r in got] == [(a.admin_id, a.tenant_id, "admin")]
    assert none == []


async def test_resolve_api_key_ignores_revoked(
    app_sessionmaker: SM, owner_engine, two_tenants: Worlds
) -> None:  # type: ignore[no-untyped-def]
    a, _ = two_tenants
    live = await add_api_key(owner_engine, a.tenant_id, a.admin_id)
    dead = await add_api_key(owner_engine, a.tenant_id, a.admin_id, revoked=True)
    async with tenant_session(app_sessionmaker, tenant_id=None, user_id=None) as s:
        got = (await s.execute(text("select * from auth.resolve_api_key(:h)"), {"h": live})).all()
        none = (await s.execute(text("select * from auth.resolve_api_key(:h)"), {"h": dead})).all()
    assert [r.tenant_id for r in got] == [a.tenant_id] and none == []


RLS_EXEMPT = {
    "alembic_version",
    "llm_cache",  # PUBLIC data only (ADR-0003)
    # public SEC data: no tenant column; fa_app read-only, only fa_worker writes
    "companies",
    "filings",
    "sections",
    "filing_tables",
    "xbrl_facts",
    # evaluation runs/results/labels: system data with no tenant column
    "eval_runs",
    "eval_results",
    "human_labels",
    "checkpoint_migrations",  # LangGraph schema version numbers only
    "rate_limits",  # counters only; no grants, reached through auth.hit_rate_limit
    "login_failures",  # hashed emails + IPs; no grants, reached through auth.login_wait & co.
    "llm_provider_switches",  # global operator config; the app roles may only read it
}


async def test_every_table_has_forced_rls_except_allowlist(owner_engine) -> None:  # type: ignore[no-untyped-def]
    async with owner_engine.connect() as c:
        rows = (
            await c.execute(
                text(
                    "select c.relname, c.relrowsecurity, c.relforcerowsecurity from pg_class c "
                    "join pg_namespace n on n.oid = c.relnamespace "
                    "where n.nspname = 'public' and c.relkind = 'r'"
                )
            )
        ).all()
    missing = [
        r.relname
        for r in rows
        if r.relname not in RLS_EXEMPT and not (r.relrowsecurity and r.relforcerowsecurity)
    ]
    assert missing == []


async def test_two_team_user_sees_only_session_team_memberships(
    app_sessionmaker: SM,
    owner_engine,  # type: ignore[no-untyped-def]
    two_tenants: Worlds,
) -> None:  # review M1
    from tests.factories import add_member

    a, b = two_tenants
    await add_member(owner_engine, a.admin_id, b.tenant_id, "analyst")  # A's admin also in team B
    async with tenant_session(app_sessionmaker, tenant_id=a.tenant_id, user_id=a.admin_id) as s:
        tenants = {
            UUID(str(t))
            for t in (await s.execute(text("select tenant_id from memberships"))).scalars()
        }
    assert tenants == {a.tenant_id}


async def test_app_role_cannot_read_password_hashes(
    app_sessionmaker: SM, two_tenants: Worlds
) -> None:  # review M2
    a, _ = two_tenants
    with pytest.raises(DBAPIError, match="permission denied"):
        async with tenant_session(app_sessionmaker, tenant_id=a.tenant_id, user_id=a.admin_id) as s:
            await s.execute(text("select password_hash from users"))


async def test_user_teams_uses_context_not_argument(
    app_sessionmaker: SM, two_tenants: Worlds
) -> None:  # review M3
    a, b = two_tenants
    async with tenant_session(app_sessionmaker, tenant_id=None, user_id=a.admin_id) as s:
        mine = (await s.execute(text("select tenant_id from auth.user_teams()"))).scalars().all()
    async with tenant_session(app_sessionmaker, tenant_id=None, user_id=None) as s:
        nobody = (await s.execute(text("select tenant_id from auth.user_teams()"))).scalars().all()
    assert [UUID(str(t)) for t in mine] == [a.tenant_id] and nobody == []


async def test_deleting_key_creator_user_succeeds(owner_engine, two_tenants: Worlds) -> None:  # type: ignore[no-untyped-def]  # review I4
    a, _ = two_tenants
    await add_api_key(owner_engine, a.tenant_id, a.admin_id)
    async with owner_engine.begin() as c:
        await c.execute(text("delete from users where id = :u"), {"u": a.admin_id})
