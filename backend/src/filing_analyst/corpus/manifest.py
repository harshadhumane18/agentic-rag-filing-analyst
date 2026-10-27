"""Corpus manifest (which companies/forms/years) and the metric → XBRL concept map."""

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

Sector = Literal["big_tech", "banks", "retail", "energy", "other"]  # other: added by approval
CORPUS_FORMS = frozenset({"10-K", "10-Q", "10-K/A", "10-Q/A"})
CORPUS_FISCAL_YEARS = range(2022, 2025)

ConceptMap = dict[str, list[str]]


class Company(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    ticker: str = Field(pattern=r"^[A-Z.]{1,6}$")
    cik: str = Field(pattern=r"^\d{10}$")
    name: str
    sector: Sector
    fiscal_year_end: str = Field(pattern=r"^(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])$")
    # company's own fiscal-year label minus the computed one (-1 for "named after start year")
    fiscal_year_offset: int = Field(default=0, ge=-1, le=1)


class Corpus(BaseModel):
    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    companies: list[Company]
    forms: frozenset[str] = CORPUS_FORMS
    fiscal_years: range = CORPUS_FISCAL_YEARS

    def by_ticker(self, ticker: str) -> Company:
        for c in self.companies:
            if c.ticker == ticker.upper():
                return c
        raise KeyError(ticker)


def load_corpus(path: Path) -> Corpus:
    raw = yaml.safe_load(path.read_text())
    companies = [Company.model_validate(row) for row in raw["companies"]]
    for attr in ("ticker", "cik"):
        values = [getattr(c, attr) for c in companies]
        if len(values) != len(set(values)):
            raise ValueError(f"duplicate {attr} in corpus manifest")
    return Corpus(companies=companies)


def load_concepts(path: Path) -> ConceptMap:
    raw = yaml.safe_load(path.read_text())
    concepts: ConceptMap = {str(k): [str(c) for c in v] for k, v in raw.items()}
    empty = [k for k, v in concepts.items() if not v]
    if empty:
        raise ValueError(f"metrics without concepts: {empty}")
    return concepts
