"""Resolve stable gold-evidence locators to chunk ids for a given chunking strategy."""

import re
from decimal import Decimal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.answers.numbers import ParsedNumber, extract_numbers
from filing_analyst.db.tenant import tenant_session
from filing_analyst.evals.golden import FactLocator, Question, SectionLocator

_WS = re.compile(r"\s+")

SECTION_CHUNKS = text(
    "select c.id, c.text from chunks c join documents d on d.id = c.document_id "
    "where d.filing_accession = :a and c.strategy = :s and c.section_key = :k"
)
# Every ingested filing that reports the fact: the original and later comparatives are all
# valid evidence. Facts also come from filings outside the corpus (e.g. the next year's 10-K
# re-reporting FY2024), whose tables we don't have.
FACT_ROWS = text(
    "select distinct value, unit, accession from xbrl_facts where cik = :c and concept = :k "
    "and fiscal_year = :fy and fiscal_period = :fp "
    "and accession in (select accession from filings)"
)
FACT_TABLE_CHUNKS = text(
    "select c.id, c.text, t.scale from chunks c join documents d on d.id = c.document_id "
    "join filing_tables t on t.id = c.table_id where d.filing_accession = :a and c.strategy = :s"
)
FILING_CIK = text("select cik from filings where accession = :a")
NOTE_CHUNKS = text(
    "select c.id from chunks c join documents d on d.id = c.document_id "
    "join notes n on n.id = d.note_id join tenants t on t.id = n.tenant_id "
    "where t.slug = :team and n.title = :title and c.strategy = :s"
)


def _norm(s: str) -> str:
    return _WS.sub(" ", s).strip()


MIN_SIGNIFICANT = 3  # "12" or "0" appear in any table; three digits are evidence of a figure


def cell_matches(displayed: ParsedNumber, value: Decimal, scale: int, per_share: bool) -> bool:
    """The displayed cell is `value` rounded at the table's scale: within half a unit of its
    last shown digit, big enough not to be a rounding artefact ("0" for EPS in a millions
    table), and specific enough not to be a coincidence."""
    if per_share and scale != 1:
        return False  # per-share cells sit unscaled even inside "in millions" tables
    shown = displayed.value
    exponent = shown.as_tuple().exponent
    decimals = max(0, -exponent) if isinstance(exponent, int) else 0
    half_unit = Decimal("0.5") * Decimal(10) ** -decimals * scale
    if abs(shown * scale - value) > half_unit:
        return False
    if abs(shown) * scale * 10 < abs(value):
        return False
    if per_share:
        return decimals >= 2  # per-share amounts are printed with cents; "6" is a page number
    return len(str(abs(shown)).replace(".", "").lstrip("0")) >= MIN_SIGNIFICANT


async def _section(s: AsyncSession, loc: SectionLocator, strategy: str) -> set[UUID]:
    rows = (
        await s.execute(SECTION_CHUNKS, {"a": loc.accession, "s": strategy, "k": loc.section_key})
    ).all()
    quote = _norm(loc.quote) if loc.quote else None
    return {UUID(str(r.id)) for r in rows if quote is None or quote in _norm(r.text)}


async def _fact(s: AsyncSession, loc: FactLocator, strategy: str) -> set[UUID]:
    """Table chunks with a cell that shows the fact, in any ingested filing that reports it."""
    facts = (
        await s.execute(
            FACT_ROWS,
            {"c": loc.cik, "k": loc.concept, "fy": loc.fiscal_year, "fp": loc.fiscal_period},
        )
    ).all()
    out: set[UUID] = set()
    for fact in facts:
        rows = (await s.execute(FACT_TABLE_CHUNKS, {"a": fact.accession, "s": strategy})).all()
        value, per_share = Decimal(fact.value), "/shares" in fact.unit
        for r in rows:
            # per-share values sit unscaled inside "in millions, except per share" tables
            scales = {int(r.scale), 1}
            cells = extract_numbers(r.text)
            if any(cell_matches(n, value, sc, per_share) for n in cells for sc in scales):
                out.add(UUID(str(r.id)))
    return out


async def gold_groups(
    sm: async_sessionmaker[AsyncSession], q: Question, strategy: str, tenant_id: UUID | None
) -> dict[str, set[UUID]]:
    """Gold chunks per company (CIK; "note" for team notes): a comparison is answered only when
    every company's evidence is retrieved, so hit@k needs every group."""
    out: dict[str, set[UUID]] = {}
    async with tenant_session(sm, tenant_id=tenant_id, user_id=None) as s:
        for loc in q.evidence:
            if isinstance(loc, SectionLocator):
                cik = (await s.execute(FILING_CIK, {"a": loc.accession})).scalar()
                key, ids = str(cik or loc.accession), await _section(s, loc, strategy)
            elif isinstance(loc, FactLocator):
                key, ids = loc.cik, await _fact(s, loc, strategy)
            else:
                rows = (
                    await s.execute(
                        NOTE_CHUNKS, {"team": loc.team, "title": loc.note_title, "s": strategy}
                    )
                ).all()
                key, ids = "note", {UUID(str(r.id)) for r in rows}
            out.setdefault(key, set()).update(ids)
    return out


async def gold_chunk_ids(
    sm: async_sessionmaker[AsyncSession], q: Question, strategy: str, tenant_id: UUID | None
) -> set[UUID]:
    groups = await gold_groups(sm, q, strategy, tenant_id)
    return set().union(*groups.values()) if groups else set()
