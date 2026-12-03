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
from dataclasses import asdict, dataclass, field
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Tuple

import numpy as np
import pandas as pd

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

    def __post_init__(self):
        if self.k < 1 or not 0 <= self.min_drawdown < 1:
            raise ValueError("k >= 1, 0 <= min_drawdown < 1")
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


@dataclass
class Stage1Result:
    now_utc: str
    sessions: Dict[str, str]                           # venue -> target session
    rows: List[Stage1Row]
    errors: Dict[str, str] = field(default_factory=dict)
    duration_s: float = 0.0
    universe_size: int = 0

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

    def summary(self) -> Dict:
        return {"now_utc": self.now_utc, "sessions": dict(self.sessions), "universe_size": self.universe_size,
                "n_rows": len(self.rows), "n_candidates": len(self.candidates), "by_venue": self.by_venue(),
                "reasons": self.reason_counts(), "errors": len(self.errors), "duration_s": round(self.duration_s, 2)}


def run_stage1(listings: pd.DataFrame, source, now, cfg: Stage1Config = Stage1Config(),
               venues: Optional[Iterable[str]] = None, log: Callable[[str], None] = print,
               clock: Callable[[], float] = time.monotonic) -> Stage1Result:
    """Stage 1 over `listings` (rows with ticker, isin, venue, sector, name, currency). `source` has
    `daily(tickers, start, end, adjusted) -> bars.DailyResult` (a MultiVenueYahooSource built with
    `batch_fetch.backoff_source` chunks the request itself). `venues`: only these venue codes (default all
    present in `listings`)."""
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
        for _, row in grp.iterrows():
            res.rows.append(evaluate_stage1(row, frames.get(row["ticker"]), tgt, venue, cfg))
        log(f"stage1 {code}: target {tgt.date()}, {len(tickers)} listings, "
            f"{sum(1 for x in res.rows if x.venue == code and x.candidate)} candidates")
    res.duration_s = clock() - t0
    return res
