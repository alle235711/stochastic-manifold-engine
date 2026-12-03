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

Data-quality guard (Step 2; `quality_guard=True`, the source default):
  Step 1 found Yahoo daily bars of European listings with no range (open =
  high = low = close): all of 2008 for the iShares DE / CAC.PA / IMIB.MI
  listings, 50-90 % of the first years of most XETRA listings, ~0 from 2017,
  never on US listings. On such a day the open and the low are not prices.
  `bar_quality` labels every row:
    flat_bar     O = H = L = C. Daily: always. Intraday: only without
                 volume (a 5-minute bar with one print is legitimately flat);
    zero_volume  volume == 0 on a session row, when the listing reports
                 volume at all (daily: some volume > 0 in the frame;
                 intraday: some volume > 0 in that session) — a series that
                 never reports volume is not judged on it;
    missing      no close (a missing or stale session);
    ok           otherwise.
  `apply_quality_guard` turns the prices of flat_bar / zero_volume rows into
  NaN (never filled, never replaced by a sibling's price), adds `quality`,
  and makes `open_ok` require high > low on daily rows.
  `cross_listing_guard` compares, session by session, the close of each
  listing with the listings of the same ISIN and ISO currency
  (`isin_siblings`): with one valid sibling close that day, the ratio of the
  two; with two or more, the median of the whole group (own close included,
  so a single outlier cannot drag the reference). |close / ref - 1| >
  XL_TOL_CLOSE (1.5 %) marks the row `cross_listing_mismatch` and blanks it
  (with two listings both are blanked: which one is wrong cannot be told).
  Rows without a valid sibling at that date are left as they are.
  `normalize_daily` / `normalize_intraday` keep their Step 1 behaviour unless
  `quality_guard=True` is passed (the frozen etf_rebound panels were built
  without it).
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


# ── data-quality guard (Step 2) ───────────────────────────────────────────
Q_OK, Q_FLAT, Q_ZERO_VOLUME, Q_MISSING, Q_XL = "ok", "flat_bar", "zero_volume", "missing", "cross_listing_mismatch"
Q_BAD = (Q_FLAT, Q_ZERO_VOLUME, Q_XL)
XL_TOL_CLOSE = 0.015


def _flat(df: pd.DataFrame) -> pd.Series:
    o, h, lo, c = (df[k].astype(float) for k in PRICE_COLS)
    fin = np.isfinite(o) & np.isfinite(h) & np.isfinite(lo) & np.isfinite(c)
    return fin & (o == h) & (h == lo) & (lo == c)


def bar_quality(df: pd.DataFrame, *, intraday: bool = False, session: Optional[pd.Series] = None) -> pd.Series:
    """Quality label of every row (see the module docstring). Intraday rows are grouped by `session`
    (default: the frame's `session` column, else the UTC date of the index) to decide whether the
    listing reports volume in that session."""
    if df.empty:
        return pd.Series([], index=df.index, dtype=object)
    vol = df["volume"].astype(float) if "volume" in df.columns else pd.Series(np.nan, index=df.index)
    close = df["close"].astype(float)
    flat = _flat(df)
    zero = vol.eq(0.0)
    if intraday:
        if session is not None:
            key = session
        elif "session" in df.columns:
            key = df["session"]
        else:
            key = pd.Series(pd.DatetimeIndex(df.index).normalize(), index=df.index)
        reported = (vol > 0).groupby(pd.Series(np.asarray(key), index=df.index)).transform("any").astype(bool)
        flat_bad = flat & ~(vol > 0)
    else:
        reported = pd.Series(bool((vol > 0).any()), index=df.index)
        flat_bad = flat
    q = pd.Series(Q_OK, index=df.index, dtype=object)
    q[zero & reported] = Q_ZERO_VOLUME
    q[flat_bad] = Q_FLAT
    q[~np.isfinite(close)] = Q_MISSING
    return q


def apply_quality_guard(df: pd.DataFrame, *, intraday: bool = False) -> Tuple[pd.DataFrame, Dict]:
    """Prices of flat_bar / zero_volume rows -> NaN, `quality` column, daily `open_ok` with high > low.
    Report: counts per label, whether volume is reported, flagged rows per year."""
    q = bar_quality(df, intraday=intraday)
    out = df.copy()
    bad = q.isin([Q_FLAT, Q_ZERO_VOLUME]).to_numpy()
    out.loc[bad, PRICE_COLS] = np.nan
    out["quality"] = q.to_numpy()
    if not intraday and "open_ok" in out.columns:
        o, h, lo = out["open"], out["high"], out["low"]
        out["open_ok"] = ((o > 0) & (o >= lo) & (o <= h) & (h > lo)).to_numpy()
    years = pd.DatetimeIndex(out.index).year if len(out) else pd.Index([])
    flagged = pd.Series(bad, index=years)
    rep = {"rows": int(len(out)), Q_FLAT: int((q == Q_FLAT).sum()), Q_ZERO_VOLUME: int((q == Q_ZERO_VOLUME).sum()),
           "volume_reported": bool((out["volume"].astype(float) > 0).any()) if "volume" in out.columns else False,
           "flagged_by_year": {int(y): int(n) for y, n in flagged.groupby(level=0).sum().items() if n}}
    return out, rep


def isin_siblings(listings: pd.DataFrame, available: Optional[Sequence[str]] = None) -> Dict[str, List[str]]:
    """ticker -> the other listings with the same ISIN and the same ISO currency (GBX counts as GBP)."""
    c = listings if available is None else listings[listings["ticker"].isin(set(available))]
    c = c.assign(_iso=c["currency"].map(V.iso_currency))
    out: Dict[str, List[str]] = {}
    for _, g in c.groupby(["isin", "_iso"], sort=False):
        tick = list(g["ticker"])
        for t in tick:
            out[t] = [x for x in tick if x != t]
    return out


def cross_listing_deviation(frames: Mapping[str, pd.DataFrame], ticker: str, siblings: Sequence[str]
                            ) -> pd.DataFrame:
    """Per session of `ticker`: number of siblings with a valid close that day, the reference (the sibling's close
    with one sibling, the median of the group with own close included with two or more) and the deviation
    close / ref - 1 (NaN without a sibling or without an own close)."""
    own = frames[ticker]["close"].astype(float)
    sib = [frames[s]["close"].astype(float).reindex(own.index) for s in siblings if s in frames]
    if not sib:
        return pd.DataFrame({"n_sib": 0, "ref": np.nan, "dev": np.nan}, index=own.index)
    m = pd.concat(sib, axis=1)
    n_sib = m.notna().sum(axis=1).astype(int)
    group = pd.concat([own.rename("_own"), m], axis=1).median(axis=1, skipna=True)
    single = m.max(axis=1, skipna=True)
    ref = pd.Series(np.where(n_sib == 1, single, np.where(n_sib >= 2, group, np.nan)), index=own.index)
    return pd.DataFrame({"n_sib": n_sib, "ref": ref, "dev": own / ref - 1.0}, index=own.index)


def cross_listing_guard(frames: Mapping[str, pd.DataFrame], siblings: Mapping[str, Sequence[str]],
                        tol: float = XL_TOL_CLOSE) -> Tuple[Dict[str, pd.DataFrame], Dict[str, Dict]]:
    """Blank the sessions whose close disagrees with the same-ISIN, same-currency siblings by more than `tol`
    (see `cross_listing_deviation`). Deviations are measured on the input frames (all listings first, then the
    blanking), so the result does not depend on the order of the tickers. Rows keep a `quality` column."""
    devs = {t: cross_listing_deviation(frames, t, siblings.get(t, [])) for t in frames}
    out: Dict[str, pd.DataFrame] = {}
    rep: Dict[str, Dict] = {}
    for t, f in frames.items():
        d = devs[t]
        g = f.copy()
        if "quality" not in g.columns:
            g["quality"] = np.where(np.isfinite(g["close"].astype(float)), Q_OK, Q_MISSING)
        bad = (d["dev"].abs() > tol).to_numpy()
        g.loc[bad, PRICE_COLS] = np.nan
        g.loc[bad, "quality"] = Q_XL
        if "open_ok" in g.columns:
            g.loc[bad, "open_ok"] = False
        compared = d["dev"].notna()
        mism = d.index[bad]
        rep[t] = {"siblings": list(siblings.get(t, [])), "sessions_compared": int(compared.sum()),
                  "mismatch": int(bad.sum()),
                  "max_abs_dev": float(d["dev"].abs().max()) if compared.any() else None,
                  "first_mismatch": mism[0].date().isoformat() if len(mism) else None,
                  "last_mismatch": mism[-1].date().isoformat() if len(mism) else None}
        out[t] = g
    return out, rep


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
                    cutoff: Optional[date] = None, quality_guard: bool = False) -> Tuple[pd.DataFrame, Dict]:
    """Yahoo daily OHLCV (+ extras) -> venue-session frame; see the module docstring. With
    `quality_guard` the flat / zero-volume rows are blanked and a `quality` column is added."""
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
    if quality_guard:
        df, rep["quality"] = apply_quality_guard(df)
        return df[cols + ["quality"]], rep
    return df[cols], rep


