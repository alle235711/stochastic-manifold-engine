"""
services/intraday_bars.py — intraday bars for the Intraday Sniper signals.
================================================================================
DATA ONLY: nothing here (nor anything it imports from ib_insync) can place,
modify or cancel an order; a structural test (tests/test_sniper_no_orders.py)
forbids the order symbols in this module.

BarSource.bars(ticker, interval, lookback_days, now=None) -> DataFrame
    index   bar_start (UTC, tz-aware), regular NYSE session only
    columns open, high, low, close, volume, bar_end (UTC), source
            ("ibkr" | "yahoo"), fetched_utc
    closed bars only: bar_end <= now - grace (the bar in progress, which
    both IBKR and Yahoo return, is dropped). Session grid, early closes and
    bar_end = min(start + interval, session close) are those of the
    Intraday Sniper (agent.sniper.data.to_bars).

IbkrBarSource   enabled only with IBKR_ENABLED=true; its own connection with
                clientId IBKR_SNIPER_CLIENT_ID (default 53: CLAUDE.md reserves
                53+ for new IBKR consumers; the app uses 17, the paper jobs
                51/52), reqHistoricalData(useRTH=True, whatToShow="TRADES",
                formatDate=2). Pacing: at most one request per (ticker,
                interval) per bar of that interval; a second call inside the
                same bar is served from the previous answer. Each request
                connects, fetches and disconnects in a private event loop
                (the sniper process is synchronous).
YahooBarSource  yfinance through agent.data.market_cache.fetch_with_retry
                (three attempts, backoff 1/2/4 s); depth: 5m/15m 60 days,
                1m 7 days (Yahoo's limits).
FallbackBarSource  IBKR first, then Yahoo; records why it fell back
                ("disabled", "unreachable", "no_permissions", "error") and
                never raises to the caller: when both fail it returns an
                empty frame with the reasons in .last.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

import pandas as pd

INTERVAL_MINUTES = {"1m": 1, "5m": 5, "15m": 15}
YAHOO_MAX_DAYS = {"1m": 7, "5m": 60, "15m": 60}
IBKR_BAR_SIZE = {"1m": "1 min", "5m": "5 mins", "15m": "15 mins"}
# historical-data request depth per bar size (IBKR serves at most about a
# week of 1-minute bars and a few months of 5/15-minute bars per request)
IBKR_MAX_DAYS = {"1m": 5, "5m": 30, "15m": 60}
DEFAULT_GRACE = timedelta(minutes=3)
COLUMNS = ["open", "high", "low", "close", "volume", "bar_end", "source",
           "fetched_utc"]
# IBKR error codes that mean "no market-data permission / subscription"
PERMISSION_CODES = {162, 354, 10089, 10090, 10167, 10168, 10197}
FALLBACK_REASONS = ("disabled", "unreachable", "no_permissions", "error")


class BarSourceError(Exception):
    """A source could not serve bars; `reason` is one of FALLBACK_REASONS
    (or "yahoo_failed")."""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _env_flag(name: str, default: str = "false") -> bool:
    return os.environ.get(name, default).strip().lower() in {
        "1", "true", "yes", "on"}


def empty_frame() -> pd.DataFrame:
    df = pd.DataFrame(columns=COLUMNS)
    df.index = pd.DatetimeIndex([], tz="UTC", name="bar_start")
    return df


def normalize_frame(raw: pd.DataFrame, interval: str, now, grace: timedelta,
                    source: str, fetched: datetime) -> pd.DataFrame:
    """OHLCV frame (any timezone, Open/High/Low/Close/Volume) -> closed
    regular-session bars in the BarSource schema."""
    from agent.sniper.data import closed, to_bars
    if interval not in INTERVAL_MINUTES:
        raise ValueError(f"unsupported interval {interval!r}")
    b = closed(to_bars(raw, INTERVAL_MINUTES[interval]), now, grace)
    if b is None or b.empty:
        return empty_frame()
    out = pd.DataFrame({
        "open": b["Open"].astype(float), "high": b["High"].astype(float),
        "low": b["Low"].astype(float), "close": b["Close"].astype(float),
        "volume": (b["Volume"].astype(float) if "Volume" in b.columns
                   else 0.0),
        "bar_end": b["bar_end"]}, index=b.index)
    out.index.name = "bar_start"
    out["source"] = source
    out["fetched_utc"] = pd.Timestamp(fetched).tz_convert("UTC") \
        if pd.Timestamp(fetched).tzinfo else \
        pd.Timestamp(fetched).tz_localize("UTC")
    return out.dropna(subset=["open", "high", "low", "close"])


class BarSource:
    """Interface: bars(ticker, interval, lookback_days, now=None)."""
    name = "base"

    def __init__(self, grace: timedelta = DEFAULT_GRACE,
                 clock: Callable[[], datetime] = utc_now):
        self.grace = grace
        self.clock = clock

    def bars(self, ticker: str, interval: str, lookback_days: int,
             now=None) -> pd.DataFrame:            # pragma: no cover
        raise NotImplementedError


# ── Yahoo ────────────────────────────────────────────────────────────────
class YahooBarSource(BarSource):
    name = "yahoo"

    def __init__(self, fetcher: Optional[Callable[..., pd.DataFrame]] = None,
                 sleep: Callable[[float], None] = time.sleep, **kw):
        super().__init__(**kw)
        self.fetcher = fetcher
        self.sleep = sleep

    def bars(self, ticker, interval, lookback_days, now=None):
        from agent.data.market_cache import (
            fetch_with_retry, yahoo_symbol, yf_fetcher,
        )
        if interval not in YAHOO_MAX_DAYS:
            raise BarSourceError("error", f"interval {interval}")
        now = now or self.clock()
        days = max(1, min(int(lookback_days), YAHOO_MAX_DAYS[interval]))
        sym = yahoo_symbol(ticker)
        errors: List[str] = []
        got, missing = fetch_with_retry(self.fetcher or yf_fetcher, [sym],
                                        sleep=self.sleep, errors=errors,
                                        period=f"{days}d", interval=interval)
        if missing or sym not in got:
            raise BarSourceError("yahoo_failed",
                                 "; ".join(errors) or "no rows")
        return normalize_frame(got[sym], interval, now, self.grace,
                               self.name, self.clock())


# ── IBKR (historical data only) ──────────────────────────────────────────
def _run_coroutine(factory: Callable[[], Any]) -> Any:
    """Run factory() to completion in a private event loop on a dedicated
    thread: the caller's event-loop state (running or not) is untouched."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
        return ex.submit(lambda: asyncio.run(factory())).result()


