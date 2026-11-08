"""
crypto/http.py — rate-limited, public-only REST client.

Respects the exchange REST weight budget: a trailing 60 s ledger of the weight we
spent plus the server-reported `X-MBX-USED-WEIGHT-1M` header (when present)
decide how long to wait. 429 -> sleep `Retry-After` and retry (bounded); 418
(IP ban) -> raise immediately, never retry. Only GET is exposed: there is no
code path that can place an order (and no credentials are ever attached).
"""

from __future__ import annotations

import time
from collections import deque
from typing import Any, Callable, Deque, Mapping, Optional, Tuple

import httpx


class RateLimitError(RuntimeError):
    pass


class IpBannedError(RuntimeError):
    pass


class WeightLimiter:
    """Trailing-window weight budget (per minute) with an injectable clock/sleep."""

    def __init__(
        self,
        limit_per_min: int,
        budget_fraction: float = 0.25,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if limit_per_min <= 0 or not (0 < budget_fraction <= 1):
            raise ValueError("limit_per_min > 0 and 0 < budget_fraction <= 1 required")
        self.budget = max(1, int(limit_per_min * budget_fraction))
        self._clock, self._sleep = clock, sleep
        self._spent: Deque[Tuple[float, int]] = deque()
        self.server_used: Optional[int] = None
        self.waited_s = 0.0

    def _prune(self, now: float) -> int:
        while self._spent and now - self._spent[0][0] >= 60.0:
            self._spent.popleft()
        return sum(w for _, w in self._spent)

    def acquire(self, weight: int) -> None:
        if weight > self.budget:
            raise ValueError(f"single request weight {weight} exceeds the configured per-minute budget {self.budget}")
        while True:
            now = self._clock()
            used = self._prune(now)
            if self.server_used is not None:
                used = max(used, self.server_used)
            if used + weight <= self.budget:
                self._spent.append((now, weight))
                return
            wait = 60.0 - (now - self._spent[0][0]) if self._spent else 1.0
            wait = max(wait, 0.05)
            self.waited_s += wait
            self.server_used = None  # stale after sleeping; the next response refreshes it
            self._sleep(wait)

    def observe(self, headers: Mapping[str, str]) -> None:
        v = headers.get("x-mbx-used-weight-1m") or headers.get("X-MBX-USED-WEIGHT-1M")
        if v is not None:
            try:
                self.server_used = int(v)
            except ValueError:
                pass


class RestClient:
    def __init__(
        self,
        base_url: str,
        limiter: WeightLimiter,
        *,
        timeout_s: float = 20.0,
        transport: Optional[httpx.BaseTransport] = None,
        max_429_retries: int = 3,
        sleep: Callable[[float], None] = time.sleep,
        user_agent: str = "sme-crypto-research/0.1 (public data)",
    ):
        self.base_url = base_url.rstrip("/")
        self.limiter = limiter
        self.max_429_retries = max_429_retries
        self._sleep = sleep
        self._client = httpx.Client(
            base_url=self.base_url, timeout=timeout_s, transport=transport, headers={"User-Agent": user_agent}
        )
        self.requests = 0

    def get(self, path: str, params: Optional[Mapping[str, Any]] = None, *, weight: int) -> Any:
        for attempt in range(self.max_429_retries + 1):
            self.limiter.acquire(weight)
            resp = self._client.get(path, params=dict(params or {}))
            self.requests += 1
            self.limiter.observe(resp.headers)
            if resp.status_code == 418:
                raise IpBannedError(
                    f"HTTP 418 from {self.base_url}{path}: IP banned; Retry-After="
                    f"{resp.headers.get('retry-after')}s. Stop and wait, do not retry."
                )
            if resp.status_code == 429:
                retry_after = float(resp.headers.get("retry-after", "10") or 10)
                if attempt >= self.max_429_retries:
                    raise RateLimitError(f"HTTP 429 from {path} after {attempt + 1} attempts")
                self._sleep(retry_after)
                continue
            if resp.status_code in (403, 451):
                raise RuntimeError(
                    f"HTTP {resp.status_code} from {self.base_url}{path}: blocked (geo-restriction or WAF). "
                    "Public market data only; try the market-data mirror "
                    "(BinanceAdapter(spot_rest='https://data-api.binance.vision')) or another network. Not retried."
                )
            resp.raise_for_status()
            return resp.json()
        raise RateLimitError("unreachable")  # pragma: no cover

    def close(self) -> None:
        self._client.close()
