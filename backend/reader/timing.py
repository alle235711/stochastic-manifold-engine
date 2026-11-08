"""Timing convention (design A.3): from the news timestamp to the first executable auction.

Auctions of a NYSE session ``d``: ``OPEN(d)`` and ``CLOSE(d)``. Decision deadlines (New York):
``D(OPEN) = 09:00``, ``D(CLOSE) = 15:30`` (``12:30`` on early-close days). With the decision
latency ``delta`` (default 5 minutes) a headline with effective instant ``t`` goes to

    a(j) = min { a : D(a) >= t + delta }.

Stage 2 (history) uses the source ``created_at`` as ``t``; stage 3 (live) will use
``max(created_at, received)``. All arithmetic is on aware datetimes (``zoneinfo``), so DST
changes (2025-03-09, 2025-11-02, 2026-03-08, ...) are handled by the tz database.

Holding window (A.2): ``OPEN(d) -> CLOSE(d + h - 1)`` and ``CLOSE(d) -> CLOSE(d + h)`` in sessions.
Entry price: the session Open for an OPEN auction, the Close for a CLOSE auction. The initial
reaction (everything up to the auction) is never part of the holding return."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from functools import total_ordering
from typing import Optional

from research import nyse_calendar as cal

NY = cal.NY
DELTA_MINUTES = 5
OPEN_DEADLINE = time(9, 0)
CLOSE_DEADLINE = time(15, 30)
CLOSE_DEADLINE_EARLY = time(12, 30)


@total_ordering
@dataclass(frozen=True)
class Auction:
    session: date
    kind: str   # 'OPEN' | 'CLOSE'

    def __post_init__(self) -> None:
        if self.kind not in ("OPEN", "CLOSE"):
            raise ValueError(f"bad auction kind {self.kind!r}")

    def order_key(self) -> tuple:     # time order (alphabetical order of the kinds would be wrong)
        return (self.session, 0 if self.kind == "OPEN" else 1)

    def __lt__(self, other: "Auction") -> bool:
        return self.order_key() < other.order_key()

    def __str__(self) -> str:
        return f"{self.kind}({self.session.isoformat()})"

    def deadline(self) -> datetime:
        if self.kind == "OPEN":
            return datetime.combine(self.session, OPEN_DEADLINE, tzinfo=NY)
        t = CLOSE_DEADLINE_EARLY if cal.is_early_close(self.session) else CLOSE_DEADLINE
        return datetime.combine(self.session, t, tzinfo=NY)

    @property
    def price_field(self) -> str:
        return "open" if self.kind == "OPEN" else "close"


def assign_auction(t_eff: datetime, delta_minutes: float = DELTA_MINUTES) -> Auction:
    """First auction whose deadline is not before ``t_eff + delta``. ``t_eff`` must be aware."""
    if t_eff.tzinfo is None or t_eff.utcoffset() is None:
        raise ValueError("naive datetime: refusing to guess a time zone")
    u = t_eff.astimezone(NY) + timedelta(minutes=delta_minutes)
    d = u.date()
    if not cal.is_session(d):
        return Auction(cal.next_session(d), "OPEN")
    if u <= Auction(d, "OPEN").deadline():
        return Auction(d, "OPEN")
    if u <= Auction(d, "CLOSE").deadline():
        return Auction(d, "CLOSE")
    return Auction(cal.next_session(d), "OPEN")


def exit_session(a: Auction, h: int) -> date:
    """Session whose CLOSE ends the holding window."""
    if h < 1:
        raise ValueError("h >= 1")
    return cal.add_sessions(a.session, h - 1 if a.kind == "OPEN" else h)


def dividend_sessions(a: Auction, h: int) -> tuple:
    """Ex-dividend sessions ``s`` whose cash is received by a position held over the window:
    ``a.session < s <= exit`` (the ON interval of ``s`` lies after the entry)."""
    return a.session, exit_session(a, h)


def safe_start_instant(safe_start: date) -> datetime:
    return datetime.combine(safe_start, time(0, 0), tzinfo=NY)


def in_window(a: Auction, first: date, last: date) -> bool:
    return first <= a.session <= last


def last_exit_needed(last_signal_session: date, h_max: int) -> date:
    """Latest exit date any position of a signal on ``last_signal_session`` can have."""
    return cal.add_sessions(last_signal_session, h_max)


def parse_instant(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    from .timeutil import parse_utc
    return parse_utc(value)
