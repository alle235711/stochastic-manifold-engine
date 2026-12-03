"""
etf_scanner/bars.py — daily and intraday bars of ETFs listed on several venues (Yahoo).
================================================================================
`MultiVenueYahooSource` is a dedicated adapter: it implements the
`services.intraday_bars.BarSource` interface and reuses the retry/backoff of
`agent.data.market_cache.fetch_with_retry` (and `yf_fetcher` for the
auto-adjusted daily series), but neither of those modules is changed:

* symbols keep their venue suffix (`venues.yahoo_ticker`; `yahoo_symbol`,
  which turns every "." into "-", is never called for a suffixed ticker);
* sessions, early closes and timezones are those of the listing's venue
  (`venues`, exchange_calendars), not NYSE's;
* `services/screener/basket.py` is NOT used, so its deterministic JSON
  fallback can never inject synthetic prices.

Daily bars, `daily(tickers, start, end, adjusted)`:
  adjusted=True   yf.download(auto_adjust=True) through `yf_fetcher` — for
                  trend statistics (slope, R^2, positive months, drawdown of
                  the trend window). Yahoo rescales the whole past at every
                  dividend: inside a window ending at t the factors of later
                  dividends are one constant, so log slopes, R^2, signs of
                  monthly returns and drawdowns computed at t are unchanged.
  adjusted=False  yf.download(auto_adjust=False, actions=True) through
                  `RecordingFetcher` — executable price levels for drawdowns
                  and forward returns; the cash dividends (ex-date rows) and
                  "Adj Close" are kept as columns. Yahoo's "Close" is still
                  split-adjusted (returns across a split are right, levels
                  before it are not the printed ones).
Normalisation (`normalize_daily`, in this order):
  1. index -> naive session date in the venue timezone, duplicates dropped;
  2. dividend units (raw only): D / C_prev > 0.2 means the dividend is in the
     sub-unit of a unit price (D / 100); for a sub-unit listing (GBX) a ratio
     < 0.0005 means the dividend is in pounds (D * 100);
  3. sub-unit prices to the ISO unit (GBX * 0.01 = GBP);
  4. causal 100x repair: a price 50x-200x (or 1/200-1/50) the previous valid
     close is a pence/pound glitch and is rescaled (counted);
  5. rows on/after the cutoff dropped (counted) — the request itself already
     ends at the cutoff;
  6. reindex on the venue sessions between the first and the last row: rows
     on non-sessions dropped (counted), missing sessions are NaN (never
     forward-filled);
  7. stale rows (volume 0 and O = H = L = C = previous close: Yahoo repeats the
     last price on a day without trades) become NaN with `stale = True`;
  8. `open_ok` = the open lies in [low, high] and is > 0.

Intraday bars, `bars(ticker, "5m"|"15m", lookback_days, now)` (BarSource
schema + `session` and `minutes_to_close`): raw prices, bar starts on the
venue grid (open + k * interval, before the session close, early closes
included), bar_end = min(start + interval, close), closed bars only (bar_end
<= now - grace). Yahoo serves 60 days of 5m/15m bars, i.e. only recent data:
the intraday path is operational (live scanner) and refuses to run when the
source carries a study cutoff.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from services.intraday_bars import (
    DEFAULT_GRACE, INTERVAL_MINUTES, YAHOO_MAX_DAYS, BarSource, BarSourceError, empty_frame, utc_now,
)

from . import venues as V

PRICE_COLS = ["open", "high", "low", "close"]
GLITCH_HI = (50.0, 200.0)          # ratio to the previous close read as a pence/pound glitch
GLITCH_LO = (1 / 200.0, 1 / 50.0)
DIV_RATIO_HI = 0.2
DIV_RATIO_LO_SUBUNIT = 0.0005
INTRADAY_INTERVALS = ("5m", "15m")

Fetcher = Callable[..., pd.DataFrame]


class UnitUnknownError(ValueError):
    """An LSE listing without its catalogue currency: pence or pounds cannot be told apart."""


class CutoffError(RuntimeError):
    """A request or a row reaches the study cutoff."""


# ── fetchers ──────────────────────────────────────────────────────────────
class RecordingFetcher:
    """yf.download-compatible fetcher for `fetch_with_retry` that also records, per symbol,
    the columns `_split` drops ("Adj Close", "Dividends", "Stock Splits", "Capital Gains")."""

    EXTRA = ("Adj Close", "Dividends", "Stock Splits", "Capital Gains")

    def __init__(self, auto_adjust: bool = False, download: Optional[Callable[..., pd.DataFrame]] = None):
        self.auto_adjust = auto_adjust
        self.download = download
        self.extras: Dict[str, pd.DataFrame] = {}

    def __call__(self, symbols: Sequence[str], **kw) -> pd.DataFrame:
        dl = self.download
        if dl is None:
            import yfinance as yf
            dl = yf.download
        raw = dl(list(symbols), progress=False, threads=True, group_by="ticker",
                 auto_adjust=self.auto_adjust, actions=not self.auto_adjust, **kw)
        self._record(raw, symbols)
        return raw

    def _record(self, raw: Optional[pd.DataFrame], symbols: Sequence[str]) -> None:
        if raw is None or raw.empty:
            return
        for s in symbols:
            if isinstance(raw.columns, pd.MultiIndex):
                if s not in raw.columns.get_level_values(0):
                    continue
                df = raw[s]
            elif len(symbols) == 1:
                df = raw
            else:
                continue
            cols = [c for c in self.EXTRA if c in df.columns]
            if cols:
                ex = df[cols].copy()
                self.extras[s] = ex.loc[~ex.index.duplicated(keep="last")].sort_index()


def default_fetcher_factory(adjusted: bool) -> Fetcher:
    if adjusted:
        from agent.data.market_cache import yf_fetcher
        return yf_fetcher
    return RecordingFetcher(auto_adjust=False)


# ── normalisation ─────────────────────────────────────────────────────────
def _naive_local_dates(index, tz: str) -> pd.DatetimeIndex:
    idx = pd.DatetimeIndex(pd.to_datetime(index))
    if idx.tz is not None:
        idx = idx.tz_convert(tz).tz_localize(None)
    return idx.normalize()


def fix_dividend_units(div: pd.Series, close_prev: pd.Series, scale: float) -> Tuple[pd.Series, int]:
    """Dividends in the price unit of the raw quotes (before the sub-unit scaling)."""
    d = div.astype(float).fillna(0.0).copy()
    fixes = 0
    for t in d.index[d > 0]:
        cp = close_prev.get(t, np.nan)
        if not (np.isfinite(cp) and cp > 0):
            continue
        r = d[t] / cp
        if r > DIV_RATIO_HI:
            d[t] = d[t] / 100.0
            fixes += 1
        elif scale == 0.01 and r < DIV_RATIO_LO_SUBUNIT:
            d[t] = d[t] * 100.0
            fixes += 1
    return d, fixes


def repair_unit_glitches(df: pd.DataFrame, cols: Sequence[str] = PRICE_COLS) -> Tuple[pd.DataFrame, int]:
    """Causal: each price is compared with the previous valid (repaired) close."""
    out = df.copy()
    vals = out[list(cols)].to_numpy(dtype=float, copy=True)
    ci = list(cols).index("close")
    prev = np.nan
    n = 0
    for i in range(len(vals)):
        if np.isfinite(prev) and prev > 0:
            for j in range(vals.shape[1]):
                x = vals[i, j]
                if not (np.isfinite(x) and x > 0):
                    continue
                r = x / prev
                if GLITCH_HI[0] <= r <= GLITCH_HI[1]:
                    vals[i, j] = x / 100.0
                    n += 1
                elif GLITCH_LO[0] <= r <= GLITCH_LO[1]:
                    vals[i, j] = x * 100.0
                    n += 1
        c = vals[i, ci]
        if np.isfinite(c) and c > 0:
            prev = c
    out[list(cols)] = vals
    return out, n


def normalize_daily(raw: pd.DataFrame, venue: V.Venue, currency: str, *,
                    extras: Optional[pd.DataFrame] = None, adjusted: bool,
                    cutoff: Optional[date] = None) -> Tuple[pd.DataFrame, Dict]:
    """Yahoo daily OHLCV (+ extras) -> venue-session frame; see the module docstring."""
    rep: Dict = {"venue": venue.code, "currency": V.iso_currency(currency), "adjusted": adjusted,
                 "rows_in": 0 if raw is None else int(len(raw)), "dividend_unit_fixes": 0,
                 "glitch_repairs": 0, "after_cutoff_dropped": 0, "non_session_dropped": 0,
                 "non_session_examples": [], "missing_sessions": 0, "stale": 0}
    cols = ["open", "high", "low", "close", "volume", "stale", "open_ok"]
    if not adjusted:
        cols[5:5] = ["dividend", "adj_close"]
    if raw is None or raw.empty:
        return pd.DataFrame(columns=cols, index=pd.DatetimeIndex([], name="session")), rep
    df = raw.rename(columns=str.lower)[[c for c in ("open", "high", "low", "close", "volume") if c in
                                       raw.rename(columns=str.lower).columns]].copy()
    df.index = _naive_local_dates(df.index, venue.tz)
    df = df.loc[~df.index.duplicated(keep="last")].sort_index()
    for c in ("open", "high", "low", "close", "volume"):
        if c not in df.columns:
            df[c] = np.nan
    scale = V.price_scale(currency)
    if not adjusted:
        ex = extras.copy() if extras is not None else pd.DataFrame(index=df.index)
        if len(ex):
            ex.index = _naive_local_dates(ex.index, venue.tz)
            ex = ex.loc[~ex.index.duplicated(keep="last")]
        ex = ex.reindex(df.index)
        div = ex["Dividends"] if "Dividends" in ex.columns else pd.Series(0.0, index=df.index)
        div, rep["dividend_unit_fixes"] = fix_dividend_units(div, df["close"].shift(1), scale)
        df["dividend"] = div * scale
        df["adj_close"] = (ex["Adj Close"].astype(float) if "Adj Close" in ex.columns else np.nan) * scale
    for c in PRICE_COLS:
        df[c] = df[c].astype(float) * scale
    df, rep["glitch_repairs"] = repair_unit_glitches(df)
    if cutoff is not None:
        late = df.index >= pd.Timestamp(cutoff)
        rep["after_cutoff_dropped"] = int(late.sum())
        df = df.loc[~late]
    if df.empty:
        return pd.DataFrame(columns=cols, index=pd.DatetimeIndex([], name="session")), rep
    sess = V.sessions(venue, df.index.min(), df.index.max())
    off = df.index.difference(sess)
    rep["non_session_dropped"] = int(len(off))
    rep["non_session_examples"] = [d.date().isoformat() for d in off[:5]]
    df = df.reindex(sess)
    df.index.name = "session"
    rep["missing_sessions"] = int(df["close"].isna().sum())
    prev_close = df["close"].shift(1)
    stale = ((df["volume"].fillna(-1) == 0) & (df["open"] == df["close"]) & (df["high"] == df["close"])
             & (df["low"] == df["close"]) & (df["close"] == prev_close))
    df["stale"] = stale.to_numpy()
    df.loc[stale, PRICE_COLS] = np.nan
    rep["stale"] = int(stale.sum())
    if not adjusted:
        df["dividend"] = df["dividend"].fillna(0.0)
    df["open_ok"] = ((df["open"] > 0) & (df["open"] >= df["low"]) & (df["open"] <= df["high"])).to_numpy()
    if cutoff is not None and len(df) and df.index.max() >= pd.Timestamp(cutoff):
        raise CutoffError(f"row {df.index.max().date()} on/after the cutoff {cutoff}")
    return df[cols], rep


def normalize_intraday(raw: pd.DataFrame, venue: V.Venue, currency: str, interval: str, now,
                       grace: timedelta, source: str, fetched) -> pd.DataFrame:
    """Yahoo intraday OHLCV -> closed bars on the venue grid (BarSource schema +
    session, minutes_to_close)."""
    if interval not in INTERVAL_MINUTES:
        raise ValueError(f"unsupported interval {interval!r}")
    if raw is None or raw.empty:
        return _empty_intraday()
    step = pd.Timedelta(minutes=INTERVAL_MINUTES[interval])
    df = raw.rename(columns=str.lower).copy()
    idx = pd.DatetimeIndex(pd.to_datetime(df.index))
    df.index = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    df = df.loc[~df.index.duplicated(keep="last")].sort_index().dropna(subset=["close"])
    if "volume" not in df.columns:
        df["volume"] = 0.0
    scale = V.price_scale(currency)
    for c in PRICE_COLS:
        df[c] = df[c].astype(float) * scale
    df, _ = repair_unit_glitches(df)
    local_day = df.index.tz_convert(venue.tz).tz_localize(None).normalize()
    keep: List[int] = []
    ends: List[pd.Timestamp] = []
    mtc: List[float] = []
    for d in pd.unique(local_day):
        d = pd.Timestamp(d)
        if not V.is_session(venue, d):
            continue
        op, cl = V.session_bounds(venue, d)
        for i in np.flatnonzero(local_day == d):
            s = df.index[i]
            if op <= s < cl and ((s - op) % step) == pd.Timedelta(0):
                e = min(s + step, cl)
                keep.append(int(i))
                ends.append(e)
                mtc.append((cl - e).total_seconds() / 60.0)
    if not keep:
        return _empty_intraday()
    out = df.iloc[keep][PRICE_COLS + ["volume"]].astype(float)
    out["bar_end"] = pd.DatetimeIndex(ends).tz_convert("UTC")
    out["session"] = local_day[keep]
    out["minutes_to_close"] = mtc
    t = pd.Timestamp(now)
    t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
    out = out.loc[out["bar_end"] <= t - pd.Timedelta(grace)]
    out.index.name = "bar_start"
    out["source"] = source
    f = pd.Timestamp(fetched)
    out["fetched_utc"] = f.tz_convert("UTC") if f.tzinfo else f.tz_localize("UTC")
    return out[["open", "high", "low", "close", "volume", "bar_end", "source", "fetched_utc", "session",
                "minutes_to_close"]].dropna(subset=PRICE_COLS)


def _empty_intraday() -> pd.DataFrame:
    df = empty_frame()
    df["session"] = pd.Series(dtype="datetime64[ns]")
    df["minutes_to_close"] = pd.Series(dtype=float)
    return df


# ── the source ────────────────────────────────────────────────────────────
@dataclass
class DailyResult:
    frames: Dict[str, pd.DataFrame]
    reports: Dict[str, Dict]
    missing: List[str]
    errors: List[str] = field(default_factory=list)


class MultiVenueYahooSource(BarSource):
    """Yahoo bars of suffixed (multi-venue) tickers on their own venue's calendar.

    venues      ticker -> venue code (needed only to tell NYSE from NASDAQ; a suffix decides)
    currencies  ticker -> catalogue listing currency (EUR, USD, GBP, GBX, ...); required for LSE
    cutoff      exclusive end date no request or row may reach (the study sets 2026-08-01);
                with a cutoff the intraday path is refused
    window_guard  optional callable(start, end_inclusive) run before every daily request
                (the study plugs research.holdout_guard here)
    """

    name = "yahoo_multivenue"

    def __init__(self, venues: Optional[Mapping[str, str]] = None, currencies: Optional[Mapping[str, str]] = None,
                 fetcher_factory: Callable[[bool], Fetcher] = default_fetcher_factory,
                 sleep: Callable[[float], None] = time.sleep, cutoff: Optional[date] = None,
                 window_guard: Optional[Callable[[date, date], None]] = None, batch: int = 50,
                 grace: timedelta = DEFAULT_GRACE, clock=utc_now):
        super().__init__(grace=grace, clock=clock)
        self.venue_hints = {k.upper(): v for k, v in (venues or {}).items()}
        self.currencies = {k.upper(): v for k, v in (currencies or {}).items()}
        self.fetcher_factory = fetcher_factory
        self.sleep = sleep
        self.cutoff = cutoff
        self.window_guard = window_guard
        self.batch = batch

    # identity
    def venue(self, ticker: str) -> V.Venue:
        return V.venue_for(ticker, self.venue_hints.get(ticker.upper()))

    def currency(self, ticker: str) -> str:
        v = self.venue(ticker)
        c = self.currencies.get(ticker.upper())
        if c is None:
            if v.code == "LSE":
                raise UnitUnknownError(f"{ticker}: LSE listing without a catalogue currency (GBX/GBP/USD)")
            return v.currency
        return c

    @staticmethod
    def yahoo_symbol(ticker: str) -> str:
        return V.yahoo_ticker(ticker)

    # daily
    def daily(self, tickers: Sequence[str], start, end, adjusted: bool) -> DailyResult:
        """Daily bars in [start, end) (end exclusive, as yf.download), one frame per ticker."""
        from agent.data.market_cache import fetch_with_retry
        s = pd.Timestamp(start).date()
        e = pd.Timestamp(end).date()
        if self.cutoff is not None and e > self.cutoff:
            e = self.cutoff
        if e <= s:
            raise CutoffError(f"empty request window {s}..{e}")
        if self.window_guard is not None:
            self.window_guard(s, e - timedelta(days=1))
        ymap = {self.yahoo_symbol(t): t for t in tickers}
        for t in tickers:                              # fail before any request
            self.currency(t)
        frames: Dict[str, pd.DataFrame] = {}
        reports: Dict[str, Dict] = {}
        missing: List[str] = []
        errors: List[str] = []
        syms = list(ymap)
        for i in range(0, len(syms), self.batch):
            chunk = syms[i:i + self.batch]
            fetcher = self.fetcher_factory(adjusted)
            got, lost = fetch_with_retry(fetcher, chunk, sleep=self.sleep, errors=errors,
                                         start=s.isoformat(), end=e.isoformat(), interval="1d")
            extras = getattr(fetcher, "extras", {})
            for y in chunk:
                t = ymap[y]
                if y not in got:
                    missing.append(t)
                    continue
                frames[t], reports[t] = normalize_daily(got[y], self.venue(t), self.currency(t),
                                                        extras=extras.get(y), adjusted=adjusted, cutoff=self.cutoff)
                reports[t]["yahoo_symbol"] = y
        return DailyResult(frames, reports, missing, errors)

    # intraday (BarSource interface)
    def bars(self, ticker: str, interval: str, lookback_days: int, now=None) -> pd.DataFrame:
        from agent.data.market_cache import fetch_with_retry
        if self.cutoff is not None:
            raise CutoffError("the intraday path serves only recent bars and is refused on a source with a "
                              "study cutoff")
        if interval not in INTRADAY_INTERVALS:
            raise BarSourceError("error", f"interval {interval} (5m or 15m)")
        now = now or self.clock()
        days = max(1, min(int(lookback_days), YAHOO_MAX_DAYS[interval]))
        sym = self.yahoo_symbol(ticker)
        errors: List[str] = []
        got, missing = fetch_with_retry(self.fetcher_factory(False), [sym], sleep=self.sleep, errors=errors,
                                        period=f"{days}d", interval=interval)
        if missing or sym not in got:
            raise BarSourceError("yahoo_failed", "; ".join(errors) or "no rows")
        return normalize_intraday(got[sym], self.venue(ticker), self.currency(ticker), interval, now,
                                  self.grace, self.name, self.clock())

    def minutes_to_close(self, ticker: str, now=None) -> Optional[float]:
        return V.minutes_to_close(self.venue(ticker), now or self.clock())
