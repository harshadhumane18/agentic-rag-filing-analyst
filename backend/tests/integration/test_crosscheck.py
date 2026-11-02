"""The golden-vs-printed-filing cross-check (M12 12.2) on the Apple FY2024 10-K fixture."""

from datetime import date
from typing import Any

from sqlalchemy import text

from filing_analyst.evals.crosscheck import crosscheck, render_crosscheck
from filing_analyst.evals.golden import FactLocator, NumericExpected, Question

AAPL = "0000320193"


def q(qid: str, concept: str, fy: int = 2024) -> Question:
    return Question(
        id=qid,
        type="lookup",
        question="What was it?",
        expected=NumericExpected(value=1, unit="USD"),
        evidence=[FactLocator(cik=AAPL, concept=concept, fiscal_year=fy, fiscal_period="FY")],
    )


async def test_printed_missing_and_outside_facts(
    mini_corpus: Any, owner_engine: Any, worker_sessionmaker: Any
) -> None:
    async with owner_engine.begin() as c:
        acc = await c.scalar(text("select accession from filings where cik = :c"), {"c": AAPL})
        for concept, value in (("Revenues", 391035000000), ("MadeUp", 123456789123)):
            await c.execute(
                text(
                    "insert into xbrl_facts (cik, taxonomy, concept, unit, value, period_end, "
                    "fiscal_year, fiscal_period, form, accession, filed) values (:c, 'us-gaap', "
                    ":k, 'USD', :v, :pe, 2024, 'FY', '10-K', :a, :f)"
                ),
                {
                    "c": AAPL,
                    "k": concept,
                    "v": value,
                    "pe": date(2024, 9, 28),
                    "a": acc,
                    "f": date(2024, 11, 1),
                },
            )
    got = {
        r.question_id: r.status
        for r in await crosscheck(
            worker_sessionmaker,
            [
                q("lookup-001", "Revenues"),
                q("lookup-002", "MadeUp"),
                q("lookup-003", "Revenues", 2019),
            ],
            "section_tables",
        )
    }
    assert got == {"lookup-001": "found", "lookup-002": "not_found", "lookup-003": "no_filing"}
    md = render_crosscheck([], "v2")
    assert "machine" in md and "not a human" in md
