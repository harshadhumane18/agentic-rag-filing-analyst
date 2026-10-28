"""Gold-locator cell matching (roadmap M9 9.6): a displayed table cell is the fact only if it
rounds to it at the table's scale, so EPS 14.87 never "matches" a '0' in a millions table."""

from decimal import Decimal

from filing_analyst.answers.numbers import ParsedNumber, extract_numbers
from filing_analyst.evals.locate import cell_matches


def cell(text: str) -> ParsedNumber:
    (n,) = extract_numbers(text)
    return n


def test_eps_does_not_match_zero_in_millions_table() -> None:
    assert not cell_matches(cell("0"), Decimal("14.87"), 10**6, per_share=True)


def test_eps_matches_unscaled_cell() -> None:
    assert cell_matches(cell("14.87"), Decimal("14.87"), 1, per_share=True)
    assert not cell_matches(cell("14.88"), Decimal("14.87"), 1, per_share=True)


def test_loss_in_parentheses_matches() -> None:
    assert cell_matches(cell("(1,234)"), Decimal("-1234000000"), 10**6, per_share=False)
    assert not cell_matches(cell("1,234"), Decimal("-1234000000"), 10**6, per_share=False)


def test_rounded_cell_matches_within_half_unit() -> None:
    assert cell_matches(cell("391,035"), Decimal("391035000000"), 10**6, per_share=False)
    assert cell_matches(cell("391,035"), Decimal("391035400000"), 10**6, per_share=False)
    assert not cell_matches(cell("391,036"), Decimal("391035000000"), 10**6, per_share=False)


def test_short_cells_need_per_share() -> None:
    # "12" is in every table (notes, months): two significant digits aren't evidence of a fact
    assert not cell_matches(cell("12"), Decimal("12000000"), 10**6, per_share=False)


def test_page_number_is_not_eps() -> None:
    # per-share amounts are printed with cents; a "6" in a table of contents is a page
    assert not cell_matches(cell("6"), Decimal("6.08"), 1, per_share=True)


def test_per_share_values_are_never_scaled() -> None:
    # "$0.00001 par value" in a millions table is not EPS 6.08 (0.00001 x 10^6 rounds near it)
    assert not cell_matches(cell("$0.00001"), Decimal("6.08"), 10**6, per_share=True)
