"""Pull numbers out of answer prose and compare them to expected values, unit- and scale-aware.

"$391.0 billion", "$391,035 million" and "391.035B" all equal 391,035,000,000 USD;
"(3.2)%" is -3.2 percent; "$6.08 per share" is a per-share amount; "2.3x" is a ratio.
"""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from filing_analyst.evals.golden import NumericExpected

_SCALES = {
    "trillion": 10**12,
    "billion": 10**9,
    "bn": 10**9,
    "b": 10**9,
    "million": 10**6,
    "mm": 10**6,
    "m": 10**6,
    "thousand": 10**3,
    "k": 10**3,
}
_NUM = re.compile(
    r"(?P<neg>\()?\s*(?P<cur>\$)?\s*"
    r"(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"\s*(?P<close>\))?"
    r"\s*(?P<scale>trillion|billion|million|thousand|bn\b|mm\b|b\b|m\b|k\b)?"
    r"\s*(?P<pct>%|percent\b|per\s*cent\b|percentage\s+points?\b|pp\b)?"
    r"(?P<x>x\b)?"
    r"(?P<ps>\s*per\s+(?:diluted\s+|basic\s+)?share)?",
    re.I,
)
PERCENT_TOLERANCE_PP = Decimal("0.1")
RELATIVE_TOLERANCE = Decimal("0.005")


@dataclass(frozen=True)
class ParsedNumber:
    value: Decimal
    unit: str | None  # USD | USD/share | percent | ratio | None (bare number)


def extract_numbers(text: str) -> list[ParsedNumber]:
    out: list[ParsedNumber] = []
    for m in _NUM.finditer(text):
        try:
            value = Decimal(m.group("num").replace(",", ""))
        except InvalidOperation:
            continue
        if m.group("neg") and m.group("close"):
            value = -value
        if m.group("scale"):
            value *= _SCALES[m.group("scale").lower()]
        if m.group("pct"):
            unit: str | None = "percent"
        elif m.group("ps"):
            unit = "USD/share"
        elif m.group("x"):
            unit = "ratio"
        elif m.group("cur") or m.group("scale"):
            unit = "USD"
        else:
            unit = None
        out.append(ParsedNumber(value, unit))
    return out


def written_numbers(text: str) -> list[Decimal]:
    """Figures as written, before scale words ("$391.0 billion" -> 391.0; "(1,234)" -> -1234)."""
    out = []
    for m in _NUM.finditer(text):
        try:
            value = Decimal(m.group("num").replace(",", ""))
        except InvalidOperation:
            continue
        out.append(-value if m.group("neg") and m.group("close") else value)
    return out


def mask_numbers(text: str) -> str:
    """Every figure (with its currency, scale and unit words) replaced by "X"."""

    def one(m: re.Match[str]) -> str:
        whole = m.group(0)
        return whole[: len(whole) - len(whole.lstrip())] + "X"  # keep the space before it

    return _NUM.sub(one, text)


def _close(expected: Decimal, got: Decimal, unit: str) -> bool:
    if unit == "percent":
        return abs(expected - got) <= PERCENT_TOLERANCE_PP
    return abs(expected - got) <= max(RELATIVE_TOLERANCE * abs(expected), Decimal("0.01"))


def numeric_match(expected: NumericExpected, answer_text: str) -> bool:
    targets = [expected.value, *expected.alt_values]
    compatible = {expected.unit, None}
    if expected.unit == "shares":
        compatible.add("USD")  # "1.2 billion shares" parses with a scale but no currency
    return any(
        n.unit in compatible and _close(t, n.value, expected.unit)
        for n in extract_numbers(answer_text)
        for t in targets
    )
