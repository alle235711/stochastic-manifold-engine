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
DEFAULT_GRACE = timedelta(minutes=3)    # agent_config_v2 pulse.grace_minutes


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


def session_of(now: datetime, grace: timedelta = DEFAULT_GRACE) -> date:
    """Latest session whose close + `grace` has passed at `now`: before
    session_close(today) + grace (half days included) today's session is
    not closed yet, so the previous one is returned. `grace` is the
    closed-bar grace of the market cache (pulse.grace_minutes)."""
    today = now.astimezone(NY).date()
    if is_session(today) and now >= session_close(today) + grace:
        return today
    return previous_session(today)


# ── Early closes (13:00 New York), used by the intraday layer (v2) ────────
# Rules: the day after Thanksgiving, and July 3 / December 24 when they are
# sessions. They match the half days observed in the yfinance 60m history
# (2023-11-24, 2024-07-03, 2024-11-29, 2024-12-24, 2025-07-03, 2025-11-28,
# 2025-12-24). Other unscheduled early closes are not modelled: the pulse is
# data-driven and a missing bar makes its cycle a no-op.

REGULAR_CLOSE = (16, 0)
EARLY_CLOSE = (13, 0)


def is_early_close(day) -> bool:
    d = _d(day)
    if not is_session(d):
        return False
    if (d.month, d.day) in ((7, 3), (12, 24)):
        return True
    return d.month == 11 and d.weekday() == 4 and \
        (d - timedelta(days=1)) in _holidays()


def session_close(day) -> datetime:
    """Close of the session `day` as an aware New York datetime."""
    d = _d(day)
    h, m = EARLY_CLOSE if is_early_close(d) else REGULAR_CLOSE
    return datetime(d.year, d.month, d.day, h, m, tzinfo=NY)


def session_ordinal(day) -> int:
    """Number of NYSE sessions from 2000-01-03 up to `day` (exclusive):
    the session index of the v2 exit rules (cooldown, target gap)."""
    import numpy as np
    hol = sorted(str(h) for h in _holidays())
    return int(np.busday_count("2000-01-03", str(_d(day)), holidays=hol))
