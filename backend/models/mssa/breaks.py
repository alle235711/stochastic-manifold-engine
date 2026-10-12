"""
breaks.py — causal structural-break statistics on the M-SSA subspace.
================================================================================
At an evaluation instant t (index of the last closed bar of y, the
transformed series):

    test window  [t - N_T + 1, t]                          (N_T bars)
    base window  N_B bars ending at t - N_T - g (gap g >= 0), disjoint
    constraints  N_T >= L, N_B >= 2L

Both windows are standardized with mu, s of the BASE window only (no
look-ahead; re-standardizing the test window would erase level shifts).
U_r(t) are the leading r = break_rank ST-EOFs of T_B(t) (r fixed over the
whole series so the statistic is comparable in time).

    E_in   = sum_{k<=r} sigma_k^2 / sum_k sigma_k^2          (base, in-sample)
    E_out  = ||U_r^T T_T||_F^2 / ||T_T||_F^2                 (test)
    S_t    = (1 - E_out) / (1 - E_in)                         primary statistic
             (Moskvina & Zhigljavsky 2003 normalisation, scale-invariant
             version; None / not identifiable if 1 - E_in < 1e-12)
    Delta_t     = E_in - E_out in [-1, 1]
    Delta_eta_t = E_in(t) - E_in(t - h),  h = break_stride (NaN if t - h
                  was not evaluated)
    d_t    = sqrt(r - ||U_r(t-h)^T U_r(t)||_F^2) / sqrt(r) in [0, 1]
             (projection distance, principal angles)
    rho_t  = (||T_T||^2 / K_T) / (||T_B||^2 / K_B)          scale ratio
    c_m(t) = ||[(I - U_r U_r^T) T_T]^(m)||^2 / ||(I - U_r U_r^T) T_T||^2,
             sum_m c_m = 1                                  channel blame

||(I - P) T_T||^2 is computed as ||T_T||^2 - ||U_r^T T_T||^2 clipped to
[0, ||T_T||^2]; the channel shares use the explicit residual blocks.

Causal robust z: z_t = (S_t - med_W) / (1.4826 MAD_W) over the last W
values STRICTLY before t (NaN with fewer than z_min_obs valid values or
MAD = 0). One-sided alarm: models.rough_volatility.regimes.detect_regimes
on z+ = max(z, 0) (NaN kept); alarm state = +1. Default thresholds are
uncalibrated; calibrate_break_alarm estimates their ARL0 under the null
without changing any configuration.

Rolling computation: the small-side Gram (T_B^T T_B if K_B <= ML, else
T_B T_B^T) is built in batch with np.matmul over stacks (n_t, ., .) and
solved with batched np.linalg.eigh; U_r = T_B V_r Sigma_r^{-1} on the K x K
side. Conditioning guard: lambda_r / lambda_1 < 1e-8 -> scipy SVD for that
t (recorded). Chunks over t are sized by max_bytes. Cost per instant
O(ML K_B min(ML, K_B)).
"""

from __future__ import annotations

import dataclasses
from typing import Any, Dict, Optional, Sequence, Tuple

import numpy as np
import scipy.linalg as sla
from numpy.lib.stride_tricks import sliding_window_view

from models.rough_volatility.regimes import arl0_estimate, detect_regimes

from .embedding import check_budget, trajectory_stack
from .preprocessing import standard_stats, zero_variance_channels
from .spectrum import fit_null, simulate_null
from .types import (BreakSeries, FloatArray, IntArray, MSSABreakParams,
                    MSSABreakReference, MSSAInputError, MSSAParams)

MAD_SCALE = 1.4826
COND_MIN = 1e-8
IDENT_MIN = 1e-12


def first_evaluable(bp: MSSABreakParams) -> int:
    return bp.base_length + bp.gap + bp.test_length - 1


def default_eval_idx(N: int, bp: MSSABreakParams) -> IntArray:
    """Instants ending at the last bar, spaced by break_stride."""
    t0 = first_evaluable(bp)
    if N - 1 < t0:
        return np.zeros(0, dtype=np.int64)
    return np.arange(N - 1, t0 - 1, -bp.break_stride,
                     dtype=np.int64)[::-1].copy()


def _chunk_bytes(M: int, L: int, bp: MSSABreakParams) -> int:
    KB = bp.base_length - L + 1
    KT = bp.test_length - L + 1
    ML = M * L
    g = min(ML, KB)
    return 8 * (ML * KB + 3 * ML * KT + 3 * g * g + ML * bp.break_rank
                + 4 * M * (bp.base_length + bp.test_length))


