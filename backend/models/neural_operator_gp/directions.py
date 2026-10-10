r"""
directions.py — predictive directions and operator attribution (§3.10).
================================================================================
**(a) Granger directions in latent space** (``granger_predictive_direction``),
on the test block only. For every ordered pair $j\to i$ two OLS
regressions of $y_{i,t+1}$:

* restricted: $[1,\ z_i(t),\dots,z_i(t-p+1),\ \bar y_{\cdot,t}]$ (own latent
  lags and the market factor, the cross-sectional mean of $y_{\cdot,t}$);
* full: the restricted regressors plus $z_j(t),\dots,z_j(t-p+1)$, $p=2$.

Wald statistic of the $p\,d_z$ added coefficients with the Newey–West
(Bartlett) covariance of the full OLS,
$W=\hat\beta_u^\top[\hat V_{uu}]^{-1}\hat\beta_u$, asymptotically
$\chi^2_{pd_z}$; Benjamini–Hochberg at $q=0.10$ over the $N(N-1)$
hypotheses. Effect size: the partial $R^2$, $(SSR_r-SSR_f)/SSR_r$.
Everything is batched over the pairs (normal equations, residuals and HAC
meats as batched matrix products, chunked by ``max_bytes``); there is no
loop over pairs.

**Null calibration (deviation from the asymptotic reference, NOTES §8).**
With the test block of the real configuration ($T\approx190$,
$k_f=2+2pd_z=18$, $pd_z=8$) the sandwich estimator is noisy (the scores
$x_te_t$ have kurtosis $\approx9$ even for Gaussian data) and the
$\chi^2_{pd_z}$ reference rejects about 24 % of true nulls at 5 % and
4 % at 0.1 % — fatal for BH over $10^4$ hypotheses. The p-values are
therefore taken from a **wild bootstrap under the null** (Davidson and
Flachaire, 2008): with the restricted residuals $\hat e_{r,i}$ and
Rademacher multipliers $\eta_{b,i,t}$, $y^*_{i,t+1}=\hat e_{r,i,t}\eta_{b,i,t}$
(the restricted fitted part cancels in $W$), the same design and the
same HAC Wald give $W^*_{b,ij}$; pooled over the $B\,N(N-1)$ draws (for
the tail resolution BH needs),
$p_{ij}=\big(1+\#\{W^*\ge W_{ij}\}\big)/\big(1+BN(N-1)\big)$. The
asymptotic p-values are reported as well (``p_value_asymptotic``).

This is a **predictive** direction, not interventional causality: the
market factor controls only part of the common confounding.

**(b) Operator attribution** (``operator_attribution``):
$I_{j\to i}(t)=\|\partial z_i(t)/\partial X_{j,t}\|_F$ via
``torch.func.jacrev`` vectorised over the dates of a chunk with
``torch.func.vmap``; the reported value is the mean over the test block.
It is a sensitivity of the trained encoder, not a causal effect.

**(c) Export**: directed edges ``{source, target, lag, max_lag, q_value,
effect_size, attribution}`` for the BH discoveries, a time-ordered
hypothetical parent graph (cycles allowed) — see NOTES §6 for how it maps
onto Orca and what a structural causal model would still need.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

import numpy as np
from scipy.stats import chi2

from .types import MIB, NOGPInputError, NOGPResourceError

ATTR_LIVE_NN = 24            # (N, N) arrays per cotangent (18 measured)
GRANGER_LABEL = "granger_predictive_direction"
ATTRIBUTION_LABEL = "operator_attribution"


def benjamini_hochberg(p: np.ndarray, q: float = 0.10
                       ) -> Dict[str, np.ndarray]:
    """BH step-up: rejections and adjusted p-values (q-values)."""
    p = np.asarray(p, dtype=np.float64)
    m = p.size
    order = np.argsort(p, kind="stable")
    ranked = p[order]
    adj = ranked * m / np.arange(1, m + 1)
    adj = np.minimum.accumulate(adj[::-1])[::-1]
    qv = np.empty(m)
    qv[order] = np.minimum(adj, 1.0)
    thresh = q * np.arange(1, m + 1) / m
    ok = ranked <= thresh
    k = int(np.max(np.nonzero(ok)[0]) + 1) if ok.any() else 0
    rej = np.zeros(m, dtype=bool)
    rej[order[:k]] = True
    return {"reject": rej, "q_value": qv}


def _lagged(z: np.ndarray, p: int) -> np.ndarray:
    """(T + p - 1, N, d) -> (T, N, p*d): [z(t), z(t-1), ..., z(t-p+1)]."""
    T = z.shape[0] - p + 1
    return np.concatenate([z[p - 1 - k:p - 1 - k + T] for k in range(p)],
                          axis=-1)


def _hac_meat(g: np.ndarray, lag: int) -> np.ndarray:
    """Newey–West meat of scores g (..., T, k)."""
    S = np.einsum("...ti,...tj->...ij", g, g)
    for k in range(1, lag + 1):
        G = np.einsum("...ti,...tj->...ij", g[..., k:, :], g[..., :-k, :])
        S = S + (1.0 - k / (lag + 1.0)) * (G + np.swapaxes(G, -1, -2))
    return S


def granger_latent(y_next: np.ndarray, z: np.ndarray, market: np.ndarray,
                   lags: int = 2, hac_lag: int = 5, q: float = 0.10,
                   max_bytes: int = 256 * MIB,
                   labels: Optional[Sequence[str]] = None,
                   n_boot: int = 20, seed: int = 0) -> Dict[str, Any]:
    r"""Batched latent Granger tests for every ordered pair $j\to i$.

    ``y_next`` (T, N): $y_{\cdot,t+1}$ for the T test dates; ``z``
    (T + p - 1, N, d): latents from $p-1$ dates before the first test date;
    ``market`` (T,): $\bar y_{\cdot,t}$. Returns p-values (wild bootstrap
    with ``n_boot`` replicates, or $\chi^2$ if ``n_boot == 0``), q-values,
    rejections, Wald statistics and partial $R^2$ as (N, N) matrices
    indexed [target i, source j] (NaN on the diagonal).
    """
    y = np.asarray(y_next, dtype=np.float64)
    T, N = y.shape
    Z = _lagged(np.asarray(z, dtype=np.float64), lags)        # (T, N, pd)
    if Z.shape[0] != T:
        raise NOGPInputError("z must cover p-1 dates before the test block")
    k_u = Z.shape[-1]
    mk = np.asarray(market, dtype=np.float64).reshape(T, 1)
    one = np.ones((T, 1))
    R = np.concatenate([np.broadcast_to(one, (N, T, 1)),
                        np.swapaxes(Z, 0, 1),
                        np.broadcast_to(mk, (N, T, 1))], axis=-1)  # (N,T,kr)
    k_r = R.shape[-1]
    k_f = k_r + k_u
    if T <= k_f + 1:
        raise NOGPInputError(f"T = {T} too short for {k_f} regressors")
    yi = y.T                                                  # (N, T)
    # restricted fits (one per target)
    br = np.linalg.solve(np.einsum("nti,ntj->nij", R, R),
                         np.einsum("nti,nt->ni", R, yi)[..., None])[..., 0]
    e_r = yi - np.einsum("nti,ni->nt", R, br)                 # (N, T)
    ssr_r = (e_r ** 2).sum(-1)
    ii, jj = np.nonzero(~np.eye(N, dtype=bool))               # i target
    n_pairs = ii.size
    B = int(n_boot)
    eta = None
    if B > 0:                                    # Rademacher, (B, N, T)
        g = np.random.default_rng(seed)
        eta = 2.0 * g.integers(0, 2, size=(B, N, T)).astype(np.float64) - 1
    wald = np.empty(n_pairs)
    wald_b = np.empty((B, n_pairs))
    ssr_f = np.empty(n_pairs)
    per_pair = 8 * (B + 1) * (T * k_f * 3 + k_f * k_f * (hac_lag + 4))
    if per_pair > max_bytes:
        raise NOGPResourceError(
            f"Granger needs {per_pair / MIB:.1f} MiB per pair, above "
            f"max_bytes = {max_bytes / MIB:.1f} MiB")
    chunk = int(max_bytes // per_pair)
    Zs = np.swapaxes(Z, 0, 1)                                 # (N, T, pd)

    def wald_of(Xf: np.ndarray, XtXi: np.ndarray, yt: np.ndarray
                ) -> tuple:
        """HAC Wald of the u-block for responses yt (..., c, T)."""
        beta = np.einsum("cij,...cj->...ci", XtXi,
                         np.einsum("cti,...ct->...ci", Xf, yt))
        e = yt - np.einsum("cti,...ci->...ct", Xf, beta)
        meat = _hac_meat(Xf * e[..., None], hac_lag)
        V = XtXi @ meat @ XtXi
        Vu = V[..., k_r:, k_r:]
        bu = beta[..., k_r:]
        w = np.einsum("...i,...i->...", bu,
                      np.linalg.solve(Vu, bu[..., None])[..., 0])
        return w, (e * e).sum(-1)

    for a in range(0, n_pairs, chunk):
        ti, sj = ii[a:a + chunk], jj[a:a + chunk]
        Xf = np.concatenate([R[ti], Zs[sj]], axis=-1)         # (c, T, kf)
        XtXi = np.linalg.inv(np.einsum("cti,ctj->cij", Xf, Xf))
        wald[a:a + chunk], ssr_f[a:a + chunk] = wald_of(Xf, XtXi, yi[ti])
        if B > 0:                    # all replicates at once, same design
            wald_b[:, a:a + chunk] = wald_of(Xf, XtXi,
                                             e_r[ti] * eta[:, ti])[0]
    p_asym = chi2.sf(wald, k_u)
    if B > 0:
        null = np.sort(wald_b.ravel())
        n_ge = null.size - np.searchsorted(null, wald, side="left")
        p = (1.0 + n_ge) / (1.0 + null.size)
    else:
        p = p_asym
    bh = benjamini_hochberg(p, q)
    partial_r2 = (ssr_r[ii] - ssr_f) / ssr_r[ii]

    def mat(v: np.ndarray, fill: float = np.nan) -> np.ndarray:
        M = np.full((N, N), fill)
        M[ii, jj] = v
        return M

    out: Dict[str, Any] = {
        "label": GRANGER_LABEL, "p_value": mat(p),
        "p_value_asymptotic": mat(p_asym), "q_value": mat(bh["q_value"]),
        "reject": mat(bh["reject"].astype(float), 0.0).astype(bool),
        "wald": mat(wald), "partial_r2": mat(partial_r2),
        "df": int(k_u), "n_obs": int(T), "lags": int(lags),
        "hac_lag": int(hac_lag), "q": float(q), "n_tests": int(n_pairs),
        "n_boot": B, "null_calibration": "wild_bootstrap_pooled"
        if B > 0 else "chi2_asymptotic",
        "n_discoveries": int(bh["reject"].sum())}
    if labels is not None:
        out["labels"] = list(labels)
    return out


def operator_attribution(model: Any, X: Any, A: Any,
                         max_bytes: int = 256 * MIB) -> np.ndarray:
    r"""Mean over dates of $\|\partial z_i(t)/\partial X_{j,t}\|_F$, (N, N).

    ``model.latent(X, A)`` maps (B, N, c0, P) windows to (B, N, d) latents;
    the Jacobian is taken per date with ``torch.func.jacrev`` and
    vectorised over the dates of a chunk with ``torch.func.vmap``.

    Memory: reverse mode pushes one cotangent per output coordinate
    ($Nd$ of them) through the encoder, and every cotangent carries
    $O(N^2)$ intermediates of the hybrid Laplacian (gradients of $A$,
    $D^{-1/2}$, the softplus Gram, the $L\,H$ products). The working set
    is taken as ``ATTR_LIVE_NN`` (N, N) float64 arrays per cotangent per
    date (measured: about 18 at N = 107) plus the Jacobian row; the
    cotangents are processed ``chunk_size`` at a time (``jacrev``) and
    the dates ``n_dates`` at a time (``vmap``) so that the product stays
    within ``max_bytes``.
    """
    import torch
    from torch.func import jacrev, vmap

    n, N = X.shape[0], X.shape[1]
    feat = int(np.prod(X.shape[2:]))

    def f(x1: torch.Tensor) -> torch.Tensor:
        return model.latent(x1.unsqueeze(0), A)[0]

    with torch.no_grad():
        d = int(f(X[0]).shape[-1])
    n_out = N * d
    unit = 8 * (ATTR_LIVE_NN * N * N + 2 * N * feat)   # one cotangent, date
    units = int(max_bytes // unit)
    if units < 1:
        raise NOGPResourceError(
            f"operator attribution needs {unit / MIB:.1f} MiB per cotangent "
            f"and date, above max_bytes = {max_bytes / MIB:.1f} MiB")
    cot = min(n_out, units)
    n_dates = max(1, units // n_out) if cot == n_out else 1
    jac_one = jacrev(f, chunk_size=cot)
    acc = torch.zeros(N, N, dtype=X.dtype)
    # the derivative is w.r.t. the input only: parameters that require
    # grad would make autograd keep the batched graph of every cotangent
    # (about 7x the memory at N = 107); they are frozen and restored
    params = [q for q in model.parameters() if q.requires_grad]
    try:
        for q in params:
            q.requires_grad_(False)
        for a in range(0, n, n_dates):
            J = vmap(jac_one)(X[a:a + n_dates])    # (c, N, d, N, c0, P)
            acc += torch.sqrt((J * J).sum(dim=(2, 4, 5))).sum(0)
    finally:
        for q in params:
            q.requires_grad_(True)
    return (acc / n).detach().numpy()


def export_edges(granger: Dict[str, Any], attribution: Optional[np.ndarray],
                 labels: Sequence[str]) -> List[Dict[str, Any]]:
    """BH discoveries as hypothetical-parent edges (source -> target)."""
    rej = granger["reject"]
    edges = []
    for i, j in zip(*np.nonzero(rej)):
        edges.append({
            "source": str(labels[j]), "target": str(labels[i]),
            "lag": 1, "max_lag": int(granger["lags"]),
            "q_value": float(granger["q_value"][i, j]),
            "effect_size": float(granger["partial_r2"][i, j]),
            "attribution": (None if attribution is None
                            else float(attribution[i, j])),
            "kind": GRANGER_LABEL})
    edges.sort(key=lambda e: (e["q_value"], e["source"], e["target"]))
    return edges
