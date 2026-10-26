import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from filing_analyst.db.tenant import tenant_session
from tests.corpus_helpers import VEC, add_chunk, add_document, ensure_company
from tests.db_helpers import one
from tests.factories import TenantWorld

SM = async_sessionmaker[AsyncSession]
Worlds = tuple[TenantWorld, TenantWorld]


async def test_worker_role_unprivileged(owner_engine: AsyncEngine) -> None:
    assert await one(
        owner_engine, "select rolsuper, rolbypassrls from pg_roles where rolname='fa_worker'"
    ) == (False, False)


@pytest.mark.parametrize(
    "stmt",
    [
        "insert into companies (cik, ticker, name, sector, fiscal_year_end) values ('0000000001','X','X','banks','1231')",
        "insert into xbrl_facts (cik, taxonomy, concept, unit, value, period_end, fiscal_year, fiscal_period, form, accession, filed) "
        "values ('0000320193','us-gaap','Revenues','USD',1,'2024-01-01',2024,'FY','10-K','a','2024-01-01')",
    ],
)
async def test_api_role_cannot_write_public_corpus(app_sessionmaker: SM, stmt: str) -> None:
    with pytest.raises(DBAPIError, match="permission denied"):
        async with tenant_session(app_sessionmaker, tenant_id=None, user_id=None) as s:
            await s.execute(text(stmt))


async def test_public_chunk_visible_to_every_team_note_chunk_only_to_owner(
    worker_sessionmaker: SM, app_sessionmaker: SM, two_tenants: Worlds
) -> None:
    a, b = two_tenants
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        pub = await add_chunk(s, await add_document(s, tenant_id=None), tenant_id=None)
    async with tenant_session(worker_sessionmaker, tenant_id=a.tenant_id, user_id=None) as s:
        doc = await add_document(s, tenant_id=a.tenant_id, kind="team_note")
        note = await add_chunk(s, doc, tenant_id=a.tenant_id, source_kind="team_note")

    async def visible(tenant_id):  # type: ignore[no-untyped-def]
        async with tenant_session(app_sessionmaker, tenant_id=tenant_id, user_id=None) as s:
            return set((await s.execute(text("select id from chunks"))).scalars())

    assert await visible(a.tenant_id) == {pub, note}
    assert await visible(b.tenant_id) == {pub}
    assert await visible(None) == {pub}


async def test_team_cannot_write_public_rows(worker_sessionmaker: SM, two_tenants: Worlds) -> None:
    a, _ = two_tenants
    with pytest.raises(DBAPIError, match="row-level security"):
        async with tenant_session(worker_sessionmaker, tenant_id=a.tenant_id, user_id=None) as s:
            await add_document(s, tenant_id=None)


async def test_api_role_cannot_write_chunks(app_sessionmaker: SM, worker_sessionmaker: SM) -> None:
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        doc = await add_document(s, tenant_id=None)
    with pytest.raises(DBAPIError, match="permission denied"):
        async with tenant_session(app_sessionmaker, tenant_id=None, user_id=None) as s:
            await add_chunk(s, doc, tenant_id=None)


async def test_embedding_dimension_enforced(worker_sessionmaker: SM) -> None:
    with pytest.raises(DBAPIError, match="dimensions"):
        async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
            await add_chunk(
                s,
                await add_document(s, tenant_id=None),
                tenant_id=None,
                embedding="[" + ",".join(["0.1"] * 383) + "]",
            )


async def test_chunk_tsv_generated(worker_sessionmaker: SM) -> None:
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        cid = await add_chunk(s, await add_document(s, tenant_id=None), tenant_id=None)
        hit = (
            await s.execute(
                text("select tsv @@ to_tsquery('english', 'revenue') from chunks where id = :i"),
                {"i": cid},
            )
        ).scalar()
    assert hit is True


async def test_worker_can_write_public_corpus(worker_sessionmaker: SM) -> None:
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        await ensure_company(s)
        assert VEC
