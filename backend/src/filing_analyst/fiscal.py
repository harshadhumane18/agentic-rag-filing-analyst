"""Fiscal calendar math: map period dates to (fiscal_year, fiscal_period).

Companies end fiscal years in different months, and 52/53-week filers end a few days off
their nominal fiscal-year end (Apple's "0926" year has ended on Sep 28 and Sep 30), so
year-end matching uses a tolerance window.

Naming conventions differ too: most companies name a fiscal year after the calendar year it
ends in, but some January-FYE retailers (Home Depot, Target, Lowe's, …) name it after the year
it *starts* in. `offset` (per company, derived from the company's own XBRL filings) maps the
computed year onto the company's own label, so filings, facts and scope all agree.
"""

import calendar
from datetime import date, timedelta

TOLERANCE = timedelta(days=10)
QUARTER_DAYS = 91.3
VALID_PERIODS = frozenset({"FY", "Q1", "Q2", "Q3", "Q4", "H1", "9M", "I"})


def nominal_end(year: int, fye: str) -> date:
    month, day = int(fye[:2]), int(fye[2:])
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def _computed_year(period_end: date, fye: str) -> int:
    years = (period_end.year - 1, period_end.year, period_end.year + 1)
    for y in years:  # a year end within tolerance names its fiscal year
        if abs(period_end - nominal_end(y, fye)) <= TOLERANCE:
            return y
    return next(y for y in years if period_end <= nominal_end(y, fye) + TOLERANCE)


def fiscal_year_for(period_end: date, fye: str, offset: int = 0) -> int:
    return _computed_year(period_end, fye) + offset


def _quarter(period_end: date, computed_year: int, fye: str) -> int:
    fy_start = nominal_end(computed_year - 1, fye) + timedelta(days=1)
    return min(4, max(1, round((period_end - fy_start).days / QUARTER_DAYS)))


def _instant_label(period_end: date, computed_year: int, fye: str) -> str:
    """Balance-sheet style facts are labelled by the period they close."""
    if abs(period_end - nominal_end(computed_year, fye)) <= TOLERANCE:
        return "FY"
    q = _quarter(period_end, computed_year, fye)
    fy_start = nominal_end(computed_year - 1, fye) + timedelta(days=1)
    boundary = fy_start + timedelta(days=round(q * QUARTER_DAYS))
    return f"Q{q}" if q < 4 and abs(period_end - boundary) <= TOLERANCE else "I"


def fiscal_period_for(
    period_start: date | None, period_end: date, fye: str, offset: int = 0
) -> tuple[int, str]:
    computed = _computed_year(period_end, fye)
    fy = computed + offset
    if period_start is None:
        return fy, _instant_label(period_end, computed, fye)
    days = (period_end - period_start).days
    if 350 <= days <= 380:
        return fy, "FY"
    if 80 <= days <= 100:
        return fy, f"Q{_quarter(period_end, computed, fye)}"
    if 170 <= days <= 190:
        return fy, "H1"
    if 260 <= days <= 280:
        return fy, "9M"
    raise ValueError(f"irregular duration of {days} days ({period_start}..{period_end})")


def filing_fiscal(
    dei_fp: str | None, report_date: date, form: str, fye: str, offset: int = 0
) -> tuple[int, str]:
    """The fiscal year always comes from the company rule (report date + offset), the same rule
    the XBRL facts use, so filings and facts agree. A filing's own DEI fiscal year is not
    trusted: filers change conventions between filings. DEI only refines the period label."""
    computed = _computed_year(report_date, fye)
    fy = computed + offset
    if dei_fp in VALID_PERIODS and dei_fp != "I":
        return fy, dei_fp
    if form.startswith("10-K"):
        return fy, "FY"
    return fy, f"Q{_quarter(report_date, computed, fye)}"