def _stats_chunk(y: np.ndarray, ts: np.ndarray, L: int,
                 bp: MSSABreakParams, params: MSSAParams
                 ) -> Dict[str, Any]:
    NB, NT, g, r = bp.base_length, bp.test_length, bp.gap, bp.break_rank
    base_start = ts - NT - g - NB + 1
    test_start = ts - NT + 1
    yb = sliding_window_view(y, NB, axis=0)[base_start].transpose(0, 2, 1)
    yt = sliding_window_view(y, NT, axis=0)[test_start].transpose(0, 2, 1)
    mu, s = standard_stats(yb, params.standardize)          # (n, M)
    zero = zero_variance_channels(yb, s, params.standardize)
    base_ok = ~np.any(zero, axis=1)
    s = np.where(zero, 1.0, s)
    xb = (yb - mu[:, None, :]) / s[:, None, :]
    xt = (yt - mu[:, None, :]) / s[:, None, :]
    TB = trajectory_stack(xb, L)                            # (n, ML, KB)
    TT = trajectory_stack(xt, L, min_K=1)                   # (n, ML, KT)
    n, ML, KB = TB.shape
    KT = TT.shape[2]
    eB = np.einsum("nij,nij->n", TB, TB)
    eT = np.einsum("nij,nij->n", TT, TT)
    if KB <= ML:
        w, Q = np.linalg.eigh(np.matmul(TB.transpose(0, 2, 1), TB))
        lam = w[:, ::-1][:, :r]
        Vr = Q[:, :, ::-1][:, :, :r]
        sig = np.sqrt(np.clip(lam, 0.0, None))
        with np.errstate(divide="ignore", invalid="ignore"):
            Ur = np.matmul(TB, Vr) / np.where(sig > 0, sig, 1.0)[:, None, :]
    else:
        w, Q = np.linalg.eigh(np.matmul(TB, TB.transpose(0, 2, 1)))
        lam = w[:, ::-1][:, :r]
        Ur = Q[:, :, ::-1][:, :, :r]
    with np.errstate(divide="ignore", invalid="ignore"):
        cond = np.where(lam[:, 0] > 0, lam[:, -1] / lam[:, 0], 0.0)
    fallback = np.flatnonzero(cond < COND_MIN)
    for i in fallback:
        U, sv, _ = sla.svd(TB[i], full_matrices=False, check_finite=False)
        k = min(r, sv.size)
        Ur[i] = 0.0
        Ur[i, :, :k] = U[:, :k]
        lam[i] = 0.0
        lam[i, :k] = sv[:k] ** 2
    tail = np.clip(eB - lam.sum(axis=1), 0.0, None)
    with np.errstate(divide="ignore", invalid="ignore"):
        one_m_ein = np.where(eB > 0, tail / eB, np.nan)
        e_in = 1.0 - one_m_ein
        A = np.matmul(Ur.transpose(0, 2, 1), TT)            # (n, r, KT)
        eA = np.einsum("nij,nij->n", A, A)
        resid = np.clip(eT - eA, 0.0, eT)
        one_m_eout = np.where(eT > 0, resid / eT, np.nan)
        e_out = 1.0 - one_m_eout
        ident = base_ok & (one_m_ein >= IDENT_MIN) & (eT > 0)
        S = np.where(ident, one_m_eout / np.where(ident, one_m_ein, 1.0),
                     np.nan)
        ratio = np.where(eB > 0, (eT / KT) / (eB / KB), np.nan)
        R = TT - np.matmul(Ur, A)
        res_m = np.einsum("nmlk,nmlk->nm", R.reshape(n, -1, L, KT),
                          R.reshape(n, -1, L, KT))
        tot = res_m.sum(axis=1, keepdims=True)
        contrib = np.where(tot > 0, res_m / tot, np.nan)
    # a zero-variance channel in the base window makes the standardization
    # undefined: every statistic of that instant is not identifiable
    bad = ~base_ok
    e_in[bad], e_out[bad], ratio[bad] = np.nan, np.nan, np.nan
    contrib[bad] = np.nan
    return {"S": S, "e_in": e_in, "e_out": e_out, "ratio": ratio,
            "contrib": contrib, "ident": ident, "Ur": Ur,
            "base_ok": base_ok, "fallback": ts[fallback]}


