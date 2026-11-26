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
    # a minus sign (hyphen or U+2212) right before the figure; not inside a range or word
    # ("2023-2024", "Q3-2024", "pre-2020")
    r"(?P<neg>\()?\s*(?:(?<![\w.,)])(?P<minus>[-\u2212])(?=\$?\d))?(?P<cur>\$)?\s*"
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
        if (m.group("neg") and m.group("close")) or m.group("minus"):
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
        negative = (m.group("neg") and m.group("close")) or m.group("minus")
        out.append(-value if negative else value)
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


# A change word right before a figure gives it a sign when grading ("decreased by approximately
# 5.61%" = -5.61). "fell to $383 billion" states a level ("to" breaks the link), and "higher" or
# "lower" never sign a figure: comparison gaps are positive.
_CHANGE_DOWN = (
    r"fell|declin(?:ed|es?|ing)|decreas(?:ed|es?|ing)|dropp?(?:ed|s)?|shrank|shrinks?|contracted"
    r"|down|(?:a\s+)?(?:decrease|decline|drop|fall|reduction)\s+of"
)
_CHANGE_UP = (
    r"rose|rises?|grew|grows?|increas(?:ed|es?|ing)|climb(?:ed|s)?|expand(?:ed|s)?"
    r"|up|(?:an?\s+)?(?:increase|rise|growth|gain)\s+of"
)
_CHANGE_WORD = re.compile(
    rf"\b(?:(?P<down>{_CHANGE_DOWN})|(?P<up>{_CHANGE_UP}))(?:\s+by)?"
    r"(?:\s+(?:approximately|about|roughly|around|nearly|almost|some|just|over|under))?\s*$",
    re.I,
)
_MINUS_BEFORE = re.compile(r"(?<![\w.,)])[-\u2212]$")


# "diluted earnings per share for FY2024 was $7.95": the unit comes before the figure. Only linking
# words, dates and fiscal periods may stand between, so another metric's figure never takes it.
_PER_SHARE_BEFORE = re.compile(
    r"\bper\s+(?:(?:diluted|basic|common)\s+)*share\b(?P<gap>[^.;:$%]*)$", re.I
)
_LINKING = frozenset(
    "of was were is are at for in the a an year years quarter ended fiscal fy q reported to rose "
    "fell grew increased decreased declined approximately about roughly diluted basic first "
    "second third fourth january february march april may june july august september october "
    "november december".split()
)


def _per_share_before(before: str) -> bool:
    m = _PER_SHARE_BEFORE.search(before)
    return m is not None and all(
        w.isdigit() or w.lower() in _LINKING for w in re.findall(r"[A-Za-z]+|\d+", m.group("gap"))
    )


def graded_numbers(text: str) -> list[ParsedNumber]:
    """Figures as the grader reads them: signed by a minus sign or by the change word right before
    them, and per share when "per share" comes before or after them. A figure whose sign and word
    disagree ("increased by -5%") is left out: it matches nothing. extract_numbers (the
    verifier's and the gold locator's parser) reads only an explicit minus sign, never words."""
    out: list[ParsedNumber] = []
    for m in _NUM.finditer(text):
        parsed = extract_numbers(m.group(0))
        if not parsed:
            continue
        n = parsed[0]
        before = text[: m.start() + len(m.group(0)) - len(m.group(0).lstrip())]
        minus = bool(_MINUS_BEFORE.search(before)) and n.value > 0
        word = _CHANGE_WORD.search(before.rstrip("-\u2212").rstrip())
        value = -n.value if minus else n.value
        if word is not None:
            wants_down = word.group("down") is not None
            if (value < 0) != wants_down:
                if value > 0 and wants_down:  # "decreased by 5.61%": the word gives the sign
                    value = -value
                else:  # the sign contradicts the word
                    continue
        unit = n.unit
        if unit == "USD" and m.group("cur") and not m.group("scale") and _per_share_before(before):
            unit = "USD/share"
        out.append(ParsedNumber(value, unit))
    return out


def numeric_match(expected: NumericExpected, answer_text: str) -> bool:
    targets = [expected.value, *expected.alt_values]
    compatible = {expected.unit, None}
    if expected.unit == "shares":
        compatible.add("USD")  # "1.2 billion shares" parses with a scale but no currency
    return any(
        n.unit in compatible and _close(t, n.value, expected.unit)
        for n in graded_numbers(answer_text)
        for t in targets
    )
