"""
etf_scanner/preclose_scanner.py — pre-close trigger of the ETF scanner (simulation / measurement only; no orders).
================================================================================
At a time `now`, for every venue whose session is in progress and whose close is
between `window_end_min` and `window_start_min` minutes away (default T-25 .. T-5,
early closes from exchange_calendars: LSE 12:30, Euronext 14:05, NYSE 13:00 ...;
time zones and DST from the venue's IANA zone), each tradable listing of that
venue is evaluated on:

  price       close of the last CLOSED intraday bar of today's session (5m by
              default, data-quality guard on), with its age in minutes; a price
              older than `max_price_age_min` is not used (reason `price_stale`)
  drop        provisional dd_k = 1 - price / ref_k, ref_k = max of the k last closed
              sessions' raw closes, dividend-corrected (signals.provisional_drawdown);
              dd_k >= threshold (0.04); the daily history must end at the previous
              session of the venue (else `daily_history_stale`)
  trend       signals.is_regular_trend(trend_metrics(adjusted closes up to session
              t-k, 252)) — the definition of the pre-registered study (HT_TRIGGER)
  near low    range_pos = (price - session low) / (session high - session low) <= 0.25,
              high / low of today's closed bars (the price is inside them)
  cross-listing  when other listings of the same ISIN and ISO currency are in the
              window, |price / median(sibling prices) - 1| <= 1.5 % (bars.XL_TOL_CLOSE);
              otherwise the price is not trusted (reason `cross_listing_mismatch`)

A listing passing every condition is a SIGNAL with the peak-recovery levels
(hitting.barrier_levels; tracked by storage.py with hitting.double_barrier):
  peak_price         P_peak = ref_k, the local maximum of the k sessions before the drop
                     (dividend-corrected closes)
  entry_price        P_entry = the current price (pre-close entry)
  take_profit_price  P_tp = P_peak * (1 - tp_gap), tp_gap = 0.005 (a GTC limit just below the peak)
  stop_loss_price    P_sl = P_entry * (1 - stop_pct), stop_pct = 0.03 (`sl_pct` in the code, the same number),
                     stop_mode "close" (a session CLOSE at or below P_sl) or "intrabar" (Low <= P_sl)
  expected_gain_pct  100 * (P_tp / P_entry - 1)  (peak 100, entry 96 -> TP 99.50, +3.65 %)
Defaults since the 1,000-ETF scale-up (etf_scanner/params.py): stop 3 % in "close" mode (they were 1 %
intrabar in the study grid, which hitting.py still carries untouched). The flag `idiosyncratic_flag` is added
by twostage.py: 1 when the region's benchmark (SWDA.MI for the European venues, SPY for the US ones) fell
less than 2 % over the same k-session window (an isolated drop), 0 when it fell 2 % or more (systemic),
None when the benchmark is not evaluable. It never withholds a signal unless the CLI asks for
`--idiosyncratic-only`.
These levels replace the former target P_entry * 1.005 (study etf_hitting_time, closed
with a null result: docs/research/ETF_HITTING_TIME_CALIBRATION.md). They are declared,
not calibrated: the in-sample map of docs/research/ETF_PEAK_RECOVERY_EXPLORATION.md is
an exploration, not a validation. The scanner only reads market data and returns
objective numbers; it sends nothing to any broker.

Not handled (declared): a cash dividend going ex TODAY is unknown intraday and taken
as 0 (an ex-date drop of the dividend size adds to dd_k); Yahoo intraday bars of
some venues may be delayed — the price age is reported and bounded.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import timedelta
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

from etf_scanner import bars as B
from etf_scanner import hitting as HT
from etf_scanner import params as PRM
from etf_scanner import signals as S
from etf_scanner import venues as V
from services.intraday_bars import utc_now


@dataclass(frozen=True)
class PreCloseConfig:
    k: int = PRM.K
    threshold: float = PRM.THRESHOLD
    range_pos_max: float = PRM.RANGE_POS_MAX
    window_start_min: float = 25.0          # T - 25 minutes
    window_end_min: float = 5.0             # T - 5 minutes
    tp_gap: float = PRM.TP_GAP              # P_tp = P_peak * (1 - tp_gap)
    sl_pct: float = PRM.STOP_PCT            # P_sl = P_entry * (1 - sl_pct)  (the CLI calls it --stop-pct)
    stop_mode: str = PRM.STOP_MODE          # hitting.STOP_MODES
    interval: str = "5m"
    require_trend: bool = True
    trend_window: int = PRM.TREND_WINDOW
    max_price_age_min: float = 30.0
    xl_tol: float = B.XL_TOL_CLOSE
    cross_check: bool = True
    daily_lookback_days: int = 430          # calendar days of daily history (>= 252 sessions + k)

    @property
    def stop_pct(self) -> float:
        return self.sl_pct

    def __post_init__(self):
        if not self.window_start_min > self.window_end_min >= 0:
            raise ValueError("window_start_min > window_end_min >= 0")
        if self.k < 1 or not 0 < self.threshold < 1:
            raise ValueError("k >= 1, 0 < threshold < 1")
        if not 0 <= self.tp_gap < self.threshold or not 0 < self.sl_pct < 1:
            raise ValueError("0 <= tp_gap < threshold (P_tp above the entry), 0 < sl_pct < 1")
        if self.stop_mode not in HT.STOP_MODES:
            raise ValueError(f"stop_mode in {HT.STOP_MODES}")
        if self.interval not in B.INTRADAY_INTERVALS:
            raise ValueError(f"interval {self.interval} (5m or 15m)")


def _utc(now) -> pd.Timestamp:
    t = pd.Timestamp(now)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


# ── the window ────────────────────────────────────────────────────────────
def preclose_window(venue: V.Venue, now, cfg: PreCloseConfig = PreCloseConfig()) -> Optional[Dict]:
    """The venue's pre-close window at `now`: {venue, session, close_utc, minutes_to_close, early_close}
    when the session is in progress and window_end_min <= minutes to the close <= window_start_min,
    else None."""
    t = _utc(now)
    mtc = V.minutes_to_close(venue, t)
    if mtc is None or not cfg.window_end_min <= mtc <= cfg.window_start_min:
        return None
    sess = V.session_at(venue, t)
    _, close = V.session_bounds(venue, sess)
    return {"venue": venue.code, "session": sess, "close_utc": close, "minutes_to_close": float(mtc),
            "early_close": V.is_early_close(venue, sess)}


def venues_in_window(now, cfg: PreCloseConfig = PreCloseConfig(),
                     venues: Optional[Iterable[V.Venue]] = None) -> List[Dict]:
    """Every venue (default: all of venues.VENUES) whose pre-close window contains `now`."""
    out = []
    for v in (venues if venues is not None else V.VENUES.values()):
        w = preclose_window(v, now, cfg)
        if w is not None:
            out.append(w)
    return out


# ── today's bars ──────────────────────────────────────────────────────────
def session_extremes(intraday: pd.DataFrame, session) -> Optional[Dict]:
    """High, low, last close and last bar end of the CLOSED bars of `session` (NaN bars ignored)."""
    if intraday is None or intraday.empty or "session" not in intraday.columns:
        return None
    d = pd.Timestamp(session).normalize()
    b = intraday.loc[pd.DatetimeIndex(intraday["session"]).normalize() == d]
    b = b.dropna(subset=["high", "low", "close"])
    if b.empty:
        return None
    b = b.sort_values("bar_end")
    return {"high": float(b["high"].max()), "low": float(b["low"].min()), "last": float(b["close"].iloc[-1]),
            "open": float(b["open"].iloc[0]), "last_bar_end": _utc(b["bar_end"].iloc[-1]), "n_bars": int(len(b))}


def range_pos(price: float, high: float, low: float) -> Optional[float]:
    if not (np.isfinite(price) and np.isfinite(high) and np.isfinite(low)) or high <= low:
        return None
    return float((price - low) / (high - low))


# ── evaluation ────────────────────────────────────────────────────────────
@dataclass
class PreCloseEvaluation:
    ticker: str
    isin: str
    venue: str
    sector: str
    name: str
    currency: str
    session: str
    now_utc: str
    minutes_to_close: Optional[float]
    early_close: bool
    k: int
    price: Optional[float] = None
    price_bar_end_utc: Optional[str] = None
    price_age_min: Optional[float] = None
    session_high: Optional[float] = None
    session_low: Optional[float] = None
    range_pos: Optional[float] = None
    peak_price: Optional[float] = None
    drawdown: Optional[float] = None
    trend_regular: Optional[bool] = None
    trend: Optional[Dict] = None
    xl_siblings: List[str] = field(default_factory=list)
    xl_dev: Optional[float] = None
    tp_gap: float = PRM.TP_GAP
    sl_pct: float = PRM.STOP_PCT
    stop_mode: str = PRM.STOP_MODE
    entry_price: Optional[float] = None
    take_profit_price: Optional[float] = None
    stop_loss_price: Optional[float] = None
    expected_gain_pct: Optional[float] = None
    reasons: List[str] = field(default_factory=list)
    # set by twostage.py (None when the scan is run without it)
    idiosyncratic_flag: Optional[bool] = None
    benchmark: Optional[str] = None
    market_drawdown: Optional[float] = None
    universe_size: Optional[int] = None
    stage1_drawdown: Optional[float] = None

    @property
    def triggered(self) -> bool:
        return not self.reasons

    @property
    def stop_pct(self) -> float:
        return self.sl_pct

    def as_dict(self) -> Dict:
        d = asdict(self)
        d["triggered"] = self.triggered
        d["stop_pct"] = self.sl_pct
        return d

    def notification(self) -> Dict:
        """Objective fields only (what the runner sends): no opinion, no order."""
        return {"ticker": self.ticker, "isin": self.isin, "venue": self.venue, "sector": self.sector,
                "name": self.name, "currency": self.currency, "session": self.session,
                "drawdown_pct": None if self.drawdown is None else round(100 * self.drawdown, 2),
                "price": self.price, "peak_price": self.peak_price, "entry_price": self.entry_price,
                "take_profit_price": self.take_profit_price, "stop_loss_price": self.stop_loss_price,
                "expected_gain_pct": None if self.expected_gain_pct is None else round(self.expected_gain_pct, 3),
                "tp_gap_pct": round(100 * self.tp_gap, 3), "sl_pct": round(100 * self.sl_pct, 3),
                "stop_pct": round(100 * self.sl_pct, 3), "stop_mode": self.stop_mode,
                "idiosyncratic_flag": self.idiosyncratic_flag, "benchmark": self.benchmark,
                "market_drawdown_pct": None if self.market_drawdown is None else round(100 * self.market_drawdown, 2),
                "universe_size": self.universe_size,
                "minutes_to_close": None if self.minutes_to_close is None else round(self.minutes_to_close, 1),
                "price_age_min": None if self.price_age_min is None else round(self.price_age_min, 1),
                "range_pos": None if self.range_pos is None else round(self.range_pos, 3), "k": self.k}


def _get(listing: Mapping, key: str, default: str = "") -> str:
    v = listing.get(key, default) if hasattr(listing, "get") else default
    return default if v is None or (isinstance(v, float) and np.isnan(v)) else str(v)


def evaluate(listing: Mapping, daily_raw: Optional[pd.DataFrame], daily_adj: Optional[pd.DataFrame],
             intraday: Optional[pd.DataFrame], now, cfg: PreCloseConfig = PreCloseConfig(),
             sibling_prices: Optional[Mapping[str, float]] = None, dividend_today: float = 0.0
             ) -> PreCloseEvaluation:
    """Evaluate one listing at `now` (pure: the frames are given). `daily_raw` / `daily_adj`: venue-session
    frames of CLOSED sessions (bars.normalize_daily, raw with `dividend`); `intraday`: closed bars with
    `session` and `bar_end` (bars.normalize_intraday); `sibling_prices`: current prices of other listings of
    the same ISIN and ISO currency (ticker -> price)."""
    t = _utc(now)
    venue = V.VENUES[_get(listing, "venue")]
    win = preclose_window(venue, t, cfg)
    sess = win["session"] if win else V.session_at(venue, t)
    ev = PreCloseEvaluation(
        ticker=_get(listing, "ticker"), isin=_get(listing, "isin"), venue=venue.code, sector=_get(listing, "sector"),
        name=_get(listing, "name"), currency=V.iso_currency(_get(listing, "currency", venue.currency)),
        session="" if sess is None else str(pd.Timestamp(sess).date()), now_utc=t.isoformat(),
        minutes_to_close=V.minutes_to_close(venue, t), early_close=bool(win["early_close"]) if win else False,
        k=cfg.k, tp_gap=cfg.tp_gap, sl_pct=cfg.sl_pct, stop_mode=cfg.stop_mode)
    if win is None:
        ev.reasons.append("outside_preclose_window")
        return ev
    # price and today's range
    ext = session_extremes(intraday, sess)
    if ext is None:
        ev.reasons.append("no_intraday_bars")
        return ev
    price = ext["last"]
    ev.price = price
    ev.price_bar_end_utc = ext["last_bar_end"].isoformat()
    ev.price_age_min = (t - ext["last_bar_end"]).total_seconds() / 60.0
    ev.session_high, ev.session_low = ext["high"], ext["low"]
    ev.range_pos = range_pos(price, ext["high"], ext["low"])
    ev.entry_price = price
    if ev.price_age_min > cfg.max_price_age_min:
        ev.reasons.append("price_stale")
    # daily history: closed sessions up to the previous one
    prev = V.offset_session(venue, sess, -1)
    hist = None if daily_raw is None else daily_raw.loc[daily_raw.index < pd.Timestamp(sess)]
    if hist is None or hist.empty or prev is None or hist.index[-1] != prev:
        ev.reasons.append("daily_history_stale")
    else:
        closes = hist["close"].astype(float)
        divs = hist["dividend"] if "dividend" in hist.columns else None
        dd = S.provisional_drawdown(price, closes, cfg.k, dividend_today=dividend_today, dividends=divs)
        if dd is None:
            ev.reasons.append("drop_not_evaluable")
        else:
            ev.drawdown = float(dd)
            ev.peak_price = float(price / (1.0 - dd))
            lv = HT.barrier_levels(ev.peak_price, price, cfg.tp_gap, cfg.sl_pct)
            ev.take_profit_price = float(lv["tp"])
            ev.stop_loss_price = float(lv["sl"])
            ev.expected_gain_pct = float(100.0 * lv["expected_gain"])
            if dd < cfg.threshold:
                ev.reasons.append("drop_below_threshold")
    # trend at session t-k (adjusted closes)
    if daily_adj is not None and not daily_adj.empty:
        adj = daily_adj.loc[daily_adj.index < pd.Timestamp(sess), "close"].astype(float)
        upto = len(adj) - cfg.k + 1
        m = S.trend_metrics(adj.iloc[:upto], cfg.trend_window) if upto > 0 else None
        ev.trend = m.as_dict() if m else None
        ev.trend_regular = bool(S.is_regular_trend(m)) if m is not None else None
    if cfg.require_trend and ev.trend_regular is not True:
        ev.reasons.append("trend_not_regular" if ev.trend_regular is False else "trend_not_evaluable")
    if ev.range_pos is None:
        ev.reasons.append("no_session_range")
    elif ev.range_pos > cfg.range_pos_max:
        ev.reasons.append("not_near_session_low")
    # cross-listing coherence of the current price
    sib = {k: float(v) for k, v in (sibling_prices or {}).items() if v is not None and np.isfinite(v) and v > 0}
    if cfg.cross_check and sib:
        ev.xl_siblings = sorted(sib)
        vals = list(sib.values())
        ref = vals[0] if len(vals) == 1 else float(np.median(vals + [price]))
        ev.xl_dev = float(price / ref - 1.0)
        if abs(ev.xl_dev) > cfg.xl_tol:
            ev.reasons.append("cross_listing_mismatch")
    return ev


# ── the scanner ───────────────────────────────────────────────────────────
@dataclass
class ScanResult:
    now_utc: str
    venues: List[Dict]
    evaluations: List[PreCloseEvaluation]
    errors: Dict[str, str] = field(default_factory=dict)
    stage: Dict = field(default_factory=dict)          # two-stage details (twostage.py); {} for a bare Stage 2

    @property
    def signals(self) -> List[PreCloseEvaluation]:
        return [e for e in self.evaluations if e.triggered]

    def as_dict(self) -> Dict:
        return {"now_utc": self.now_utc,
                "venues": [{**w, "session": str(pd.Timestamp(w["session"]).date()),
                            "close_utc": _utc(w["close_utc"]).isoformat()} for w in self.venues],
                "evaluations": [e.as_dict() for e in self.evaluations], "errors": dict(self.errors),
                "n_signals": len(self.signals), "stage": dict(self.stage)}


class PreCloseScanner:
    """Runs `evaluate` on every listing of `listings` whose venue is in its pre-close window.

    listings   rows with ticker, isin, venue, currency, sector, name (the tradable universe)
    source     an object with `daily(tickers, start, end, adjusted) -> bars.DailyResult` and
               `bars(ticker, interval, lookback_days, now) -> intraday frame` (bars.MultiVenueYahooSource)
    catalogue  all listings (for the cross-listing siblings; default: `listings`)
    """

    def __init__(self, listings: pd.DataFrame, source, cfg: PreCloseConfig = PreCloseConfig(),
                 catalogue: Optional[pd.DataFrame] = None, clock: Callable = utc_now):
        self.listings = listings.reset_index(drop=True)
        self.source = source
        self.cfg = cfg
        self.catalogue = (catalogue if catalogue is not None else listings).reset_index(drop=True)
        self.clock = clock

    def _intraday(self, tickers: Sequence[str], now, errors: Dict[str, str]) -> Dict[str, pd.DataFrame]:
        out = {}
        for tk in tickers:
            try:
                out[tk] = self.source.bars(tk, self.cfg.interval, 2, now=now)
            except Exception as exc:          # one listing never stops the others
                errors[tk] = f"intraday: {type(exc).__name__}: {exc}"
        return out

    def scan(self, now=None) -> ScanResult:
        t = _utc(now if now is not None else self.clock())
        wins = venues_in_window(t, self.cfg)
        res = ScanResult(t.isoformat(), wins, [])
        if not wins:
            return res
        by_venue = {w["venue"]: w for w in wins}
        todo = self.listings[self.listings["venue"].isin(list(by_venue))]
        if todo.empty:
            return res
        sib_map = B.isin_siblings(self.catalogue)
        sib_needed = sorted({s for tk in todo["ticker"] for s in sib_map.get(tk, [])
                             if self.cfg.cross_check and self._venue_of(s) in by_venue} - set(todo["ticker"]))
        intraday = self._intraday(list(todo["ticker"]) + sib_needed, t, res.errors)
        prices = {}
        for tk, df in intraday.items():
            v = self._venue_of(tk)
            ext = session_extremes(df, by_venue[v]["session"]) if v in by_venue else None
            if ext is not None:
                prices[tk] = ext["last"]
        raw, adj = {}, {}
        for code, grp in todo.groupby("venue"):
            sess = pd.Timestamp(by_venue[code]["session"])
            start = sess - pd.Timedelta(days=self.cfg.daily_lookback_days)
            tks = list(grp["ticker"])
            for adjusted, dest in ((False, raw), (True, adj)):
                try:
                    r = self.source.daily(tks, start, sess, adjusted=adjusted)
                    dest.update(r.frames)
                    for tk in r.missing:
                        res.errors.setdefault(tk, f"daily ({'adjusted' if adjusted else 'raw'}): no rows")
                except Exception as exc:
                    for tk in tks:
                        res.errors.setdefault(tk, f"daily: {type(exc).__name__}: {exc}")
        for _, row in todo.iterrows():
            tk = row["ticker"]
            sibs = {s: prices.get(s) for s in sib_map.get(tk, []) if s in prices}
            res.evaluations.append(evaluate(row, raw.get(tk), adj.get(tk), intraday.get(tk), t, self.cfg,
                                            sibling_prices=sibs))
        return res

    def _venue_of(self, ticker: str) -> Optional[str]:
        m = self.catalogue.loc[self.catalogue["ticker"] == ticker, "venue"]
        return str(m.iloc[0]) if len(m) else None


def next_window_start(now, cfg: PreCloseConfig = PreCloseConfig(), venues: Optional[Iterable[V.Venue]] = None,
                      horizon_days: int = 10) -> Optional[pd.Timestamp]:
    """The earliest pre-close window start (close - window_start_min) at or after `now` over the venues
    (for the runner's loop), None if no session within `horizon_days`."""
    t = _utc(now)
    best = None
    for v in (venues if venues is not None else V.VENUES.values()):
        for d in V.sessions(v, (t - timedelta(days=1)).tz_localize(None), (t + timedelta(days=horizon_days))
                            .tz_localize(None)):
            _, close = V.session_bounds(v, d)
            start = close - pd.Timedelta(minutes=cfg.window_start_min)
            end = close - pd.Timedelta(minutes=cfg.window_end_min)
            if end < t:
                continue
            cand = max(start, t)
            if best is None or cand < best:
                best = cand
            break
    return best
