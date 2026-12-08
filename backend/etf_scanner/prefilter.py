"""
etf_scanner/prefilter.py — Stage 1 of the two-stage scan: the daily batch prefilter (read only; no orders).
================================================================================
The live scanner covers ~1,000-1,200 listings on seven venues. Pulling 5m bars for all of them in every
pre-close window is slow and trips Yahoo's limiter, so the scan is split:

  Stage 1 (this module, once per target session, any time before the pre-close window): one batch
      download of the last ~14 months of RAW daily bars (+ `Adj Close` and dividends) of the universe, in
      chunks of ~175 symbols (`batch_fetch.BackoffFetcher`: threads=True, 429 back-off, suffixes kept).
      Per listing, at the TARGET session t (the session in progress, else the next one):
        P_peak   = max over the last k closed sessions of the dividend-corrected raw close
                   (`signals.provisional_drawdown`, the formula of Stage 2)
        dd1      = 1 - C_{t-1} / P_peak       drawdown at the last daily close
        trend    = regular trend of the adjusted closes up to session t-k: annualised log slope, R^2,
                   share of positive months, max drawdown (`signals.trend_metrics`, 252 sessions)
      A listing is a CANDIDATE when its trend is regular AND dd1 >= 2.5 % (`params.STAGE1_MIN_DRAWDOWN`),
      i.e. it is already close to the 4 % trigger.
  Stage 2 (`twostage.py` + `preclose_scanner.py`): in each venue's T-25..T-5 window, intraday bars only for
      the candidates of that venue.

Nothing here is a pass / fail gate derived from a backtest: Stage 1 only narrows the list of listings that
Stage 2 has to look at; every ETF that satisfies the full filter is still reported.

Declared limits
  * A listing that is < 2.5 % below its peak at the last close and then falls through 4 % within the
    session is invisible to Stage 1 (an intraday-only crash).
  * Stage 1 reads `Adj Close` of the raw download for the trend while Stage 2 reads the adjusted
    download: the two agree up to the data vendor's rounding, they are not the same request.
  * A listing without a daily bar for the session before the target (halted, holiday mismatch, Yahoo hole)
    is recorded as `daily_history_stale` and is not a candidate: Stage 2 would refuse it for the same reason.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field, replace
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from etf_scanner import live_bar as LB
from etf_scanner import params as PRM
from etf_scanner import signals as S
from etf_scanner import venues as V


@dataclass(frozen=True)
class Stage1Config:
    k: int = PRM.K
    min_drawdown: float = PRM.STAGE1_MIN_DRAWDOWN
    trend_window: int = PRM.TREND_WINDOW
    min_slope: float = PRM.TREND_MIN_SLOPE
    min_r2: float = PRM.TREND_MIN_R2
    min_pos_months: float = PRM.TREND_MIN_POS_MONTHS
    max_dd: float = PRM.TREND_MAX_DD
    lookback_days: int = PRM.STAGE1_LOOKBACK_DAYS
    require_trend: bool = True
    # live bar (live_bar.py): OFF by default = the closed-bar convention of the studies, bit for bit
    include_live_bar: bool = PRM.INCLUDE_LIVE_BAR
    live_stale_minutes: int = PRM.LIVE_STALE_MINUTES

    def __post_init__(self):
        if self.k < 1 or not 0 <= self.min_drawdown < 1:
            raise ValueError("k >= 1, 0 <= min_drawdown < 1")
        if self.live_stale_minutes < 1:
            raise ValueError("live_stale_minutes >= 1")
        if self.lookback_days < self.trend_window * 1.4:
            raise ValueError("lookback_days must cover trend_window sessions (about 1.4 calendar days each)")

    def as_dict(self) -> Dict:
        return asdict(self)


def _utc(now) -> pd.Timestamp:
    t = pd.Timestamp(now)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def target_session(venue: V.Venue, now) -> Optional[pd.Timestamp]:
    """The session whose pre-close window Stage 1 prepares: the session in progress at `now`, else the first
    session that has not closed yet (the next one when `now` is after the close, a holiday or a weekend)."""
    t = _utc(now)
    cur = V.session_at(venue, t)
    if cur is not None:
        return cur
    cal = V.calendar(venue)
    d = V._day(t.tz_convert(venue.tz))
    cand = d if cal.is_session(d) else cal.date_to_session(d, direction="next")
    for _ in range(15):
        _, close = V.session_bounds(venue, cand)
        if close > t:
            return V._day(cand)
        cand = cal.next_session(cand)
    return None


@dataclass
class Stage1Row:
    ticker: str
    isin: str
    venue: str
    sector: str
    name: str
    currency: str
    target_session: str
    last_session: Optional[str] = None
    last_close: Optional[float] = None
    peak_price: Optional[float] = None
    drawdown: Optional[float] = None
    slope_ann: Optional[float] = None
    r2: Optional[float] = None
    pct_pos_months: Optional[float] = None
    trend_max_dd: Optional[float] = None
    trend_regular: Optional[bool] = None
    trend_basis: Optional[str] = None
    reasons: List[str] = field(default_factory=list)
    # live bar (live_bar.py). `drawdown` is the CLOSED-bar drawdown of the studies unless live_bar_status == "used",
    # in which case it is (P_peak - P_live) / P_peak and `drawdown_closed` keeps the closed-bar value; `peak_price`
    # is the closed-bar P_peak in both cases (the live price never updates it).
    live_bar_status: str = LB.STATUS_DISABLED
    live_price: Optional[float] = None
    live_price_ts: Optional[str] = None
    live_volume_missing: bool = False
    live_bar_note: Optional[str] = None
    drawdown_closed: Optional[float] = None
    candidate_basis: Optional[str] = None           # "closed" | "live" | "both" for a candidate, else None

    @property
    def candidate(self) -> bool:
        return not self.reasons

    def as_dict(self) -> Dict:
        d = asdict(self)
        d["candidate"] = self.candidate
        return d


def _get(listing: Mapping, key: str, default: str = "") -> str:
    v = listing.get(key, default) if hasattr(listing, "get") else default
    return default if v is None or (isinstance(v, float) and np.isnan(v)) else str(v)


def _adjusted_closes(hist: pd.DataFrame) -> Tuple[pd.Series, str]:
    """Adjusted closes of the raw frame: its `adj_close` where the close is valid; the raw close (basis
    "close", unadjusted) when the vendor gave fewer than 90 % of them."""
    close = hist["close"].astype(float)
    if "adj_close" in hist.columns:
        adj = hist["adj_close"].astype(float).where(close.notna())
        if adj.notna().sum() >= 0.9 * close.notna().sum() and close.notna().sum() > 0:
            return adj, "adj_close"
    return close, "close"


def evaluate_stage1(listing: Mapping, raw: Optional[pd.DataFrame], target: pd.Timestamp, venue: V.Venue,
                    cfg: Stage1Config = Stage1Config()) -> Stage1Row:
    """Stage-1 row of one listing from its RAW daily frame (`bars.normalize_daily`, adjusted=False)."""
    row = Stage1Row(ticker=_get(listing, "ticker"), isin=_get(listing, "isin"), venue=venue.code,
                    sector=_get(listing, "sector"), name=_get(listing, "name"),
                    currency=V.iso_currency(_get(listing, "currency", venue.currency)),
                    target_session=str(pd.Timestamp(target).date()))
    if raw is None or raw.empty:
        row.reasons.append("no_daily_data")
        return row
    hist = raw.loc[raw.index < pd.Timestamp(target)]
    prev = V.offset_session(venue, target, -1)
    if hist.empty or prev is None or hist.index[-1] != prev:
        row.reasons.append("daily_history_stale")
        return row
    row.last_session = str(hist.index[-1].date())
    closes = hist["close"].astype(float)
    last = closes.iloc[-1]
    if not (np.isfinite(last) and last > 0):
        row.reasons.append("last_close_missing")
        return row
    row.last_close = float(last)
    divs = hist["dividend"] if "dividend" in hist.columns else None
    dd = S.provisional_drawdown(float(last), closes, cfg.k, dividend_today=0.0, dividends=divs)
    if dd is None:
        row.reasons.append("drop_not_evaluable")
    else:
        row.drawdown = float(dd)
        row.drawdown_closed = float(dd)
        row.peak_price = float(last / (1.0 - dd))
        if dd < cfg.min_drawdown:
            row.reasons.append("drawdown_below_stage1")
    adj, row.trend_basis = _adjusted_closes(hist)
    upto = len(adj) - cfg.k + 1
    m = S.trend_metrics(adj.iloc[:upto], cfg.trend_window) if upto > 0 else None
    if m is not None:
        row.slope_ann, row.r2, row.pct_pos_months = m.slope_ann, m.r2, m.pct_pos_months
        row.trend_max_dd = m.max_drawdown
        row.trend_regular = bool(S.is_regular_trend(m, cfg.min_slope, cfg.min_r2, cfg.min_pos_months, cfg.max_dd))
    if cfg.require_trend and row.trend_regular is not True:
        row.reasons.append("trend_not_regular" if row.trend_regular is False else "trend_not_evaluable")
    return row


LIVE_ELIGIBLE_REASONS = frozenset({"drawdown_below_stage1"})


def live_eligible(row: Stage1Row) -> bool:
    """A live bar can only matter for a listing whose closed-bar evaluation is otherwise sound: regular trend (when
    required), a valid last close and P_peak, and nothing but a shallow closed-bar drawdown against it. A listing
    without a trend or without data is not asked for a live price (one request less per ticker)."""
    return (row.peak_price is not None and row.last_close is not None
            and set(row.reasons) <= LIVE_ELIGIBLE_REASONS)


def _with_live(row: Stage1Row, res: LB.LiveBarResult, cfg: Stage1Config) -> Stage1Row:
    """A copy of the CLOSED-state `row` with the live outcome applied. The trend fields, `peak_price`, `last_close`
    are untouched (the live price never enters them). With a `used` bar the exposed drawdown is
    (P_peak - P_live) / P_peak and candidacy is WIDENED: a listing is a candidate when the closed-bar drawdown OR
    the live drawdown reaches `min_drawdown` (Stage 1 only narrows the list; the live bar must never remove a
    listing the closed-bar convention keeps)."""
    out = replace(row, reasons=list(row.reasons))
    out.live_bar_status = res.status
    out.live_price_ts = res.price_ts
    out.live_volume_missing = bool(res.volume_missing)
    out.live_bar_note = res.note
    if res.status != LB.STATUS_USED or row.peak_price is None or res.price is None:
        out.candidate_basis = ("closed" if out.candidate else None)
        return out
    dd_closed = row.drawdown_closed if row.drawdown_closed is not None else row.drawdown
    dd_live = 1.0 - float(res.price) / float(row.peak_price)
    out.live_price = float(res.price)
    out.drawdown_closed = dd_closed
    out.drawdown = float(dd_live)
    closed_ok = dd_closed is not None and dd_closed >= cfg.min_drawdown
    live_ok = dd_live >= cfg.min_drawdown
    if live_ok and "drawdown_below_stage1" in out.reasons:
        out.reasons.remove("drawdown_below_stage1")
    if out.candidate:
        out.candidate_basis = "both" if (closed_ok and live_ok) else ("closed" if closed_ok else "live")
    return out


def refresh_live(rows: Sequence[Stage1Row], live_source, venue: V.Venue, target, now,
                 cfg: Stage1Config = Stage1Config()) -> List[Stage1Row]:
    """Apply the live bar to CLOSED-state rows of one venue (see live_bar.py): returns new rows, the inputs are
    never mutated, so the same closed rows can be refreshed at every scan of a pre-close window.

    include_live_bar off  -> the rows unchanged (status "disabled")
    no session in progress -> every row "session_closed" (the closed bars already hold the last session)
    session in progress   -> ONE batched request of `live_source.quotes(tickers, target, now)` for the eligible rows
                             only; each quote goes through `live_bar.classify_live_quote`.
    `live_source` is None -> eligible rows are "absent" (note "no_live_source"): nothing is invented."""
    if not cfg.include_live_bar:
        return [replace(r, reasons=list(r.reasons)) for r in rows]
    if LB.live_session_state(venue, target, now) != "open":
        res = LB.session_closed_result()
        return [_with_live(r, res, cfg) for r in rows]
    asked = [r for r in rows if live_eligible(r)]
    quotes: Mapping = {}
    notes: Mapping = {}
    if asked and live_source is not None:
        try:
            quotes = live_source.quotes([r.ticker for r in asked], target, now)
        except Exception as exc:                          # noqa: BLE001 — a live failure never stops Stage 1
            notes = {r.ticker: f"live_source_failed: {type(exc).__name__}" for r in asked}
        else:
            notes = dict(getattr(live_source, "notes", {}) or {})
    asked_ids = {id(r) for r in asked}
    out: List[Stage1Row] = []
    for r in rows:
        if id(r) not in asked_ids:
            out.append(_with_live(r, LB.LiveBarResult(LB.STATUS_ABSENT, note="not_requested"), cfg))
        elif live_source is None:
            out.append(_with_live(r, LB.LiveBarResult(LB.STATUS_ABSENT, note="no_live_source"), cfg))
        else:
            q = quotes.get(r.ticker)
            res = LB.classify_live_quote(q, venue, target, now, cfg.live_stale_minutes, last_close=r.last_close)
            if q is None and res.status == LB.STATUS_ABSENT and r.ticker in notes:
                res = replace(res, note=notes[r.ticker])
            out.append(_with_live(r, res, cfg))
    return out


@dataclass
class Stage1Result:
    now_utc: str
    sessions: Dict[str, str]                           # venue -> target session
    rows: List[Stage1Row]
    errors: Dict[str, str] = field(default_factory=dict)
    duration_s: float = 0.0
    universe_size: int = 0
    closed_rows: Dict[str, List[Stage1Row]] = field(default_factory=dict)   # venue -> closed-bar rows (live runs only)

    @property
    def candidates(self) -> List[Stage1Row]:
        return [r for r in self.rows if r.candidate]

    def by_venue(self) -> Dict[str, Dict[str, int]]:
        out: Dict[str, Dict[str, int]] = {}
        for r in self.rows:
            d = out.setdefault(r.venue, {"universe": 0, "loaded": 0, "candidates": 0})
            d["universe"] += 1
            d["loaded"] += int("no_daily_data" not in r.reasons)
            d["candidates"] += int(r.candidate)
        return out

    def reason_counts(self) -> Dict[str, int]:
        c: Dict[str, int] = {}
        for r in self.rows:
            for why in r.reasons:
                c[why] = c.get(why, 0) + 1
        return dict(sorted(c.items(), key=lambda kv: -kv[1]))

    def live_counts(self) -> Dict[str, int]:
        c: Dict[str, int] = {}
        for r in self.rows:
            c[r.live_bar_status] = c.get(r.live_bar_status, 0) + 1
        return dict(sorted(c.items(), key=lambda kv: -kv[1]))

    def summary(self) -> Dict:
        out = {"now_utc": self.now_utc, "sessions": dict(self.sessions), "universe_size": self.universe_size,
               "n_rows": len(self.rows), "n_candidates": len(self.candidates), "by_venue": self.by_venue(),
               "reasons": self.reason_counts(), "errors": len(self.errors), "duration_s": round(self.duration_s, 2)}
        if any(r.live_bar_status != LB.STATUS_DISABLED for r in self.rows):     # absent when the live bar is off
            out["live_bar"] = self.live_counts()
        return out


def run_stage1(listings: pd.DataFrame, source, now, cfg: Stage1Config = Stage1Config(),
               venues: Optional[Iterable[str]] = None, log: Callable[[str], None] = print,
               clock: Callable[[], float] = time.monotonic, live_source=None) -> Stage1Result:
    """Stage 1 over `listings` (rows with ticker, isin, venue, sector, name, currency). `source` has
    `daily(tickers, start, end, adjusted) -> bars.DailyResult` (a MultiVenueYahooSource built with
    `batch_fetch.backoff_source` chunks the request itself). `venues`: only these venue codes (default all
    present in `listings`).

    The daily request ends at the target session (exclusive): closed bars only. With `cfg.include_live_bar` the
    rows of each venue are then refreshed with the live bar of the session in progress (`refresh_live`, one more
    batched request for the eligible listings only, through `live_source`); the closed-bar rows are kept in
    `Stage1Result.closed_rows` so a later scan can refresh them again without re-downloading 430 days."""
    t0 = clock()
    t = _utc(now)
    wanted = set(venues) if venues is not None else None
    res = Stage1Result(t.isoformat(), {}, [], universe_size=int(len(listings)))
    for code, grp in listings.groupby("venue", sort=True):
        if wanted is not None and code not in wanted:
            continue
        venue = V.VENUES[code]
        tgt = target_session(venue, t)
        if tgt is None:
            res.errors[code] = "no target session within 15 sessions"
            continue
        res.sessions[code] = str(tgt.date())
        tickers = list(grp["ticker"])
        start = tgt - pd.Timedelta(days=cfg.lookback_days)
        try:
            r = source.daily(tickers, start, tgt, adjusted=False)
        except Exception as exc:                       # noqa: BLE001 — a venue never stops the others
            for tk in tickers:
                res.errors[tk] = f"daily: {type(exc).__name__}: {exc}"
            frames: Mapping[str, pd.DataFrame] = {}
        else:
            frames = r.frames
            for tk in r.missing:
                res.errors.setdefault(tk, "daily: no rows")
        venue_rows = [evaluate_stage1(row, frames.get(row["ticker"]), tgt, venue, cfg) for _, row in grp.iterrows()]
        if cfg.include_live_bar:
            res.closed_rows[code] = venue_rows
            venue_rows = refresh_live(venue_rows, live_source, venue, tgt, t, cfg)
        res.rows.extend(venue_rows)
        log(f"stage1 {code}: target {tgt.date()}, {len(tickers)} listings, "
            f"{sum(1 for x in venue_rows if x.candidate)} candidates")
    res.duration_s = clock() - t0
    return res
