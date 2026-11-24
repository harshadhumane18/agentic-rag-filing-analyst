from decimal import Decimal

import pytest

from filing_analyst.answers.numbers import ParsedNumber, extract_numbers, numeric_match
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


# Signs in graded answers (owner, 2026-11-24): a change word right before the figure gives its sign
# ("decreased/fell/down" = minus, "increased/rose/up" = plus); a sign the words contradict is wrong.
DOWN = NumericExpected(value=Decimal("-5.61"), unit="percent")
UP = NumericExpected(value=Decimal("5.61"), unit="percent")


@pytest.mark.parametrize(
    "answer",
    [
        "Cisco's total revenue decreased by approximately 5.61% from fiscal 2023 to fiscal 2024.",
        "Walmart's net income shrank by approximately 5.61% in FY2023.",
        "Revenue fell 5.61% year over year.",
        "Revenue was down 5.61%.",
        "a decline of 5.61%",
        "Cisco's revenue changed by -5.61% (a decrease).",
        "Revenue changed by −5.61%.",
        "Revenue decreased by -5.61%.",  # the word and the sign agree
    ],
)
def test_a_decrease_in_words_or_sign_matches_a_negative_value(answer: str) -> None:
    assert numeric_match(DOWN, answer)


@pytest.mark.parametrize(
    "answer",
    [
        "Revenue increased by 5.61%.",
        "Revenue rose 5.61%.",
        "Revenue grew by about 5.61%.",
        "Revenue was up 5.61%.",
        "an increase of 5.61%",
        "Revenue changed by 5.61%.",
    ],
)
def test_an_increase_in_words_matches_a_positive_value(answer: str) -> None:
    assert numeric_match(UP, answer)
    assert not numeric_match(DOWN, answer)


@pytest.mark.parametrize(
    "answer",
    [
        "Revenue decreased by 5.61%.",
        "Revenue fell 5.61%.",
        "Revenue changed by -5.61%.",
        "Revenue increased by -5.61%.",  # the word and the sign disagree: wrong either way
    ],
)
def test_a_sign_the_words_contradict_stays_wrong(answer: str) -> None:
    assert not numeric_match(UP, answer)


def test_increased_by_a_negative_number_is_not_a_decrease() -> None:
    assert not numeric_match(DOWN, "Revenue increased by -5.61%.")


def test_a_level_after_a_change_word_keeps_its_own_sign() -> None:
    # "fell to $383.3 billion" states a level, not a change; "3% to" signs only the 3%
    level = NumericExpected(value=Decimal("383300000000"), unit="USD")
    assert numeric_match(level, "Revenue fell to $383.3 billion in fiscal 2023.")
    assert numeric_match(level, "Revenue decreased 3% to $383.3 billion.")
    assert numeric_match(
        NumericExpected(value=Decimal("-3"), unit="percent"),
        "Revenue decreased 3% to $383.3 billion.",
    )


def test_a_comparison_gap_is_not_signed_by_higher_or_lower() -> None:
    gap = NumericExpected(value=Decimal("65052000000"), unit="USD")
    assert numeric_match(gap, "Cisco's revenue was lower than Meta's by $65,052,000,000.")
    assert numeric_match(gap, "Meta had higher total revenue than Cisco by $65.05 billion.")


def test_the_verifier_parser_is_unchanged() -> None:
    # grading signs live in numeric_match only; extract_numbers (verifier, gold locator) is as before
    assert extract_numbers("decreased by 5.61%") == [ParsedNumber(Decimal("5.61"), "percent")]


@pytest.mark.parametrize(
    ("text", "value", "unit"),
    [
        ("changed by -5.61% (a decrease)", Decimal("-5.61"), "percent"),
        ("a change of −5.61 percent", Decimal("-5.61"), "percent"),
        ("free cash flow was -$14.9 billion", Decimal("-14900000000"), "USD"),
        (
            "changed by -5.605459840696164777711498649%",
            Decimal("-5.605459840696164777711498649"),
            "percent",
        ),
    ],
)
def test_a_leading_minus_sign_makes_the_number_negative(
    text: str, value: Decimal, unit: str
) -> None:
    assert extract_numbers(text) == [ParsedNumber(value, unit)]


@pytest.mark.parametrize(
    ("text", "values"),
    [
        ("fiscal 2023-2024", [Decimal(2023), Decimal(2024)]),  # a range, not a negative year
        ("Q3-2024 results", [Decimal(3), Decimal(2024)]),
        ("pre-2020 filings", [Decimal(2020)]),
        ("2.1%–2.3%", [Decimal("2.1"), Decimal("2.3")]),  # an en dash is a range
    ],
)
def test_a_hyphen_inside_a_range_or_word_is_not_a_minus_sign(
    text: str, values: list[Decimal]
) -> None:
    assert [n.value for n in extract_numbers(text)] == values


def test_a_signed_change_is_graded_with_its_sign() -> None:
    down = NumericExpected(value=Decimal("-5.61"), unit="percent")
    assert numeric_match(down, "Cisco's revenue changed by -5.61% (a decrease).")
    assert not numeric_match(NumericExpected(value=Decimal("5.61"), unit="percent"), "-5.61%")
