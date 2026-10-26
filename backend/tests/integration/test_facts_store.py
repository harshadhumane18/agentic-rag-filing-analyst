from datetime import date
from decimal import Decimal
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.corpus.manifest import load_concepts
from filing_analyst.db.tenant import tenant_session
from filing_analyst.xbrl.facts import FactRow, FinancialFacts, parse_companyfacts, upsert_facts
from tests.corpus_helpers import ensure_company
from tests.fixtures_util import load_json
from tests.unit.test_xbrl_parse import AAPL

SM = async_sessionmaker[AsyncSession]
CONCEPTS = load_concepts(Path(__file__).resolve().parents[2] / "config" / "concepts.yaml")


async def seed_company(sm: SM) -> None:
    async with tenant_session(sm, tenant_id=None, user_id=None) as s:
        await ensure_company(s)


async def count(sm: SM) -> int:
    async with tenant_session(sm, tenant_id=None, user_id=None) as s:
        return int((await s.execute(text("select count(*) from xbrl_facts"))).scalar_one())


async def test_upsert_is_idempotent(worker_sessionmaker: SM) -> None:
    await seed_company(worker_sessionmaker)
    rows = parse_companyfacts(load_json("companyfacts_aapl.json"), AAPL).rows
    first = await upsert_facts(worker_sessionmaker, rows)
    n = await count(worker_sessionmaker)
    second = await upsert_facts(worker_sessionmaker, rows)
    assert first == n > 1000 and second == 0 and await count(worker_sessionmaker) == n


async def test_lookup_resolves_metric_via_concept_map(
    worker_sessionmaker: SM, app_sessionmaker: SM
) -> None:
    await seed_company(worker_sessionmaker)
    await upsert_facts(
        worker_sessionmaker, parse_companyfacts(load_json("companyfacts_aapl.json"), AAPL).rows
    )
    ref = await FinancialFacts(app_sessionmaker, CONCEPTS).lookup("aapl", "revenue", 2024, "FY")
    assert ref is not None and ref.value == Decimal(391035000000)
    assert (ref.concept, ref.company_cik, ref.unit, ref.period_end) == (
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        AAPL.cik,
        "USD",
        date(2024, 9, 28),
    )
    by_cik = await FinancialFacts(app_sessionmaker, CONCEPTS).lookup(
        AAPL.cik, "NetIncomeLoss", 2024, "FY"
    )
    assert by_cik is not None and by_cik.value == Decimal(93736000000)


def fact(value: int, accn: str, filed: date, form: str) -> FactRow:
    return FactRow(
        cik=AAPL.cik,
        taxonomy="us-gaap",
        concept="Revenues",
        unit="USD",
        value=Decimal(value),
        period_start=date(2022, 9, 25),
        period_end=date(2023, 9, 30),
        duration_days=370,
        fiscal_year=2023,
        fiscal_period="FY",
        form=form,
        accession=accn,
        filed=filed,
        frame=None,
    )


async def test_amendment_versions_facts(worker_sessionmaker: SM, app_sessionmaker: SM) -> None:
    await seed_company(worker_sessionmaker)
    await upsert_facts(
        worker_sessionmaker,
        [
            fact(100, "orig", date(2023, 11, 1), "10-K"),
            fact(110, "amend", date(2024, 2, 1), "10-K/A"),
        ],
    )
    ff = FinancialFacts(app_sessionmaker, {"x": ["Revenues"]})
    orig = await ff.lookup("AAPL", "x", 2023, "FY", basis="as_reported")
    latest = await ff.lookup("AAPL", "x", 2023, "FY", basis="latest")
    assert orig is not None and (orig.value, orig.filing_accession) == (Decimal(100), "orig")
    assert latest is not None and (latest.value, latest.filing_accession) == (Decimal(110), "amend")
    assert await count(worker_sessionmaker) == 2


async def test_lookup_missing_returns_none(worker_sessionmaker: SM, app_sessionmaker: SM) -> None:
    await seed_company(worker_sessionmaker)
    ff = FinancialFacts(app_sessionmaker, CONCEPTS)
    assert await ff.lookup("AAPL", "revenue", 1999, "FY") is None
    assert await ff.lookup("ZZZZ", "revenue", 2024, "FY") is None


async def test_reload_relabels_fiscal_year(worker_sessionmaker: SM) -> None:
    from dataclasses import replace

    await seed_company(worker_sessionmaker)
    row = fact(1, "a-1", date(2023, 11, 3), "10-K")
    assert await upsert_facts(worker_sessionmaker, [row]) == 1
    assert await upsert_facts(worker_sessionmaker, [row]) == 0  # unchanged: untouched
    assert await upsert_facts(worker_sessionmaker, [replace(row, fiscal_year=2024)]) == 1
    async with tenant_session(worker_sessionmaker, tenant_id=None, user_id=None) as s:
        fys = (await s.execute(text("select fiscal_year from xbrl_facts"))).scalars().all()
    assert fys == [2024]
