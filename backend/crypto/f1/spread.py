# flake8: noqa: E501  (long prose lines in docstrings / generated markdown)
"""
crypto/f1/spread.py — quoted-spread ESTIMATES from OHLC bars (pure, numpy only).

LIMIT (declare it wherever a number from here is quoted): these are estimates from 1-hour OHLC, not observed
spreads. Corwin–Schultz (2012) separates spread from variance through the high/low ranges of two consecutive bars;
Abdi–Ranaldo (2017) uses the close and the mid-range. Both are noisy on 23 pairs, both can be 0 or large in a
volatile hour, and both measure the bid-ask of the TRADED price (bounce), not the depth you would sweep with a taker
order of your size. They are cost PROXIES; real bookTicker history would be needed to replace them.

Known properties (tested): Abdi–Ranaldo is nearly unbiased on a simulated bid/ask bounce; Corwin–Schultz with the zero floor
reads HIGH when the spread is small against the hourly volatility (a true 0 reads ~7 bp at 0.2 %/h), i.e. it is a conservative
cost proxy for liquid symbols and close to unbiased only for spreads of a few bp and above.

Everything is on a REGULAR hourly grid (NaN where a bar is missing). The trailing estimate at an entry bar `e` uses
only the 24 bars with grid index e-24 .. e-1 (all closed before the entry Open): no look-ahead.

    S_CS   = mean over pairs of max(0, 2(e^a - 1)/(1 + e^a)),  a = (sqrt(2b) - sqrt(b))/(3 - 2 sqrt 2) - sqrt(g/(3 - 2 sqrt 2))
             b = ln(H_t/L_t)^2 + ln(H_t+1/L_t+1)^2,  g = ln(max(H_t,H_t+1)/min(L_t,L_t+1))^2
    S_AR   = sqrt(max(0, mean over pairs of 4 (c_t - eta_t)(c_t - eta_t+1)))      c = ln close, eta = ln((H+L)/2)

Values are fractions of the price (0.001 = 10 bp) for the FULL quoted spread.
"""

from __future__ import annotations

from typing import Tuple

import numpy as np

K2 = 3.0 - 2.0 * np.sqrt(2.0)
WINDOW_BARS = 24
MIN_PAIRS = 12


def cs_pairs(high: np.ndarray, low: np.ndarray) -> np.ndarray:
    """S_CS of the pair (t, t+1) for every t (length n-1; NaN if a bar is missing). Negative values set to 0."""
    h, lw = np.asarray(high, float), np.asarray(low, float)
    with np.errstate(invalid="ignore", divide="ignore"):
        hl = np.log(h / lw) ** 2
        beta = hl[:-1] + hl[1:]
        gam = np.log(np.maximum(h[:-1], h[1:]) / np.minimum(lw[:-1], lw[1:])) ** 2
        alpha = (np.sqrt(2.0 * beta) - np.sqrt(beta)) / K2 - np.sqrt(gam / K2)
        s = 2.0 * (np.exp(alpha) - 1.0) / (1.0 + np.exp(alpha))
    s = np.where(np.isfinite(s), np.maximum(s, 0.0), np.nan)
    return s


def ar_pair_products(close: np.ndarray, high: np.ndarray, low: np.ndarray) -> np.ndarray:
    """4 (c_t - eta_t)(c_t - eta_{t+1}) for every t (length n-1; NaN if a bar is missing)."""
    c, h, lw = (np.asarray(x, float) for x in (close, high, low))
    with np.errstate(invalid="ignore", divide="ignore"):
        cl = np.log(c)
        eta = np.log((h + lw) / 2.0)
    return 4.0 * (cl[:-1] - eta[:-1]) * (cl[:-1] - eta[1:])


def _trailing_mean(x: np.ndarray, entry_idx: np.ndarray, window: int, min_count: int) -> np.ndarray:
    """
    Mean of the finite values x[g] for g in [e-window, e-2] (pairs (g, g+1) closed before bar e), per entry index e.
    NaN if fewer than `min_count` finite pairs. `x` is indexed by the first bar of the pair.
    """
    fin = np.isfinite(x)
    cs = np.concatenate([[0.0], np.cumsum(np.where(fin, x, 0.0))])
    cn = np.concatenate([[0], np.cumsum(fin.astype(np.int64))])
    e = np.asarray(entry_idx, dtype=np.int64)
    a = np.clip(e - window, 0, x.size)
    b = np.clip(e - 1, 0, x.size)  # exclusive end: g <= e-2
    cnt = np.where(b > a, cn[b] - cn[a], 0)
    tot = np.where(b > a, cs[b] - cs[a], 0.0)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = tot / cnt
    return np.where((cnt >= min_count) & (e - window >= 0), out, np.nan)


def trailing_spreads(
    close: np.ndarray,
    high: np.ndarray,
    low: np.ndarray,
    entry_idx: np.ndarray,
    *,
    window: int = WINDOW_BARS,
    min_pairs: int = MIN_PAIRS,
) -> Tuple[np.ndarray, np.ndarray]:
    """(S_CS, S_AR) at each entry grid index, from the `window` bars before it. NaN when fewer than `min_pairs` pairs."""
    cs = _trailing_mean(cs_pairs(high, low), entry_idx, window, min_pairs)
    ar_raw = _trailing_mean(ar_pair_products(close, high, low), entry_idx, window, min_pairs)
    ar = np.sqrt(np.maximum(ar_raw, 0.0))
    return cs, np.where(np.isfinite(ar_raw), ar, np.nan)


def trailing_quote_volume(qv: np.ndarray, entry_idx: np.ndarray, *, window: int = WINDOW_BARS) -> np.ndarray:
    """Sum of the quote volume of the `window` bars before each entry bar (a missing bar = no trade = 0). NaN if the
    grid does not yet cover `window` bars before the entry (a new listing)."""
    v = np.where(np.isfinite(qv), qv, 0.0)
    cs = np.concatenate([[0.0], np.cumsum(v)])
    e = np.asarray(entry_idx, dtype=np.int64)
    ok = (e - window >= 0) & (e <= v.size)
    a = np.clip(e - window, 0, v.size)
    b = np.clip(e, 0, v.size)
    return np.where(ok, cs[b] - cs[a], np.nan)


def combine(cs: np.ndarray, ar: np.ndarray) -> np.ndarray:
    """Cost proxy used by the portfolio: mean of the finite estimates (NaN if neither)."""
    a = np.stack([np.asarray(cs, float), np.asarray(ar, float)])
    with np.errstate(invalid="ignore"):
        n = np.isfinite(a).sum(0)
        s = np.where(np.isfinite(a), a, 0.0).sum(0)
    return np.where(n > 0, s / np.maximum(n, 1), np.nan)
