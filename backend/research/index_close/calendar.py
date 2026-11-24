"""
research/index_close/calendar.py — NYSE sessions 2010–2026 (pure; no import from agent/).
================================================================================
Full-day holidays: the same pandas rules as ``agent/nyse.py`` (re-implemented here,
not imported: this package must not import from agent/), plus the unscheduled
closures of the period, which that module does not model:

    2012-10-29, 2012-10-30  Hurricane Sandy
    2018-12-05              national day of mourning (G. H. W. Bush)
    2025-01-09              national day of mourning (J. Carter)

Early closes (13:00 New York): the day after Thanksgiving; July 3 and December 24
when they are sessions. (Checked by hand against NYSE practice 2010–2026: July 3
early closes 2012–2014, 2017–2019, 2023–2025; none when July 4 falls on a weekend.)
"""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache
from typing import List

from pandas.tseries.holiday import (
    AbstractHolidayCalendar, GoodFriday, Holiday, USLaborDay, USMartinLutherKingJr,
    USMemorialDay, USPresidentsDay, USThanksgivingDay, nearest_workday, sunday_to_monday,
)

UNSCHEDULED_CLOSURES = (date(2012, 10, 29), date(2012, 10, 30), date(2018, 12, 5), date(2025, 1, 9))


class _NYSE(AbstractHolidayCalendar):
    rules = [
        Holiday("NewYearsDay", month=1, day=1, observance=sunday_to_monday),
        USMartinLutherKingJr, USPresidentsDay, GoodFriday, USMemorialDay,
        Holiday("Juneteenth", month=6, day=19, start_date="2022-06-19", observance=nearest_workday),
        Holiday("IndependenceDay", month=7, day=4, observance=nearest_workday),
        USLaborDay, USThanksgivingDay,
        Holiday("Christmas", month=12, day=25, observance=nearest_workday),
    ]


@lru_cache(maxsize=1)
def holidays() -> frozenset:
    days = _NYSE().holidays(start="2009-01-01", end="2027-12-31")
    return frozenset({d.date() for d in days} | set(UNSCHEDULED_CLOSURES))


def is_session(d: date) -> bool:
    return d.weekday() < 5 and d not in holidays()


def is_early_close(d: date) -> bool:
    if not is_session(d):
        return False
    if (d.month, d.day) in ((7, 3), (12, 24)):
        return True
    return d.month == 11 and d.weekday() == 4 and (d - timedelta(days=1)) in holidays()


def close_minute(d: date) -> int:
    """Minute of day (New York) of the close: 960 (16:00) or 780 (13:00)."""
    return 780 if is_early_close(d) else 960


def sessions(start: date, end: date) -> List[date]:
    """Sessions in [start, end] inclusive."""
    out, d = [], start
    while d <= end:
        if is_session(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def previous_session(d: date) -> date:
    p = d - timedelta(days=1)
    while not is_session(p):
        p -= timedelta(days=1)
    return p
