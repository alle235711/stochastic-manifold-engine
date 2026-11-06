"""Small async helpers shared by the sources (stop-aware sleep, rate limiter, backoff)."""

from __future__ import annotations

import asyncio
import random
from typing import Awaitable, Callable, Optional

SleepFn = Callable[[float], Awaitable[None]]


def make_stop_aware_sleep(stop: asyncio.Event) -> SleepFn:
    async def _sleep(seconds: float) -> None:
        if seconds <= 0:
            await asyncio.sleep(0)
            return
        try:
            await asyncio.wait_for(stop.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass
    return _sleep


def backoff_delay(attempt: int, base: float, cap: float, rng: Callable[[], float] = random.random) -> float:
    """Exponential backoff with jitter in [0.5, 1.0] of the nominal delay."""
    nominal = min(cap, base * (2 ** max(0, attempt)))
    return nominal * (0.5 + 0.5 * rng())


class MinIntervalLimiter:
    """Serialises callers so consecutive ``wait()`` returns are >= ``interval`` seconds apart."""

    def __init__(self, interval_s: float, *, now: Optional[Callable[[], float]] = None,
                 sleep: Optional[SleepFn] = None):
        self.interval = float(interval_s)
        self._now = now or (lambda: asyncio.get_running_loop().time())
        self._sleep = sleep or asyncio.sleep
        self._next = 0.0
        self._lock: Optional[asyncio.Lock] = None

    async def wait(self) -> None:
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            now = self._now()
            delay = self._next - now
            if delay > 0:
                await self._sleep(delay)
                now = self._next
            self._next = max(now, self._next) + self.interval
