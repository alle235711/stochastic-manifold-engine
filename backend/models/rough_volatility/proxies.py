"""
proxies.py — daily log-volatility proxies, their theoretical noise, and the
causal standardisation of returns.
================================================================================
Range-based variance proxies (one value per day, from O/H/L/C):

    Parkinson (default)  s2 = (ln(H/L))^2 / (4 ln 2)
    Garman-Klass         s2 = 1/2 (ln(H/L))^2 - (2 ln 2 - 1)(ln(C/O))^2
    Rogers-Satchell      s2 = ln(H/C) ln(H/O) + ln(L/C) ln(L/O)

and y_t = ln sigma_hat_t = 1/2 ln s2_t. A day is INVALID (excluded and
reported) if any price is non-finite or <= 0, if H <= L, or if s2 is
non-finite or <= 0. Invalid days are never interpolated: the increment series
Delta y only uses pairs of CONSECUTIVE valid days, and every break is reported.

Even at constant volatility the proxy is noisy: y_t = ln sigma_t + eps_t.
proxy_noise() measures mean and sd of eps by Monte Carlo on a discretely
sampled intraday Brownian path (nsteps steps; open and close simulated too).
The mean cancels in the increments; the sd is the sigma_eps of the
proxy-noise model used by the H_vol estimator.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Dict, Tuple

import numpy as np

PARKINSON = "parkinson"
GARMAN_KLASS = "garman_klass"
ROGERS_SATCHELL = "rogers_satchell"
PROXIES = (PARKINSON, GARMAN_KLASS, ROGERS_SATCHELL)

EWMA_LAMBDA = 0.94
EWMA_BURN_IN = 20

_LN2 = float(np.log(2.0))
_NOISE_CHUNK = 2000


def _check_proxy(proxy: str) -> None:
    if proxy not in PROXIES:
        raise ValueError(f"unknown proxy {proxy!r}; expected one of {PROXIES}")


def _variance_from_logs(hl, co, hc, ho, lc, lo, proxy: str) -> np.ndarray:
    """s2 from log-price differences (hl = ln H/L, co = ln C/O, ...)."""
    if proxy == PARKINSON:
        return hl ** 2 / (4.0 * _LN2)
    if proxy == GARMAN_KLASS:
        return 0.5 * hl ** 2 - (2.0 * _LN2 - 1.0) * co ** 2
    return hc * ho + lc * lo


def proxy_variance(open_, high, low, close,
                   proxy: str = PARKINSON) -> Tuple[np.ndarray, np.ndarray]:
    """(s2, valid): daily variance proxy and validity mask.

    s2 is NaN on invalid days (non-finite or non-positive prices, H <= L,
    s2 non-finite or <= 0).
    """
    _check_proxy(proxy)
    o, h, lo_, c = (np.asarray(v, dtype=np.float64).ravel()
                    for v in (open_, high, low, close))
    if not (o.size == h.size == lo_.size == c.size):
        raise ValueError("open/high/low/close must have the same length")
    prices = np.vstack([o, h, lo_, c])
    ok = np.all(np.isfinite(prices) & (prices > 0.0), axis=0) & (h > lo_)
    s2 = np.full(o.size, np.nan)
    if ok.any():
        lh, ll, lop, lc = (np.log(v[ok]) for v in (h, lo_, o, c))
        s2[ok] = _variance_from_logs(lh - ll, lc - lop, lh - lc, lh - lop,
                                     ll - lc, ll - lop, proxy)
    valid = ok & np.isfinite(s2) & (s2 > 0.0)
    s2[~valid] = np.nan
    return s2, valid


def log_vol_proxy(open_, high, low, close,
                  proxy: str = PARKINSON) -> Dict[str, Any]:
    """y_t = ln sigma_hat_t (NaN on invalid days) + validity report."""
    s2, valid = proxy_variance(open_, high, low, close, proxy)
    y = np.full(s2.size, np.nan)
    y[valid] = 0.5 * np.log(s2[valid])
    return {"y": y, "valid": valid,
            "invalid_days": np.flatnonzero(~valid).tolist()}


def proxy_increments(y, valid) -> Dict[str, Any]:
    """Delta y over pairs of consecutive valid days only (no interpolation).

    Returns dy, t_index (the later day of each pair) and breaks: the days
    t >= 1 whose increment y_t - y_{t-1} was NOT formed because t or t-1 is
    invalid. The increment series is the concatenation of the valid runs.
    """
    y = np.asarray(y, dtype=np.float64).ravel()
    valid = np.asarray(valid, dtype=bool).ravel()
    pair = valid[1:] & valid[:-1]
    t_index = np.flatnonzero(pair) + 1
    return {"dy": y[t_index] - y[t_index - 1],
            "t_index": t_index,
            "breaks": (np.flatnonzero(~pair) + 1).tolist()}


@lru_cache(maxsize=32)
def proxy_noise(proxy: str = PARKINSON, nsteps: int = 390,
                n_paths: int = 20000, seed: int = 0) -> Tuple[float, float]:
    """(mean, sd) of eps = ln sigma_hat - ln sigma at constant volatility.

    Monte Carlo on a Brownian path with unit daily variance sampled at
    `nsteps` intraday steps: open = X_0 = 0, close = X_nsteps, high/low =
    max/min over the sampled points including the open. Paths whose s2 <= 0
    (possible for Rogers-Satchell) are discarded, as invalid days would be.
    Seeded and cached.
    """
    _check_proxy(proxy)
    rng = np.random.default_rng(seed)
    step_sd = 1.0 / np.sqrt(nsteps)
    eps = []
    done = 0
    while done < n_paths:
        m = min(_NOISE_CHUNK, n_paths - done)
        path = np.cumsum(rng.standard_normal((m, nsteps)) * step_sd, axis=1)
        hi = np.maximum(path.max(axis=1), 0.0)
        lo = np.minimum(path.min(axis=1), 0.0)
        cl = path[:, -1]
        s2 = _variance_from_logs(hi - lo, cl, hi - cl, hi, lo - cl, lo,
                                 proxy)
        keep = s2 > 0.0
        eps.append(0.5 * np.log(s2[keep]))
        done += m
    e = np.concatenate(eps)
    return float(e.mean()), float(e.std(ddof=1))


def proxy_noise_sd(proxy: str = PARKINSON, nsteps: int = 390,
                   n_paths: int = 20000, seed: int = 0) -> float:
    """sd of ln sigma_hat under constant-volatility intraday Brownian motion.

    This is the sigma_eps of the proxy-noise model y_t = x_t + eps_t.
    """
    return proxy_noise(proxy, int(nsteps), int(n_paths), int(seed))[1]


def ewma_standardize(r, lam: float = EWMA_LAMBDA,
                     burn_in: int = EWMA_BURN_IN) -> np.ndarray:
    """Causal standardisation z_t = r_t / sigma_hat_{t-1}.

    sigma_hat^2_t = lam sigma_hat^2_{t-1} + (1 - lam) r_t^2, seeded with the
    mean of r^2 over the first `burn_in` returns, so z_t depends on r_0..r_t
    only. z is NaN for t < burn_in and wherever sigma_hat_{t-1} == 0.
    """
    r = np.asarray(r, dtype=np.float64).ravel()
    z = np.full(r.size, np.nan)
    if r.size <= burn_in:
        return z
    var = float(np.mean(r[:burn_in] ** 2))
    for t in range(burn_in, r.size):
        if var > 0.0:
            z[t] = r[t] / np.sqrt(var)
        var = lam * var + (1.0 - lam) * r[t] ** 2
    return z
