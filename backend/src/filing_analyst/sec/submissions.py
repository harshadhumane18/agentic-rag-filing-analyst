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


RECENT_10KS = 5


def fiscal_year_offset(companyfacts: dict[str, Any], fye: str) -> int:
    """The company's own fiscal-year label minus the computed year, from its 10-K facts.

    For each 10-K, the annual period ending latest is the report's own year; its filing-level
    `fy` is the company's label for that year. Only the most recent RECENT_10KS reports vote
    (TJX switched convention in 2022 and its older years would outvote the current one); the
    most common difference wins, ties going to the most recent report (0 if none).
    """
    from collections import Counter
    from datetime import date as _date

    from filing_analyst.fiscal import fiscal_year_for

    current: dict[str, tuple[str, int]] = {}
    for concepts in companyfacts.get("facts", {}).values():
        for spec in concepts.values():
            for entries in spec.get("units", {}).values():
                for e in entries:
                    if e.get("form") != "10-K" or e.get("fp") != "FY" or not e.get("start"):
                        continue
                    days = (_date.fromisoformat(e["end"]) - _date.fromisoformat(e["start"])).days
                    if 350 <= days <= 380 and e["end"] > current.get(e["accn"], ("", 0))[0]:
                        current[e["accn"]] = (e["end"], int(e["fy"]))
    recent = sorted(current.values(), reverse=True)[:RECENT_10KS]
    diffs = [fy - fiscal_year_for(_date.fromisoformat(end), fye) for end, fy in recent]
    if not diffs:
        return 0
    counts = Counter(diffs)
    return max(counts, key=lambda d: (counts[d], -diffs.index(d)))


async def resolve_companies(
    client: EdgarClient, tickers: dict[str, list[str]], overrides: dict[str, str] | None = None
) -> list[Company]:
    """Resolve ticker → CIK/name/FYE from SEC (never typed by hand)."""
    index = await client.get_json(TICKERS_URL, ttl_s=DAY_S)
    by_ticker = {row["ticker"].upper(): row for row in index.values()}
    out: list[Company] = []
    for sector, symbols in tickers.items():
        for ticker in symbols:
            if overrides and ticker.upper() in overrides:  # e.g. a ticker moved to a new holdco
                cik = overrides[ticker.upper()]
            else:
                row = by_ticker.get(ticker.upper())
                if row is None:
                    raise KeyError(f"ticker {ticker} not found in SEC company_tickers.json")
                cik = f"{int(row['cik_str']):010d}"
            name, fye = await company_profile(client, cik)
            offset = fiscal_year_offset(await client.get_json(companyfacts_url(cik)), fye)
            out.append(
                Company(
                    ticker=ticker.upper(),
                    cik=cik,
                    name=name,
                    sector=sector,
                    fiscal_year_end=fye,
                    fiscal_year_offset=offset,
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
