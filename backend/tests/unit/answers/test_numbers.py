from decimal import Decimal

import pytest

from filing_analyst.answers.numbers import extract_numbers, numeric_match
from filing_analyst.evals.golden import NumericExpected

REV = NumericExpected(value=Decimal(391035000000), unit="USD")


@pytest.mark.parametrize(
    "answer",
    [
        "Apple's FY2024 revenue was $391.0 billion.",
        "Net sales: $391,035 million",
        "about 391.035B",
        "$391,035,000,000",
        "391.04 bn",
    ],
)
def test_numeric_match_normalizes_units_and_scale(answer: str) -> None:
    assert numeric_match(REV, answer)


@pytest.mark.parametrize("answer", ["$383.3 billion", "$391 million", "no figure given"])
def test_numeric_mismatch(answer: str) -> None:
    assert not numeric_match(REV, answer)


def test_percent_tolerance_in_points() -> None:
    e = NumericExpected(value=Decimal("2.05"), unit="percent")
    assert numeric_match(e, "grew 2.1%") and numeric_match(e, "(growth of 2.0 percent)")
    assert not numeric_match(e, "grew 2.3%")
    assert numeric_match(NumericExpected(value=Decimal("-3.2"), unit="percent"), "a (3.2)% decline")


def test_per_share_and_alt_values() -> None:
    assert numeric_match(
        NumericExpected(value=Decimal("6.08"), unit="USD/share"), "diluted EPS of $6.08 per share"
    )
    alt = NumericExpected(value=Decimal(110), unit="USD", alt_values=[Decimal(100)])
    assert numeric_match(alt, "reported $100") and numeric_match(alt, "restated to $110")


def test_extract_numbers_units() -> None:
    nums = extract_numbers("Revenue $391.0 billion, margin 31.5%, EPS $6.08 per share, 2.3x")
    assert (Decimal("391000000000.0"), "USD") in [(n.value, n.unit) for n in nums]
    assert (Decimal("31.5"), "percent") in [(n.value, n.unit) for n in nums]
    assert (Decimal("6.08"), "USD/share") in [(n.value, n.unit) for n in nums]
    assert (Decimal("2.3"), "ratio") in [(n.value, n.unit) for n in nums]


def test_mask_numbers_keeps_spacing_and_units_out() -> None:
    from filing_analyst.answers.numbers import mask_numbers

    assert mask_numbers("Net sales rose to $391.0 billion, up 2%.") == "Net sales rose to X, up X."
