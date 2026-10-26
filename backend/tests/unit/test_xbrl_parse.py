from decimal import Decimal

from filing_analyst.corpus.manifest import Company
from filing_analyst.xbrl.facts import parse_companyfacts
from tests.fixtures_util import load_json

AAPL = Company(
    ticker="AAPL", cik="0000320193", name="Apple Inc.", sector="big_tech", fiscal_year_end="0926"
)
REV = "RevenueFromContractWithCustomerExcludingAssessedTax"


def rows():  # type: ignore[no-untyped-def]
    return parse_companyfacts(load_json("companyfacts_aapl.json"), AAPL).rows


def test_parse_aapl_revenue_fy2024() -> None:
    fy24 = [
        r for r in rows() if r.concept == REV and (r.fiscal_year, r.fiscal_period) == (2024, "FY")
    ]
    assert {r.value for r in fy24} == {Decimal(391035000000)}
    assert all(r.taxonomy == "us-gaap" and r.unit == "USD" and r.cik == AAPL.cik for r in fy24)


def test_fiscal_fields_come_from_period_not_filing() -> None:
    comparative = [
        r
        for r in rows()
        if r.concept == REV
        and r.accession == "0000320193-24-000123"
        and r.period_end.isoformat() == "2022-09-24"
    ]
    assert (
        comparative and comparative[0].fiscal_year == 2022 and comparative[0].fiscal_period == "FY"
    )


def test_quarters_and_instants_present() -> None:
    labels = {(r.fiscal_period) for r in rows()}
    assert {"FY", "Q1", "I"} <= labels


def test_irregular_durations_skipped_and_counted() -> None:
    body = {
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            {
                                "start": "2024-01-01",
                                "end": "2024-02-15",
                                "val": 1,
                                "accn": "a",
                                "form": "10-Q",
                                "filed": "2024-03-01",
                            }
                        ]
                    }
                }
            }
        }
    }
    parsed = parse_companyfacts(body, AAPL)
    assert parsed.rows == [] and parsed.skipped == 1
