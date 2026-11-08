"""NYSE session helpers over ``agent.nyse`` (imported unchanged; half days included)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import List

from agent import nyse as _nyse

NY = _nyse.NY


def is_session(day: date) -> bool:
    return _nyse.is_session(day)


def next_session(day: date) -> date:
    return _nyse.next_session(day)


def previous_session(day: date) -> date:
    return _nyse.previous_session(day)


def is_early_close(day: date) -> bool:
    return _nyse.is_early_close(day)


def session_close(day: date) -> datetime:
    return _nyse.session_close(day)


def add_sessions(day: date, n: int) -> date:
    """``day`` moved by ``n`` sessions (``day`` itself need not be a session when n > 0)."""
    d = day
    step = _nyse.next_session if n >= 0 else _nyse.previous_session
    for _ in range(abs(n)):
        d = step(d)
    return d


def sessions_between(start: date, end: date) -> List[date]:
    """Sessions in ``[start, end]`` (inclusive)."""
    out, d = [], start
    while d <= end:
        if _nyse.is_session(d):
            out.append(d)
        d += timedelta(days=1)
    return out
