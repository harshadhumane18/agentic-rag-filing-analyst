import random
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.db.tenant import tenant_session
from filing_analyst.retrieval.types import Filters, RetrievalQuery
from filing_analyst.retrieval.vector import vector_search
from tests.corpus_helpers import add_chunk, add_document, ensure_company
from tests.factories import TenantWorld

SM = async_sessionmaker[AsyncSession]


def vec(rng: random.Random) -> list[float]:
    v = [rng.gauss(0, 1) for _ in range(384)]
    n = sum(x * x for x in v) ** 0.5
    return [x / n for x in v]


def lit(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


async def test_filtered_vector_search_returns_k_with_iterative_scan(
    worker_sessionmaker: SM, app_sessionmaker: SM
) -> None:
    rng = random.Random(1)
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        await ensure_company(s)
        doc = await add_document(s, tenant_id=None)
        rows = []
        for i in range(2012):
            mine = i < 12
            rows.append(
                {
                    "d": doc,
                    "o": i,
                    "cik": "0000320193" if mine else f"{9000000000 + i % 50}",
                    "fy": 2023 if mine else 2020 + i % 5,
                    "e": lit(vec(rng)),
                }
            )
        await s.execute(
            text(
                "insert into chunks (document_id, tenant_id, strategy, ordinal, kind, text, embed_text, char_start, "
                "char_end, source_kind, company_cik, fiscal_year, embedding) values (:d, null, 'section', :o, 'text', "
                "'t', 't', 0, 1, 'filing', :cik, :fy, cast(:e as vector))"
            ),
            rows,
        )
    q = RetrievalQuery(
        text="x", filters=Filters(tickers=frozenset({"AAPL"}), fiscal_years=frozenset({2023}))
    )
    async with tenant_session(app_sessionmaker, tenant_id=None, user_id=None) as s:
        hits = await vector_search(s, q, vec(rng), "section", 8)
        ciks = set(
            (
                await s.execute(
                    text("select company_cik from chunks where id = any(:i)"),
                    {"i": [h for h, _ in hits]},
                )
            ).scalars()
        )
    assert len(hits) == 8 and ciks == {"0000320193"}
    assert [sc for _, sc in hits] == sorted((sc for _, sc in hits), reverse=True)
    assert all(-1.0 <= sc <= 1.0 for _, sc in hits)


async def test_vector_search_tenant_scope(
    worker_sessionmaker: SM, app_sessionmaker: SM, two_tenants: tuple[TenantWorld, TenantWorld]
) -> None:
    a, b = two_tenants
    rng = random.Random(2)
    v = vec(rng)
    async with tenant_session(worker_sessionmaker, tenant_id=a.tenant_id, user_id=None) as s:
        note = await add_chunk(
            s,
            await add_document(s, tenant_id=a.tenant_id, kind="team_note"),
            tenant_id=a.tenant_id,
            embedding=lit(v),
            source_kind="team_note",
        )

    async def ids(tenant: UUID) -> list[UUID]:
        async with tenant_session(app_sessionmaker, tenant_id=tenant, user_id=None) as s:
            return [h for h, _ in await vector_search(s, RetrievalQuery(text="x"), v, "section", 5)]

    assert note in await ids(a.tenant_id) and note not in await ids(b.tenant_id)
