"""Helpers to insert minimal corpus rows in tests."""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

VEC = "[" + ",".join(["0.01"] * 384) + "]"


async def ensure_company(s: AsyncSession, cik: str = "0000320193", ticker: str = "AAPL") -> None:
    await s.execute(
        text(
            "insert into companies (cik, ticker, name, sector, fiscal_year_end) "
            "values (:c, :t, :n, 'big_tech', '0928') on conflict do nothing"
        ),
        {"c": cik, "t": ticker, "n": ticker},
    )


async def add_document(
    s: AsyncSession, *, tenant_id: UUID | None, kind: str = "filing", title: str = "doc"
) -> UUID:
    return UUID(
        str(
            (
                await s.execute(
                    text(
                        "insert into documents (tenant_id, source_kind, title, text, content_hash, parser_version) "
                        "values (:t, :k, :title, 'Revenue increased.', '\\x00', '1') returning id"
                    ),
                    {"t": tenant_id, "k": kind, "title": title},
                )
            ).scalar_one()
        )
    )


async def add_chunk(
    s: AsyncSession,
    document_id: UUID,
    *,
    tenant_id: UUID | None,
    embedding: str = VEC,
    source_kind: str = "filing",
) -> UUID:
    return UUID(
        str(
            (
                await s.execute(
                    text(
                        "insert into chunks (document_id, tenant_id, strategy, ordinal, kind, text, embed_text, "
                        "char_start, char_end, source_kind, embedding) values (:d, :t, 'section', 0, 'text', "
                        "'Revenue increased.', 'Revenue increased.', 0, 18, :sk, cast(:e as vector)) returning id"
                    ),
                    {"d": document_id, "t": tenant_id, "e": embedding, "sk": source_kind},
                )
            ).scalar_one()
        )
    )
