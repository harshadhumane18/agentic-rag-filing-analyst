"""Deterministic metadata filters from a question: companies, fiscal years/periods, sections.

LLM-free on purpose: free, fast, testable. Tickers that are also ordinary words or common
abbreviations (C, MS, HD, LOW, COST, KR, DG, USB) only count with market/filing context
("C's", "C 2024 10-K", "ticker MS") or via a company-name alias.
"""

import re

from filing_analyst.corpus.manifest import Company
from filing_analyst.retrieval.types import Filters

AMBIGUOUS = frozenset({"C", "MS", "HD", "LOW", "COST", "KR", "DG", "USB"})
# Hand-curated name aliases (lower-case); tickers come from the manifest.
ALIASES: dict[str, tuple[str, ...]] = {
    "AAPL": ("apple",),
    "MSFT": ("microsoft",),
    "NVDA": ("nvidia",),
    "GOOGL": ("alphabet", "google"),
    "AMZN": ("amazon",),
    "META": ("meta platforms", "facebook"),
    "ORCL": ("oracle",),
    "CSCO": ("cisco",),
    "JPM": ("jpmorgan", "jp morgan", "j.p. morgan"),
    "BAC": ("bank of america", "bofa"),
    "C": ("citigroup", "citi"),
    "WFC": ("wells fargo",),
    "GS": ("goldman sachs", "goldman"),
    "MS": ("morgan stanley",),
    "USB": ("u.s. bancorp", "us bancorp"),
    "PNC": ("pnc",),
    "WMT": ("walmart",),
    "COST": ("costco",),
    "TGT": ("target corporation", "target corp"),
    "HD": ("home depot",),
    "LOW": ("lowe's", "lowe’s", "lowes"),
    "TJX": ("tjx",),
    "DG": ("dollar general",),
    "KR": ("kroger",),
    "XOM": ("exxon", "exxonmobil"),
    "CVX": ("chevron",),
    "COP": ("conocophillips",),
    "SLB": ("schlumberger", "slb"),
    "EOG": ("eog",),
    "OXY": ("occidental",),
    "PSX": ("phillips 66",),
    "MPC": ("marathon petroleum",),
}
SECTIONS: dict[str, frozenset[str]] = {
    "risk factor": frozenset({"1A", "II-1A"}),
    "md&a": frozenset({"7", "I-2"}),
    "management's discussion": frozenset({"7", "I-2"}),
    "management’s discussion": frozenset({"7", "I-2"}),
    "legal proceeding": frozenset({"3", "II-1"}),
    "cybersecurity": frozenset({"1C"}),
    "market risk": frozenset({"7A", "I-3"}),
    "controls and procedures": frozenset({"9A", "I-4"}),
}
_TICKER = re.compile(r"\b[A-Z]{1,5}\b")
_CONTEXT_AFTER = re.compile(
    r"^(?:['’]s\b|\s+(?:stock|shares|inc\b|corp\b|\d{4}|fy|fiscal|10-[kq]|q[1-4]))", re.I
)
_CONTEXT_BEFORE = re.compile(r"(?:ticker|nyse:|nasdaq:)\s*$", re.I)
_YEAR = re.compile(r"(?<!\d)(20\d\d)(?!\d)")
_QUARTER = re.compile(r"\bq([1-4])\b", re.I)
_QUARTER_WORDS = {"first": "Q1", "second": "Q2", "third": "Q3", "fourth": "Q4"}


def extract_filters(text: str, companies: list[Company]) -> Filters:
    tickers: set[str] = set()
    known = {c.ticker for c in companies}
    for m in _TICKER.finditer(text):
        t = m.group(0)
        if t not in known:
            continue
        if (
            t not in AMBIGUOUS
            or _CONTEXT_AFTER.match(text[m.end() : m.end() + 14])
            or _CONTEXT_BEFORE.search(text[max(0, m.start() - 12) : m.start()])
        ):
            tickers.add(t)
    lower = text.lower()
    for t, aliases in ALIASES.items():
        if t in known and any(re.search(rf"(?<!\w){re.escape(a)}(?!\w)", lower) for a in aliases):
            tickers.add(t)
    periods = {f"Q{q}" for q in _QUARTER.findall(text)}
    periods |= {p for w, p in _QUARTER_WORDS.items() if re.search(rf"\b{w}\s+quarter\b", lower)}
    if re.search(r"\b(annual|full[- ]year)\b", lower):
        periods.add("FY")
    sections: set[str] = set()
    for phrase, keys in SECTIONS.items():
        if phrase in lower:
            sections |= keys
    forms = {
        f for f, pat in (("10-K", r"\b10-k\b"), ("10-Q", r"\b10-q\b")) if re.search(pat, lower)
    }
    return Filters(
        tickers=frozenset(tickers),
        fiscal_years=frozenset(int(y) for y in _YEAR.findall(text)),
        fiscal_periods=frozenset(periods),
        forms=frozenset(forms),
        section_keys=frozenset(sections),
    )
