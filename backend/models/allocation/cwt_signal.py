"""
cwt_signal.py — CWT cycle signal S_C with a Monte-Carlo-calibrated gate and
the high-frequency energy z-score on |r| (blueprint §2.3). Pure.
================================================================================
Series: daily log-returns of the last N sessions, transformed with the
package CWT (models.wavelet_transform.cwt, Morlet omega0 = 6, dj = 1/8).

Candidate scales: lambda_j = 1.033 s_j >= 4 and L_j + M_j + 1 <= N, with
L_j = ceil(sqrt2 s_j) (COI half-width) and M_j = ceil(2 lambda_j). On the
segment [N - L_j - M_j, N - L_j):
    Pbar_j = mean |W(s_j, t)|^2 / sigma^2
    P_k    = (1 - a^2) / (1 + a^2 - 2 a cos(2 pi / lambda_j))   (AR(1) a_hat)
    nu_j   = 2 sqrt(1 + (M_j / (2.32 s_j))^2)
    p_j    = P(chi2_nu >= nu_j Pbar_j / P_k)
The statistic p_min = min_j p_j is NOT compared with 0.05 (on white noise
that gives ~60% false positives): the threshold p*(N) is the 5% quantile of
p_min under white noise, tabulated in cwt_gate_table.json (calibrated by
agent/diagnostics/calibrate_cwt_gate.py) and interpolated in log N.

If p_min <= p*(N), at j* = argmin p_j (ranked on log p, no underflow ties):
    z(t)   = (dj / (C_delta psi0(0))) sum_{|j - j*| <= 8} W(s_j, t) / sqrt(s_j)
    t*     = N - 1 - L_{j*};  phi = arg z(t*);  A = RMS |z| on the segment
    omega  = mean phase increment arg(z(t+1) conj z(t)) on the segment
    s_omega = sd(increments) / sqrt(n_eff),  n_eff = max(1, M / (2.32 s_j*))
    S_C    = (A / sigma_h) sum_{k=1..h} cos(phi + omega (L + k))
                              * exp(-s_omega^2 (L + k)^2 / 2)
otherwise S_C = None (not significant).

HF energy on |r|: band variance (dj/C_energy) sum_{2 <= P_j <= 8} |W|^2/s_j
over the variance of |r| (the share of the total variance in the 2-8 session
band), at the last time where every band scale is outside the COI, z-scored
against its previous 252 values.
"""

from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np
from scipy.stats import chi2

from models.wavelet_transform.coi import valid_mask
from models.wavelet_transform.cwt import cwt
from models.wavelet_transform.morlet import (
    GAMMA, PSI0_ZERO, c_delta, c_energy, fourier_factor,
)
from models.wavelet_transform.significance import (
    background_classic, estimate_ar1,
)

from .features import NOT_SIGNIFICANT, UNAVAILABLE

TABLE_PATH = Path(__file__).with_name("cwt_gate_table.json")
DJ = 0.125
LAMBDA_MIN = 4.0
BAND_VOICES = 8
HF_BAND = (2.0, 8.0)


def candidate_scales(scales, n: int) -> Dict[str, np.ndarray]:
    scales = np.asarray(scales, dtype=float)
    lam = fourier_factor() * scales
    big_l = np.ceil(np.sqrt(2.0) * scales).astype(int)
    big_m = np.ceil(2.0 * lam).astype(int)
    ok = (lam >= LAMBDA_MIN) & (big_l + big_m + 1 <= n)
    return {"index": np.flatnonzero(ok), "lam": lam, "L": big_l,
            "M": big_m}


def scale_tests(x, dj: float = DJ) -> Dict[str, Any]:
    """CWT of x and the per-scale chi-square tests on the end segments."""
    x = np.asarray(x, dtype=float).ravel()
    n = x.size
    big_w, scales, _periods, meta = cwt(x, dt=1.0, dj=dj)
    sigma2 = float(meta["sigma2"])
    alpha = estimate_ar1(x)
    cand = candidate_scales(scales, n)
    rows = []
    for j in cand["index"]:
        lo = n - cand["L"][j] - cand["M"][j]
        hi = n - cand["L"][j]
        pbar = float(np.mean(np.abs(big_w[j, lo:hi]) ** 2)) / sigma2
        pk = float(background_classic([scales[j]], alpha,
                                      [cand["lam"][j]])[0])
        nu = 2.0 * math.sqrt(1.0 + (cand["M"][j]
                                    / (GAMMA * scales[j])) ** 2)
        logp = float(chi2.logsf(nu * pbar / pk, nu))
        rows.append((int(j), pbar, pk, nu, logp))
    return {"W": big_w, "scales": scales, "sigma2": sigma2, "alpha": alpha,
            "cand": cand, "rows": rows, "n": n}


@lru_cache(maxsize=1)
def gate_table() -> Dict[str, Any]:
    return json.loads(TABLE_PATH.read_text())


def p_star(n: int, table: Optional[Dict[str, Any]] = None) -> float:
    """5% white-noise quantile of p_min, interpolated in log N."""
    tab = table or gate_table()
    ns = np.log(np.asarray(tab["N"], dtype=float))
    ps = np.asarray(tab["p_star"], dtype=float)
    return float(np.interp(math.log(n), ns, ps))


