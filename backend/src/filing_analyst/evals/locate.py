"""Resolve stable gold-evidence locators to chunk ids for a given chunking strategy."""

import re
from decimal import Decimal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.db.tenant import tenant_session
from filing_analyst.evals.golden import FactLocator, NoteLocator, Question, SectionLocator

_WS = re.compile(r"\s+")

SECTION_CHUNKS = text(
    "select c.id, c.text from chunks c join documents d on d.id = c.document_id "
    "where d.filing_accession = :a and c.strategy = :s and c.section_key = :k"
)
# Every ingested filing that reports the fact: the original and later comparatives are all
# valid evidence. Facts also come from filings outside the corpus (e.g. the next year's 10-K
# re-reporting FY2024), whose tables we don't have.
FACT_ROWS = text(
    "select distinct value, accession from xbrl_facts where cik = :c and concept = :k "
    "and fiscal_year = :fy and fiscal_period = :fp "
    "and accession in (select accession from filings)"
)
FACT_TABLE_CHUNKS = text(
    "select c.id, c.text, t.scale from chunks c join documents d on d.id = c.document_id "
    "join filing_tables t on t.id = c.table_id where d.filing_accession = :a and c.strategy = :s"
)
NOTE_CHUNKS = text(
    "select c.id from chunks c join documents d on d.id = c.document_id "
    "join notes n on n.id = d.note_id join tenants t on t.id = n.tenant_id "
    "where t.slug = :team and n.title = :title and c.strategy = :s"
)


def _norm(s: str) -> str:
    return _WS.sub(" ", s).strip()


def _formats(value: Decimal, scale: int) -> set[str]:
    v = value / Decimal(scale)
    return {f"{v:,.0f}", f"{v:,.1f}", f"{v:,.2f}"}


async def _section(s: AsyncSession, loc: SectionLocator, strategy: str) -> set[UUID]:
    rows = (
        await s.execute(SECTION_CHUNKS, {"a": loc.accession, "s": strategy, "k": loc.section_key})
    ).all()
    quote = _norm(loc.quote) if loc.quote else None
    return {UUID(str(r.id)) for r in rows if quote is None or quote in _norm(r.text)}


async def _fact(s: AsyncSession, loc: FactLocator, strategy: str) -> set[UUID]:
    facts = (
        await s.execute(
            FACT_ROWS,
            {"c": loc.cik, "k": loc.concept, "fy": loc.fiscal_year, "fp": loc.fiscal_period},
        )
    ).all()
    out: set[UUID] = set()
    for fact in facts:
        rows = (await s.execute(FACT_TABLE_CHUNKS, {"a": fact.accession, "s": strategy})).all()
        for r in rows:
            # per-share values sit unscaled inside "in millions, except per share" tables
            scales = {int(r.scale), 1}
            if any(f in r.text for sc in scales for f in _formats(Decimal(fact.value), sc)):
                out.add(UUID(str(r.id)))
    return out


async def gold_chunk_ids(
    sm: async_sessionmaker[AsyncSession], q: Question, strategy: str, tenant_id: UUID | None
) -> set[UUID]:
    out: set[UUID] = set()
    async with tenant_session(sm, tenant_id=tenant_id, user_id=None) as s:
        for loc in q.evidence:
            if isinstance(loc, SectionLocator):
                out |= await _section(s, loc, strategy)
            elif isinstance(loc, FactLocator):
                out |= await _fact(s, loc, strategy)
            elif isinstance(loc, NoteLocator):
                rows = (
                    await s.execute(
                        NOTE_CHUNKS, {"team": loc.team, "title": loc.note_title, "s": strategy}
                    )
                ).all()
                out |= {UUID(str(r.id)) for r in rows}
    return out
