"""
Public, read-only HTTP for thinbook.

* `PublicGet`: GET only, ONE pinned base URL (Kraken Futures public market data), shared client, global rate limiter,
  retries with exponential backoff on 429 / 5xx / timeouts / connection errors.
* `hyperliquid_info`: the only function of the whole `crypto` tree allowed to POST (the Hyperliquid info endpoint takes
  its read-only queries as a JSON body). Whitelisted query types, one pinned URL, >= 2.4 s spacing, retries.
Nothing here is authenticated; logs and error messages carry paths and counts only, never payloads.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Optional

import httpx

KRAKEN_BASE = "https://futures.kraken.com"
HL_INFO_URL = "https://api.hyperliquid.xyz/info"
HL_READ_ONLY_TYPES = frozenset({"meta", "fundingHistory", "candleSnapshot"})
HL_MIN_INTERVAL_S = 2.4
USER_AGENT = "sme-crypto-research/0.1 (public data)"


class PublicGetError(RuntimeError):
    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


def _retry_after(resp: httpx.Response, default: float) -> float:
    try:
        return min(60.0, max(0.0, float(resp.headers["retry-after"]))) if "retry-after" in resp.headers else default
    except ValueError:
        return default


class PublicGet:
    """Thread-safe GET-only client for the pinned Kraken Futures host."""

    def __init__(
        self,
        *,
        max_rps: float = 8.0,
        retries: int = 6,
        timeout: float = 60.0,
        backoff_base: float = 0.5,
        transport: Optional[httpx.BaseTransport] = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        if max_rps <= 0:
            raise ValueError("max_rps must be > 0")
        self._interval = 1.0 / max_rps
        self._retries = retries
        self._backoff = backoff_base
        self._sleep, self._clock = sleep, clock
        self._lock = threading.Lock()
        self._next = 0.0
        self.requests = 0
        self.retried = 0
        self._client = httpx.Client(
            base_url=KRAKEN_BASE,
            timeout=timeout,
            headers={"User-Agent": USER_AGENT},
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def _pace(self) -> None:
        with self._lock:
            now = self._clock()
            slot = max(now, self._next)
            self._next = slot + self._interval
            self.requests += 1
        if slot > now:
            self._sleep(slot - now)

    def get_json(self, path: str, params: Optional[dict] = None) -> Any:
        if not path.startswith("/") or path.startswith("//"):
            raise ValueError("path must be absolute on the pinned host")
        last_status: Optional[int] = None
        for attempt in range(self._retries + 1):
            self._pace()
            wait = self._backoff * (2 ** attempt)
            try:
                resp = self._client.get(path, params=params)
            except (httpx.TimeoutException, httpx.TransportError):
                resp = None
            if resp is not None:
                last_status = resp.status_code
                if resp.status_code == 200:
                    try:
                        return resp.json()
                    except ValueError:
                        pass
                elif resp.status_code == 429 or resp.status_code >= 500:
                    wait = _retry_after(resp, wait)
                else:
                    raise PublicGetError(f"HTTP {resp.status_code} on {path}", resp.status_code)
            if attempt < self._retries:
                self.retried += 1
                self._sleep(min(wait, 60.0))
        raise PublicGetError(f"giving up on {path} after {self._retries + 1} attempts", last_status)


_HL_LOCK = threading.Lock()
_HL_LAST: list = [None]
_HL_CLIENT: list = [None]


def hyperliquid_info(
    body: Any,
    *,
    client: Any = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    min_interval: float = HL_MIN_INTERVAL_S,
    retries: int = 5,
) -> Any:
    kind = body["type"] if isinstance(body, dict) and "type" in body else None
    if not isinstance(kind, str) or kind not in HL_READ_ONLY_TYPES:
        raise ValueError("hyperliquid_info: query type not in the read-only whitelist")
    with _HL_LOCK:
        if client is None:
            if _HL_CLIENT[0] is None:
                _HL_CLIENT[0] = httpx.Client(timeout=60.0, headers={"User-Agent": USER_AGENT})
            client = _HL_CLIENT[0]
        last_status: Optional[int] = None
        for attempt in range(1, retries + 1):
            if _HL_LAST[0] is not None:
                gap = min_interval - (clock() - _HL_LAST[0])
                if gap > 0:
                    sleep(gap)
            _HL_LAST[0] = clock()
            try:
                resp = client.post(HL_INFO_URL, json=body)
            except (httpx.TimeoutException, httpx.TransportError):
                resp = None
            if resp is not None:
                last_status = resp.status_code
                if resp.status_code == 200:
                    try:
                        return resp.json()
                    except ValueError:
                        pass
                elif resp.status_code != 429 and resp.status_code < 500:
                    raise PublicGetError(f"HTTP {resp.status_code} on the info endpoint", resp.status_code)
            if attempt < retries:
                sleep(20.0 * attempt)
        raise PublicGetError(f"info endpoint: giving up after {retries} attempts", last_status)
