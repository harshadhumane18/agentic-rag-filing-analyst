"""EDGAR company submissions: filing listings (incl. older pages) and company profiles."""

from dataclasses import dataclass
from datetime import date
from typing import Any

from filing_analyst.corpus.manifest import Company, Sector
from filing_analyst.sec.client import EdgarClient

DAY_S = 86_400
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"


def submissions_url(cik: str) -> str:
    return f"https://data.sec.gov/submissions/CIK{cik}.json"


def companyfacts_url(cik: str) -> str:
    return f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"


def document_url(cik: str, accession: str, primary_document: str) -> str:
    return (
        f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
        f"{accession.replace('-', '')}/{primary_document}"
    )


@dataclass(frozen=True)
class FilingRef:
    accession: str
    form: str
    filing_date: date
    report_date: date
    primary_document: str
    is_amendment: bool


def _rows(cols: dict[str, list[Any]]) -> list[dict[str, Any]]:
    keys = ("accessionNumber", "form", "filingDate", "reportDate", "primaryDocument")
    return [
        dict(zip(keys, values, strict=True))
        for values in zip(*(cols[k] for k in keys), strict=True)
    ]


async def list_filings(client: EdgarClient, cik: str, forms: frozenset[str]) -> list[FilingRef]:
    data = await client.get_json(submissions_url(cik), ttl_s=DAY_S)
    rows = _rows(data["filings"]["recent"])
    # Large filers overflow `recent`; older filings live in paginated files[] (never skip them).
    for page in data["filings"].get("files", []):
        rows += _rows(
            await client.get_json(f"https://data.sec.gov/submissions/{page['name']}", ttl_s=DAY_S)
        )
    refs: dict[str, FilingRef] = {}
    for r in rows:
        if r["form"] not in forms or r["accessionNumber"] in refs:
            continue
        filed = date.fromisoformat(r["filingDate"])
        refs[r["accessionNumber"]] = FilingRef(
            accession=r["accessionNumber"],
            form=r["form"],
            filing_date=filed,
            report_date=date.fromisoformat(r["reportDate"]) if r["reportDate"] else filed,
            primary_document=r["primaryDocument"],
            is_amendment=r["form"].endswith("/A"),
        )
    return sorted(refs.values(), key=lambda f: (f.filing_date, f.accession))


async def company_profile(client: EdgarClient, cik: str) -> tuple[str, str]:
    data = await client.get_json(submissions_url(cik), ttl_s=DAY_S)
    return str(data["name"]), str(data["fiscalYearEnd"])


async def resolve_companies(client: EdgarClient, tickers: dict[str, list[str]]) -> list[Company]:
    """Resolve ticker → CIK/name/FYE from SEC (never typed by hand)."""
    index = await client.get_json(TICKERS_URL, ttl_s=DAY_S)
    by_ticker = {row["ticker"].upper(): row for row in index.values()}
    out: list[Company] = []
    for sector, symbols in tickers.items():
        for ticker in symbols:
            row = by_ticker.get(ticker.upper())
            if row is None:
                raise KeyError(f"ticker {ticker} not found in SEC company_tickers.json")
            cik = f"{int(row['cik_str']):010d}"
            name, fye = await company_profile(client, cik)
            out.append(
                Company(
                    ticker=ticker.upper(),
                    cik=cik,
                    name=name,
                    sector=sector,
                    fiscal_year_end=fye,
                )
            )
    return out


__all__ = [
    "FilingRef",
    "Sector",
    "companyfacts_url",
    "document_url",
    "list_filings",
    "resolve_companies",
    "submissions_url",
]
