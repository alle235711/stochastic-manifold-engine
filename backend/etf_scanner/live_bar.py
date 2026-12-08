"""
etf_scanner/live_bar.py — the live (in-session) daily bar of Stage 1 (read only; no orders).
================================================================================
Convention (docs/etf_scanner/NOTES_live_bar_sizing.md §2.1), the single place where it is implemented.

  closed_bars   the daily bars dated BEFORE the target session of the venue, plus the bar of "today" only when
                the venue's session of today is already over (`prefilter.target_session` then points to the next
                session and `end` of the daily request moves with it). Trend (slope, R^2, share of positive
                months, SMA-type statistics), P_peak (max of the last k closed raw closes, dividend-corrected) and
                the Stage-1 threshold are computed on `closed_bars` ONLY, exactly as the studies define them.
  P_live        the last price of the session in progress, never used by the trend and never an input of P_peak:
                drawdown_live = (P_peak - P_live) / P_peak.
  one row per date. If the daily feed already carries a row dated like the session in progress, that row IS the
                live bar (partial); once the session is over the same row is a closed bar. No duplicates.

What discards a live price (and ONLY that), falling back to `closed_bars`:
  * `P_live` is NaN, not finite or <= 0                                            -> status "absent"
  * the row is not dated like the session in progress (no bar yet, or the last row is an older day) -> "absent"
  * the 100x pence / pounds glitch against the last close (`bars.GLITCH_*`; never silently repaired) -> "absent"
  * a REAL intraday price timestamp older than `live_stale_minutes` (or from before the session open) -> "stale"
What does NOT discard it:
  * a daily feed with a date-only index (`YYYY-MM-DD`: what `yf.download(interval="1d")` returns, measured on
    2026-12-08 with yfinance 1.8.0). Such a row has no price time: the age against midnight is NEVER computed;
    the row is checked for the date (= the venue's session in progress) and for a finite P_live > 0 instead;
  * `Volume` equal to 0 or NaN (frequent on live bars of European UCITS ETFs): it only sets
    `live_volume_missing = True`, an informative flag.
  The daily bar of a quality-guarded `MultiVenueYahooSource.daily` is NOT used here on purpose: `bars.normalize_daily`
  blanks zero-volume and flat (O = H = L = C) rows, which is right for a closed bar and wrong for a live one.

Status of every Stage-1 row:
  used            P_live accepted: drawdown_live exposed, candidacy widened (see prefilter.refresh_live)
  stale           a real price timestamp older than `live_stale_minutes`
  absent          no usable live bar (see above, or the listing was not asked: not a trend candidate)
  session_closed  no session of the venue is in progress (after the close, before the open, holiday, weekend): the
                  last closed bar is already in `closed_bars`
  disabled        `include_live_bar` is off (the default of studies and of every library call)

Pure functions plus `YahooLiveBarSource` (the only I/O: one batched daily request per chunk of listings, through the
same 429-aware `batch_fetch.BackoffFetcher` as Stage 1). `bars.py` (frozen) is imported, never modified.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from typing import Callable, Dict, List, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

from etf_scanner import bars as B
from etf_scanner import batch_fetch as BF
from etf_scanner import params as PRM
from etf_scanner import venues as V

STATUS_USED, STATUS_STALE, STATUS_ABSENT = "used", "stale", "absent"
STATUS_SESSION_CLOSED, STATUS_DISABLED = "session_closed", "disabled"
STATUSES = (STATUS_USED, STATUS_STALE, STATUS_ABSENT, STATUS_SESSION_CLOSED, STATUS_DISABLED)
FUTURE_TOLERANCE_MIN = 5.0          # clock skew tolerated on a real price timestamp


@dataclass(frozen=True)
class LiveQuote:
    """What a feed says about one listing's session in progress. `price` is in the main unit of the ISO currency
    (GBX already scaled, like every price of the scanner). `price_ts` is set ONLY when the feed gives a real
    intraday price time (UTC); a daily bar never does."""
    session: pd.Timestamp
    price: Optional[float]
    volume: Optional[float] = None
    price_ts: Optional[pd.Timestamp] = None


@dataclass(frozen=True)
class LiveBarResult:
    status: str
    price: Optional[float] = None
    price_ts: Optional[str] = None
    volume_missing: bool = False
    note: Optional[str] = None

    def as_dict(self) -> Dict:
        return asdict(self)


def _utc(x) -> pd.Timestamp:
    t = pd.Timestamp(x)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def _day(x) -> pd.Timestamp:
    t = pd.Timestamp(x)
    return (t.tz_localize(None) if t.tzinfo is not None else t).normalize()


def live_session_state(venue: V.Venue, target, now) -> str:
    """"open" when the session in progress at `now` is the target session (a live bar can exist), else "closed"
    (no session in progress: after the close, before the open, holiday or weekend)."""
    cur = V.session_at(venue, _utc(now))
    return "open" if cur is not None and _day(cur) == _day(target) else "closed"


def _volume_missing(v: Optional[float]) -> bool:
    return v is None or not np.isfinite(v) or float(v) <= 0.0


def disabled_result() -> LiveBarResult:
    return LiveBarResult(STATUS_DISABLED)


def session_closed_result() -> LiveBarResult:
    return LiveBarResult(STATUS_SESSION_CLOSED, note=("no session of the venue in progress: the last closed bar "
                                                      "is already part of closed_bars"))


def classify_live_quote(quote: Optional[LiveQuote], venue: V.Venue, target, now,
                        stale_minutes: float = PRM.LIVE_STALE_MINUTES,
                        last_close: Optional[float] = None) -> LiveBarResult:
    """Accept or discard the live quote of one listing (pure; see the module docstring for the rules)."""
    t = _utc(now)
    if live_session_state(venue, target, t) != "open":
        return session_closed_result()
    if quote is None:
        return LiveBarResult(STATUS_ABSENT, note="no_row_for_session")
    vol_missing = _volume_missing(quote.volume)
    if quote.session is None or _day(quote.session) != _day(target):
        return LiveBarResult(STATUS_ABSENT, volume_missing=vol_missing, note="row_date_mismatch")
    p = quote.price
    if p is None or not np.isfinite(p) or float(p) <= 0.0:
        return LiveBarResult(STATUS_ABSENT, volume_missing=vol_missing, note="invalid_price")
    p = float(p)
    ts_txt: Optional[str] = None
    if quote.price_ts is not None:
        ts = _utc(quote.price_ts)
        ts_txt = ts.isoformat()
        opened, _ = V.session_bounds(venue, target)
        age = (t - ts).total_seconds() / 60.0
        if ts < opened:
            return LiveBarResult(STATUS_STALE, None, ts_txt, vol_missing, "price_before_session_open")
        if age > float(stale_minutes):
            return LiveBarResult(STATUS_STALE, None, ts_txt, vol_missing, f"price_age_min={age:.1f}")
        if age < -FUTURE_TOLERANCE_MIN:
            return LiveBarResult(STATUS_STALE, None, ts_txt, vol_missing, "price_timestamp_in_the_future")
    if last_close is not None and np.isfinite(last_close) and last_close > 0:
        r = p / float(last_close)
        if B.GLITCH_HI[0] <= r <= B.GLITCH_HI[1] or B.GLITCH_LO[0] <= r <= B.GLITCH_LO[1]:
            return LiveBarResult(STATUS_ABSENT, None, ts_txt, vol_missing, "unit_glitch_vs_last_close")
    return LiveBarResult(STATUS_USED, p, ts_txt, vol_missing, None)


# ── from a daily frame to a quote ─────────────────────────────────────────
def _local_dates(index, tz: str) -> pd.DatetimeIndex:
    idx = pd.DatetimeIndex(pd.to_datetime(index))
    if idx.tz is not None:
        idx = idx.tz_convert(tz).tz_localize(None)
    return idx.normalize()


def quote_from_daily_frame(df: Optional[pd.DataFrame], session, venue: V.Venue, scale: float = 1.0
                           ) -> Optional[LiveQuote]:
    """The row of `df` (a raw Yahoo daily frame of ONE symbol: Open / High / Low / Close / Volume, any case) dated
    like `session` in the venue's local calendar; None if there is none. The price time is unknown (daily feed):
    `price_ts` stays None."""
    if df is None or df.empty:
        return None
    d = df.rename(columns=str.lower)
    if "close" not in d.columns:
        return None
    dates = _local_dates(d.index, venue.tz)
    hit = np.flatnonzero(np.asarray(dates == _day(session)))
    if not len(hit):
        return None
    row = d.iloc[int(hit[-1])]
    close = pd.to_numeric(row.get("close"), errors="coerce")
    vol = pd.to_numeric(row.get("volume"), errors="coerce") if "volume" in d.columns else np.nan
    price = float(close) * float(scale) if np.isfinite(close) else float("nan")
    return LiveQuote(session=_day(session), price=price, volume=None if not np.isfinite(vol) else float(vol))


def _split(raw: Optional[pd.DataFrame], symbols: Sequence[str]) -> Dict[str, pd.DataFrame]:
    out: Dict[str, pd.DataFrame] = {}
    if raw is None or raw.empty:
        return out
    if isinstance(raw.columns, pd.MultiIndex):
        present = set(raw.columns.get_level_values(0))
        for s in symbols:
            if s in present:
                f = raw[s].dropna(how="all")
                if not f.empty:
                    out[s] = f
    elif len(symbols) == 1:
        f = raw.dropna(how="all")
        if not f.empty:
            out[symbols[0]] = f
    return out


class YahooLiveBarSource:
    """Live quotes of the session in progress from Yahoo DAILY bars: one batched request per chunk, `end` = the day
    after the session (exclusive), so the partial bar of today is in the frame. Never raises: a failed chunk or a
    missing symbol is simply absent from the result (its reason in `notes`).

    venues / currencies   ticker -> venue code / catalogue currency (GBX, GBP, USD, ...); an LSE listing without a
                          catalogue currency is skipped (`unit_unknown`): pence and pounds are never guessed.
    fetcher_factory       callable -> a yf.download-compatible fetcher (default: batch_fetch.BackoffFetcher, 429-aware)
    """

    name = "yahoo_daily_live"

    def __init__(self, venues: Mapping[str, str], currencies: Mapping[str, str],
                 fetcher_factory: Optional[Callable[[], Callable[..., pd.DataFrame]]] = None,
                 batch: int = PRM.STAGE1_CHUNK, lookback_days: int = 7,
                 sleep: Callable[[float], None] = time.sleep):
        self.venue_hints = {k.upper(): v for k, v in venues.items()}
        self.currencies = {k.upper(): v for k, v in currencies.items()}
        self.fetcher_factory = fetcher_factory or (lambda: BF.BackoffFetcher(auto_adjust=False, sleep=sleep))
        self.batch = int(batch)
        self.lookback_days = int(lookback_days)
        self.notes: Dict[str, str] = {}
        self.errors: List[str] = []

    def _venue(self, ticker: str) -> V.Venue:
        return V.venue_for(ticker, self.venue_hints.get(ticker.upper()))

    def quotes(self, tickers: Sequence[str], session, now=None) -> Dict[str, LiveQuote]:
        self.notes, self.errors = {}, []
        s = _day(session)
        start = (s - pd.Timedelta(days=self.lookback_days)).date().isoformat()
        end = (s + pd.Timedelta(days=1)).date().isoformat()
        ymap: Dict[str, str] = {}
        scale: Dict[str, float] = {}
        for tk in tickers:
            try:
                v = self._venue(tk)
                cur = self.currencies.get(tk.upper())
                if cur is None and v.code == "LSE":
                    self.notes[tk] = "unit_unknown"
                    continue
                scale[tk] = V.price_scale(cur if cur is not None else v.currency)
                ymap[V.yahoo_ticker(tk)] = tk
            except V.VenueError as exc:
                self.notes[tk] = f"venue_error: {exc}"
        out: Dict[str, LiveQuote] = {}
        syms = list(ymap)
        for i in range(0, len(syms), self.batch):
            chunk = syms[i:i + self.batch]
            try:
                raw = self.fetcher_factory()(chunk, start=start, end=end, interval="1d")
            except Exception as exc:                     # noqa: BLE001 — a chunk never stops the scan
                self.errors.append(f"{type(exc).__name__}: {exc}"[:200])
                for y in chunk:
                    self.notes[ymap[y]] = "download_failed"
                continue
            frames = _split(raw, chunk)
            for y in chunk:
                tk = ymap[y]
                q = quote_from_daily_frame(frames.get(y), s, self._venue(tk), scale[tk])
                if q is None:
                    self.notes[tk] = "no_row_for_session"
                else:
                    out[tk] = q
        return out
