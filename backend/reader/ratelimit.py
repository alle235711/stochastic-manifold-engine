"""Client-side quota for the scorer: requests per minute (sliding window) and per day.

The counters are PERSISTED (append-only ``quota_log`` rows in the score store), so a restart, a
second process or the next morning sees what was already spent. One row is written BEFORE each
HTTP attempt (a failed attempt still counts against the provider's quota: conservative).

Defaults requested for the free tier: 10 requests/minute, 250 requests/day (the real limits of
``gemini-3.1-flash-lite`` on the user's project are to be read in AI Studio: design V4). The
day is the calendar day in ``quota_day_timezone`` (the provider's daily quota resets at midnight
Pacific time - to verify)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Awaitable, Callable, Optional
from zoneinfo import ZoneInfo

from .score_store import ScoreStore
from .timeutil import Clock, iso_utc, parse_utc, utc_now


class QuotaExhausted(RuntimeError):
    """The daily request budget is spent: stop cleanly, rerun after the reset."""

    def __init__(self, day_key: str, limit: int, used: int):
        super().__init__(f"daily request budget spent for {day_key}: {used}/{limit}")
        self.day_key, self.limit, self.used = day_key, limit, used


class PersistentQuotaLimiter:
    def __init__(self, store: ScoreStore, scorer_id: str, *, rpm: int = 10, rpd: int = 250,
                 timezone: str = "America/Los_Angeles", clock: Clock = utc_now,
                 sleep: Optional[Callable[[float], Awaitable[None]]] = None):
        if rpm < 1 or rpd < 1:
            raise ValueError("rpm and rpd must be >= 1")
        self.store, self.scorer_id, self.rpm, self.rpd = store, scorer_id, rpm, rpd
        self.tz = ZoneInfo(timezone)
        self.clock = clock
        self._sleep = sleep or asyncio.sleep
        self.waited_s = 0.0

    def day_key(self, now: Optional[datetime] = None) -> str:
        return (now or self.clock()).astimezone(self.tz).strftime("%Y-%m-%d")

    def used_today(self) -> int:
        return self.store.quota_count(self.scorer_id, self.day_key())

    def remaining_today(self) -> int:
        return max(0, self.rpd - self.used_today())

    async def acquire(self) -> None:
        """Wait for a free per-minute slot, refuse when the day is spent, then reserve one request."""
        while True:
            now = self.clock()
            day = self.day_key(now)
            used = self.store.quota_count(self.scorer_id, day)
            if used >= self.rpd:
                raise QuotaExhausted(day, self.rpd, used)
            recent = self.store.quota_times(self.scorer_id, iso_utc(now - timedelta(seconds=60)))
            if len(recent) >= self.rpm:
                oldest = parse_utc(recent[-self.rpm])
                wait = max(0.05, (oldest + timedelta(seconds=60) - now).total_seconds() + 0.05)
                self.waited_s += wait
                await self._sleep(wait)
                continue
            self.store.quota_reserve(self.scorer_id, iso_utc(now), day)
            return