class IbkrBarSource(BarSource):
    name = "ibkr"

    def __init__(self, enabled: Optional[bool] = None,
                 host: Optional[str] = None, port: Optional[int] = None,
                 client_id: Optional[int] = None,
                 timeout: Optional[float] = None,
                 ib_factory: Optional[Callable[[], Any]] = None,
                 contract_factory: Optional[Callable[[str], Any]] = None,
                 **kw):
        super().__init__(**kw)
        self.enabled = _env_flag("IBKR_ENABLED") if enabled is None \
            else bool(enabled)
        self.host = host or os.environ.get("IBKR_HOST", "127.0.0.1")
        self.port = int(port or os.environ.get("IBKR_PORT", "7497"))
        self.client_id = int(client_id if client_id is not None else
                             os.environ.get("IBKR_SNIPER_CLIENT_ID", "53"))
        self.timeout = float(timeout if timeout is not None else
                             os.environ.get("IBKR_CONNECT_TIMEOUT", "4"))
        self.ib_factory = ib_factory
        self.contract_factory = contract_factory
        self._lock = threading.Lock()
        self._failed: Dict[Tuple[str, str], Tuple[int, BarSourceError]] = {}
        self._paced: Dict[Tuple[str, str],
                          Tuple[int, pd.DataFrame, datetime]] = {}
        self.requests = 0

    def _bar_slot(self, interval: str, now) -> int:
        m = INTERVAL_MINUTES[interval]
        return int(pd.Timestamp(now).timestamp() // (60 * m))

    def _contract(self, ticker: str):
        if self.contract_factory is not None:
            return self.contract_factory(ticker)
        from services.market_data import make_ib_contract
        return make_ib_contract(ticker)

    async def _fetch(self, ticker: str, interval: str, days: int):
        if self.ib_factory is not None:
            ib = self.ib_factory()
        else:
            from ib_insync import IB
            ib = IB()
        errors: List[Tuple[int, str]] = []

        def on_error(_req_id, code, msg, *_rest):
            errors.append((int(code), str(msg)))
        ib.errorEvent += on_error
        try:
            try:
                await asyncio.wait_for(
                    ib.connectAsync(self.host, self.port,
                                    clientId=self.client_id,
                                    timeout=self.timeout),
                    timeout=self.timeout + 2.0)
            except Exception as exc:
                raise BarSourceError("unreachable",
                                     f"{type(exc).__name__}: {exc}")
            try:
                bars = await ib.reqHistoricalDataAsync(
                    self._contract(ticker), endDateTime="",
                    durationStr=f"{days} D",
                    barSizeSetting=IBKR_BAR_SIZE[interval],
                    whatToShow="TRADES", useRTH=True, formatDate=2)
            except BarSourceError:
                raise
            except Exception as exc:
                raise BarSourceError("error", f"{type(exc).__name__}: {exc}")
            if not bars:
                perm = [(c, m) for c, m in errors if c in PERMISSION_CODES
                        or "permission" in m.lower()]
                if perm:
                    raise BarSourceError("no_permissions",
                                         f"{perm[0][0]}: {perm[0][1]}")
                raise BarSourceError("error", "empty historical data" + (
                    f" ({errors[0][0]}: {errors[0][1]})" if errors else ""))
            return bars
        finally:
            try:
                ib.errorEvent -= on_error
            except Exception:
                pass
            try:
                ib.disconnect()
            except Exception:
                pass

    def bars(self, ticker, interval, lookback_days, now=None):
        if not self.enabled:
            raise BarSourceError("disabled", "IBKR_ENABLED is not true")
        if interval not in IBKR_BAR_SIZE:
            raise BarSourceError("error", f"interval {interval}")
        now = now or self.clock()
        key = (ticker, interval)
        slot = self._bar_slot(interval, now)
        with self._lock:
            hit = self._paced.get(key)
            if hit is not None and hit[0] == slot:     # same bar: no request
                return normalize_frame(hit[1], interval, now, self.grace,
                                       self.name, hit[2])
            bad = self._failed.get(key)
            if bad is not None and bad[0] == slot:     # failed in this bar
                raise bad[1]
        days = max(1, min(int(lookback_days), IBKR_MAX_DAYS[interval]))
        self.requests += 1
        try:
            bars = _run_coroutine(lambda: self._fetch(ticker, interval,
                                                      days))
        except BarSourceError as exc:
            with self._lock:
                self._failed[key] = (slot, exc)
            raise
        except Exception as exc:
            err = BarSourceError("error", f"{type(exc).__name__}: {exc}")
            with self._lock:
                self._failed[key] = (slot, err)
            raise err
        raw = pd.DataFrame(
            [(pd.Timestamp(b.date), b.open, b.high, b.low, b.close,
              b.volume) for b in bars],
            columns=["date", "Open", "High", "Low", "Close", "Volume"])
        idx = pd.DatetimeIndex(raw.pop("date"))
        raw.index = idx.tz_localize("UTC") if idx.tz is None else \
            idx.tz_convert("UTC")
        fetched = self.clock()
        with self._lock:
            self._paced[key] = (slot, raw, fetched)
        return normalize_frame(raw, interval, now, self.grace, self.name,
                               fetched)


# ── fallback ─────────────────────────────────────────────────────────────
class FallbackBarSource(BarSource):
    """IBKR, then Yahoo; never raises. .last describes the latest call."""
    name = "fallback"

    def __init__(self, primary: Optional[BarSource] = None,
                 fallback: Optional[BarSource] = None, **kw):
        super().__init__(**kw)
        self.primary = primary if primary is not None else \
            IbkrBarSource(grace=self.grace, clock=self.clock)
        self.fallback = fallback if fallback is not None else \
            YahooBarSource(grace=self.grace, clock=self.clock)
        self.last: Dict[str, Any] = {}

    def bars(self, ticker, interval, lookback_days, now=None):
        reason, detail = None, None
        try:
            df = self.primary.bars(ticker, interval, lookback_days, now)
            self.last = {"source": self.primary.name, "fallback_reason": None,
                         "detail": None, "rows": int(len(df)),
                         "interval": interval, "at_utc": self.clock()}
            return df
        except BarSourceError as exc:
            reason, detail = exc.reason, exc.detail
        except Exception as exc:                      # never to the loop
            reason, detail = "error", f"{type(exc).__name__}: {exc}"
        try:
            df = self.fallback.bars(ticker, interval, lookback_days, now)
            self.last = {"source": self.fallback.name,
                         "fallback_reason": reason, "detail": detail,
                         "rows": int(len(df)), "interval": interval,
                         "at_utc": self.clock()}
            return df
        except Exception as exc:
            self.last = {"source": None, "fallback_reason": reason,
                         "detail": f"{detail}; yahoo: "
                                   f"{type(exc).__name__}: {exc}",
                         "rows": 0, "interval": interval,
                         "at_utc": self.clock()}
            return empty_frame()


def default_bar_source(grace: timedelta = DEFAULT_GRACE) -> FallbackBarSource:
    return FallbackBarSource(grace=grace)