def normalize_intraday(raw: pd.DataFrame, venue: V.Venue, currency: str, interval: str, now,
                       grace: timedelta, source: str, fetched, quality_guard: bool = False) -> pd.DataFrame:
    """Yahoo intraday OHLCV -> closed bars on the venue grid (BarSource schema +
    session, minutes_to_close). With `quality_guard` the flat-without-volume / zero-volume bars are
    dropped and the guard report is left in `out.attrs["quality"]`."""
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
    qrep = None
    if quality_guard:
        out, qrep = apply_quality_guard(out, intraday=True)
    out = out[["open", "high", "low", "close", "volume", "bar_end", "source", "fetched_utc", "session",
               "minutes_to_close"]].dropna(subset=PRICE_COLS)
    if qrep is not None:
        out.attrs["quality"] = qrep
    return out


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
    quality_guard blank / drop degenerate bars (flat, zero volume) on daily and intraday rows
                (default True since Step 2; the frozen etf_rebound panels were built without it)
    """

    name = "yahoo_multivenue"

    def __init__(self, venues: Optional[Mapping[str, str]] = None, currencies: Optional[Mapping[str, str]] = None,
                 fetcher_factory: Callable[[bool], Fetcher] = default_fetcher_factory,
                 sleep: Callable[[float], None] = time.sleep, cutoff: Optional[date] = None,
                 window_guard: Optional[Callable[[date, date], None]] = None, batch: int = 50,
                 grace: timedelta = DEFAULT_GRACE, clock=utc_now, quality_guard: bool = True):
        super().__init__(grace=grace, clock=clock)
        self.venue_hints = {k.upper(): v for k, v in (venues or {}).items()}
        self.currencies = {k.upper(): v for k, v in (currencies or {}).items()}
        self.fetcher_factory = fetcher_factory
        self.sleep = sleep
        self.cutoff = cutoff
        self.window_guard = window_guard
        self.batch = batch
        self.quality_guard = quality_guard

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
                                                        extras=extras.get(y), adjusted=adjusted, cutoff=self.cutoff,
                                                        quality_guard=self.quality_guard)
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
                                  self.grace, self.name, self.clock(), quality_guard=self.quality_guard)

    def minutes_to_close(self, ticker: str, now=None) -> Optional[float]:
        return V.minutes_to_close(self.venue(ticker), now or self.clock())
