"""Half-spread estimators from daily OHLC (design C.1): Abdi-Ranaldo (2017), Corwin-Schultz (2012).

Pure functions on pandas objects; only sessions <= d - 1 may be passed by the caller.

Abdi-Ranaldo, with c_t = ln C_t and eta_t = (ln H_t + ln L_t) / 2:
    s_hat^2 = max(0, 4 * E[(c_t - eta_t) (c_t - eta_{t+1})]),   half spread h = s_hat / 2
estimated on a rolling window of 21 consecutive pairs (t, t+1) (``window_pairs``); the
per-session series is then summarised by its median over the last 20 sessions (the filter of
design B.3). Output is a FRACTION of the price (0.0025 = 25 bps).
"""

from __future__ import annotations

import math
from typing import Optional

import numpy as np
import pandas as pd

AR_WINDOW_PAIRS = 21
MEDIAN_SESSIONS = 20
HALF_SPREAD_FLOOR = 2e-4   # 2 bps floor used when COSTING fills (design C.1); not applied by the filter


def _ar_terms(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    """Product (c_t - eta_t)(c_t - eta_{t+1}) at row t (NaN at the last row)."""
    c = np.log(close.astype(float))
    eta = 0.5 * (np.log(high.astype(float)) + np.log(low.astype(float)))
    return (c - eta) * (c - eta.shift(-1))


def abdi_ranaldo_half_spread(high: pd.Series, low: pd.Series, close: pd.Series,
                             window_pairs: int = AR_WINDOW_PAIRS) -> pd.Series:
    """Rolling AR half-spread (fraction of price), indexed like the input.

    Value at row ``t`` uses the pairs ``(t-window_pairs, t-1) ... (t-1, t)`` i.e. only rows
    ``<= t``: the pair ``(u, u+1)`` is available once the row ``u+1`` is. Rows without a full
    window are NaN."""
    term = _ar_terms(high, low, close).shift(1)       # pair (u, u+1) is known at row u+1
    mean = term.rolling(window_pairs, min_periods=window_pairs).mean()
    s2 = (4.0 * mean).clip(lower=0.0)
    return np.sqrt(s2) / 2.0


def corwin_schultz_half_spread(high: pd.Series, low: pd.Series, window: int = 1) -> pd.Series:
    """Corwin-Schultz two-day high-low spread (fraction of price, half = S / 2), floored at 0.

    beta = sum of the squared log(H/L) of two consecutive days, gamma = squared log of the
    two-day high over the two-day low; alpha = (sqrt(2 beta) - sqrt(beta)) / (3 - 2 sqrt 2)
    - sqrt(gamma / (3 - 2 sqrt 2)); S = 2 (e^alpha - 1) / (1 + e^alpha). Rolling mean of ``window``
    daily estimates (default: the raw daily estimate); used only as a cross-check."""
    h, l_ = high.astype(float), low.astype(float)
    hl = np.log(h / l_) ** 2
    beta = hl + hl.shift(1)
    gamma = np.log(np.maximum(h, h.shift(1)) / np.minimum(l_, l_.shift(1))) ** 2
    k = 3.0 - 2.0 * math.sqrt(2.0)
    alpha = (np.sqrt(2.0 * beta) - np.sqrt(beta)) / k - np.sqrt(gamma / k)
    spread = 2.0 * (np.exp(alpha) - 1.0) / (1.0 + np.exp(alpha))
    spread = spread.clip(lower=0.0)
    if window > 1:
        spread = spread.rolling(window, min_periods=window).mean()
    return spread / 2.0


def median_half_spread(series: pd.Series, sessions: int = MEDIAN_SESSIONS) -> Optional[float]:
    """Median of the last ``sessions`` finite values (None if fewer than ``sessions``)."""
    s = series.dropna().tail(sessions)
    return float(s.median()) if len(s) >= sessions else None


def costed_half_spread(h: Optional[float]) -> float:
    """Half spread charged on a fill: estimate with the 2 bps floor (missing -> floor)."""
    return HALF_SPREAD_FLOOR if h is None or not math.isfinite(h) else max(h, HALF_SPREAD_FLOOR)
