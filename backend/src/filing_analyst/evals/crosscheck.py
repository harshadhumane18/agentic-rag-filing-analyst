"""Golden answers against the printed filings (M12 12.2).

The numeric golden set is built from XBRL facts, and the agent answers from XBRL facts too:
an error in the XBRL data would be "correct" on both sides. This machine check looks for each
question's input facts in the filing's own printed tables (the table cells a reader sees).
It is not a human check: the owner's hand check of 40 answers is a separate worksheet.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.answers.numbers import ParsedNumber, extract_numbers
from filing_analyst.db.tenant import tenant_session
from filing_analyst.evals.golden import FactLocator, Question
from filing_analyst.evals.locate import FACT_ROWS, FACT_TABLE_CHUNKS, cell_matches

Status = Literal["found", "not_found", "no_table", "no_filing"]
_ORDER: dict[Status, int] = {"found": 0, "no_filing": 1, "no_table": 2, "not_found": 3}
TABLES_IN = text(
    "select count(*) from filing_tables t join documents d on d.id = t.document_id "
    "where d.filing_accession = :a"
)


@dataclass(frozen=True)
class CrossCheck:
    question_id: str
    status: Status
    detail: str
    tickers: tuple[str, ...] = ()


async def _printed(s: AsyncSession, loc: FactLocator, strategy: str, facts: list[Any]) -> int:
    """Table chunks showing the fact's magnitude: statements print outflows in parentheses
    ("(44,477)" for capital expenditures) where XBRL stores a positive value."""
    found = 0
    for fact in facts:
        rows = (await s.execute(FACT_TABLE_CHUNKS, {"a": fact.accession, "s": strategy})).all()
        value, per_share = abs(Decimal(fact.value)), "/shares" in fact.unit
        for r in rows:
            cells = [ParsedNumber(abs(n.value), n.unit) for n in extract_numbers(r.text)]
            if any(
                cell_matches(n, value, sc, per_share) for n in cells for sc in {int(r.scale), 1}
            ):
                found += 1
    return found


async def _locator(s: AsyncSession, loc: FactLocator, strategy: str) -> tuple[Status, str]:
    what = f"{loc.concept} FY{loc.fiscal_year} {loc.fiscal_period}"
    facts = (
        await s.execute(
            FACT_ROWS,
            {"c": loc.cik, "k": loc.concept, "fy": loc.fiscal_year, "fp": loc.fiscal_period},
        )
    ).all()
    if not facts:
        return "no_filing", f"{what}: reported only in filings outside the corpus"
    found = await _printed(s, loc, strategy, list(facts))
    if found:
        return "found", f"{what}: printed in {found} table chunk(s)"
    tables = sum([int(await s.scalar(TABLES_IN, {"a": f.accession}) or 0) for f in facts])
    if tables == 0:
        return "no_table", f"{what}: the filing has no parsed tables"
    values = ", ".join(sorted({str(f.value) for f in facts}))
    return "not_found", f"{what} = {values}: no printed cell shows it"


async def crosscheck(
    sm: async_sessionmaker[AsyncSession], questions: list[Question], strategy: str
) -> list[CrossCheck]:
    """One result per numeric question: the worst of its input facts."""
    out = []
    async with tenant_session(sm, tenant_id=None, user_id=None) as s:
        for q in questions:
            locs = [e for e in q.evidence if isinstance(e, FactLocator)]
            if not locs:
                continue
            results = [await _locator(s, loc, strategy) for loc in locs]
            worst = max(results, key=lambda r: _ORDER[r[0]])
            out.append(
                CrossCheck(q.id, worst[0], "; ".join(d for _, d in results), tuple(q.tickers))
            )
    return out


def render_crosscheck(results: list[CrossCheck], golden: str) -> str:
    counts = {st: sum(r.status == st for r in results) for st in _ORDER}
    lines = [
        f"# Golden {golden}: numeric answers against the printed filings",
        "",
        "A **machine** check, not a human one: each question's input XBRL facts are looked "
        "for in the printed tables of the filings that report them (a cell that shows the "
        "value at the table's scale). The owner's hand check of 40 answers is a separate "
        "worksheet.",
        "",
        "| Status | Questions | Meaning |",
        "|---|---|---|",
        f"| found | {counts['found']} | every input is printed in a table of its filing |",
        f"| not_found | {counts['not_found']} | an input is in XBRL but no printed cell shows it |",
        f"| no_table | {counts['no_table']} | the filing's tables weren't parsed |",
        f"| no_filing | {counts['no_filing']} | the fact comes from a filing outside the corpus |",
        "",
    ]
    missing: dict[str, int] = {}
    for r in results:
        if r.status == "not_found":
            for t in r.tickers:
                missing[t] = missing.get(t, 0) + 1
    if missing:
        lines += ["**Not found, by company** (a comparison counts for both):", ""]
        lines += [f"- {t}: {n}" for t, n in sorted(missing.items(), key=lambda x: -x[1])]
        lines += [""]
    lines += [
        "## Not found",
        "",
    ]
    lines += [f"- `{r.question_id}`: {r.detail}" for r in results if r.status == "not_found"]
    return "\n".join(lines) + "\n"
