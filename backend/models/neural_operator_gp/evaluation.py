r"""
evaluation.py — out-of-sample metrics, baselines, HAC test (§3.9).
================================================================================
Pure numpy (no torch). Run **only on the test block**, which is never used
to choose anything; the best baseline per metric is chosen on the
validation block (pre-registered in ``EVAL_PROTOCOL.json``).

Metrics per test date $t$ (target $y_{\cdot,t+1}$, raw return
$r_{t+1}=S_ty_{t+1}$, $S_t=\mathrm{diag}(\hat\sigma_t)$):

* predictive log-likelihood $\log\mathcal N(y_{\cdot,t+1}\mid0,C_t)$, with
  $C_t=\bar K_t+\mathrm{diag}(\bar\psi_t)$ for the model, and the baseline
  correlation for the baselines;
* realised squared return of the global minimum-variance portfolio
  $w_t\propto\Sigma_t^{-1}\mathbf 1$ ($\mathbf 1^\top w=1$) with
  $\Sigma_t=S_tC_tS_t$, i.e. $(w_t^\top r_{t+1})^2$.

Baselines, all on the $W=252$ standardised returns $y_{t-W+1..t}$ (known
at $t$), as correlation matrices (unit diagonal, since $y$ is the
EWMA-standardised return):

* Ledoit & Wolf (2004) shrinkage of the sample correlation towards the
  constant-correlation target, analytic optimal intensity
  $\hat\delta=\max(0,\min(1,\hat\kappa/T))$, $\hat\kappa=(\hat\pi-\hat\rho)
  /\hat\gamma$, implemented below in numpy and applied to the window
  standardised to unit (1/T) variance;
* the sample correlation cleaned by Marchenko–Pastur
  (``clip_correlation_mp`` of ``models.metric_graph.graph``, $q=N/W$,
  replicated over a batch of dates by ``mp_clip_batched``);
* the identity.

Test: paired per-date differences against the best baseline,
Newey–West (Bartlett, lag 5) standard error of the mean, one-sided
$t$ and $p$ from the standard normal (asymptotic HAC).
"""

from __future__ import annotations

import math
from typing import Any, Dict, Tuple

import numpy as np
from scipy.stats import norm


from .types import (MIB, NOGPInputError, NOGPNumericalError,
                    NOGPResourceError)

LOG_2PI = math.log(2.0 * math.pi)


# ----------------------------------------------------------- likelihoods --

def gaussian_loglik(y: np.ndarray, C: np.ndarray) -> np.ndarray:
    r"""$\log\mathcal N(y\mid0,C)$ for batches: y (n, N), C (n, N, N)."""
    y = np.asarray(y, dtype=np.float64)
    C = np.asarray(C, dtype=np.float64)
    try:
        L = np.linalg.cholesky(C)
    except np.linalg.LinAlgError as exc:
        raise NOGPNumericalError("covariance not positive definite") from exc
    a = np.linalg.solve(L, y[..., None])[..., 0]
    logdet = 2.0 * np.log(np.diagonal(L, axis1=-2, axis2=-1)).sum(-1)
    N = y.shape[-1]
    return -0.5 * ((a * a).sum(-1) + logdet + N * LOG_2PI)


def gmv_weights(Sigma: np.ndarray) -> np.ndarray:
    r"""GMV weights $w=\Sigma^{-1}\mathbf 1/(\mathbf 1^\top\Sigma^{-1}
    \mathbf 1)$, batched over leading axes."""
    S = np.asarray(Sigma, dtype=np.float64)
    one = np.ones(S.shape[:-1] + (1,))
    x = np.linalg.solve(S, one)[..., 0]
    return x / x.sum(-1, keepdims=True)


def gmv_squared_returns(Sigma: np.ndarray, r_next: np.ndarray) -> np.ndarray:
    """Realised $(w_t^\\top r_{t+1})^2$ of the GMV portfolio."""
    w = gmv_weights(Sigma)
    return (w * np.asarray(r_next)).sum(-1) ** 2


