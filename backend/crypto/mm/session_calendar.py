"""
NYSE regular sessions on the common UTC-ns clock (C2_THEORY §1.1: the regime r(t) of the fair-value model).

Standard library only (crypto/ must not import agent/; pandas is not needed). Full-day holidays follow the same
rules as agent/nyse.py (New Year's Day Sunday -> Monday and no Friday closure for a Saturday, MLK, Presidents',
Good Friday, Memorial, Juneteenth from 2022 nearest workday, Independence nearest workday, Labor, Thanksgiving,
Christmas nearest workday); a test cross-checks the two. Early closes at 13:00 New York (NOT in agent/nyse.py;
rule as usually published by NYSE, NOT VERIFIED on nyse.com from this sandbox): the day after Thanksgiving,
Christmas Eve (Mon–Thu), and July 3 when it is a Mon–Thu trading day. Unscheduled closures are not modelled:
then the underlying simply sends nothing and the filter's variance grows (the P3f staleness filter stops quoting).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from typing import List, Tuple
from zoneinfo import ZoneInfo

from models.market_making.fairvalue import PiecewiseConstant

NY = ZoneInfo("America/New_York")
OPEN, CLOSE, EARLY_CLOSE = time(9, 30), time(16, 0), time(13, 0)


def _easter(y: int) -> date:
    """Anonymous Gregorian algorithm (Meeus/Jones/Butcher)."""
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    ll = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ll) // 451
    month = (h + ll - 7 * m + 114) // 31
    day = (h + ll - 7 * m + 114) % 31 + 1
    return date(y, month, day)


def _nth_weekday(y: int, month: int, weekday: int, n: int) -> date:
    d = date(y, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _last_weekday(y: int, month: int, weekday: int) -> date:
    d = date(y + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _nearest_workday(d: date) -> date:
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


@lru_cache(maxsize=None)
def holidays(y: int) -> frozenset:
    nyd = date(y, 1, 1)
    out = {
        nyd + timedelta(days=1) if nyd.weekday() == 6 else nyd,
        _nth_weekday(y, 1, 0, 3),
        _nth_weekday(y, 2, 0, 3),
        _easter(y) - timedelta(days=2),
        _last_weekday(y, 5, 0),
        _nearest_workday(date(y, 7, 4)),
        _nth_weekday(y, 9, 0, 1),
        _nth_weekday(y, 11, 3, 4),
        _nearest_workday(date(y, 12, 25)),
    }
    if y >= 2022:
        out.add(_nearest_workday(date(y, 6, 19)))
    if nyd.weekday() == 5:  # Saturday New Year: no Friday closure (pandas sunday_to_monday rule)
        out.discard(nyd)
    return frozenset(d for d in out if d.year == y)


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in holidays(d.year)


def early_close(d: date) -> bool:
    thanks = _nth_weekday(d.year, 11, 3, 4)
    if d == thanks + timedelta(days=1):
        return True
    if d.month == 12 and d.day == 24 and d.weekday() < 4:
        return True
    if d.month == 7 and d.day == 3 and d.weekday() < 4:
        return True
    return False


def _ns(d: date, t: time) -> int:
    return int(datetime.combine(d, t, tzinfo=NY).astimezone(timezone.utc).timestamp()) * 1_000_000_000


def sessions(first: date, last: date) -> List[Tuple[int, int]]:
    """[(open_ns, close_ns)] of the regular sessions of the days first..last (inclusive, New York dates)."""
    out, d = [], first
    while d <= last:
        if is_trading_day(d):
            out.append((_ns(d, OPEN), _ns(d, EARLY_CLOSE if early_close(d) else CLOSE)))
        d += timedelta(days=1)
    return out


def regime(start_ns: int, end_ns: int, *, pad_days: int = 7) -> PiecewiseConstant:
    """1 inside a regular session, 0 outside, for a window covering [start_ns, end_ns) (padded)."""
    first = datetime.fromtimestamp(start_ns / 1e9, timezone.utc).astimezone(NY).date() - timedelta(days=pad_days)
    last = datetime.fromtimestamp(end_ns / 1e9, timezone.utc).astimezone(NY).date() + timedelta(days=pad_days)
    knots, values = [], [0.0]
    for o, c in sessions(first, last):
        knots += [o, c]
        values += [1.0, 0.0]
    return PiecewiseConstant(knots, values)


def always_open() -> PiecewiseConstant:
    """Regime for synthetic tests: always in session."""
    return PiecewiseConstant.constant(1.0)
