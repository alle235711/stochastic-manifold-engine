"""
etf_scanner/signals.py — daily signals of the ETF scanner (pure: no I/O, no state).
================================================================================
Inputs are venue-session series (index = the venue's sessions, NaN on a
missing or stale session, never forward-filled): positional shifts count
sessions of THAT venue.

Regular trend (adjusted closes, `auto_adjust=True`), over the last W sessions
(W = 126 ~ 6 months, 252 ~ 12 months), with at least 90 % valid closes:
  slope_ann   OLS slope of ln P on time in years (calendar days / 365.25):
              the annualised log growth; growth_ann = exp(slope_ann) - 1
  r2          R^2 of that regression (1 = a perfectly regular exponential)
  pct_pos_months  share of positive month-end to month-end returns inside
              the window (month-end = last valid close of each calendar month)
  max_drawdown    max over the window of 1 - P_t / max_{s<=t} P_s
Adjusted prices are causal for these statistics: a later dividend multiplies
the whole window by one constant.

Sharp drop (raw closes, `auto_adjust=False`), seen at the close of session t,
window of k sessions (k in {2, 3, 5}):
  ref_k(t) = max_{s in t-k..t-1} (C_s - D(s, t])      D(s, t] = cash dividends
             with ex-date in (s, t] (known at t: causal); = max(Q_{t-k..t-1})
             - Dcum_t with Q = C + Dcum
  dd_k(t)  = 1 - C_t / ref_k(t)       (a dividend alone is never a drop)
  needs C_t and the k closes of the window (any NaN -> not evaluable)
Volatility-normalised version:
  r_s      = ln((C_s + D_s) / C_{s-1})     (dividend-inclusive daily log return)
  sigma2_t = EWMA of r^2 known at the close of t-k (returns strictly before
             the window): agent.sniper.levels.ewma_forecast (lambda = 0.94,
             initialised with the mean of the first n_init = 20 squares) over
             every valid return up to t-k; `ewma_variance_path` is the same
             recursion for all t at once (equality pinned by a test)
  z_k(t)   = ln(C_t / ref_k(t)) / sqrt(k * sigma2_t)
Events: `decluster` keeps the first trigger and blocks the next `refractory`
sessions of the same series.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Dict, Optional, Sequence

import numpy as np
import pandas as pd

TREND_WINDOWS = {"6m": 126, "12m": 252}
MIN_COVERAGE = 0.90
FLEX_KS = (2, 3, 5)
FLEX_PCT = 0.04
EWMA_LAMBDA = 0.94
EWMA_N_INIT = 20


# ── trend ─────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class TrendMetrics:
    window: int
    n_valid: int
    start: str
    end: str
    slope_ann: float
    growth_ann: float
    r2: float
    pct_pos_months: Optional[float]
    n_months: int
    max_drawdown: float

    def as_dict(self) -> Dict:
        return asdict(self)


def max_drawdown(prices: Sequence[float]) -> float:
    p = np.asarray(prices, dtype=float)
    p = p[np.isfinite(p)]
    if p.size == 0:
        return float("nan")
    return float(np.max(1.0 - p / np.maximum.accumulate(p)))


def monthly_returns(close: pd.Series) -> pd.Series:
    """Month-end to month-end simple returns (month-end = last valid close of the month)."""
    s = close.dropna()
    if s.empty:
        return s
    me = s.groupby(s.index.to_period("M")).last()
    return me.pct_change().dropna()


def trend_metrics(close: pd.Series, window: int, min_coverage: float = MIN_COVERAGE
                  ) -> Optional[TrendMetrics]:
    """Trend statistics of the last `window` sessions of `close` (adjusted); None when fewer
    than min_coverage * window valid closes."""
    w = close.iloc[-window:]
    s = w.dropna()
    s = s[s > 0]
    if len(w) < window or len(s) < math.ceil(min_coverage * window) or len(s) < 3:
        return None
    t = np.asarray((s.index - s.index[0]).days, dtype=float) / 365.25
    y = np.log(s.to_numpy(dtype=float))
    tc = t - t.mean()
    slope = float(np.dot(tc, y - y.mean()) / np.dot(tc, tc))
    fit = y.mean() + slope * tc
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    r2 = 1.0 - float(np.sum((y - fit) ** 2)) / ss_tot if ss_tot > 0 else 0.0
    mr = monthly_returns(s)
    return TrendMetrics(window=window, n_valid=int(len(s)), start=str(s.index[0].date()),
                        end=str(s.index[-1].date()), slope_ann=slope, growth_ann=math.expm1(slope), r2=r2,
                        pct_pos_months=float((mr > 0).mean()) if len(mr) else None, n_months=int(len(mr)),
                        max_drawdown=max_drawdown(s.to_numpy()))


def trend_table(close: pd.Series, windows: Optional[Dict[str, int]] = None) -> Dict[str, Optional[Dict]]:
    out = {}
    for name, w in (windows or TREND_WINDOWS).items():
        m = trend_metrics(close, w)
        out[name] = m.as_dict() if m else None
    return out


def is_regular_trend(m: Optional[TrendMetrics], min_slope: float = 0.0, min_r2: float = 0.6,
                     min_pos_months: float = 0.6, max_dd: float = 0.20) -> bool:
    """Scanner default for a 'regular uptrend' (thresholds are declared, not calibrated)."""
    if m is None or m.pct_pos_months is None:
        return False
    return (m.slope_ann > min_slope and m.r2 >= min_r2 and m.pct_pos_months >= min_pos_months
            and m.max_drawdown <= max_dd)


# ── sharp drop ────────────────────────────────────────────────────────────
def _div(close: pd.Series, dividend: Optional[pd.Series]) -> pd.Series:
    if dividend is None:
        return pd.Series(0.0, index=close.index)
    return dividend.reindex(close.index).fillna(0.0).astype(float)


def reference_high(close: pd.Series, k: int, dividend: Optional[pd.Series] = None) -> pd.Series:
    """ref_k(t) = max_{s in t-k..t-1}(C_s - D(s, t]); NaN unless all k closes are valid."""
    if k < 1:
        raise ValueError("k >= 1")
    dcum = _div(close, dividend).cumsum()
    q = close.astype(float) + dcum
    return q.shift(1).rolling(k, min_periods=k).max() - dcum


def drawdown_k(close: pd.Series, k: int, dividend: Optional[pd.Series] = None) -> pd.Series:
    """dd_k(t) = 1 - C_t / ref_k(t) (positive = drop)."""
    return 1.0 - close.astype(float) / reference_high(close, k, dividend)


def daily_log_returns(close: pd.Series, dividend: Optional[pd.Series] = None) -> pd.Series:
    c = close.astype(float)
    return np.log((c + _div(close, dividend)) / c.shift(1))


def ewma_variance_path(r2: pd.Series, lam: float = EWMA_LAMBDA, n_init: int = EWMA_N_INIT) -> pd.Series:
    """Value at s = agent.sniper.levels.ewma_forecast(valid r^2 up to and including s, lam, n_init);
    NaN before n_init valid values; carried over NaN sessions (no update)."""
    if not 0.0 < lam < 1.0 or n_init < 1:
        raise ValueError("lambda in (0, 1), n_init >= 1")
    vals = r2.to_numpy(dtype=float)
    out = np.full(len(vals), np.nan)
    seen = 0
    acc = 0.0
    s = float("nan")
    for i, v in enumerate(vals):
        if np.isfinite(v):
            seen += 1
            if seen < n_init:
                acc += v
            elif seen == n_init:
                s = (acc + v) / n_init
            else:
                s = lam * s + (1.0 - lam) * v
        if seen >= n_init:
            out[i] = s
    return pd.Series(out, index=r2.index)


def sigma_z(close: pd.Series, k: int, dividend: Optional[pd.Series] = None, lam: float = EWMA_LAMBDA,
            n_init: int = EWMA_N_INIT) -> pd.DataFrame:
    """ln(C_t / ref_k(t)), sigma2 known at t-k and z_k(t)."""
    ref = reference_high(close, k, dividend)
    logdrop = np.log(close.astype(float) / ref)
    r = daily_log_returns(close, dividend)
    var = ewma_variance_path(r * r, lam, n_init).shift(k)
    z = logdrop / np.sqrt(k * var)
    return pd.DataFrame({"ref": ref, "logdrop": logdrop, "sigma2": var, "z": z})


def decluster(fire: pd.Series, refractory: int) -> pd.Series:
    """First trigger kept, the next `refractory` sessions blocked (per series)."""
    f = fire.fillna(False).to_numpy(dtype=bool)
    out = np.zeros(len(f), dtype=bool)
    block_until = -1
    for i, x in enumerate(f):
        if x and i > block_until:
            out[i] = True
            block_until = i + refractory
    return pd.Series(out, index=fire.index)


def flex_frame(close: pd.Series, k: int, dividend: Optional[pd.Series] = None, pct: float = FLEX_PCT,
               z_star: Optional[float] = None, lam: float = EWMA_LAMBDA, n_init: int = EWMA_N_INIT
               ) -> pd.DataFrame:
    """Per session: dd_k, z_k and the raw triggers fire_pct (dd >= pct), fire_sig (z <= -z_star)."""
    sz = sigma_z(close, k, dividend, lam, n_init)
    dd = 1.0 - close.astype(float) / sz["ref"]
    out = pd.DataFrame({"close": close.astype(float), "ref": sz["ref"], "dd": dd, "z": sz["z"],
                        "sigma2": sz["sigma2"]})
    out["fire_pct"] = (dd >= pct).fillna(False)
    out["fire_sig"] = ((sz["z"] <= -z_star) if z_star is not None else pd.Series(False, index=close.index)
                       ).fillna(False)
    return out


def provisional_drawdown(price: float, closes: pd.Series, k: int, dividend_today: float = 0.0,
                         dividends: Optional[pd.Series] = None) -> Optional[float]:
    """Live (intraday) dd_k with the current price in place of C_t: `closes` are the last
    closed sessions (the last k are the window), `dividend_today` the cash dividend going
    ex today (0 if none)."""
    if len(closes) < k or not np.isfinite(price) or price <= 0:
        return None
    w = closes.iloc[-k:].astype(float)
    if w.isna().any():
        return None
    d = _div(closes, dividends).iloc[-k:]
    # dividends with ex-date after s and up to today: those of later window sessions + today's
    later = d[::-1].cumsum()[::-1].shift(-1).fillna(0.0) + dividend_today
    ref = float((w - later).max())
    return 1.0 - price / ref
