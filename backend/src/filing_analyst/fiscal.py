"""Fiscal calendar math: map period dates to (fiscal_year, fiscal_period).

Companies end fiscal years in different months, and 52/53-week filers end a few days off
their nominal fiscal-year end (Apple's "0926" year has ended on Sep 28 and Sep 30), so
year-end matching uses a tolerance window.
"""

import calendar
from datetime import date, timedelta

TOLERANCE = timedelta(days=10)
VALID_PERIODS = frozenset({"FY", "Q1", "Q2", "Q3", "Q4", "H1", "9M", "I"})


def nominal_end(year: int, fye: str) -> date:
    month, day = int(fye[:2]), int(fye[2:])
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def fiscal_year_for(period_end: date, fye: str) -> int:
    years = (period_end.year - 1, period_end.year, period_end.year + 1)
    for y in years:  # a year end within tolerance names its fiscal year
        if abs(period_end - nominal_end(y, fye)) <= TOLERANCE:
            return y
    return next(y for y in years if period_end <= nominal_end(y, fye) + TOLERANCE)


def _quarter(period_end: date, fiscal_year: int, fye: str) -> int:
    fy_start = nominal_end(fiscal_year - 1, fye) + timedelta(days=1)
    return min(4, max(1, round((period_end - fy_start).days / 91.3)))


def fiscal_period_for(period_start: date | None, period_end: date, fye: str) -> tuple[int, str]:
    fy = fiscal_year_for(period_end, fye)
    if period_start is None:
        return fy, "I"
    days = (period_end - period_start).days
    if 350 <= days <= 380:
        return fy, "FY"
    if 80 <= days <= 100:
        return fy, f"Q{_quarter(period_end, fy, fye)}"
    if 170 <= days <= 190:
        return fy, "H1"
    if 260 <= days <= 280:
        return fy, "9M"
    raise ValueError(f"irregular duration of {days} days ({period_start}..{period_end})")


def filing_fiscal(
    dei_fy: int | None, dei_fp: str | None, report_date: date, form: str, fye: str
) -> tuple[int, str]:
    """A filing's own DEI fiscal focus wins; otherwise compute from its report date."""
    fy = dei_fy if dei_fy else fiscal_year_for(report_date, fye)
    if dei_fp in VALID_PERIODS and dei_fp != "I":
        return fy, dei_fp
    if form.startswith("10-K"):
        return fy, "FY"
    return fy, f"Q{_quarter(report_date, fy, fye)}"
