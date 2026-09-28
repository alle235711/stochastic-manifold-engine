"""
agent/nyse.py — NYSE trading sessions (full-day holidays), no new
dependencies: pandas.tseries.holiday rules.
================================================================================
New Year's Day (Sunday -> Monday; no Friday closure for a Saturday),
Martin Luther King Jr. Day, Presidents' Day, Good Friday, Memorial Day,
Juneteenth (from 2022, nearest workday), Independence Day (nearest workday),
Labor Day, Thanksgiving, Christmas (nearest workday). Unscheduled closures
(e.g. national days of mourning) are not modelled: the daemon then finds no
fresh bar and records a no-op, and the day's orders expire.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

import pandas as pd
from pandas.tseries.holiday import (
    AbstractHolidayCalendar, GoodFriday, Holiday, USLaborDay,
    USMartinLutherKingJr, USMemorialDay, USPresidentsDay, USThanksgivingDay,
    nearest_workday, sunday_to_monday,
)

NY = ZoneInfo("America/New_York")


class NYSEHolidayCalendar(AbstractHolidayCalendar):
    rules = [
        Holiday("NewYearsDay", month=1, day=1, observance=sunday_to_monday),
        USMartinLutherKingJr,
        USPresidentsDay,
        GoodFriday,
        USMemorialDay,
        Holiday("Juneteenth", month=6, day=19, start_date="2022-06-19",
                observance=nearest_workday),
        Holiday("IndependenceDay", month=7, day=4,
                observance=nearest_workday),
        USLaborDay,
        USThanksgivingDay,
        Holiday("Christmas", month=12, day=25, observance=nearest_workday),
    ]


@lru_cache(maxsize=1)
def _holidays() -> frozenset:
    days = NYSEHolidayCalendar().holidays(start="2000-01-01",
                                          end="2040-12-31")
    return frozenset(d.date() for d in days)


def _d(x) -> date:
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    return pd.Timestamp(x).date()


def is_session(day) -> bool:
    d = _d(day)
    return d.weekday() < 5 and d not in _holidays()


def next_session(day) -> date:
    d = _d(day) + timedelta(days=1)
    while not is_session(d):
        d += timedelta(days=1)
    return d


def previous_session(day) -> date:
    d = _d(day) - timedelta(days=1)
    while not is_session(d):
        d -= timedelta(days=1)
    return d


def session_of(now: datetime) -> date:
    """Session whose close has passed at `now` (latest session <= today)."""
    today = now.astimezone(NY).date()
    return today if is_session(today) else previous_session(today)