def p_min(tests: Dict[str, Any]) -> Optional[float]:
    if not tests["rows"]:
        return None
    return float(math.exp(min(r[4] for r in tests["rows"])))


def band_z(big_w, scales, j_star: int, dj: float = DJ,
           voices: int = BAND_VOICES) -> np.ndarray:
    """Complex band reconstruction over |j - j*| <= voices."""
    lo = max(0, j_star - voices)
    hi = min(len(scales), j_star + voices + 1)
    s = np.asarray(scales, dtype=float)[lo:hi]
    pref = dj / (c_delta() * PSI0_ZERO)
    return pref * np.sum(np.asarray(big_w)[lo:hi] / np.sqrt(s)[:, None],
                         axis=0)


def damped_cos(phi, sigma):
    """E[cos(phi + eps)], eps ~ N(0, sigma^2) = cos(phi) exp(-sigma^2/2)."""
    return np.cos(phi) * np.exp(-0.5 * np.asarray(sigma, dtype=float) ** 2)


def ridge_estimates(z: np.ndarray, t_star: int, m: int,
                    s_star: float) -> Dict[str, float]:
    """phi, A, omega and sigma_omega on the segment ending at t_star."""
    seg = z[t_star - m + 1:t_star + 1]
    inc = np.angle(seg[1:] * np.conj(seg[:-1]))
    n_eff = max(1.0, m / (GAMMA * s_star))
    sd = float(np.std(inc, ddof=1)) if inc.size > 1 else 0.0
    return {"phi": float(np.angle(z[t_star])),
            "A": float(np.sqrt(np.mean(np.abs(seg) ** 2))),
            "omega": float(np.mean(inc)) if inc.size else 0.0,
            "sigma_omega": sd / math.sqrt(n_eff)}


def extrapolated_sum(phi: float, omega: float, sigma_omega: float,
                     lead: int, horizon: int) -> float:
    """sum_{k=1..h} cos(phi + omega (L + k)) exp(-s^2 (L + k)^2 / 2)."""
    steps = lead + np.arange(1, horizon + 1, dtype=float)
    return float(np.sum(damped_cos(phi + omega * steps,
                                   sigma_omega * steps)))


def cycle_signal(x, sigma_h: Optional[float], horizon: int = 21,
                 dj: float = DJ, threshold: Optional[float] = None
                 ) -> Dict[str, Any]:
    """S_C (None if not significant) with its diagnostics."""
    tests = scale_tests(x, dj)
    pm = p_min(tests)
    thr = p_star(tests["n"]) if threshold is None else float(threshold)
    base = {"p_min": pm, "p_star": thr, "alpha": tests["alpha"],
            "n_candidates": len(tests["rows"])}
    if pm is None:
        return {**base, "value": None, "status": UNAVAILABLE}
    if pm > thr:
        return {**base, "value": None, "status": NOT_SIGNIFICANT}
    j_star = min(tests["rows"], key=lambda r: (r[4], r[0]))[0]
    cand = tests["cand"]
    big_l, m = int(cand["L"][j_star]), int(cand["M"][j_star])
    t_star = tests["n"] - 1 - big_l
    z = band_z(tests["W"], tests["scales"], j_star, dj)
    rid = ridge_estimates(z, t_star, m, float(tests["scales"][j_star]))
    out = {**base, **rid, "j_star": j_star, "L": big_l, "M": m,
           "period": float(cand["lam"][j_star]), "t_star": t_star}
    if sigma_h is None or not sigma_h > 0:
        return {**out, "value": None, "status": UNAVAILABLE}
    total = extrapolated_sum(rid["phi"], rid["omega"], rid["sigma_omega"],
                             big_l, horizon)
    return {**out, "value": rid["A"] / float(sigma_h) * total,
            "status": "ok"}


def hf_energy_z(abs_r, band=HF_BAND, window: int = 252, dj: float = DJ,
                min_history: int = 63) -> Dict[str, Any]:
    """z-score of the 2-8 session variance share of |r| (current vs past)."""
    x = np.asarray(abs_r, dtype=float).ravel()
    n = x.size
    big_w, scales, periods, meta = cwt(x, dt=1.0, dj=dj)
    sigma2 = float(meta["sigma2"])
    idx = np.flatnonzero((periods >= band[0]) & (periods <= band[1]))
    if idx.size == 0 or not sigma2 > 0:
        return {"value": None, "status": UNAVAILABLE}
    vm = valid_mask(scales, n)
    ok_t = np.all(vm[idx], axis=0)
    share = (dj / c_energy()) * np.sum(
        np.abs(big_w[idx]) ** 2 / scales[idx][:, None], axis=0) / sigma2
    times = np.flatnonzero(ok_t)
    if times.size < min_history + 1:
        return {"value": None, "status": UNAVAILABLE}
    now = int(times[-1])
    hist = share[times[:-1]][-window:]
    sd = float(np.std(hist, ddof=1))
    if not sd > 0:
        return {"value": None, "status": UNAVAILABLE}
    return {"value": float((share[now] - np.mean(hist)) / sd),
            "share_now": float(share[now]), "t_now": now,
            "n_history": int(hist.size), "status": "ok"}
