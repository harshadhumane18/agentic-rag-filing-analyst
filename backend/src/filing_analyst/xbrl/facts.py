"""XBRL company facts: normalize to fiscal periods, store versioned by filing, look up.

`fy`/`fp` in SEC companyfacts describe the *filing*, not the fact (a FY2024 10-K tags its
FY2022 comparative as fy=2024), so fiscal fields are recomputed from each fact's own dates.
"""

from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Literal

import sqlalchemy as sa
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.corpus.manifest import Company, ConceptMap
from filing_analyst.db.tenant import tenant_session
from filing_analyst.fiscal import fiscal_period_for

TAXONOMIES = ("us-gaap", "dei")
BATCH = 1000

UNIQUE_COLUMNS = (  # matches the table's UNIQUE NULLS NOT DISTINCT constraint
    "cik",
    "taxonomy",
    "concept",
    "unit",
    "period_start",
    "period_end",
    "accession",
)
_facts = sa.table(
    "xbrl_facts",
    *(
        sa.column(c)
        for c in (
            "id",
            "cik",
            "taxonomy",
            "concept",
            "unit",
            "value",
            "period_start",
            "period_end",
            "duration_days",
            "fiscal_year",
            "fiscal_period",
            "form",
            "accession",
            "filed",
            "frame",
        )
    ),
)


@dataclass(frozen=True)
class FactRow:
    cik: str
    taxonomy: str
    concept: str
    unit: str
    value: Decimal
    period_start: date | None
    period_end: date
    duration_days: int | None
    fiscal_year: int
    fiscal_period: str
    form: str
    accession: str
    filed: date
    frame: str | None


@dataclass(frozen=True)
class ParsedFacts:
    rows: list[FactRow]
    skipped: int


@dataclass(frozen=True)
class FactRef:
    """Roadmap §2 EvidenceRef variant for a structured XBRL fact."""

    fact_id: str
    concept: str
    company_cik: str
    period_end: date
    value: Decimal
    unit: str
    filing_accession: str
    fiscal_year: int
    fiscal_period: str
    filed: date


def parse_companyfacts(body: dict[str, Any], company: Company) -> ParsedFacts:
    rows: list[FactRow] = []
    skipped = 0
    for taxonomy in TAXONOMIES:
        for concept, spec in body.get("facts", {}).get(taxonomy, {}).items():
            for unit, entries in spec.get("units", {}).items():
                for e in entries:
                    start = date.fromisoformat(e["start"]) if e.get("start") else None
                    end = date.fromisoformat(e["end"])
                    try:
                        fy, fp = fiscal_period_for(
                            start, end, company.fiscal_year_end, company.fiscal_year_offset
                        )
                    except ValueError:
                        skipped += 1
                        continue
                    rows.append(
                        FactRow(
                            cik=company.cik,
                            taxonomy=taxonomy,
                            concept=concept,
                            unit=unit,
                            value=Decimal(str(e["val"])),
                            period_start=start,
                            period_end=end,
                            duration_days=(end - start).days if start else None,
                            fiscal_year=fy,
                            fiscal_period=fp,
                            form=e["form"],
                            accession=e["accn"],
                            filed=date.fromisoformat(e["filed"]),
                            frame=e.get("frame"),
                        )
                    )
    return ParsedFacts(rows=rows, skipped=skipped)


async def upsert_facts(sm: async_sessionmaker[AsyncSession], rows: list[FactRow]) -> int:
    """Insert facts not yet present (unique per period + accession) and relabel existing ones
    whose fiscal year/period changed. Returns rows inserted or relabelled."""
    inserted = 0
    async with tenant_session(sm, tenant_id=None, user_id=None) as s:
        for i in range(0, len(rows), BATCH):
            ins = insert(_facts).values([asdict(r) for r in rows[i : i + BATCH]])
            stmt = ins.on_conflict_do_update(
                index_elements=list(UNIQUE_COLUMNS),
                set_={
                    "fiscal_year": ins.excluded.fiscal_year,
                    "fiscal_period": ins.excluded.fiscal_period,
                },
                where=sa.or_(
                    _facts.c.fiscal_year != ins.excluded.fiscal_year,
                    _facts.c.fiscal_period != ins.excluded.fiscal_period,
                ),
            ).returning(_facts.c.id)
            inserted += len((await s.execute(stmt)).all())
    return inserted


_LOOKUP_SQL = (
    "select id, concept, cik, period_end, value, unit, accession, fiscal_year, fiscal_period, "
    "filed from xbrl_facts where cik = :c and concept = :k and fiscal_year = :fy "
    "and fiscal_period = :fp order by filed {o}, accession {o} limit 1"
)
# as_reported = earliest filing that reported the period; latest = most recent (amendments win)
_LOOKUP = {
    "as_reported": text(_LOOKUP_SQL.format(o="asc")),
    "latest": text(_LOOKUP_SQL.format(o="desc")),
}


class FinancialFacts:
    def __init__(self, sm: async_sessionmaker[AsyncSession], concepts: ConceptMap) -> None:
        self._sm, self._concepts = sm, concepts

    async def lookup(
        self,
        company: str,
        metric_or_concept: str,
        fiscal_year: int,
        fiscal_period: str,
        basis: Literal["as_reported", "latest"] = "latest",
    ) -> FactRef | None:
        async with tenant_session(self._sm, tenant_id=None, user_id=None) as s:
            cik = (
                company
                if company.isdigit() and len(company) == 10
                else (
                    await s.execute(
                        text("select cik from companies where ticker = :t"), {"t": company}
                    )
                ).scalar()
            )
            if cik is None:
                return None
            for concept in self._concepts.get(metric_or_concept, [metric_or_concept]):
                row = (
                    await s.execute(
                        _LOOKUP[basis],
                        {"c": cik, "k": concept, "fy": fiscal_year, "fp": fiscal_period},
                    )
                ).first()
                if row is not None:
                    return FactRef(
                        fact_id=str(row.id),
                        concept=row.concept,
                        company_cik=row.cik,
                        period_end=row.period_end,
                        value=row.value,
                        unit=row.unit,
                        filing_accession=row.accession,
                        fiscal_year=row.fiscal_year,
                        fiscal_period=row.fiscal_period,
                        filed=row.filed,
                    )
        return None