def scale_covariance(C: np.ndarray, scale: np.ndarray) -> np.ndarray:
    r"""$\Sigma^{raw}=SCS$ with $S=\mathrm{diag}(\hat\sigma)$."""
    s = np.asarray(scale, dtype=np.float64)
    return C * s[..., :, None] * s[..., None, :]


# ------------------------------------------------------------- baselines --

def ledoit_wolf_constant_correlation(X: np.ndarray
                                     ) -> Tuple[np.ndarray, np.ndarray]:
    r"""Ledoit & Wolf (2004) shrinkage towards constant correlation.

    ``X`` (..., T, N) observations. With $m$ the column means,
    $S=\frac1T\sum_t(x_t-m)(x_t-m)^\top$, $\bar r$ the mean off-diagonal
    sample correlation and the target $F_{ii}=S_{ii}$,
    $F_{ij}=\bar r\sqrt{S_{ii}S_{jj}}$:

    * $\hat\pi=\sum_{ij}\frac1T\sum_t[(x_{it}-m_i)(x_{jt}-m_j)-S_{ij}]^2$,
    * $\hat\rho=\sum_i\hat\pi_{ii}+\sum_{i\ne j}\frac{\bar r}2\big(
      \sqrt{S_{jj}/S_{ii}}\,\hat\theta_{ii,ij}+\sqrt{S_{ii}/S_{jj}}\,
      \hat\theta_{jj,ij}\big)$, with $\hat\theta_{ii,ij}=\frac1T\sum_t
      [(x_{it}-m_i)^2-S_{ii}][(x_{it}-m_i)(x_{jt}-m_j)-S_{ij}]$,
    * $\hat\gamma=\|F-S\|_F^2$, $\hat\kappa=(\hat\pi-\hat\rho)/\hat\gamma$,
      $\hat\delta=\max(0,\min(1,\hat\kappa/T))$.

    Returns $(\hat\delta F+(1-\hat\delta)S,\ \hat\delta)$.

    The fourth moments are formed from moment matrices, never from the
    (T, N, N) products: with centred $x$,
    $\hat\pi_{ij}=\overline{x_i^2x_j^2}-S_{ij}^2$ and
    $\hat\theta_{ii,ij}=\overline{x_i^3x_j}-S_{ii}S_{ij}$, so the memory
    per date is $O(N^2+TN)$.
    """
    X = np.asarray(X, dtype=np.float64)
    T = X.shape[-2]
    Xc = X - X.mean(axis=-2, keepdims=True)
    S = np.einsum("...ti,...tj->...ij", Xc, Xc) / T
    var = np.diagonal(S, axis1=-2, axis2=-1)
    sd = np.sqrt(var)
    R = S / (sd[..., :, None] * sd[..., None, :])
    N = S.shape[-1]
    off = ~np.eye(N, dtype=bool)
    rbar = R[..., off].mean(-1)
    F = rbar[..., None, None] * sd[..., :, None] * sd[..., None, :]
    di = np.arange(N)
    F[..., di, di] = var
    X2 = Xc * Xc
    pi_mat = np.einsum("...ti,...tj->...ij", X2, X2) / T - S * S
    pi_hat = pi_mat.sum((-2, -1))
    theta = (np.einsum("...ti,...tj->...ij", X2 * Xc, Xc) / T
             - var[..., :, None] * S)                         # theta_ii,ij
    ratio = sd[..., None, :] / sd[..., :, None]               # sqrt(Sjj/Sii)
    term = ratio * theta + (1.0 / ratio) * np.swapaxes(theta, -1, -2)
    term = np.where(off, term, 0.0)
    rho_hat = (np.diagonal(pi_mat, axis1=-2, axis2=-1).sum(-1)
               + 0.5 * rbar * term.sum((-2, -1)))
    gamma_hat = ((F - S) ** 2).sum((-2, -1))
    with np.errstate(divide="ignore", invalid="ignore"):
        kappa = (pi_hat - rho_hat) / gamma_hat
    delta = np.clip(kappa / T, 0.0, 1.0)
    delta = np.where(np.isfinite(delta), delta, 1.0)
    shrunk = delta[..., None, None] * F + (1.0 - delta[..., None, None]) * S
    return shrunk, delta


