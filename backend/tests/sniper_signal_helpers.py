"""Monte Carlo references for the simulated intraday signals (no network).

* mc_exit: first exit of a Brownian motion with drift from (lo, u) on a time
  grid, with the Brownian-bridge correction for crossings between grid
  points (P(max of the bridge >= u) = exp(-2 (u - x0)(u - x1) / dt)).
* bridge_bars: OHLC bars of a continuous-time price martingale
  P = P0 exp(W_tau - tau/2): every bar is m_fine Gaussian steps of the log
  price, and the high / low of each step are drawn from the exact law of
  the maximum / minimum of the Brownian bridge between its endpoints
  (M = (x0 + x1 + sqrt((x1 - x0)^2 - 2 dt ln U)) / 2), so the events
  {High >= barrier} have the law of the continuous path.
"""

from __future__ import annotations

import math
from typing import Tuple

import numpy as np


def mc_exit(lo: float, u: float, T: float, n: int, m: int, seed: int,
            mu: float = -0.5) -> Tuple[float, float, float, float]:
    """(P exit at u, SE, P exit at lo, SE) before T, start 0."""
    rng = np.random.default_rng(seed)
    dt = T / m
    sd = math.sqrt(dt)
    x = np.zeros(n)
    idx = np.arange(n)
    hit = np.zeros(n, dtype=np.int8)            # +1 upper, -1 lower
    for _ in range(m):
        if idx.size == 0:
            break
        x0 = x[idx]
        x1 = x0 + mu * dt + sd * rng.standard_normal(idx.size)
        pu = np.where(x1 >= u, 1.0, np.exp(-2.0 * (u - x0) *
                                           np.maximum(u - x1, 0.0) / dt))
        pl = np.where(x1 <= lo, 1.0, np.exp(-2.0 * (x0 - lo) *
                                            np.maximum(x1 - lo, 0.0) / dt))
        up = rng.random(idx.size) < pu
        down = rng.random(idx.size) < pl
        both = up & down
        # both barriers inside one step (negligible on fine grids): the
        # nearer endpoint decides
        first_up = np.where(both, (u - x0) < (x0 - lo), up)
        done_up = up & (~both | first_up)
        done_dn = down & (~both | ~first_up)
        hit[idx[done_up]] = 1
        hit[idx[done_dn]] = -1
        x[idx] = x1
        idx = idx[~(done_up | done_dn)]
    pu_hat = float(np.mean(hit == 1))
    pl_hat = float(np.mean(hit == -1))
    return (pu_hat, math.sqrt(pu_hat * (1 - pu_hat) / n),
            pl_hat, math.sqrt(pl_hat * (1 - pl_hat) / n))


def bridge_bars(n_paths: int, var_per_bar, m_fine: int, seed: int,
                p0: float = 100.0):
    """(open, high, low, close) arrays (n_paths x n_bars) of the martingale
    P0 exp(W_tau - tau/2), tau the cumulated variance."""
    rng = np.random.default_rng(seed)
    var = np.asarray(var_per_bar, dtype=float)
    nb = var.size
    o = np.empty((n_paths, nb))
    h = np.empty((n_paths, nb))
    lo = np.empty((n_paths, nb))
    c = np.empty((n_paths, nb))
    x = np.zeros(n_paths)
    for j in range(nb):
        dt = var[j] / m_fine
        sd = math.sqrt(dt)
        o[:, j] = x
        hi = x.copy()
        lw = x.copy()
        for _ in range(m_fine):
            x1 = x - 0.5 * dt + sd * rng.standard_normal(n_paths)
            d2 = (x1 - x) ** 2
            mx = 0.5 * (x + x1 + np.sqrt(d2 - 2.0 * dt *
                                         np.log(rng.random(n_paths))))
            mn = 0.5 * (x + x1 - np.sqrt(d2 - 2.0 * dt *
                                         np.log(rng.random(n_paths))))
            hi = np.maximum(hi, mx)
            lw = np.minimum(lw, mn)
            x = x1
        h[:, j] = hi
        lo[:, j] = lw
        c[:, j] = x
    return (p0 * np.exp(o), p0 * np.exp(h), p0 * np.exp(lo),
            p0 * np.exp(c))
