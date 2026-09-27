"""
estimators.py — Hurst exponent of INCREMENTS from the Morlet CWT, by weighted
least squares on log power against the EXACT expected response.
================================================================================
Input is always a series of increments (log-returns, or first differences of
log-volatility). The only estimation machinery is models.wavelet_transform:
cwt() on the increments, its COI valid_mask (factor 1), unnormalised |W|^2.

Per scale j over the COI-valid cells:
    Pbar_j = mean |W|^2,   n_a(j) = #valid cells,
    nu_j   = 2 sqrt(1 + (n_a / (gamma s_j))^2)          (gamma = 2.32)
Scales used: s_j >= s_min (default: the smallest CWT scale), s_j <= N/8
(global) or W/4 (local), n_a >= 16.

Model: E[Pbar_j] = A E_j(H) + sigma_eps^2 E_j^eps (response.py). With
ln(chi2_nu/nu) having mean c_j = psi(nu_j/2) - ln(nu_j/2) and variance
psi'(nu_j/2), the profile is

    L(H) = min_A sum_j w_j [ln Pbar_j - c_j - ln(A E_j(H) + s2 E_j^eps)]^2
    w_j  = 1 / psi'(nu_j/2),    s2 = sigma_eps^2

noise = "none"        sigma_eps = 0, ln A in closed form;
        "theoretical" sigma_eps given (proxy_noise_sd), ln A by a vectorised
                      Gauss-Newton over the whole H grid (after a coarse scan);
        "free"        sigma_eps on the grid 0, 0.02, ..., 0.6 (sensitivity
                      diagnostic only).

H_hat = argmin on H = 0.01..0.99 with parabolic sub-grid refinement;
SE = sqrt(2 / L''(H_hat)) * sqrt(dj0/dj). The second factor (2.19 at
dj = 1/8) is the CWT scale-redundancy correction: adjacent scales are not
independent, and without it the SE understates the true spread ~2x.
Identifiability (noise modes): False if SE > 0.10 or SNR = sqrt(A)/sigma_eps
< 0.5.

Local estimates: "trailing" (causal) recomputes the package CWT on every
window [t-W+1, t]; "centered" takes one CWT of the whole series and a
Gaussian time kernel (sd W/4) over the valid cells, with the effective cell
count n_eff = (sum K)^2 / sum K^2 in place of n_a.

Diagnostics only (NOT estimators): the simple OLS of log2 Pbar on log2 s,
H = (1 + beta_2)/2 (biased: it ignores the exact response), and the package
local_slope (ln P on log2 s), H = (1 + beta_pkg/ln 2)/2.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

import numpy as np
from scipy.special import digamma, polygamma

from models.wavelet_transform.coi import valid_mask
from models.wavelet_transform.cwt import cwt
from models.wavelet_transform.morlet import DELTA_J0, GAMMA
from models.wavelet_transform.observables import local_slope

from .response import H_GRID, H_STEP, response_tables

NOISE_NONE = "none"
NOISE_THEORETICAL = "theoretical"
NOISE_FREE = "free"
NOISE_MODES = (NOISE_NONE, NOISE_THEORETICAL, NOISE_FREE)
MODE_TRAILING = "trailing"
MODE_CENTERED = "centered"

DEFAULT_DJ = 0.125
DEFAULT_WINDOW = 126
MIN_CELLS = 16
MIN_SCALES = 8
GLOBAL_SMAX_FRAC = 1.0 / 8.0
LOCAL_SMAX_FRAC = 1.0 / 4.0
SE_MAX = 0.10
SNR_MIN = 0.5
FREE_SIGMA_GRID = np.round(np.arange(31) * 0.02, 2)

_U_SCAN = np.arange(-16.0, 1.0001, 1.0)    # coarse ln A scan (A0 e^off)
_NEWTON_ITERS = 60
_U_TOL = 1e-9
_ROW_CHUNK = 128


def se_redundancy(dj: float = DEFAULT_DJ) -> float:
    """sqrt(dj0/dj): CWT scale-redundancy factor applied to the SE."""
    return float(np.sqrt(DELTA_J0 / dj))


def _log_chi2_moments(nu):
    """(c, w): mean and inverse variance of ln(chi2_nu / nu)."""
    half = 0.5 * np.asarray(nu, dtype=np.float64)
    return digamma(half) - np.log(half), 1.0 / polygamma(1, half)


# -- profile over the H grid ------------------------------------------------
def _noisy_ln_a(z, w, e_fgn, b, ln_a0):
    """argmin_u sum_j w (z - ln(e^u E_j(H) + b_j))^2 for every (row, H).

    Coarse scan of u around the noise-free ln A0 (which bounds it from
    above), then safeguarded Newton (exact Hessian, Gauss-Newton when it is
    not positive, step halving until the objective does not increase) on
    the still-active (row, H) cells only. u >= ln A0 - 16 (A ~ 0).
    """
    n_r, n_h = ln_a0.shape
    zk = np.repeat(z, n_h, axis=0)                  # cell k = row * n_h + h
    wk = np.repeat(w, n_h, axis=0)
    ek = np.tile(e_fgn, (n_r, 1))

    def q_of(u, idx):
        m = np.log(np.exp(u)[:, None] * ek[idx] + b)
        return np.sum(wk[idx] * (zk[idx] - m) ** 2, axis=1)

    every = np.arange(n_r * n_h)
    u0 = ln_a0.ravel()
    u_lo = u0 + _U_SCAN[0]
    u, q = u_lo.copy(), q_of(u_lo, every)
    for off in _U_SCAN[1:]:
        q_try = q_of(u0 + off, every)
        better = q_try < q
        u = np.where(better, u0 + off, u)
        q = np.where(better, q_try, q)

    active = every
    for _ in range(_NEWTON_ITERS):
        if active.size == 0:
            break
        a_e = np.exp(u[active])[:, None] * ek[active]
        tot = a_e + b
        f = a_e / tot
        r = zk[active] - np.log(tot)
        wa = wk[active]
        grad = -2.0 * np.sum(wa * f * r, axis=1)
        hess = 2.0 * np.sum(wa * (f * f - r * f * (1.0 - f)), axis=1)
        gn = 2.0 * np.sum(wa * f * f, axis=1) + 1e-300
        step = np.clip(-grad / np.where(hess > 0, hess, gn), -2.0, 2.0)
        taken = np.zeros(active.size)
        pend = np.arange(active.size)
        for _half in range(30):
            k = active[pend]
            u_try = np.maximum(u[k] + step[pend], u_lo[k])
            q_try = q_of(u_try, k)
            ok = q_try <= q[k]
            taken[pend[ok]] = u_try[ok] - u[k[ok]]
            u[k[ok]] = u_try[ok]
            q[k[ok]] = q_try[ok]
            pend = pend[~ok]
            if pend.size == 0:
                break
            step[pend] *= 0.5
        active = active[np.abs(taken) > _U_TOL]
    return q.reshape(n_r, n_h), u.reshape(n_r, n_h)


def _profile_rows(z, w, e_fgn, b):
    """L (R, H) and ln A (R, H) for rows z, w (R, J); b = sigma_eps^2 E^eps.

    Entries with w == 0 are ignored. b is None for noise-free fits (ln A in
    closed form); otherwise see _noisy_ln_a.
    """
    log_e = np.log(e_fgn)
    sw = w.sum(axis=1)[:, None]
    ln_a0 = ((w * z).sum(axis=1)[:, None] - w @ log_e.T) / sw
    if b is None:
        resid = z[:, None, :] - log_e[None, :, :] - ln_a0[:, :, None]
        return np.sum(w[:, None, :] * resid ** 2, axis=2), ln_a0
    return _noisy_ln_a(z, w, e_fgn, b, ln_a0)


def _profile(z, w, e_fgn, b):
    """_profile_rows in row chunks (bounded memory)."""
    out_l, out_u = [], []
    for i0 in range(0, z.shape[0], _ROW_CHUNK):
        sl = slice(i0, i0 + _ROW_CHUNK)
        lp, up = _profile_rows(z[sl], w[sl], e_fgn, b)
        out_l.append(lp)
        out_u.append(up)
    return np.vstack(out_l), np.vstack(out_u)


def _estimate_from_profile(prof, ln_a, redundancy: float) -> Dict[str, Any]:
    """Argmin + parabolic refinement of each profile row; SE from curvature.

    At a grid boundary H_hat stays on the boundary node, the curvature is
    taken from the nearest interior triple and at_boundary is set.
    """
    rows = np.arange(prof.shape[0])
    n_h = prof.shape[1]
    i = np.argmin(prof, axis=1)
    ic = np.clip(i, 1, n_h - 2)
    l_m, l_0, l_p = prof[rows, ic - 1], prof[rows, ic], prof[rows, ic + 1]
    denom = l_m - 2.0 * l_0 + l_p
    interior = i == ic
    with np.errstate(divide="ignore", invalid="ignore"):
        off = np.where(interior & (denom > 0), 0.5 * (l_m - l_p) / denom, 0.0)
        curv = denom / H_STEP ** 2
        se = np.where(curv > 0, np.sqrt(2.0 / curv) * redundancy, np.inf)
    h_hat = H_GRID[i] + off * H_STEP
    nb = np.clip(i + np.sign(off).astype(int), 0, n_h - 1)
    ln_a = ln_a[rows, i] + np.abs(off) * (ln_a[rows, nb] - ln_a[rows, i])
    return {"H": h_hat, "se": se, "lnA": ln_a, "at_boundary": ~interior,
            "index": i}


def _identifiable(se, a_hat, sigma_eps):
    """(snr, identifiable): SE <= 0.10 and, with noise, sqrt(A)/sig >= 0.5."""
    se = np.asarray(se, dtype=np.float64)
    if sigma_eps > 0:
        snr = np.sqrt(a_hat) / sigma_eps
        ok = (se <= SE_MAX) & (snr >= SNR_MIN)
    else:
        snr = np.full(se.shape, np.inf)
        ok = se <= SE_MAX
    return snr, ok & np.isfinite(se)


def _check_noise(noise: str, sigma_eps: Optional[float], allow_free: bool):
    if noise not in NOISE_MODES or (noise == NOISE_FREE and not allow_free):
        raise ValueError(f"unsupported noise mode {noise!r}")
    if noise == NOISE_THEORETICAL:
        if sigma_eps is None or not sigma_eps > 0:
            raise ValueError("noise='theoretical' needs sigma_eps > 0")
        return float(sigma_eps)
    return 0.0


# -- per-scale statistics -----------------------------------------------------
def scale_statistics(x, s_max: float, dj: float = DEFAULT_DJ,
                     s_min: Optional[float] = None) -> Dict[str, Any]:
    """Package CWT of x; Pbar_j, n_a(j), nu_j and the used-scale mask."""
    x = np.asarray(x, dtype=np.float64).ravel()
    n = x.size
    big_w, scales, _periods, _meta = cwt(x, dt=1.0, dj=dj)
    vm = valid_mask(scales, n)
    n_a = vm.sum(axis=1)
    power = np.abs(big_w) ** 2
    with np.errstate(invalid="ignore", divide="ignore"):
        pbar = np.where(n_a > 0, (power * vm).sum(axis=1) / n_a, np.nan)
    lo = scales[0] if s_min is None else float(s_min)
    use = (scales >= lo) & (scales <= s_max) & (n_a >= MIN_CELLS)
    nu = 2.0 * np.sqrt(1.0 + (n_a / (GAMMA * scales)) ** 2)
    return {"scales": scales, "pbar": pbar, "n_a": n_a, "nu": nu,
            "use": use, "power": power, "valid": vm}


def hurst_from_log2_regression(pbar, scales) -> float:
    """Diagnostic: OLS of log2 Pbar on log2 s -> H = (1 + beta_2)/2."""
    beta = np.polyfit(np.log2(scales), np.log2(pbar), 1)[0]
    return float(0.5 * (1.0 + beta))


def hurst_from_package_slope(beta_pkg):
    """Diagnostic: package local_slope (ln P on log2 s) -> H."""
    return 0.5 * (1.0 + np.asarray(beta_pkg, dtype=np.float64) / np.log(2.0))


def _nan_result(noise: str, sigma_eps: float, reason: str) -> Dict[str, Any]:
    return {"H": np.nan, "se": np.nan, "A": np.nan, "sigma_eps": sigma_eps,
            "snr": np.nan, "identifiable": False, "at_boundary": False,
            "noise": noise, "n_scales": 0, "status": "degraded",
            "reason": reason}


# -- global estimate ----------------------------------------------------------
def estimate_hurst(x, noise: str = NOISE_NONE,
                   sigma_eps: Optional[float] = None, dj: float = DEFAULT_DJ,
                   s_min: Optional[float] = None,
                   diagnostics: bool = True) -> Dict[str, Any]:
    """Global Hurst exponent of the increments x (scales s_j <= N/8).

    diagnostics=False skips the package local_slope diagnostic (one OLS
    per time point) — for Monte Carlo loops.
    """
    sig = _check_noise(noise, sigma_eps, allow_free=True)
    x = np.asarray(x, dtype=np.float64).ravel()
    n = x.size
    st = scale_statistics(x, GLOBAL_SMAX_FRAC * n, dj, s_min)
    use = st["use"] & (st["pbar"] > 0)
    if int(use.sum()) < MIN_SCALES:
        return _nan_result(noise, sig, f"only {int(use.sum())} usable scales")
    scales = st["scales"][use]
    c, w = _log_chi2_moments(st["nu"][use])
    z = (np.log(st["pbar"][use]) - c)[None, :]
    w = w[None, :]
    tab = response_tables(n, st["scales"], dj)
    e_fgn = tab["E_fgn"][:, use]
    e_eps = tab["E_eps"][use]

    if noise == NOISE_FREE:
        profs, lnas = [], []
        for s_e in FREE_SIGMA_GRID:
            b = None if s_e == 0 else s_e ** 2 * e_eps
            lp, la = _profile(z, w, e_fgn, b)
            profs.append(lp[0])
            lnas.append(la[0])
        profs = np.array(profs)
        k_best = np.argmin(profs, axis=0)
        prof = profs[k_best, np.arange(H_GRID.size)][None, :]
        ln_a = np.array(lnas)[k_best, np.arange(H_GRID.size)][None, :]
    else:
        b = None if sig == 0 else sig ** 2 * e_eps
        prof, ln_a = _profile(z, w, e_fgn, b)

    est = _estimate_from_profile(prof, ln_a, se_redundancy(dj))
    if noise == NOISE_FREE:
        sig = float(FREE_SIGMA_GRID[k_best[est["index"][0]]])
    a_hat = np.exp(est["lnA"])
    snr, ident = _identifiable(est["se"], a_hat, sig)

    h_pkg = np.nan
    if diagnostics:
        beta_pkg = [v for v in local_slope(st["power"][use],
                                           st["valid"][use], scales)
                    if v is not None]
        if beta_pkg:
            h_pkg = float(np.median(hurst_from_package_slope(beta_pkg)))
    return {
        "H": float(est["H"][0]), "se": float(est["se"][0]),
        "A": float(a_hat[0]),
        "sigma_eps": sig, "snr": float(snr[0]),
        "identifiable": bool(ident[0]),
        "at_boundary": bool(est["at_boundary"][0]), "noise": noise,
        "n_scales": int(use.sum()),
        "scale_range": [float(scales[0]), float(scales[-1])],
        "n_cells": int(st["n_a"][use].sum()),
        "profile_min": float(prof[0].min()),
        "status": "ok",
        "diagnostics": {
            "H_simple_log2_regression": hurst_from_log2_regression(
                st["pbar"][use], scales),
            "H_package_local_slope_median": h_pkg,
        },
    }


# -- local estimates ----------------------------------------------------------
def _fit_rows(z, w, e_fgn, e_eps, sig, dj):
    """Vectorised fit of many rows; rows with too few scales -> NaN."""
    ok_rows = (np.sum(w > 0, axis=1) >= MIN_SCALES) & np.all(
        np.isfinite(z) | (w == 0), axis=1)
    r = z.shape[0]
    out = {k: np.full(r, np.nan) for k in ("H", "se", "A", "snr")}
    out["identifiable"] = np.zeros(r, dtype=bool)
    out["at_boundary"] = np.zeros(r, dtype=bool)
    if not ok_rows.any():
        return out
    zz = np.where(w > 0, z, 0.0)[ok_rows]
    b = None if sig == 0 else sig ** 2 * e_eps
    prof, ln_a = _profile(zz, w[ok_rows], e_fgn, b)
    est = _estimate_from_profile(prof, ln_a, se_redundancy(dj))
    a_hat = np.exp(est["lnA"])
    snr, ident = _identifiable(est["se"], a_hat, sig)
    out["H"][ok_rows] = est["H"]
    out["se"][ok_rows] = est["se"]
    out["A"][ok_rows] = a_hat
    out["snr"][ok_rows] = snr
    out["identifiable"][ok_rows] = ident
    out["at_boundary"][ok_rows] = est["at_boundary"]
    return out


def _trailing_inputs(x, window, dj, s_min):
    n = x.size
    first = scale_statistics(x[:window], LOCAL_SMAX_FRAC * window, dj, s_min)
    use = first["use"]
    vm = first["valid"][use]
    n_a = first["n_a"][use]
    rows = []
    for t in range(window - 1, n):
        big_w, _s, _p, _m = cwt(x[t - window + 1:t + 1], dt=1.0, dj=dj)
        power = np.abs(big_w[use]) ** 2
        rows.append((power * vm).sum(axis=1) / n_a)
    pbar = np.array(rows)
    c, w = _log_chi2_moments(first["nu"][use])
    with np.errstate(divide="ignore"):
        z = np.log(pbar) - c
    w = np.broadcast_to(w, z.shape).copy()
    w[~np.isfinite(z)] = 0.0
    tab = response_tables(window, first["scales"], dj)
    return z, w, tab["E_fgn"][:, use], tab["E_eps"][use], first["scales"][use]


def _centered_inputs(x, window, dj, s_min):
    n = x.size
    st = scale_statistics(x, LOCAL_SMAX_FRAC * window, dj, s_min)
    lo = st["scales"][0] if s_min is None else float(s_min)
    cand = (st["scales"] >= lo) & (st["scales"] <= LOCAL_SMAX_FRAC * window)
    sd = window / 4.0
    half = int(np.ceil(4.0 * sd))
    lag = np.arange(-half, half + 1)
    ker = np.exp(-0.5 * (lag / sd) ** 2)
    idx = np.flatnonzero(cand)
    num = np.empty((n, idx.size))
    den = np.empty((n, idx.size))
    den2 = np.empty((n, idx.size))
    for k, j in enumerate(idx):
        v = st["valid"][j].astype(np.float64)
        num[:, k] = np.convolve(st["power"][j] * v, ker, mode="same")
        den[:, k] = np.convolve(v, ker, mode="same")
        den2[:, k] = np.convolve(v, ker ** 2, mode="same")
    with np.errstate(divide="ignore", invalid="ignore"):
        pbar = num / den
        n_eff = den ** 2 / den2
    scales = st["scales"][idx]
    good = (den > 0) & (n_eff >= MIN_CELLS) & (pbar > 0)
    nu = 2.0 * np.sqrt(1.0 + (np.where(good, n_eff, 1.0)
                              / (GAMMA * scales[None, :])) ** 2)
    c, w = _log_chi2_moments(nu)
    with np.errstate(divide="ignore", invalid="ignore"):
        z = np.where(good, np.log(np.where(good, pbar, 1.0)) - c, 0.0)
    w = np.where(good, w, 0.0)
    tab = response_tables(n, st["scales"], dj)
    return z, w, tab["E_fgn"][:, idx], tab["E_eps"][idx], scales


def estimate_hurst_local(x, window: int = DEFAULT_WINDOW,
                         mode: str = MODE_TRAILING, noise: str = NOISE_NONE,
                         sigma_eps: Optional[float] = None,
                         dj: float = DEFAULT_DJ,
                         s_min: Optional[float] = None) -> Dict[str, Any]:
    """Local Hurst exponents aligned with x (NaN where unavailable).

    trailing: estimate at t uses x[t-W+1..t] only (causal); t < W-1 -> NaN.
    centered: Gaussian-kernel (sd W/4) average of one whole-series CWT.
    Returns arrays H, se, A, snr, identifiable, at_boundary (length N) and
    the scale grid used.
    """
    sig = _check_noise(noise, sigma_eps, allow_free=False)
    x = np.asarray(x, dtype=np.float64).ravel()
    n = x.size
    window = int(window)
    if mode not in (MODE_TRAILING, MODE_CENTERED):
        raise ValueError(f"unknown mode {mode!r}")
    out = {k: np.full(n, np.nan) for k in ("H", "se", "A", "snr")}
    out["identifiable"] = np.zeros(n, dtype=bool)
    out["at_boundary"] = np.zeros(n, dtype=bool)
    out.update({"mode": mode, "noise": noise, "window": window,
                "sigma_eps": sig, "scales": []})
    if n < window:
        return out
    if mode == MODE_TRAILING:
        z, w, e_fgn, e_eps, scales = _trailing_inputs(x, window, dj, s_min)
        rows = slice(window - 1, n)
    else:
        z, w, e_fgn, e_eps, scales = _centered_inputs(x, window, dj, s_min)
        rows = slice(0, n)
    fit = _fit_rows(z, w, e_fgn, e_eps, sig, dj)
    for k in ("H", "se", "A", "snr", "identifiable", "at_boundary"):
        out[k][rows] = fit[k]
    out["scales"] = scales.tolist()
    return out