def _standardize_window(W: np.ndarray) -> np.ndarray:
    Wc = W - W.mean(axis=-2, keepdims=True)
    sd = np.sqrt((Wc * Wc).mean(axis=-2, keepdims=True))
    if np.any(sd <= 0.0):
        raise NOGPInputError("zero-variance asset in a baseline window")
    return Wc / sd


def sample_correlation(W: np.ndarray) -> np.ndarray:
    """Sample correlations of a batch of (..., T, N) windows."""
    X = W - W.mean(axis=-2, keepdims=True)
    C = np.einsum("...ti,...tj->...ij", X, X) / (W.shape[-2] - 1)
    d = np.sqrt(np.diagonal(C, axis1=-2, axis2=-1))
    R = C / (d[..., :, None] * d[..., None, :])
    return np.clip(R, -1.0, 1.0)


def mp_clip_batched(corr: np.ndarray, q: float,
                    exclude_top_frac: float = 0.08, floor: float = 0.05
                    ) -> np.ndarray:
    r"""``models.metric_graph.graph.clip_correlation_mp`` over a batch.

    The same steps, vectorised over the leading axes: bulk variance
    $\sigma^2$ = mean of the eigenvalues below the top
    $\max(1,\mathrm{round}(0.08N))$, floored at 0.05; $\lambda_+=\sigma^2
    (1+\sqrt q)^2$; eigenvalues $\le\lambda_+$ replaced by their mean
    (trace preserved); symmetrised, rescaled to unit diagonal, clipped to
    $[-1,1]$. Equality with the per-matrix reference is tested.
    """
    w, V = np.linalg.eigh(np.asarray(corr, dtype=np.float64))
    n = w.shape[-1]
    skip = max(1, int(round(n * exclude_top_frac)))
    desc = w[..., ::-1]
    sig2 = desc[..., skip:].mean(-1) if n > skip else np.ones(w.shape[:-1])
    sig2 = np.maximum(sig2, floor)
    lam_plus = sig2 * (1.0 + np.sqrt(q)) ** 2
    bulk = w <= lam_plus[..., None]
    cnt = bulk.sum(-1)
    mean_b = np.where(cnt > 0, np.where(bulk, w, 0.0).sum(-1)
                      / np.maximum(cnt, 1), 0.0)
    wc = np.where(bulk, mean_b[..., None], w)
    C = (V * wc[..., None, :]) @ np.swapaxes(V, -1, -2)
    C = 0.5 * (C + np.swapaxes(C, -1, -2))
    d = np.sqrt(np.clip(np.diagonal(C, axis1=-2, axis2=-1), 1e-12, None))
    C = C / (d[..., :, None] * d[..., None, :])
    C = np.clip(C, -1.0, 1.0)
    idx = np.arange(n)
    C[..., idx, idx] = 1.0
    return C


