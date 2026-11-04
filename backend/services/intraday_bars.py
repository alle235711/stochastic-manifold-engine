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

IbkrBarSource   enabled only with IBKR_ENABLED=true; its own READ-ONLY
                connection (integrations.ibkr.connection) with the "sniper"
                clientId of integrations/ibkr/client_ids.py (53,
                IBKR_SNIPER_CLIENT_ID), reqHistoricalData(useRTH=True,
                whatToShow="TRADES", formatDate=2). Pacing: at most one
                request per (ticker, interval) per bar of that interval; a
                second call inside the same bar is served from the previous
                answer. Each request connects, fetches and disconnects in a
                private event loop (the sniper process is synchronous).
                Delayed data: without a market-data subscription even the
                recent historical bars of IBKR lag about 15 minutes. During
                the session (from the first closed bar to the close + 30
                min) the newest IBKR bar must end at the expected bar end
                floor(now - grace) on the interval grid (capped at the
                close); if it does not, the source raises
                BarSourceError("delayed") and the fallback serves Yahoo.
                When services.ibkr_capabilities says the bars are delayed,
                IBKR is skipped in that window without a request. Outside
                that window IBKR is used as is (complete history).
YahooBarSource  yfinance through agent.data.market_cache.fetch_with_retry
                (three attempts, backoff 1/2/4 s); depth: 5m/15m 60 days,
                1m 7 days (Yahoo's limits).
FallbackBarSource  IBKR first, then Yahoo; records why it fell back
                ("disabled", "unreachable", "no_permissions", "delayed",
                "error") and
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
FALLBACK_REASONS = ("disabled", "unreachable", "no_permissions", "error",
                    "delayed")
# the delayed-bar check runs from the first closed bar of the session to
# the close + this margin (IBKR's delayed history lags ~15-20 minutes)
DELAY_CHECK_AFTER_CLOSE = timedelta(minutes=30)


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


def expected_last_bar_end(interval: str, now, grace: timedelta
                          ) -> Optional[pd.Timestamp]:
    """End of the newest bar that must be closed at `now` during the
    regular session (09:30 open grid, capped at the session close), or None
    outside the delayed-bar check window (no session, before the first
    closed bar, later than the close + DELAY_CHECK_AFTER_CLOSE)."""
    from agent.nyse import NY, is_session, session_close
    t = pd.Timestamp(now)
    t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
    day = t.tz_convert(NY).date()
    if not is_session(day):
        return None
    op = pd.Timestamp(datetime(day.year, day.month, day.day, 9, 30),
                      tz=NY).tz_convert("UTC")
    cl = pd.Timestamp(session_close(day)).tz_convert("UTC")
    if t >= cl + DELAY_CHECK_AFTER_CLOSE:
        return None
    step = pd.Timedelta(minutes=INTERVAL_MINUTES[interval])
    k = int((t - pd.Timedelta(grace) - op) // step)
    if k < 1:
        return None
    return min(op + k * step, cl)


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
                 capability: Optional[Callable[[], str]] = None,
                 **kw):
        super().__init__(**kw)
        from integrations.ibkr.client_ids import client_id as registry_id
        from integrations.ibkr.connection import ibkr_settings
        settings = ibkr_settings()
        self.enabled = _env_flag("IBKR_ENABLED") if enabled is None \
            else bool(enabled)
        self.host = host or settings.host
        self.port = int(port or settings.port)
        self.client_id = int(client_id if client_id is not None else
                             registry_id("sniper"))
        self.timeout = float(timeout if timeout is not None else
                             settings.timeout)
        self.ib_factory = ib_factory
        self.contract_factory = contract_factory
        if capability is None:
            from services.ibkr_capabilities import bars_mode as capability
        self.capability = capability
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
            from integrations.ibkr.connection import connect_ibkr_async
            try:
                await connect_ibkr_async(self.client_id, ib=ib,
                                         timeout=self.timeout,
                                         host=self.host, port=self.port)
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
        expected = expected_last_bar_end(interval, now, self.grace)
        if expected is not None and self.capability() != "realtime":
            raise BarSourceError("delayed", "IBKR bars are delayed "
                                 "(capability), latest bars from Yahoo")
        with self._lock:
            hit = self._paced.get(key)
            if hit is not None and hit[0] == slot:     # same bar: no request
                return self._fresh(normalize_frame(
                    hit[1], interval, now, self.grace, self.name, hit[2]),
                    expected)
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
        try:
            return self._fresh(normalize_frame(raw, interval, now,
                                               self.grace, self.name,
                                               fetched), expected)
        except BarSourceError as exc:
            with self._lock:
                self._failed[key] = (slot, exc)
                self._paced.pop(key, None)
            raise

    @staticmethod
    def _fresh(df: pd.DataFrame, expected: Optional[pd.Timestamp]
               ) -> pd.DataFrame:
        """During the session the newest bar must end at `expected`; IBKR
        without a subscription lags ~15 minutes -> BarSourceError."""
        if expected is None:
            return df
        last = df["bar_end"].max() if not df.empty else None
        if last is None or pd.isna(last) or pd.Timestamp(last) < expected:
            raise BarSourceError(
                "delayed", f"newest IBKR bar ends {last}, expected "
                f"{expected} (no real-time subscription?)")
        return df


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
