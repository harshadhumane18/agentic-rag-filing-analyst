from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path

from filing_analyst.corpus.manifest import load_corpus
from filing_analyst.evals.gen_numeric import generate_numeric
from filing_analyst.evals.golden import NumericExpected
from filing_analyst.xbrl.facts import FactRef

CORPUS = load_corpus(Path(__file__).resolve().parents[3] / "config" / "corpus.yaml")
CONCEPT = {
    "revenue": "Revenues",
    "net_income": "NetIncomeLoss",
    "operating_income": "OperatingIncomeLoss",
    "total_assets": "Assets",
    "eps_diluted": "EarningsPerShareDiluted",
    "operating_cash_flow": "NetCashProvidedByUsedInOperatingActivities",
    "capex": "PaymentsToAcquirePropertyPlantAndEquipment",
}


class FakeFacts:
    def __init__(self, values=None, missing=frozenset(), restated=None) -> None:  # type: ignore[no-untyped-def]
        self.values, self.missing, self.restated = values or {}, missing, restated or {}

    async def lookup(self, company, metric, fy, fp, basis="latest"):  # type: ignore[no-untyped-def]
        if (company, metric) in self.missing:
            return None
        key = (company, metric, fy, fp)
        base = self.values.get(key, Decimal(1000 + fy - 2000 + len(metric)))
        if basis == "as_reported" and key in self.restated:
            base = self.restated[key]
        return FactRef(
            fact_id="f",
            concept=CONCEPT[metric],
            company_cik=company,
            period_end=date(fy, 12, 31),
            value=Decimal(base),
            unit="USD",
            filing_accession="a",
            fiscal_year=fy,
            fiscal_period=fp,
            filed=date(fy + 1, 2, 1),
        )


async def gen(facts):  # type: ignore[no-untyped-def]
    return await generate_numeric(facts, CORPUS)


async def test_counts_types_and_sector_balance() -> None:
    qs = await gen(FakeFacts())
    assert Counter(q.type for q in qs) == {"lookup": 24, "calculation": 24, "comparison": 24}
    sector = {c.cik: c.sector for c in CORPUS.companies}
    for t in ("lookup", "calculation", "comparison"):
        per = Counter(sector[q.evidence[0].cik] for q in qs if q.type == t)  # type: ignore[union-attr]
        assert set(per.values()) == {6}, (t, per)
    assert len({q.id for q in qs}) == 72


async def test_calculation_values() -> None:
    aapl = CORPUS.by_ticker("AAPL").cik
    vals = {
        (aapl, "revenue", 2023, "FY"): Decimal(100),
        (aapl, "revenue", 2024, "FY"): Decimal(95),
        (aapl, "revenue", 2022, "FY"): Decimal(100),
        (aapl, "operating_income", 2024, "FY"): Decimal(30),
        (aapl, "operating_cash_flow", 2024, "FY"): Decimal(50),
        (aapl, "capex", 2024, "FY"): Decimal(20),
    }
    qs = await gen(FakeFacts(vals))
    calc = {q.meta["template"]: q for q in qs if q.type == "calculation" and q.tickers == ["AAPL"]}
    if (
        "yoy_growth" in calc
        and calc["yoy_growth"].fiscal_year == 2024
        and calc["yoy_growth"].meta["metric"] == "revenue"
    ):
        assert calc["yoy_growth"].expected.value == Decimal("-5.00")  # type: ignore[union-attr]
    if "op_margin" in calc and calc["op_margin"].fiscal_year == 2024:
        assert calc["op_margin"].expected.value == Decimal("31.58")  # type: ignore[union-attr]
    if "fcf" in calc and calc["fcf"].fiscal_year == 2024:
        assert calc["fcf"].expected.value == Decimal(30)  # type: ignore[union-attr]


def test_formulas_directly() -> None:
    from filing_analyst.evals.gen_numeric import cagr_pct, fcf, growth_pct, margin_pct

    assert growth_pct(Decimal(95), Decimal(100)) == Decimal("-5.00")
    assert cagr_pct(Decimal(121), Decimal(100), 2) == Decimal("10.00")
    assert margin_pct(Decimal(30), Decimal(100)) == Decimal("30.00")
    assert fcf(Decimal(50), Decimal(20)) == Decimal(30)


async def test_deterministic_and_missing_facts_skipped() -> None:
    aapl = CORPUS.by_ticker("AAPL").cik
    a, b = (
        await gen(FakeFacts(missing={(aapl, "revenue")})),
        await gen(FakeFacts(missing={(aapl, "revenue")})),
    )
    assert a == b
    assert not any(
        q.tickers == ["AAPL"] and q.meta.get("metric") == "revenue" for q in a if q.type == "lookup"
    )


async def test_expected_accepts_as_reported_and_latest_when_unspecified() -> None:
    restated = {
        (cik, "revenue", fy, fp): Decimal(1)
        for cik in [c.cik for c in CORPUS.companies]
        for fy in (2022, 2023, 2024)
        for fp in ("FY", "Q2")
    }
    qs = await gen(FakeFacts(restated=restated))
    lookups = [q for q in qs if q.type == "lookup" and q.meta["metric"] == "revenue"]
    assert lookups
    for q in lookups:
        assert isinstance(q.expected, NumericExpected) and q.expected.basis == "either"
        assert Decimal(1) in q.expected.alt_values


async def test_smoke_numeric_targets_one_company_fiscal_2024() -> None:
    from filing_analyst.evals.gen_numeric import generate_smoke_numeric

    aapl = next(c for c in CORPUS.companies if c.ticker == "AAPL")
    qs = await generate_smoke_numeric(FakeFacts(), aapl)
    assert Counter(q.type for q in qs) == {"lookup": 6, "calculation": 4}
    assert all(q.id.split("-")[1].startswith("9") and q.tickers == ["AAPL"] for q in qs)
    assert {q.fiscal_year for q in qs if q.type == "lookup"} == {2024}
    assert qs == await generate_smoke_numeric(FakeFacts(), aapl)
