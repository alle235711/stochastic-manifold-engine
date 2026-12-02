"""
research/datakit/hyperliquid_archive/hl_client.py — read-only client of the Hyperliquid `info` endpoint.

* Whitelist of query types: `meta`, `candleSnapshot`, `fundingHistory` (nothing that names an address or an order).
* Pinned URL https://api.hyperliquid.xyz/info; the base URL can be replaced only by a loopback address (mock server
  tests).
* Rate limiting from the DOCUMENTED weights (docs: "REST requests share an aggregated weight limit of 1200 per minute";
  info requests weigh 20; `candleSnapshot` adds 1 per 60 items returned, `fundingHistory` 1 per 20): a sliding 60-second
  window with a budget of 1000 (the 1200 limit minus a 17 % margin) AND a minimum spacing of 1.15 s between requests.
  The weight of a request is reserved BEFORE it is sent, with the worst-case item count of the request, and corrected
  after the answer with the real count.
* HTTP 429 (and 5xx / transport errors): exponential back-off with deterministic jitter (seeded `random.Random`),
  `Retry-After` honoured, the limiter is frozen for the waiting time; at most `max_retries` attempts.
* Every time bound of a request is passed through `guard.assert_pre_validation_timestamp` BEFORE the request leaves; a
  request with no `endTime` is refused (the API would answer up to now); every row of the answer is re-checked.

Nothing is logged except counts, paths and status codes.
"""

from __future__ import annotations

import math
import random
import threading
import time
from collections import deque
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx

from . import guard

HL_INFO_URL = "https://api.hyperliquid.xyz/info"
ALLOWED_TYPES = frozenset({"meta", "candleSnapshot", "fundingHistory"})
MIN_INTERVAL_S = 1.15
WEIGHT_BUDGET_PER_MIN = 1000
WEIGHT_LIMIT_PER_MIN = 1200  # documented
WINDOW_S = 60.0
CANDLE_MAX_ROWS = 5000
FUNDING_PAGE_ROWS = 500
INTERVAL_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}
USER_AGENT = "sme-research-hl-archive/1 (public data, read only)"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class HLClientError(RuntimeError):
    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


class HLRateLimitError(HLClientError):
    """HTTP 429 persisted after every retry."""


def max_items(body: Dict[str, Any]) -> int:
    """Worst-case number of rows the answer to `body` can hold (used to reserve the weight)."""
    t = body.get("type")
    if t == "candleSnapshot":
        req = body["req"]
        span = int(req["endTime"]) - int(req["startTime"]) + 1
        return max(0, min(CANDLE_MAX_ROWS, math.ceil(span / INTERVAL_MS[req["interval"]]) + 1))
    if t == "fundingHistory":
        span = int(body["endTime"]) - int(body["startTime"]) + 1
        return max(0, min(FUNDING_PAGE_ROWS, math.ceil(span / 3_600_000) + 1))
    return 0


def info_weight(body: Dict[str, Any], n_items: Optional[int] = None) -> int:
    """Documented weight: 20 for these info types, + 1 per 60 candles / + 1 per 20 funding rows returned
    (rounded up)."""
    n = max_items(body) if n_items is None else int(n_items)
    t = body.get("type")
    if t == "candleSnapshot":
        return 20 + math.ceil(n / 60)
    if t == "fundingHistory":
        return 20 + math.ceil(n / 20)
    return 20


