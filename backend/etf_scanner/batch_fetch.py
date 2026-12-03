"""
etf_scanner/batch_fetch.py — Yahoo batch downloads that survive HTTP 429 (read only; no orders).
================================================================================
`bars.MultiVenueYahooSource.daily` fetches in chunks through `agent.data.market_cache.fetch_with_retry`,
which retries three times with 1-2 s pauses: fine for 72 tickers, not for ~1,100 under Yahoo's
anonymous rate limit. `BackoffFetcher` is a drop-in replacement for `bars.RecordingFetcher` (same
call signature, same `extras` attribute) that:

  * downloads with `yf.download(threads=True)` (one call per chunk of 150-200 symbols);
  * looks at the per-symbol errors yfinance records instead of raising (`yfinance.shared._ERRORS`);
    symbols whose error is a rate limit ("Too Many Requests", "Rate limited", 429) are NOT lost:
    after an exponential pause (base_delay, x2, capped, with jitter) only those symbols are asked
    again, up to `max_retries` times; the frames of the successful attempts are merged;
  * paces consecutive chunks (`pace_s`) so a long Stage-1 run does not trip the limiter at all;
  * uses a SHORT back-off for intraday requests (`interval` other than "1d": 2 retries from 2 s): a 429 in the
    middle of a 20-minute pre-close window must not cost ten minutes, the listing is simply reported missing.

A symbol that still fails after the retries is simply absent from the returned frame: the caller
(`fetch_with_retry` / `bars.daily`) reports it in `missing`, exactly as for a delisted ticker. The
fetcher never invents data and never raises on a rate limit.

Use: `MultiVenueYahooSource(..., fetcher_factory=backoff_factory(), batch=STAGE1_CHUNK)`.
"""

from __future__ import annotations

import random
import time
from typing import Callable, Dict, List, Mapping, Optional, Sequence

import pandas as pd

from etf_scanner import bars as B
from etf_scanner import params as PRM

RATE_LIMIT_MARKERS = ("too many requests", "rate limit", "rate-limit", "ratelimit", "429")


def is_rate_limit(message) -> bool:
    s = str(message).lower()
    return any(m in s for m in RATE_LIMIT_MARKERS)


def yfinance_errors() -> Dict[str, str]:
    """Per-symbol errors of the LAST yf.download call (yfinance.shared._ERRORS); {} when unavailable."""
    try:
        from yfinance import shared
        return {str(k).upper(): str(v) for k, v in dict(getattr(shared, "_ERRORS", {}) or {}).items()}
    except Exception:                                  # noqa: BLE001 — a probe must never raise
        return {}


def _per_symbol(raw: Optional[pd.DataFrame], symbols: Sequence[str]) -> Dict[str, pd.DataFrame]:
    """{symbol: frame} from a (multi-ticker) download, only the symbols with at least one row."""
    out: Dict[str, pd.DataFrame] = {}
    if raw is None or raw.empty:
        return out
    if isinstance(raw.columns, pd.MultiIndex):
        present = set(raw.columns.get_level_values(0))
        for s in symbols:
            if s in present:
                df = raw[s].dropna(how="all")
                if not df.empty:
                    out[s] = df
    elif len(symbols) == 1:
        df = raw.dropna(how="all")
        if not df.empty:
            out[symbols[0]] = df
    return out


class BackoffFetcher(B.RecordingFetcher):
    """RecordingFetcher with a per-symbol 429 retry (see the module docstring).

    download     yf.download-compatible callable (tests inject a fake one)
    errors       callable returning the per-symbol errors of the last download (default: yfinance's)
    sleep, rng   injected for tests; rng.uniform(0, jitter) is added to every pause
    """

    def __init__(self, auto_adjust: bool = False, download: Optional[Callable[..., pd.DataFrame]] = None,
                 errors: Callable[[], Mapping[str, str]] = yfinance_errors,
                 sleep: Callable[[float], None] = time.sleep, max_retries: int = 5, base_delay: float = 20.0,
                 max_delay: float = 300.0, jitter: float = 5.0, pace_s: float = 0.0,
                 rng: Optional[random.Random] = None, intraday_retries: int = 2, intraday_base_delay: float = 2.0):
        super().__init__(auto_adjust=auto_adjust, download=download)
        self._errors = errors
        self._sleep = sleep
        self.max_retries = max_retries
        self.base_delay = base_delay
        self.max_delay = max_delay
        self.jitter = jitter
        self.pace_s = pace_s
        self.intraday_retries = intraday_retries
        self.intraday_base_delay = intraday_base_delay
        self._rng = rng or random.Random(20261203)
        self.rate_limited: List[str] = []              # symbols still rate limited after the last retry
        self.pauses: List[float] = []                  # the pauses taken (observability / tests)

    def _pause(self, attempt: int, base: Optional[float] = None) -> float:
        b = self.base_delay if base is None else base
        return min(self.max_delay, b * (2.0 ** attempt)) + self._rng.uniform(0.0, self.jitter)

    def _once(self, symbols: Sequence[str], kw: Mapping) -> pd.DataFrame:
        dl = self.download
        if dl is None:
            import yfinance as yf
            dl = yf.download
        raw = dl(list(symbols), progress=False, threads=True, group_by="ticker", auto_adjust=self.auto_adjust,
                 actions=not self.auto_adjust, **kw)
        self._record(raw, symbols)
        return raw

    def __call__(self, symbols: Sequence[str], **kw) -> pd.DataFrame:
        symbols = list(symbols)
        if self.pace_s > 0:
            self._sleep(self.pace_s)
        frames: Dict[str, pd.DataFrame] = {}
        todo = symbols
        self.rate_limited = []
        intraday = str(kw.get("interval", "1d")) != "1d"
        retries = min(self.max_retries, self.intraday_retries) if intraday else self.max_retries
        base = min(self.base_delay, self.intraday_base_delay) if intraday else None
        for attempt in range(retries + 1):
            raw = self._once(todo, kw)
            frames.update(_per_symbol(raw, todo))
            errs = {k: v for k, v in self._errors().items() if is_rate_limit(v)}
            limited = [s for s in todo if s.upper() in errs and s not in frames]
            if not limited:
                self.rate_limited = []
                break
            if attempt == retries:
                self.rate_limited = limited
                break
            wait = self._pause(attempt, base)
            self.pauses.append(wait)
            self._sleep(wait)
            todo = limited
        if not frames:
            return pd.DataFrame()
        return pd.concat(frames, axis=1)               # MultiIndex (symbol, field), as group_by="ticker"


def backoff_factory(**opts) -> Callable[[bool], B.RecordingFetcher]:
    """`fetcher_factory` for MultiVenueYahooSource: a BackoffFetcher per chunk. Both the raw and the
    adjusted request go through a RecordingFetcher (the adjusted one is `auto_adjust=True`)."""
    def factory(adjusted: bool) -> B.RecordingFetcher:
        return BackoffFetcher(auto_adjust=bool(adjusted), **opts)
    return factory


def backoff_source(venues: Mapping[str, str], currencies: Mapping[str, str], chunk: int = PRM.STAGE1_CHUNK,
                   **opts) -> B.MultiVenueYahooSource:
    """A MultiVenueYahooSource that downloads in chunks of `chunk` with the 429-aware fetcher."""
    return B.MultiVenueYahooSource(venues=dict(venues), currencies=dict(currencies),
                                   fetcher_factory=backoff_factory(**opts), batch=chunk)
