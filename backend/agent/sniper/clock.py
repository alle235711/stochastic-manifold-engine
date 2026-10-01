"""
agent/sniper/clock.py — the bar grid of one NYSE session (pure).
================================================================================
Bars start at the session open (09:30 New York) every `interval` minutes;
bar_end = min(start + interval, session close), so early closes (13:00)
end the grid early. Every timestamp is a tz-aware UTC pandas Timestamp;
fmt() gives the "YYYY-MM-DD HH:MM:SS" UTC string used as the storage key
(lexicographic order = chronological order).

Schedule offsets (design §4): first decision bar_end = open + start offset
(09:45), last decision bar_end = close - end offset (15:30), forced flat at
close - flat offset (15:45). The causal fill of a decision taken at instant
u is the Open of the first fill-grid bar (5m) starting at or after u
(decision 7 of the approval).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime
from typing import List, Optional

import pandas as pd

from agent.nyse import NY, is_session, session_close

TS_FMT = "%Y-%m-%d %H:%M:%S"


def utc(ts) -> pd.Timestamp:
    t = pd.Timestamp(ts)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def fmt(ts) -> str:
    return utc(ts).strftime(TS_FMT)


def parse(s: str) -> pd.Timestamp:
    return pd.Timestamp(s).tz_localize("UTC")


def session_of_ts(ts) -> date:
    return utc(ts).tz_convert(NY).date()


@dataclass(frozen=True)
class SessionClock:
    session: date
    minutes: int
    fill_minutes: int
    open_utc: pd.Timestamp
    close_utc: pd.Timestamp
    first_decision_end: pd.Timestamp
    last_decision_end: pd.Timestamp
    flat_at: pd.Timestamp

    @classmethod
    def of(cls, session, cfg) -> "SessionClock":
        d = pd.Timestamp(session).date()
        if not is_session(d):
            raise ValueError(f"{d} is not an NYSE session")
        s = cfg.schedule
        m = cfg.instrument.minutes
        op = utc(datetime(d.year, d.month, d.day, 9, 30, tzinfo=NY))
        cl = utc(session_close(d))
        return cls(d, m, cfg.instrument.fill_minutes, op, cl,
                   op + pd.Timedelta(minutes=s.start_after_open_min),
                   cl - pd.Timedelta(minutes=s.end_before_close_min),
                   cl - pd.Timedelta(minutes=s.flat_before_close_min))

    # ── grid ─────────────────────────────────────────────────────────────
    def bar_starts(self, minutes: Optional[int] = None) -> List[pd.Timestamp]:
        m = minutes or self.minutes
        out, t = [], self.open_utc
        while t < self.close_utc:
            out.append(t)
            t = t + pd.Timedelta(minutes=m)
        return out

    def bar_end(self, start, minutes: Optional[int] = None) -> pd.Timestamp:
        m = minutes or self.minutes
        return min(utc(start) + pd.Timedelta(minutes=m), self.close_utc)

    def bar_ends(self) -> List[pd.Timestamp]:
        return [self.bar_end(s) for s in self.bar_starts()]

    def latest_bar_end(self, now, grace: pd.Timedelta
                       ) -> Optional[pd.Timestamp]:
        """Latest grid bar_end <= now - grace (None before the first)."""
        lim = utc(now) - grace
        ends = [e for e in self.bar_ends() if e <= lim]
        return ends[-1] if ends else None

    def is_decision_bar(self, bar_end) -> bool:
        e = utc(bar_end)
        return self.first_decision_end <= e <= self.last_decision_end

    def bars_to_flat(self, bar_end) -> int:
        """Bars between bar_end and the forced flat (st_bars_to_close)."""
        d = (self.flat_at - utc(bar_end)).total_seconds() / 60.0
        return max(0, int(round(d / self.minutes)))

    def fill_bar_start(self, instant) -> pd.Timestamp:
        """First fill-grid (5m) bar start >= instant, from the open."""
        u = utc(instant)
        if u <= self.open_utc:
            return self.open_utc
        k = math.ceil((u - self.open_utc).total_seconds() /
                      (60.0 * self.fill_minutes) - 1e-9)
        return self.open_utc + pd.Timedelta(minutes=k * self.fill_minutes)

    def step_times(self, grace: pd.Timedelta) -> List[pd.Timestamp]:
        """Scheduled step instants: every bar_end + grace."""
        return [e + grace for e in self.bar_ends()]