def baseline_correlations(y: np.ndarray, t_index: np.ndarray,
                          window: int = 252, max_bytes: int = 256 * MIB
                          ) -> Dict[str, np.ndarray]:
    r"""LW, MP and identity correlations at every requested date.

    ``y`` (T, N) standardised returns on the return axis; the baseline of
    date $t$ uses rows $t-W+1..t$. Dates are processed in chunks sized by
    ``max_bytes`` (the LW estimator needs a (T, N, N) tensor per date).
    """
    y = np.asarray(y, dtype=np.float64)
    idx = np.asarray(t_index, dtype=np.int64)
    N = y.shape[1]
    if idx.min() - window + 1 < 0:
        raise NOGPInputError("baseline window starts before the data")
    lw = np.empty((idx.size, N, N))
    mp = np.empty((idx.size, N, N))
    deltas = np.empty(idx.size)
    per_date = 8 * (4 * window * N + 12 * N * N)     # windows + moments
    if per_date > max_bytes:
        raise NOGPResourceError(
            f"baselines need {per_date / MIB:.1f} MiB per date, above "
            f"max_bytes = {max_bytes / MIB:.1f} MiB")
    chunk = int(max_bytes // per_date)
    offs = np.arange(-window + 1, 1)
    for a in range(0, idx.size, chunk):
        sel = idx[a:a + chunk]
        Wd = y[sel[:, None] + offs[None, :]]                   # (c, W, N)
        if not np.all(np.isfinite(Wd)):
            raise NOGPInputError("non-finite values in a baseline window")
        Z = _standardize_window(Wd)
        sh, dl = ledoit_wolf_constant_correlation(Z)
        lw[a:a + chunk] = sh
        deltas[a:a + chunk] = dl
        mp[a:a + chunk] = mp_clip_batched(sample_correlation(Wd), N / window)
    eye = np.broadcast_to(np.eye(N), (idx.size, N, N)).copy()
    return {"ledoit_wolf": lw, "marchenko_pastur": mp, "identity": eye,
            "lw_delta": deltas}


# --------------------------------------------------------------------- HAC --

def newey_west_se(d: np.ndarray, lag: int = 5) -> float:
    r"""Newey–West (Bartlett) standard error of the mean of ``d``."""
    x = np.asarray(d, dtype=np.float64)
    n = x.size
    e = x - x.mean()
    s = float(e @ e) / n
    for k in range(1, min(lag, n - 1) + 1):
        w = 1.0 - k / (lag + 1.0)
        s += 2.0 * w * float(e[k:] @ e[:-k]) / n
    return math.sqrt(max(s, 0.0) / n)


def hac_one_sided_test(d: np.ndarray, lag: int = 5) -> Dict[str, Any]:
    r"""$H_0:\ E[d]\le0$ vs $H_1:\ E[d]>0$ with a Newey–West SE."""
    x = np.asarray(d, dtype=np.float64)
    m = float(x.mean())
    se = newey_west_se(x, lag)
    t = m / se if se > 0 else (math.inf if m > 0 else -math.inf)
    p = float(norm.sf(t)) if math.isfinite(t) else (0.0 if t > 0 else 1.0)
    return {"mean": m, "se_hac": se, "t": t, "p_one_sided": p,
            "n": int(x.size), "lag": int(lag)}


# -------------------------------------------------------------- evaluate --

def model_metrics(y_next: np.ndarray, r_next: np.ndarray, scale: np.ndarray,
                  C: np.ndarray) -> Dict[str, np.ndarray]:
    """Per-date log-likelihood and GMV squared return of a covariance C."""
    return {"loglik": gaussian_loglik(y_next, C),
            "gmv_sq": gmv_squared_returns(scale_covariance(C, scale),
                                          r_next)}


def compare(model: Dict[str, np.ndarray],
            baselines: Dict[str, Dict[str, np.ndarray]],
            best: Dict[str, str], lag: int = 5) -> Dict[str, Any]:
    r"""HAC tests of the model against the pre-selected best baseline.

    Log-likelihood: $d_t=\ell^{model}_t-\ell^{base}_t$ (higher is better);
    GMV: $d_t=R^{2,base}_t-R^{2,model}_t$ (lower variance is better).
    """
    out: Dict[str, Any] = {}
    for metric, sign in (("loglik", 1.0), ("gmv_sq", -1.0)):
        b = best[metric]
        d = sign * (model[metric] - baselines[b][metric])
        out[metric] = {"baseline": b, **hac_one_sided_test(d, lag)}
    return out


def select_best_baselines(val_metrics: Dict[str, Dict[str, np.ndarray]]
                          ) -> Dict[str, str]:
    """Best baseline per metric on the VALIDATION block (never test)."""
    names = sorted(val_metrics)
    ll = {n: float(np.mean(val_metrics[n]["loglik"])) for n in names}
    gv = {n: float(np.mean(val_metrics[n]["gmv_sq"])) for n in names}
    return {"loglik": max(names, key=lambda n: (ll[n], n)),
            "gmv_sq": min(names, key=lambda n: (gv[n], n))}


def summarize(metrics: Dict[str, np.ndarray]) -> Dict[str, float]:
    """Block means: log-likelihood per date and GMV realised variance."""
    return {"loglik_mean": float(np.mean(metrics["loglik"])),
            "gmv_realised_variance": float(np.mean(metrics["gmv_sq"]))}
