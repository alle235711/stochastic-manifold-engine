"""
ridge.py — wavelet ridge extraction (Viterbi) and instantaneous frequency.
================================================================================
The ridge maximises, over the COI-valid cells (invalid cells cost -inf),

    sum_n ln R_{j_n,n} - kappa sum_n (log2 s_{j_n} - log2 s_{j_{n-1}})^2

with R = |W|^2/(sigma^2 s_j) the Liu-rectified power and kappa a stiffness
(default 1). Complexity O(N J^2). Times with no valid scale stay out of the
ridge. Multiple ridges (up to 3) are peeled off: after a ridge is found, cells
within +/-1 octave of it are excluded and the DP is rerun.

Instantaneous frequency from the phase along the ridge (0 < n < N-1, valid):

    w_inst(n) = arg( W_{n+1}(s_{j_n}) conj(W_{n-1}(s_{j_n})) ) / (2 dt)
    P_inst    = 2 pi / w_inst

null when w_inst <= 0 or outside [2 pi / P_max, pi / dt].

Ridge significance (95/99, exact background) is POINTWISE and NOT corrected for
selecting the max over scales, so on noise the flagged fraction exceeds 5%.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np

from .scales import scale_to_period

RIDGE_CAVEAT = (
    "Ridge significance is pointwise (exact AR(1) background) and NOT "
    "corrected for selecting the maximum over scales at each time; on noise "
    "the flagged fraction therefore exceeds the nominal 5%/1%."
)


def _viterbi(log_r, valid, log2s, kappa: float):
    """Best path j_n maximising sum ln R - kappa sum (l_{j_n}-l_{j_{n-1}})^2.

    Runs over the contiguous span of times that have at least one valid scale.
    Returns an int array scale_index[N] with -1 where the ridge is undefined.
    """
    j1, n = log_r.shape
    has_valid = valid.any(axis=0)
    times = np.where(has_valid)[0]
    scale_index = np.full(n, -1, dtype=np.int64)
    if times.size == 0:
        return scale_index
    n_lo, n_hi = int(times[0]), int(times[-1])

    neg = -np.inf
    emit = np.where(valid, log_r, neg)
    trans = kappa * (log2s[:, None] - log2s[None, :]) ** 2   # [j, j']

    dp = np.full((j1, n), neg)
    back = np.full((j1, n), -1, dtype=np.int64)
    dp[:, n_lo] = emit[:, n_lo]
    for t in range(n_lo + 1, n_hi + 1):
        # candidate[j, j'] = dp[j', t-1] - trans[j, j']
        cand = dp[:, t - 1][None, :] - trans
        best_prev = np.argmax(cand, axis=1)
        best_val = cand[np.arange(j1), best_prev]
        dp[:, t] = emit[:, t] + best_val
        back[:, t] = best_prev
        # a time with no valid scale cannot host the ridge
        dp[~valid[:, t], t] = neg

    # backtrack from the best terminal state
    if not np.isfinite(dp[:, n_hi]).any():
        return scale_index
    j = int(np.argmax(dp[:, n_hi]))
    for t in range(n_hi, n_lo - 1, -1):
        scale_index[t] = j
        j = int(back[j, t])
        if j < 0:
            break
    return scale_index


def _phase_period(big_w, scale_index, dt, p_min, p_max):
    """Instantaneous period from the phase difference along the ridge."""
    n = big_w.shape[1]
    w_lo = 2.0 * np.pi / p_max          # smallest admissible angular freq
    w_hi = np.pi / dt                   # Nyquist
    out: List[Optional[float]] = [None] * n
    for t in range(1, n - 1):
        j = scale_index[t]
        if j < 0:
            continue
        z = big_w[j, t + 1] * np.conj(big_w[j, t - 1])
        w_inst = float(np.angle(z)) / (2.0 * dt)
        if w_inst <= 0.0 or w_inst < w_lo or w_inst > w_hi:
            continue
        out[t] = float(2.0 * np.pi / w_inst)
    return out


def extract_ridges(
    big_w,
    scales,
    valid,
    sigma2: float,
    thresholds95,
    thresholds99,
    *,
    n_ridges: int = 1,
    kappa: float = 1.0,
    dt: float = 1.0,
    omega0: float = 6.0,
) -> List[Dict[str, Any]]:
    """Extract up to n_ridges (<=3) ridges by DP + octave peeling."""
    big_w = np.asarray(big_w, dtype=np.complex128)
    scales = np.asarray(scales, dtype=np.float64)
    valid = np.asarray(valid, dtype=bool).copy()
    thr95 = np.asarray(thresholds95, dtype=np.float64)
    thr99 = np.asarray(thresholds99, dtype=np.float64)
    n_ridges = int(max(1, min(3, n_ridges)))

    log2s = np.log2(scales)
    periods = scale_to_period(scales, omega0)
    p_min, p_max = float(periods[0]), float(periods[-1])
    power = np.abs(big_w) ** 2 / sigma2
    rect = power / scales[:, None]
    with np.errstate(divide="ignore"):
        log_r = np.log(rect)

    available = valid.copy()
    ridges: List[Dict[str, Any]] = []
    for _ in range(n_ridges):
        if not available.any():
            break
        scale_index = _viterbi(log_r, available, log2s, kappa)
        if not (scale_index >= 0).any():
            break
        n = big_w.shape[1]
        per_grid: List[Optional[float]] = [None] * n
        sig95: List[Optional[bool]] = [None] * n
        sig99: List[Optional[bool]] = [None] * n
        n_pts = 0
        n_sig95 = 0
        for t in range(n):
            j = scale_index[t]
            if j < 0:
                continue
            per_grid[t] = float(periods[j])
            s95 = bool(power[j, t] >= thr95[j])
            s99 = bool(power[j, t] >= thr99[j])
            sig95[t] = s95
            sig99[t] = s99
            n_pts += 1
            n_sig95 += int(s95)
        per_phase = _phase_period(big_w, scale_index, dt, p_min, p_max)

        ridges.append({
            "scale_index": [int(j) if j >= 0 else None for j in scale_index],
            "period_grid": per_grid,
            "period_phase": per_phase,
            "sig95": sig95,
            "sig99": sig99,
            "frac_significant95": (n_sig95 / n_pts) if n_pts else None,
            "n_points": n_pts,
        })

        # peel: remove cells within +/-1 octave of this ridge at each time
        for t in range(n):
            j = scale_index[t]
            if j < 0:
                continue
            near = np.abs(log2s - log2s[j]) <= 1.0
            available[near, t] = False

    return ridges