def projection_distance(Ua: np.ndarray, Ub: np.ndarray) -> float:
    """sqrt(r - ||Ua^T Ub||_F^2) / sqrt(r) for orthonormal (n x r) bases:
    the normalised chordal (projection) distance; sum cos^2 theta_i =
    ||Ua^T Ub||_F^2 over the principal angles theta_i."""
    r = Ua.shape[1]
    ov = Ua.T @ Ub
    return float(np.sqrt(max(r - float(np.sum(ov * ov)), 0.0) / r))


def robust_z(S: np.ndarray, window: int, min_obs: int) -> FloatArray:
    """z_i from the W values strictly before i (median / 1.4826 MAD)."""
    S = np.asarray(S, dtype=np.float64)
    n = S.size
    if n == 0:
        return np.zeros(0)
    pad = np.concatenate([np.full(window, np.nan), S])
    win = sliding_window_view(pad, window)[:n]             # S[i-W:i]
    cnt = np.sum(np.isfinite(win), axis=1)
    z = np.full(n, np.nan)
    ok = cnt >= min_obs
    if not np.any(ok):
        return z
    sub = win[ok]
    med = np.nanmedian(sub, axis=1)
    mad = np.nanmedian(np.abs(sub - med[:, None]), axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        zz = (S[ok] - med) / (MAD_SCALE * mad)
    zz[~(np.isfinite(zz) & (mad > 0))] = np.nan
    z[ok] = zz
    return z


def one_sided_alarm(z: np.ndarray, bp: MSSABreakParams) -> IntArray:
    """detect_regimes on z+ = max(z, 0); alarm state = +1 -> 1 else 0."""
    z = np.asarray(z, dtype=np.float64)
    zp = np.where(np.isfinite(z), np.maximum(z, 0.0), np.nan)
    out = detect_regimes(zp, bp.z_in, bp.m, bp.z_out)
    return (np.asarray(out["state"]) == 1).astype(np.int64)


def break_series(y: np.ndarray, params: MSSAParams, bp: MSSABreakParams,
                 eval_idx: Optional[Sequence[int]] = None) -> BreakSeries:
    """Causal break statistics at eval_idx (default: every break_stride
    bars back from the last one). y is the transformed (unstandardized)
    series (N, M)."""
    y = np.ascontiguousarray(np.asarray(y, dtype=np.float64))
    if y.ndim == 1:
        y = y[:, None]
    N, M = y.shape
    L = params.window_length
    bp.validate_against(L)
    if not np.all(np.isfinite(y)):
        raise MSSAInputError("non-finite value in the break input")
    t0 = first_evaluable(bp)
    idx = (default_eval_idx(N, bp) if eval_idx is None
           else np.asarray(eval_idx, dtype=np.int64))
    if idx.size and (idx.min() < t0 or idx.max() > N - 1):
        raise MSSAInputError(f"eval_idx must lie in [{t0}, {N - 1}]")
    if idx.size > 1 and not np.all(np.diff(idx) > 0):
        raise MSSAInputError("eval_idx must be strictly increasing")
    n = idx.size
    r, h = bp.break_rank, bp.break_stride
    if r > min(M * L, bp.base_length - L + 1):
        raise MSSAInputError("break_rank exceeds the base trajectory rank")
    per = _chunk_bytes(M, L, bp)
    check_budget(per, params.max_bytes, "one break evaluation")
    step = max(1, int(params.max_bytes // per))
    S = np.full(n, np.nan)
    e_in = np.full(n, np.nan)
    e_out = np.full(n, np.nan)
    ratio = np.full(n, np.nan)
    contrib = np.full((n, M), np.nan)
    ident = np.zeros(n, dtype=bool)
    dist = np.full(n, np.nan)
    fallback = []
    keep: Dict[int, np.ndarray] = {}
    for a in range(0, n, step):
        ts = idx[a:a + step]
        st = _stats_chunk(y, ts, L, bp, params)
        sl = slice(a, a + ts.size)
        S[sl], e_in[sl], e_out[sl] = st["S"], st["e_in"], st["e_out"]
        ratio[sl], contrib[sl], ident[sl] = (st["ratio"], st["contrib"],
                                             st["ident"])
        fallback.extend(int(t) for t in st["fallback"])
        for j, t in enumerate(ts):
            if not st["base_ok"][j]:
                continue
            prev = keep.get(int(t) - h)
            if prev is None:
                pos = np.searchsorted(ts, t - h)
                if pos < j and ts[pos] == t - h and st["base_ok"][pos]:
                    prev = st["Ur"][pos]
            if prev is not None:
                dist[a + j] = projection_distance(prev, st["Ur"][j])
        lo = (int(idx[a + step]) if a + step < n else N) - h
        keep.update({int(t): st["Ur"][j].copy() for j, t in enumerate(ts)
                     if st["base_ok"][j]})
        keep = {t: u for t, u in keep.items() if t >= lo}
    pos = np.searchsorted(idx, idx - h)
    has_prev = (pos < n) & (idx[np.minimum(pos, n - 1)] == idx - h)
    delta_eta = np.where(has_prev, e_in - e_in[np.minimum(pos, n - 1)],
                         np.nan)
    z = robust_z(S, bp.z_window, bp.z_min_obs)
    alarm = one_sided_alarm(z, bp)
    return BreakSeries(
        eval_idx=idx, S=S, e_in=e_in, e_out=e_out,
        delta_explained=e_in - e_out, delta_eta=delta_eta,
        subspace_dist=dist, energy_ratio=ratio, z=z, alarm_state=alarm,
        channel_contrib=contrib, identifiable=ident,
        svd_fallback_idx=np.asarray(fallback, dtype=np.int64), rank=r)


def reference_stats(S: np.ndarray, bp: MSSABreakParams
                    ) -> Tuple[float, float, int]:
    """median, MAD and count of the last W finite S values."""
    tail = np.asarray(S, dtype=np.float64)[-bp.z_window:]
    v = tail[np.isfinite(tail)]
    if v.size < bp.z_min_obs:
        return float("nan"), float("nan"), int(v.size)
    med = float(np.median(v))
    mad = float(np.median(np.abs(v - med)))
    if mad <= 0:
        return float("nan"), float("nan"), int(v.size)
    return med, mad, int(v.size)


def break_reference(series: BreakSeries, params: MSSAParams,
                    bp: MSSABreakParams, k_signal: int,
                    pairs: Sequence[Tuple[int, int]]) -> MSSABreakReference:
    """EOD-frozen reference: median / MAD of the last W values of S."""
    med, mad, n_obs = reference_stats(series.S, bp)
    return MSSABreakReference(
        median=med, mad=mad, n_obs=n_obs, k_signal=int(k_signal),
        pairs=tuple((int(a), int(b)) for a, b in pairs),
        params_hash=params.params_hash(), break_params_hash=bp.params_hash())


def z_from_reference(S: np.ndarray, ref: MSSABreakReference) -> FloatArray:
    S = np.asarray(S, dtype=np.float64)
    if not (np.isfinite(ref.median) and np.isfinite(ref.mad)
            and ref.mad > 0):
        return np.full(S.shape, np.nan)
    return (S - ref.median) / (MAD_SCALE * ref.mad)


def calibrate_break_alarm(y: np.ndarray, params: MSSAParams,
                          bp: MSSABreakParams, n_series: int = 20,
                          series_len: Optional[int] = None,
                          seed: int = 20261006) -> Dict[str, Any]:
    """ARL0 of the configured (z_in, m, z_out) under the homogeneous null
    fitted on y (the Monte Carlo null of spectrum.fit_null). Returns
    numbers only; no configuration is modified."""
    y = np.asarray(y, dtype=np.float64)
    if y.ndim == 1:
        y = y[:, None]
    fit = fit_null(y, params.integrated, params.phi_max)
    N = int(series_len or y.shape[0])
    if N - 1 < first_evaluable(bp) + bp.z_min_obs:
        raise MSSAInputError("series_len too short for any z value")
    steps = N - 1 if fit.integrated else N
    fit = dataclasses.replace(fit, N=N, n_steps=steps)
    children = np.random.SeedSequence(seed).spawn(n_series)
    zs = []
    for ch in children:
        ys = simulate_null(fit, [ch])[0]
        z = break_series(ys, params, bp).z
        zs.append(np.where(np.isfinite(z), np.maximum(z, 0.0), np.nan))
    out = arl0_estimate(zs, bp.z_in, bp.m, bp.z_out)
    return {**out, "n_series": int(n_series), "series_len": N,
            "seed": int(seed), "z_in": bp.z_in, "m": bp.m,
            "z_out": bp.z_out, "unit": "evaluations",
            "status": "estimate only; thresholds not changed"}
