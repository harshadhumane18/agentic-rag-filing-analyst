"""What a claim says besides its digits: which metric, which year, which direction, which scale.

The numeric verifier uses these to reject a claim whose number matches the evidence but whose
meaning doesn't ("net income was $391.0B" citing revenue; "fell to" with nothing that fell).
Deliberately lexical and conservative: when a claim names nothing, nothing is checked.
"""

import re
from decimal import Decimal
from typing import Literal

Direction = Literal["up", "down"]

# Metric names as analysts write them, per get_financial_fact metric. Longest phrases are matched
# first and blanked, so "gross profit" never also counts as "profit".
METRIC_PHRASES: dict[str, tuple[str, ...]] = {
    "revenue": (
        "revenue",
        "revenues",
        "net sales",
        "total net sales",
        "sales",
        "net revenue",
        "total net revenue",
        "total revenue",
    ),
    "net_income": ("net income", "net earnings", "net loss", "net profit", "profit"),
    "operating_income": (
        "operating income",
        "operating profit",
        "income from operations",
        "operating loss",
    ),
    "gross_profit": ("gross profit",),
    "eps_diluted": (
        "eps",
        "earnings per share",
        "diluted eps",
        "diluted earnings per share",
        "earnings per diluted share",
        "net income per share",
        "net income per diluted share",
        "per diluted share",
        "per basic share",
        "per share",
    ),
    "total_assets": ("total assets", "assets"),
    "total_liabilities": ("total liabilities", "liabilities"),
    "stockholders_equity": (
        "stockholders' equity",
        "shareholders' equity",
        "stockholders equity",
        "shareholders equity",
        "total equity",
    ),
    "operating_cash_flow": (
        "operating cash flow",
        "cash from operations",
        "cash flow from operations",
        "cash provided by operating activities",
        "net cash provided by operating activities",
    ),
    "capex": (
        "capital expenditures",
        "capital expenditure",
        "capex",
        "purchases of property and equipment",
        "purchases of property, plant and equipment",
    ),
    "net_interest_income": ("net interest income", "nii"),
    "shares_outstanding": ("shares outstanding", "outstanding shares", "common shares outstanding"),
}
_PHRASES = sorted(
    ((p, m) for m, ps in METRIC_PHRASES.items() for p in ps), key=lambda pm: -len(pm[0])
)

_FISCAL = re.compile(r"\b(?:fiscal\s+(?:year\s+)?|FY\s?'?)(\d{4}|\d{2})\b", re.I)
_YEAR = re.compile(r"(?<![\d,.$])\b((?:19|20)\d{2})\b(?![\d,])")

# Change over time only: comparatives ("higher than") and "up"/"down" ("up to") are excluded.
_DOWN = re.compile(
    # verb forms only: "contracts" (agreements) and "falls within" aren't changes
    r"\b(?:fell|declin(?:ed|es?|ing)|decreas(?:ed|es?|ing)|dropp?(?:ed|s)?"
    r"|shrank|shrinks?|contracted)\b",
    re.I,
)
_UP = re.compile(
    r"\b(?:rose|rises?|grew|grows?|increas(?:ed|es?|ing)|climb(?:ed|s)?"
    r"|expand(?:ed|s)?)\b",
    re.I,
)

# Questions whose answer is a computed value (ratio, change, difference), not a reported figure
_COMPUTE = re.compile(
    r"\bmargins?\b|\bgrowth\b|\bgr[eo]w\b|\bgrown\b|percent|per cent|%|\bby how much\b"
    r"|how much (?:more|less|higher|lower|larger|smaller)\b|\bratio\b|\bcagr\b|\bdifference\b"
    r"|free cash flow|\bchanged? (?:in|from)\b|\b(?:increase|decrease)d? by\b",
    re.I,
)
# "(scale: millions; USD)" is the header ingest writes on every table chunk (ingest/tables.py);
# "in millions" covers prose captions
_HEADER = re.compile(
    r"\(scale:\s*(thousands|millions|billions)\b|\bin\s+(thousands|millions|billions)\b", re.I
)
_HEADER_SCALE = {"thousands": 10**3, "millions": 10**6, "billions": 10**9}


def metrics_named(text: str) -> set[str]:
    rest, out = text.lower(), set()
    for phrase, metric in _PHRASES:
        pattern = re.compile(rf"(?<![\w']){re.escape(phrase)}(?![\w'])")
        if pattern.search(rest):
            out.add(metric)
            rest = pattern.sub(" ", rest)
    return out


def years_named(text: str) -> set[int]:
    years = {int(y) if len(y) == 4 else 2000 + int(y) for y in _FISCAL.findall(text)}
    return years | {int(y) for y in _YEAR.findall(_FISCAL.sub(" ", text))}


def directions(text: str) -> set[Direction]:
    out: set[Direction] = set()
    if _UP.search(text):
        out.add("up")
    if _DOWN.search(text):
        out.add("down")
    return out


def direction(text: str) -> Direction | None:
    """The one direction a claim asserts; None when it asserts none (or both, e.g. "revenue rose
    while margins fell", where no single sign can be checked)."""
    found = directions(text)
    return next(iter(found)) if len(found) == 1 else None


def table_scales(chunk_text: str) -> tuple[Decimal, ...]:
    """Scales a filing passage's bare numbers may be read at: the table header's unit only.
    Per-share cells sit unscaled inside "in millions, except per share" tables, so 1 is kept."""
    m = _HEADER.search(chunk_text[:600])
    if m is None:
        return (Decimal(1),)
    word = (m.group(1) or m.group(2)).lower()
    return (Decimal(1), Decimal(_HEADER_SCALE[word]))


def asks_for_computation(question: str) -> bool:
    return bool(_COMPUTE.search(question))
