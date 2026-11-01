"""M1 review fixes: retail fiscal-year naming (#2), instant labels (#3), XOM CIK + completeness (#1)."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
import respx

from filing_analyst.corpus.manifest import Company
from filing_analyst.fiscal import filing_fiscal, fiscal_period_for, fiscal_year_for
from filing_analyst.sec.client import EdgarClient
from filing_analyst.sec.submissions import fiscal_year_offset, resolve_companies
from filing_analyst.xbrl.facts import parse_companyfacts
from tests.fixtures_util import load_json
from tests.unit.sec.test_client import UA, FakeTime
from tests.unit.sec.test_submissions import submissions

AAPL = Company(
    ticker="AAPL", cik="0000320193", name="Apple", sector="big_tech", fiscal_year_end="0926"
)


def test_offset_applies_to_years_and_periods() -> None:
    # Home Depot names the year ending 2024-01-28 "fiscal 2023" (offset -1)
    assert fiscal_year_for(date(2024, 1, 28), "0131", offset=-1) == 2023
    assert fiscal_period_for(date(2023, 1, 30), date(2024, 1, 28), "0131", offset=-1) == (
        2023,
        "FY",
    )
    assert fiscal_period_for(date(2023, 1, 30), date(2023, 4, 30), "0131", offset=-1) == (
        2023,
        "Q1",
    )
    assert filing_fiscal(None, date(2024, 1, 28), "10-K", "0131", offset=-1) == (2023, "FY")


def test_instants_at_period_ends_get_period_labels() -> None:
    assert fiscal_period_for(None, date(2024, 9, 28), "0926") == (2024, "FY")
    assert fiscal_period_for(None, date(2023, 12, 30), "0926") == (2024, "Q1")
    assert fiscal_period_for(None, date(2024, 10, 18), "0926") == (2025, "I")  # cover-page date


def test_balance_sheet_lookup_label_is_fiscal_year_end() -> None:
    rows = parse_companyfacts(load_json("companyfacts_aapl.json"), AAPL).rows
    fy24 = {
        r.value
        for r in rows
        if r.concept == "Assets" and (r.fiscal_year, r.fiscal_period) == (2024, "FY")
    }
    assert fy24 == {Decimal(364980000000)}


def test_fiscal_year_offset_from_companyfacts() -> None:
    def fact(end: str, fy: int) -> dict[str, object]:
        return {
            "start": f"{int(end[:4]) - 1}{end[4:]}",
            "end": end,
            "val": 1,
            "accn": f"a{fy}",
            "fy": fy,
            "fp": "FY",
            "form": "10-K",
            "filed": end,
        }

    body = {
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            fact("2023-01-29", 2022),
                            fact("2024-01-28", 2023),
                            fact("2025-02-02", 2024),
                        ]
                    }
                }
            }
        }
    }
    assert fiscal_year_offset(body, "0131") == -1
    assert fiscal_year_offset({"facts": {}}, "0131") == 0


@respx.mock
async def test_cik_override_resolves_predecessor(tmp_path: Path) -> None:
    respx.get("https://www.sec.gov/files/company_tickers.json").mock(
        return_value=httpx.Response(
            200,
            json={"0": {"cik_str": 2115436, "ticker": "XOM", "title": "ExxonMobil Holdings Corp"}},
        )
    )
    respx.get("https://data.sec.gov/submissions/CIK0000034088.json").mock(
        return_value=httpx.Response(200, json=submissions([], []) | {"name": "EXXON MOBIL CORP"})
    )
    respx.get("https://data.sec.gov/api/xbrl/companyfacts/CIK0000034088.json").mock(
        return_value=httpx.Response(200, json={"facts": {}})
    )
    t = FakeTime()
    c = EdgarClient(UA, 10.0, tmp_path, sleep=t.sleep, clock=t.clock)
    (co,) = await resolve_companies(c, {"energy": ["XOM"]}, overrides={"XOM": "0000034088"})
    assert (co.cik, co.name, co.fiscal_year_offset) == ("0000034088", "EXXON MOBIL CORP", 0)


def _history(pairs: list[tuple[str, int]]) -> dict[str, object]:
    entries = [
        {
            "start": f"{int(end[:4]) - 1}{end[4:]}",
            "end": end,
            "val": 1,
            "accn": f"a{end}",
            "fy": fy,
            "fp": "FY",
            "form": "10-K",
            "filed": end,
        }
        for end, fy in pairs
    ]
    return {"facts": {"us-gaap": {"Revenues": {"units": {"USD": entries}}}}}


def test_offset_follows_recent_convention_not_full_history() -> None:
    # TJX: labelled years by their start until FY ending Jan 2022, by their end since then.
    old = [(f"{y}-01-30", y - 1) for y in range(2010, 2021)]
    recent = [(f"{y}-01-30", y) for y in range(2022, 2027)]
    assert fiscal_year_offset(_history(old + recent), "0130") == 0


def test_offset_majority_of_recent_years_when_filer_is_inconsistent() -> None:
    # Kroger's 10-K fy tags: 2021, 2022, 2024 (!), 2025 (!), 2025 for years ending 2022..2026.
    kr = [("2022-01-29", 2021), ("2023-01-28", 2022), ("2024-02-03", 2024)]
    kr += [("2025-02-01", 2025), ("2026-01-31", 2025)]
    assert fiscal_year_offset(_history(kr), "0130") == -1
