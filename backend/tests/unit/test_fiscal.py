from datetime import date, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from filing_analyst.fiscal import filing_fiscal, fiscal_period_for, fiscal_year_for, nominal_end

FYES = ["0926", "0928", "0630", "0131", "0831", "1231", "0201", "0930"]


@pytest.mark.parametrize(
    ("end", "fye", "fy"),
    [
        (date(2023, 9, 30), "0928", 2023),
        (date(2024, 9, 28), "0928", 2024),
        (date(2024, 12, 28), "0928", 2025),
        (date(2024, 1, 31), "0131", 2024),
        (date(2023, 9, 3), "0831", 2023),
        (date(2024, 12, 31), "1231", 2024),
        (date(2025, 1, 3), "1231", 2024),
        (date(2024, 1, 15), "0131", 2024),
    ],
)
def test_fiscal_year_examples(end: date, fye: str, fy: int) -> None:
    assert fiscal_year_for(end, fye) == fy


@given(fye=st.sampled_from(FYES), year=st.integers(2015, 2030), drift=st.integers(-10, 10))
def test_52_53_week_year_ends_map_to_same_fiscal_year(fye: str, year: int, drift: int) -> None:
    assert fiscal_year_for(nominal_end(year, fye) + timedelta(days=drift), fye) == year


@given(fye=st.sampled_from(FYES), year=st.integers(2015, 2030), q=st.integers(1, 4))
def test_quarter_index_from_fiscal_year_start(fye: str, year: int, q: int) -> None:
    start = nominal_end(year - 1, fye) + timedelta(days=1) + timedelta(days=91 * (q - 1))
    end = start + timedelta(days=90)
    assert fiscal_period_for(start, end, fye) == (year, f"Q{q}")


def test_period_labels() -> None:
    assert fiscal_period_for(date(2024, 9, 29), date(2024, 12, 28), "0926") == (2025, "Q1")
    assert fiscal_period_for(date(2023, 10, 1), date(2024, 9, 28), "0926") == (2024, "FY")
    assert fiscal_period_for(date(2023, 10, 1), date(2024, 3, 30), "0926") == (2024, "H1")
    assert fiscal_period_for(date(2023, 10, 1), date(2024, 6, 29), "0926") == (2024, "9M")
    assert fiscal_period_for(None, date(2024, 9, 28), "0926") == (2024, "FY")
    assert fiscal_period_for(None, date(2024, 3, 30), "0926") == (2024, "Q2")


def test_irregular_duration_raises() -> None:
    with pytest.raises(ValueError):
        fiscal_period_for(date(2024, 1, 1), date(2024, 2, 15), "1231")


def test_company_rule_sets_year_dei_sets_period() -> None:
    # A filing's own DEI fiscal year is unreliable (Kroger's flips convention between 10-Ks), so
    # the year always comes from the company rule; DEI only refines the period label.
    assert filing_fiscal("FY", date(2024, 9, 28), "10-K", "0926") == (2024, "FY")
    assert filing_fiscal(None, date(2024, 12, 28), "10-Q", "0926") == (2025, "Q1")
    assert filing_fiscal("Q2", date(2025, 3, 29), "10-Q", "0926") == (2025, "Q2")
    assert filing_fiscal("bogus", date(2024, 12, 28), "10-Q/A", "0926") == (2025, "Q1")
    assert filing_fiscal(None, date(2024, 2, 3), "10-K", "0130", offset=-1) == (2023, "FY")


def test_nominal_end_clamps_invalid_day() -> None:
    assert nominal_end(2023, "0229") == date(2023, 2, 28)
