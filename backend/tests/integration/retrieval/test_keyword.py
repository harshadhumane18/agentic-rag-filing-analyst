from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.db.tenant import tenant_session
from filing_analyst.retrieval.keyword import keyword_search
from filing_analyst.retrieval.types import Filters, RetrievalQuery
from tests.corpus_helpers import add_chunk, add_document
from tests.factories import TenantWorld

SM = async_sessionmaker[AsyncSession]


async def search(
    sm: SM, q: RetrievalQuery, tenant: UUID | None = None, strategy: str = "section"
) -> list[UUID]:
    async with tenant_session(sm, tenant_id=tenant, user_id=None) as s:
        return [cid for cid, _ in await keyword_search(s, q, strategy, 20)]


async def texts(sm: SM, ids: list[UUID]) -> list[str]:
    async with tenant_session(sm, tenant_id=None, user_id=None) as s:
        rows = {
            r.id: r
            for r in (
                await s.execute(
                    text(
                        "select id, text, section_key, fiscal_year from chunks where id = any(:i)"
                    ),
                    {"i": ids},
                )
            ).all()
        }
    return [rows[i].text for i in ids]


async def test_total_net_sales_ranks_income_statement(
    mini_corpus: None, app_sessionmaker: SM
) -> None:
    ids = await search(
        app_sessionmaker, RetrievalQuery(text="total net sales"), strategy="section_tables"
    )
    assert ids and all(
        "total net sales" in t.lower() for t in await texts(app_sessionmaker, ids[:3])
    )


async def test_filters_narrow_by_ticker_year_section(
    mini_corpus: None, app_sessionmaker: SM
) -> None:
    risk = await search(
        app_sessionmaker,
        RetrievalQuery(text="competition", filters=Filters(section_keys=frozenset({"1A"}))),
    )
    assert risk
    async with tenant_session(app_sessionmaker, tenant_id=None, user_id=None) as s:
        keys = set(
            (
                await s.execute(
                    text("select section_key from chunks where id = any(:i)"), {"i": risk}
                )
            ).scalars()
        )
    assert keys == {"1A"}
    assert (
        await search(
            app_sessionmaker,
            RetrievalQuery(text="competition", filters=Filters(tickers=frozenset({"MSFT"}))),
        )
        == []
    )
    assert (
        await search(
            app_sessionmaker,
            RetrievalQuery(text="competition", filters=Filters(fiscal_years=frozenset({2019}))),
        )
        == []
    )
    assert await search(
        app_sessionmaker,
        RetrievalQuery(text="competition", filters=Filters(tickers=frozenset({"aapl"}))),
    )


async def test_keyword_search_respects_tenant_scope(
    worker_sessionmaker: SM, app_sessionmaker: SM, two_tenants: tuple[TenantWorld, TenantWorld]
) -> None:
    a, b = two_tenants
    async with tenant_session(worker_sessionmaker, tenant_id=a.tenant_id, user_id=None) as s:
        note = await add_chunk(
            s,
            await add_document(s, tenant_id=a.tenant_id, kind="team_note"),
            tenant_id=a.tenant_id,
            source_kind="team_note",
        )
    q = RetrievalQuery(text="revenue increased")
    assert note in await search(app_sessionmaker, q, a.tenant_id)
    assert note not in await search(app_sessionmaker, q, b.tenant_id)
    assert note not in await search(
        app_sessionmaker,
        RetrievalQuery(text="revenue increased", filters=Filters(include_notes=False)),
        a.tenant_id,
    )


async def test_empty_or_stopword_query(mini_corpus: None, app_sessionmaker: SM) -> None:
    assert await search(app_sessionmaker, RetrievalQuery(text="   ")) == []
    assert await search(app_sessionmaker, RetrievalQuery(text="the and of")) == []


async def test_question_wording_need_not_all_match(mini_corpus: None, app_sessionmaker: SM) -> None:
    # "describe" appears in no chunk; an AND query would return nothing
    q = RetrievalQuery(text="What risks does Apple describe about net sales?")
    assert await search(app_sessionmaker, q, strategy="section_tables")