class RateLimiter:
    """Thread-safe sliding-window weight budget plus a minimum spacing between consecutive requests."""

    def __init__(
        self,
        budget: int = WEIGHT_BUDGET_PER_MIN,
        window_s: float = WINDOW_S,
        min_interval_s: float = MIN_INTERVAL_S,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if budget > WEIGHT_LIMIT_PER_MIN:
            raise ValueError(f"budget {budget} exceeds the documented limit {WEIGHT_LIMIT_PER_MIN} per minute")
        self.budget, self.window_s, self.min_interval_s = budget, window_s, min_interval_s
        self._clock, self._sleep = clock, sleep
        self._events: Deque[Tuple[float, int]] = deque()
        self._last_send: Optional[float] = None
        self._frozen_until = 0.0
        self._lock = threading.Lock()
        self.waited_s = 0.0
        self.sends = 0

    def _used(self, now: float) -> int:
        while self._events and now - self._events[0][0] >= self.window_s:
            self._events.popleft()
        return sum(w for _, w in self._events)

    def acquire(self, weight: int) -> None:
        if weight > self.budget:
            raise ValueError(f"weight {weight} larger than the whole budget {self.budget}")
        with self._lock:
            while True:
                now = self._clock()
                wait = max(0.0, self._frozen_until - now)
                if self._last_send is not None:
                    wait = max(wait, self.min_interval_s - (now - self._last_send))
                if self._used(now) + weight > self.budget and self._events:
                    wait = max(wait, self.window_s - (now - self._events[0][0]))
                if wait <= 1e-9:  # float noise on the clock must never keep a waiter spinning
                    break
                self.waited_s += wait
                self._sleep(wait)
            now = self._clock()
            self._events.append((now, weight))
            self._last_send = now
            self.sends += 1

    def adjust(self, delta: int) -> None:
        """Correct the last reservation with the real weight (negative = it was over-reserved)."""
        with self._lock:
            if self._events:
                t, w = self._events[-1]
                self._events[-1] = (t, max(0, w + int(delta)))

    def freeze(self, seconds: float) -> None:
        with self._lock:
            self._frozen_until = max(self._frozen_until, self._clock() + seconds)


def _check_base_url(url: str) -> str:
    u = urlparse(url)
    if url == HL_INFO_URL:
        return url
    if u.scheme in ("http", "https") and u.hostname in LOOPBACK:
        return url
    raise ValueError("base_url can only be the pinned Hyperliquid endpoint or a loopback address (mock server)")


def _check_body(body: Dict[str, Any]) -> None:
    t = body.get("type")
    if t not in ALLOWED_TYPES:
        raise ValueError(f"info query type {t!r} is outside the read-only whitelist {sorted(ALLOWED_TYPES)}")
    if t == "meta":
        if set(body) - {"type"}:
            raise ValueError("meta takes no parameter here (main dex only)")
        return
    if t == "candleSnapshot":
        req = body.get("req") or {}
        if req.get("interval") not in INTERVAL_MS or "startTime" not in req or "endTime" not in req:
            raise ValueError("candleSnapshot needs interval, startTime and endTime")
        starts, ends = [req["startTime"]], [req["endTime"]]
    else:
        if "startTime" not in body or "endTime" not in body or "coin" not in body:
            raise ValueError("fundingHistory needs coin, startTime and endTime (an open end would read up to now)")
        starts, ends = [body["startTime"]], [body["endTime"]]
    guard.assert_pre_validation_timestamp(starts + ends, what=f"{t} request window")
    if int(starts[0]) > int(ends[0]):
        raise ValueError("startTime after endTime")


class HLClient:
    def __init__(
        self,
        base_url: str = HL_INFO_URL,
        *,
        limiter: Optional[RateLimiter] = None,
        max_retries: int = 8,
        backoff_base_s: float = 5.0,
        backoff_cap_s: float = 120.0,
        jitter: float = 0.25,
        seed: int = 20261202,
        timeout_s: float = 60.0,
        sleep: Callable[[float], None] = time.sleep,
        client: Optional[httpx.Client] = None,
    ):
        self.base_url = _check_base_url(base_url)
        self.limiter = limiter or RateLimiter(sleep=sleep)
        self.max_retries, self.backoff_base_s, self.backoff_cap_s, self.jitter = (
            max_retries,
            backoff_base_s,
            backoff_cap_s,
            jitter,
        )
        self._rng = random.Random(seed)
        self._sleep = sleep
        self._client = client or httpx.Client(timeout=timeout_s, headers={"User-Agent": USER_AGENT})
        self.n_429 = 0
        self.n_requests = 0

    def backoff_delay(self, attempt: int, retry_after: Optional[float] = None) -> float:
        d = min(self.backoff_cap_s, self.backoff_base_s * (2**attempt)) * (1.0 + self.jitter * self._rng.random())
        return max(d, retry_after or 0.0)

    def _post(self, body: Dict[str, Any]) -> httpx.Response:
        # the ONE HTTP POST of this package: whitelisted read-only info query (HL takes its queries as a JSON body)
        return self._client.post(self.base_url, json=body)

    def info(self, body: Dict[str, Any]) -> Any:
        _check_body(body)  # date guard + whitelist BEFORE anything leaves
        n_max = max_items(body)
        last_status: Optional[int] = None
        for attempt in range(self.max_retries):
            self.limiter.acquire(info_weight(body, n_max))
            self.n_requests += 1
            try:
                resp = self._post(body)
            except (httpx.TimeoutException, httpx.TransportError):
                resp = None
            if resp is not None:
                last_status = resp.status_code
                if resp.status_code == 200:
                    try:
                        data = resp.json()
                    except ValueError:
                        data = None
                    if data is not None:
                        got = len(data) if isinstance(data, list) else 0
                        self.limiter.adjust(info_weight(body, got) - info_weight(body, n_max))
                        return data
                elif resp.status_code == 429 or resp.status_code >= 500:
                    ra = resp.headers.get("retry-after")
                    wait = self.backoff_delay(attempt, float(ra) if ra and ra.replace(".", "", 1).isdigit() else None)
                    if resp.status_code == 429:
                        self.n_429 += 1
                        self.limiter.freeze(wait)
                    self._sleep(wait)
                    continue
                else:
                    raise HLClientError(f"HTTP {resp.status_code} on the info endpoint", resp.status_code)
            self._sleep(self.backoff_delay(attempt))
        if last_status == 429:
            raise HLRateLimitError(f"info endpoint: HTTP 429 after {self.max_retries} attempts", 429)
        raise HLClientError(f"info endpoint: giving up after {self.max_retries} attempts", last_status)

    # ── typed helpers (bodies built here so every caller goes through the same checks) ─────────────────────
    def meta(self) -> Any:
        return self.info({"type": "meta"})

    def candles(self, coin: str, interval: str, start_ms: int, end_ms: int) -> List[dict]:
        rows = self.info(
            {
                "type": "candleSnapshot",
                "req": {"coin": coin, "interval": interval, "startTime": int(start_ms), "endTime": int(end_ms)},
            }
        )
        return parse_candles(rows)

    def funding(self, coin: str, start_ms: int, end_ms: int) -> List[dict]:
        rows = self.info({"type": "fundingHistory", "coin": coin, "startTime": int(start_ms), "endTime": int(end_ms)})
        return parse_funding(rows)


def parse_candles(rows: Any) -> List[dict]:
    """Candle rows as returned (keys t, T, o, h, l, c, v, n, i, s); every close time T and open time t is guarded."""
    if not isinstance(rows, list):
        raise HLClientError("candleSnapshot: answer is not a list")
    for r in rows:
        for k in ("t", "T", "o", "h", "l", "c", "v", "n"):
            if k not in r:
                raise HLClientError(f"candleSnapshot row without {k!r}")
    if rows:
        guard.assert_pre_validation_timestamp(
            [r["T"] for r in rows] + [r["t"] for r in rows], what="candleSnapshot rows"
        )
    return rows


def parse_funding(rows: Any) -> List[dict]:
    if not isinstance(rows, list):
        raise HLClientError("fundingHistory: answer is not a list")
    for r in rows:
        for k in ("coin", "fundingRate", "premium", "time"):
            if k not in r:
                raise HLClientError(f"fundingHistory row without {k!r}")
    if rows:
        guard.assert_pre_validation_timestamp([r["time"] for r in rows], what="fundingHistory rows")
    return rows
