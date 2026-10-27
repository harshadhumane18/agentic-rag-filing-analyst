"""Is a company in the corpus, a valid SEC registrant we haven't ingested, or unknown? (spec 8.2)

The agent checks this before answering about a company: it never answers a question about an
uncovered company from guesswork. A registrant that isn't ingested gets an `ingest_company`
proposal (approval-gated); an unknown name is an abstention.
"""

import re
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from filing_analyst.db.tenant import tenant_session
from filing_analyst.retrieval.filters import ALIASES
from filing_analyst.sec.submissions import DAY_S, TICKERS_URL

# unverified: not in the corpus and SEC couldn't be consulted; the agent proceeds and lets
# retrieval decide, rather than refusing a company it merely failed to recognise.
CoverageStatus = Literal["in_corpus", "registrant_not_ingested", "unknown", "unverified"]
IN_CORPUS = text("select ticker::text, cik, name from companies")
_SUFFIXES = re.compile(
    r"\b(the|incorporated|inc|corporation|corp|company|co|ltd|limited|plc|holdings|group|"
    r"companies|com|de|nv|n v|sa)\b"
)


def normalize_name(name: str) -> str:
    """'JPMorgan Chase & Co.' / 'JPMORGAN CHASE & CO' -> 'jpmorgan chase'; 'Amazon.com' ->
    'amazon'."""
    s = re.sub(r"[^a-z0-9 ]+", " ", name.lower())
    return " ".join(_SUFFIXES.sub(" ", s).split())


class JsonSource(Protocol):
    async def get_json(self, url: str, *, ttl_s: float | None = None) -> Any: ...


@dataclass(frozen=True)
class CoverageResult:
    status: CoverageStatus
    ticker: str | None = None
    cik: str | None = None
    name: str | None = None


class Coverage:
    def __init__(self, sm: async_sessionmaker[AsyncSession], sec: JsonSource | None) -> None:
        self._sm, self._sec = sm, sec

    async def resolve(self, name_or_ticker: str) -> CoverageResult:
        q = name_or_ticker.strip()
        key = q.upper()
        async with tenant_session(self._sm, tenant_id=None, user_id=None) as s:
            rows = (await s.execute(IN_CORPUS)).all()
        wanted = normalize_name(q)
        for r in rows:
            names = {
                normalize_name(r.name),
                *(normalize_name(a) for a in ALIASES.get(r.ticker, ())),
            }
            if key == r.ticker.upper() or (wanted and wanted in names):
                return CoverageResult("in_corpus", r.ticker, r.cik, r.name)
        if self._sec is None:
            return CoverageResult("unverified")
        index = await self._sec.get_json(TICKERS_URL, ttl_s=DAY_S)
        for row in index.values():
            title = str(row["title"]).lower()
            if (
                key == str(row["ticker"]).upper()
                or title in (q.lower(),)
                or title.startswith(q.lower() + " ")
            ):  # "Ford" matches "FORD MOTOR CO"
                cik = f"{int(row['cik_str']):010d}"
                return CoverageResult(
                    "registrant_not_ingested", row["ticker"].upper(), cik, row["title"]
                )
        return CoverageResult("unknown")
