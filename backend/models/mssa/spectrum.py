"""
spectrum.py — ST-EOF frequencies, oscillatory pairs, classification and
Monte Carlo SSA.
================================================================================
Dominant frequency of ST-EOF k (cycles per bar, resolution 1/L):

    S_k(f) = sum_m |DFT_{n_pad}(U_k^(m))(f)|^2,
    n_pad  = next_fast_len(max(8L, 256)),
    f_k    = argmax_{f in [0, 1/2]} S_k(f),   P_k = 1/f_k (inf if f_k = 0).

Zero padding refines the grid, not the resolution, which stays 1/L.

Oscillatory pair (k, k+1), greedy from k = 0 without reusing indices, when
all of: (lambda_k - lambda_{k+1}) / lambda_k <= pair_eig_rel_tol,
|f_k - f_{k+1}| <= 1/L, rho_w(k, k+1) >= pair_wcorr_min, 0 < f_k < 1/2.
Trend: an unpaired component with P_k > L (period not resolvable).

Monte Carlo SSA (Allen & Smith 1996; Allen & Robertson 1996):
  null 'ar1' — log_return / level: AR(1) per channel on y; log_price: a
  random walk whose increments are AR(1) per channel (the AR(1) mean is
  the channel drift, so a deterministic linear drift belongs to the null).
  Yule–Walker phi (|phi| <= phi_max), sigma_eps^2 = gamma_0 (1 - phi^2);
  contemporaneous innovation correlation R from the AR residuals, made PSD
  by clipping its eigenvalues at 1e-10 tr(R)/M (then rescaled to unit
  diagonal) and Cholesky-factored. Stationary start: the first innovation
  is divided by sqrt(1 - phi^2) (marginally exact). lfilter along time,
  vectorised over surrogates (the loop runs over channels only). Every
  surrogate goes through the SAME pipeline (transform space, its own
  standardization, same L). One SeedSequence child per surrogate, so the
  result does not depend on the batch size.

  Decision (mc_basis = 'own'): ordered eigenvalues of each surrogate's own
  decomposition (eigvalsh of the small-side Gram), p_k = (1 + #{lambda_k^(s)
  >= lambda_k}) / (1 + n_s); fixed-sequence procedure k = 1, 2, ... at level
  alpha, stopping at the first non-significant k: FWER <= alpha under the
  global null without Bonferroni.

  Diagnostic (never used for the decision): projection of the surrogates on
  the DATA ST-EOFs through the FFT filter bank, lambda_k^(s) =
  ||U_k^T T^(s)||^2 / K, with per-component p-values. It is liberal on the
  leading components because the data EOFs maximise the data variance.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

import numpy as np
import scipy.fft as sfft
import scipy.linalg as sla
from scipy.signal import lfilter

from .embedding import check_budget, trajectory_stack
from .filterbank import FilterBank
from .preprocessing import preprocess_transformed
from .types import (ComponentKind, FloatArray, MonteCarloTest,
                    MSSADecomposition, MSSAInputError, MSSAParams)

CAVEATS_MC = (
    "The Gaussian AR(1) null ignores volatility clustering: 'significant' "
    "means variance in excess of a linear Gaussian null, not necessarily a "
    "genuine oscillation or trend.",
    "Parametric bootstrap: the null parameters (phi, sigma, drift, innovation "
    "correlation) are estimated from the same data.",
    "Fixed-sequence test: under partial nulls (signal in the first j "
    "components) the (j+1)-th eigenvalue does not follow the pure-null "
    "distribution, so FWER control is only approximate there.",
    "The data-basis diagnostic is liberal on the leading components because "
    "the data ST-EOFs maximise the data variance (Allen & Smith 1996); it is "
    "reported but never used for the decision.",
    "With log_price input the null is a random walk (with AR(1) increments "
    "and drift): trend components are often not significant against it; "
    "this is expected and informative.",
)
CAVEAT_H60 = ("Intraday bars embed overnight gaps as if equispaced: periods "
              "are in bars, not in hours.")
CAVEAT_HEURISTIC = ("noise_method='cumulative_energy' is a heuristic: the "
                    "signal rank is the smallest r reaching the energy "
                    "threshold, with no statistical test.")


# ----------------------------------------------------------- frequencies --

def pad_length(L: int) -> int:
    return int(sfft.next_fast_len(max(8 * int(L), 256), real=True))


def dominant_frequencies(dec: MSSADecomposition, n: int,
                         fft_workers: int = 1,
                         max_bytes: int = 128 * 2 ** 20
                         ) -> Tuple[FloatArray, FloatArray]:
    """(f, P) of the first n ST-EOFs; P = inf where f = 0."""
    n = int(min(n, dec.d))
    n_pad = pad_length(dec.L)
    F = n_pad // 2 + 1
    freqs = sfft.rfftfreq(n_pad)
    Ub = dec.U_blocks()
    f = np.empty(n)
    per = 16 * dec.M * F + 8 * F
    rc = max(1, int(max_bytes // max(2 * per, 1)))
    for a in range(0, n, rc):
        b = min(n, a + rc)
        Uh = sfft.rfft(Ub[:, :, a:b], n=n_pad, axis=1, workers=fft_workers)
        S = np.einsum("mfk,mfk->fk", Uh.real, Uh.real) + \
            np.einsum("mfk,mfk->fk", Uh.imag, Uh.imag)
        f[a:b] = freqs[np.argmax(S, axis=0)]
    with np.errstate(divide="ignore"):
        P = np.where(f > 0, 1.0 / np.where(f > 0, f, 1.0), np.inf)
    return f, P


def detect_pairs(lam: np.ndarray, f: np.ndarray, rho_adj: np.ndarray,
                 L: int, eig_rel_tol: float, wcorr_min: float
                 ) -> Tuple[Tuple[int, int], ...]:
    """Greedy consecutive pairing from k = 0, no index reused."""
    n = min(lam.size, f.size, rho_adj.size + 1)
    res = 1.0 / L + 1e-12
    pairs: List[Tuple[int, int]] = []
    k = 0
    while k < n - 1:
        ok = (lam[k] > 0
              and (lam[k] - lam[k + 1]) / lam[k] <= eig_rel_tol
              and abs(f[k] - f[k + 1]) <= res
              and np.isfinite(rho_adj[k]) and rho_adj[k] >= wcorr_min
              and 0.0 < f[k] < 0.5)
        if ok:
            pairs.append((k, k + 1))
            k += 2
        else:
            k += 1
    return tuple(pairs)


def close_signal_set(k_signal: int, pairs: Sequence[Tuple[int, int]],
                     d: int) -> Tuple[int, ...]:
    """{0..k*-1}, plus the partner of a pair split by k*."""
    S = set(range(min(k_signal, d)))
    for a, b in pairs:
        if (a in S) != (b in S):
            S.update((a, b))
    return tuple(sorted(i for i in S if i < d))


def classify(d: int, period: np.ndarray, pairs: Sequence[Tuple[int, int]],
             signal: Sequence[int], L: int) -> Tuple[ComponentKind, ...]:
    """kind per component: oscillatory (pair in S), trend (unpaired in S,
    P > L), signal_other (rest of S), noise (not in S)."""
    in_pair = {i for p in pairs for i in p}
    S = set(signal)
    kinds: List[ComponentKind] = []
    for k in range(d):
        if k not in S:
            kinds.append("noise")
        elif k in in_pair:
            kinds.append("oscillatory")
        elif k < period.size and period[k] > L:
            kinds.append("trend")
        else:
            kinds.append("signal_other")
    return tuple(kinds)


def energy_split(share: np.ndarray, kinds: Sequence[ComponentKind]
                 ) -> dict:
    k = np.asarray(kinds)
    tr = float(np.sum(share[k == "trend"]))
    osc = float(np.sum(share[k == "oscillatory"]))
    oth = float(np.sum(share[k == "signal_other"]))
    sig = tr + osc + oth
    return {"eta_trend": tr, "eta_osc": osc, "eta_other": oth,
            "eta_signal": sig, "eta_noise": 1.0 - sig,
            "eta_leading": float(share[0]) if share.size else float("nan")}


def cumulative_energy_rank(share: np.ndarray, threshold: float) -> int:
    c = np.cumsum(share)
    r = int(np.searchsorted(c, threshold * (1 - 1e-15))) + 1
    return min(r, share.size)


# --------------------------------------------------------------- null fit --

@dataclass(frozen=True)
class NullFit:
    phi: FloatArray
    sigma: FloatArray
    mean: FloatArray
    corr: FloatArray
    chol: FloatArray
    y0: FloatArray
    integrated: bool
    n_steps: int
    N: int


def fit_null(y: np.ndarray, integrated: bool, phi_max: float) -> NullFit:
    """Yule–Walker AR(1) per channel (on increments if integrated)."""
    y = np.asarray(y, dtype=np.float64)
    N, M = y.shape
    z = np.diff(y, axis=0) if integrated else y
    n = z.shape[0]
    if n < 3:
        raise MSSAInputError("too few points to fit the AR(1) null")
    mean = z.mean(axis=0)
    dz = z - mean
    g0 = np.einsum("nm,nm->m", dz, dz) / n
    g1 = np.einsum("nm,nm->m", dz[1:], dz[:-1]) / n
    with np.errstate(divide="ignore", invalid="ignore"):
        phi = np.where(g0 > 0, g1 / g0, 0.0)
    phi = np.clip(phi, -phi_max, phi_max)
    sigma = np.sqrt(np.clip(g0 * (1.0 - phi ** 2), 0.0, None))
    resid = dz[1:] - phi * dz[:-1]
    corr = _innovation_corr(resid)
    chol = sla.cholesky(corr, lower=True, check_finite=False)
    return NullFit(phi=phi, sigma=sigma, mean=mean, corr=corr, chol=chol,
                   y0=y[0].copy(), integrated=bool(integrated),
                   n_steps=n, N=N)


def _innovation_corr(resid: np.ndarray) -> FloatArray:
    M = resid.shape[1]
    if M == 1:
        return np.ones((1, 1))
    r = resid - resid.mean(axis=0)
    sd = np.sqrt(np.einsum("nm,nm->m", r, r))
    ok = sd > 0
    C = np.eye(M)
    if ok.sum() >= 2:
        rr = r[:, ok] / sd[ok]
        C[np.ix_(ok, ok)] = rr.T @ rr
    C = 0.5 * (C + C.T)
    w, Q = np.linalg.eigh(C)
    floor = 1e-10 * np.trace(C) / M
    w = np.maximum(w, floor)
    C = (Q * w) @ Q.T
    dsq = np.sqrt(np.diag(C))
    C = C / np.outer(dsq, dsq)
    return 0.5 * (C + C.T)


def simulate_null(fit: NullFit, children: Sequence[np.random.SeedSequence]
                  ) -> FloatArray:
    """Surrogates in transform space, shape (B, N, M)."""
    B = len(children)
    M = fit.phi.size
    z = np.empty((B, fit.n_steps, M))
    for b, ch in enumerate(children):
        z[b] = np.random.default_rng(ch).standard_normal((fit.n_steps, M))
    eps = (z @ fit.chol.T) * fit.sigma
    eps[:, 0, :] /= np.sqrt(1.0 - fit.phi ** 2)
    u = np.empty_like(eps)
    for m in range(M):
        u[:, :, m] = lfilter([1.0], [1.0, -fit.phi[m]], eps[:, :, m], axis=1)
    u += fit.mean
    if not fit.integrated:
        return u
    y = np.empty((B, fit.N, M))
    y[:, 0, :] = fit.y0
    np.cumsum(u, axis=1, out=y[:, 1:, :])
    y[:, 1:, :] += fit.y0
    return y


# ------------------------------------------------------------ Monte Carlo --

def _top_eigenvalues(T: np.ndarray, r: int) -> FloatArray:
    """Descending top-r eigenvalues of the small-side Gram, (B, r)."""
    B, ML, K = T.shape
    if K <= ML:
        G = np.matmul(T.transpose(0, 2, 1), T)
    else:
        G = np.matmul(T, T.transpose(0, 2, 1))
    ev = np.linalg.eigvalsh(G)
    return ev[:, ::-1][:, :r]


def monte_carlo_ssa(y: np.ndarray, dec: MSSADecomposition,
                    params: MSSAParams,
                    batch_size: Optional[int] = None) -> MonteCarloTest:
    """MC-SSA with the own-basis fixed-sequence decision (see module doc).

    batch_size overrides the max_bytes-derived number of surrogates per
    batch; results are identical for every batch size (one seed per
    surrogate).
    """
    y = np.asarray(y, dtype=np.float64)
    N, M = y.shape
    L, K = dec.L, dec.K
    r = int(min(params.mc_components, dec.d))
    fit = fit_null(y, params.integrated, params.phi_max)
    n_s = params.n_surrogates
    children = np.random.SeedSequence(params.seed).spawn(n_s)
    fb = (FilterBank(dec.U_blocks()[:, :, :r], N, params.fft_workers)
          if params.mc_data_diagnostic else None)
    g = min(M * L, K)
    per = (8 * N * M * 6 + 8 * M * L * K + 16 * g * g
           + (fb.bytes_per_series() if fb is not None else 0))
    check_budget(per, params.max_bytes, "one Monte Carlo surrogate")
    B = (max(1, int(params.max_bytes // per)) if batch_size is None
         else max(1, int(batch_size)))
    own = np.empty((n_s, r))
    dat = np.empty((n_s, r)) if fb is not None else None
    for a in range(0, n_s, B):
        ys = simulate_null(fit, children[a:a + B])
        xs, _mu, _s = preprocess_transformed(ys, params.standardize)
        own[a:a + ys.shape[0]] = _top_eigenvalues(
            trajectory_stack(xs, L), r) / K
        if fb is not None and dat is not None:
            # one series at a time: the FFT grouping and the einsum path
            # then never depend on the batch size (bitwise invariance)
            for i in range(xs.shape[0]):
                dat[a + i] = fb.energies(xs[i]) / K
    lam = dec.eigenvalues[:r]
    p_own = (1.0 + np.sum(own >= lam[None, :], axis=0)) / (1.0 + n_s)
    above = np.flatnonzero(p_own > params.alpha)
    k_star = int(above[0]) if above.size else r
    p_dat = (None if dat is None else
             (1.0 + np.sum(dat >= lam[None, :], axis=0)) / (1.0 + n_s))
    q = np.quantile(own, 1.0 - params.alpha, axis=0)
    return MonteCarloTest(
        lambda_data=lam, lambda_null_own=own, lambda_null_quantile=q,
        p_value_own=p_own, lambda_null_data=dat, p_value_data=p_dat,
        k_signal=k_star, alpha=float(params.alpha), n_surrogates=int(n_s),
        null_phi=fit.phi, null_sigma=fit.sigma, null_mean=fit.mean,
        null_corr=fit.corr, integrated=fit.integrated)
