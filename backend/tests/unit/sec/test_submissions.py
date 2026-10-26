from datetime import date
from pathlib import Path
from typing import Any

import httpx
import respx

from filing_analyst.sec.client import EdgarClient
from filing_analyst.sec.submissions import (
    company_profile,
    document_url,
    list_filings,
    resolve_companies,
)
from tests.unit.sec.test_client import UA, FakeTime

FORMS = frozenset({"10-K", "10-Q", "10-K/A", "10-Q/A"})


def cols(rows: list[tuple[str, str, str, str, str]]) -> dict[str, list[str]]:
    return {
        "accessionNumber": [r[0] for r in rows],
        "form": [r[1] for r in rows],
        "filingDate": [r[2] for r in rows],
        "reportDate": [r[3] for r in rows],
        "primaryDocument": [r[4] for r in rows],
    }


def submissions(recent: list[Any], pages: list[str]) -> dict[str, Any]:
    return {
        "cik": "19617",
        "name": "JPMorgan Chase & Co",
        "fiscalYearEnd": "1231",
        "filings": {"recent": cols(recent), "files": [{"name": n} for n in pages]},
    }


def client(tmp_path: Path) -> EdgarClient:
    t = FakeTime()
    return EdgarClient(UA, 10.0, tmp_path, sleep=t.sleep, clock=t.clock)


@respx.mock
async def test_submissions_follow_older_pages(tmp_path: Path) -> None:
    respx.get("https://data.sec.gov/submissions/CIK0000019617.json").mock(
        return_value=httpx.Response(
            200,
            json=submissions(
                [
                    ("a-24", "10-K", "2025-02-14", "2024-12-31", "k24.htm"),
                    ("a-8k", "8-K", "2025-01-15", "", "x.htm"),
                ],
                ["CIK0000019617-submissions-001.json"],
            ),
        )
    )
    respx.get("https://data.sec.gov/submissions/CIK0000019617-submissions-001.json").mock(
        return_value=httpx.Response(
            200,
            json=cols(
                [
                    ("a-22", "10-K", "2023-02-21", "2022-12-31", "k22.htm"),
                    ("a-24", "10-K", "2025-02-14", "2024-12-31", "k24.htm"),
                ]
            ),
        )
    )
    refs = await list_filings(client(tmp_path), "0000019617", FORMS)
    assert [r.accession for r in refs] == ["a-22", "a-24"]
    assert refs[0].report_date == date(2022, 12, 31) and refs[0].primary_document == "k22.htm"


@respx.mock
async def test_list_filings_filters_forms_and_marks_amendments(tmp_path: Path) -> None:
    respx.get("https://data.sec.gov/submissions/CIK0000019617.json").mock(
        return_value=httpx.Response(
            200,
            json=submissions(
                [
                    ("q", "10-Q", "2024-11-01", "2024-09-30", "q.htm"),
                    ("ka", "10-K/A", "2024-04-01", "2023-12-31", "ka.htm"),
                    ("p", "DEF 14A", "2024-04-01", "", "p.htm"),
                ],
                [],
            ),
        )
    )
    refs = await list_filings(client(tmp_path), "0000019617", FORMS)
    assert [(r.accession, r.is_amendment) for r in refs] == [("ka", True), ("q", False)]


@respx.mock
async def test_company_profile_and_resolve_companies(tmp_path: Path) -> None:
    respx.get("https://www.sec.gov/files/company_tickers.json").mock(
        return_value=httpx.Response(
            200, json={"0": {"cik_str": 19617, "ticker": "JPM", "title": "JPMORGAN CHASE & CO"}}
        )
    )
    respx.get("https://data.sec.gov/submissions/CIK0000019617.json").mock(
        return_value=httpx.Response(200, json=submissions([], []))
    )
    respx.get("https://data.sec.gov/api/xbrl/companyfacts/CIK0000019617.json").mock(
        return_value=httpx.Response(200, json={"facts": {}})
    )
    c = client(tmp_path)
    assert (await company_profile(c, "0000019617")) == ("JPMorgan Chase & Co", "1231")
    (co,) = await resolve_companies(c, {"banks": ["JPM"]})
    assert (co.ticker, co.cik, co.sector, co.fiscal_year_end) == (
        "JPM",
        "0000019617",
        "banks",
        "1231",
    )


def test_document_url() -> None:
    assert document_url("0000320193", "0000320193-24-000123", "aapl-20240928.htm") == (
        "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm"
    )
