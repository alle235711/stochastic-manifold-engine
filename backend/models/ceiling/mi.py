"""
§6 — mutual information from data (docs/research/CEILING_THEORY.md §6), pure numpy/scipy.

Estimators
  ksg_local / ksg_mi     Kraskov–Stögbauer–Grassberger, algorithm 1 (their eq. (8)): max-norm in the joint space,
                         eps(i)/2 = distance to the k-th neighbour, n_x(i) = #{j : |x_j − x_i| < eps(i)/2} (strict),
                         I = psi(k) + psi(N) − <psi(n_x + 1) + psi(n_y + 1)>. Columns are mapped to normal scores
                         first (MI is invariant; the estimator is not). `ksg_local` returns the N local terms whose
                         mean is the estimate.
  gaussian_mi            Gaussian-copula information −(1/2) sum log(1 − lambda_i^2) (lambda = canonical correlations
                         of the normal scores). A LOWER bound of the true information (the Gaussian has the largest
                         joint entropy for a given covariance): it can detect, it cannot exclude.
  discrete_mi            plug-in on finite alphabets with the Miller–Madow correction.

Inference under serial dependence (blocks everywhere)
  block bootstrap        circular blocks. For KSG the blocks are resampled among the LOCAL TERMS (resampling the
                         points would create duplicates, which a nearest-neighbour estimator reads as dependence);
                         for the plug-in and Gaussian estimators the pairs themselves are resampled and the basic
                         (pivotal) interval removes the plug-in bias.
  block permutation      the outcome series is cut into blocks which are permuted (or circularly shifted): both
                         serial structures survive, the dependence between them does not. Gives the p-value of
                         independence and the null mean used as bias correction.

Local in time (the law changes slowly, §3)
  windowed_mi            the estimator on consecutive windows; local_average_mi averages them (the windows are the
                         blocks): the target is the AVERAGE LOCAL information (1/n) sum_t I_t, which pooling
                         under-estimates when one marginal is stationary (Prop. 3.6).
  adaptive_window_mi     Lepski rule: the longest trailing window whose estimate agrees with all shorter ones.
  kernel_local_terms     kernel smoothing in time of the pooled local terms (a cheap lower-bound diagnostic).

Dimension: `reduce_features` projects up to ~10 features on a few directions (regression direction of the normal
scores + principal directions). Any reduction can only LOSE information (data processing): a ceiling computed after
it holds for the strategies that use the reduced features.

Declared limits: KSG is consistent for i.i.d. samples with smooth densities (Gao–Oh–Viswanath 2018), bias
O~(N^(−1/(dx+dy))); with serial dependence the intervals below are verified numerically (tests), not proved.
"""

from __future__ import annotations

import math
from typing import Callable, Dict, Optional, Sequence, Tuple

import numpy as np
from scipy.spatial import cKDTree
from scipy.special import digamma, ndtri
from scipy.stats import norm, t as student_t

DEFAULT_SEED = 20261112


class MIInputError(ValueError):
    """Arrays of the wrong shape, non-finite values, or too few samples."""


# ── helpers ─────────────────────────────────────────────────────────────────────────────────────────
def _as2d(a, name: str) -> np.ndarray:
    v = np.asarray(a, dtype=float)
    if v.ndim == 1:
        v = v[:, None]
    if v.ndim != 2 or v.shape[0] == 0 or v.shape[1] == 0:
        raise MIInputError(f"{name}: an (n,) or (n, d) array is required")
    if not np.all(np.isfinite(v)):
        raise MIInputError(f"{name}: non-finite values (drop or impute them before estimating)")
    return v


def _pair(x, y) -> Tuple[np.ndarray, np.ndarray]:
    xa, ya = _as2d(x, "x"), _as2d(y, "y")
    if xa.shape[0] != ya.shape[0]:
        raise MIInputError(f"x and y must have the same number of samples ({xa.shape[0]} vs {ya.shape[0]})")
    return xa, ya


def normal_scores(a, *, seed: int = DEFAULT_SEED) -> np.ndarray:
    """Column-wise normal scores Phi^-1((rank + 1/2)/n); ties are broken at random (seeded)."""
    v = _as2d(a, "a")
    n = v.shape[0]
    rng = np.random.default_rng(seed)
    out = np.empty_like(v)
    for j in range(v.shape[1]):
        if np.ptp(v[:, j]) == 0.0:  # a constant column carries nothing: keep it constant (not tie-broken noise)
            out[:, j] = 0.0
            continue
        order = np.lexsort((rng.random(n), v[:, j]))
        ranks = np.empty(n)
        ranks[order] = np.arange(n)
        out[:, j] = ndtri((ranks + 0.5) / n)
    return out


def default_block(n: int) -> int:
    """Block length n^(1/3) (the convention of the repository's bootstrap), at least 1."""
    return max(1, int(round(max(n, 1) ** (1.0 / 3.0))))


def nw_lag(n: int) -> int:
    return int(math.floor(4.0 * (max(n, 1) / 100.0) ** (2.0 / 9.0)))


def newey_west_se(v: Sequence[float], lag: Optional[int] = None) -> float:
    """HAC standard error of the mean (Bartlett kernel); NaN for fewer than 2 values."""
    x = np.asarray(v, dtype=float)
    n = x.size
    if n < 2:
        return float("nan")
    L = nw_lag(n) if lag is None else int(lag)
    e = x - x.mean()
    s = float(e @ e) / n
    for ell in range(1, min(L, n - 1) + 1):
        s += 2.0 * (1.0 - ell / (L + 1.0)) * float(e[ell:] @ e[:-ell]) / n
    return math.sqrt(max(s, 0.0) / n)


def circular_block_indices(n: int, block: int, rng: np.random.Generator) -> np.ndarray:
    """n indices made of circular blocks of length `block` with uniformly random starts."""
    b = max(1, min(int(block), n))
    k = int(math.ceil(n / b))
    starts = rng.integers(0, n, size=k)
    idx = (starts[:, None] + np.arange(b)[None, :]) % n
    return idx.ravel()[:n]


def block_permutation(n: int, block: int, rng: np.random.Generator) -> np.ndarray:
    """A permutation of range(n) that keeps blocks of length `block` together (random circular origin)."""
    b = max(1, min(int(block), n))
    origin = int(rng.integers(0, n))
    base = (origin + np.arange(n)) % n
    k = int(math.ceil(n / b))
    order = rng.permutation(k)
    return np.concatenate([base[j * b: (j + 1) * b] for j in order])


def block_bootstrap_mean(
    v: Sequence[float], *, block: Optional[int] = None, B: int = 1000, seed: int = DEFAULT_SEED, level: float = 0.95
) -> Dict[str, float]:
    """Percentile interval of the mean by the circular block bootstrap (vectorised over block sums)."""
    x = np.asarray(v, dtype=float)
    n = x.size
    if n < 2:
        return {"n": float(n), "mean": float(x.mean()) if n else float("nan"), "se": float("nan"),
                "lo": float("nan"), "hi": float("nan"), "block": 0.0}
    b = min(default_block(n) if block is None else max(1, int(block)), n)
    rng = np.random.default_rng(seed)
    k = int(math.ceil(n / b))
    ext = np.concatenate([x, x[: b - 1]]) if b > 1 else x
    cs = np.concatenate([[0.0], np.cumsum(ext)])
    block_sum = cs[np.arange(n) + b] - cs[np.arange(n)]
    last = n - (k - 1) * b
    last_sum = cs[np.arange(n) + last] - cs[np.arange(n)]
    means = np.empty(B)
    chunk = max(1, int(2_000_000 // max(k, 1)))
    for lo in range(0, B, chunk):
        hi = min(B, lo + chunk)
        starts = rng.integers(0, n, size=(hi - lo, k))
        means[lo:hi] = (block_sum[starts[:, :-1]].sum(axis=1) + last_sum[starts[:, -1]]) / n
    a = (1.0 - level) / 2.0
    q = np.quantile(means, [a, 1.0 - a])
    return {"n": float(n), "mean": float(x.mean()), "se": float(means.std(ddof=1)), "lo": float(q[0]),
            "hi": float(q[1]), "block": float(b)}


def mde(se: float, alpha: float = 0.05, power: float = 0.80) -> float:
    """Minimum detectable effect of a two-sided z test: (z_{1−alpha/2} + z_power) SE."""
    return float((norm.ppf(1.0 - alpha / 2.0) + norm.ppf(power)) * se)


# ── Gaussian copula ─────────────────────────────────────────────────────────────────────────────────
def _orthobasis(a: np.ndarray, tol: float = 1e-10) -> np.ndarray:
    """Orthonormal basis of the column space of the centred matrix (rank-revealing)."""
    c = a - a.mean(axis=0, keepdims=True)
    u, s, _ = np.linalg.svd(c, full_matrices=False)
    keep = s > tol * max(s[0], 1e-300) if s.size else np.zeros(0, dtype=bool)
    return u[:, keep]


def gaussian_mi(x, y, *, copula: bool = True, seed: int = DEFAULT_SEED) -> Dict[str, float]:
    """
    Gaussian information −(1/2) sum_i log(1 − lambda_i^2), lambda_i = canonical correlations (of the normal scores
    when `copula`). `bias` = dx dy / (2n) is the null mean of the plug-in for independent samples;
    `mi_corrected` = max(mi − bias, 0). With copula=True this is a lower bound of I(X;Y).
    """
    xa, ya = _pair(x, y)
    n = xa.shape[0]
    if n < 3:
        raise MIInputError("gaussian_mi: at least 3 samples")
    if copula:
        xa, ya = normal_scores(xa, seed=seed), normal_scores(ya, seed=seed + 1)
    qx, qy = _orthobasis(xa), _orthobasis(ya)
    if qx.shape[1] == 0 or qy.shape[1] == 0:
        return {"mi": 0.0, "bias": 0.0, "mi_corrected": 0.0, "rho": 0.0, "n": float(n), "dx": 0.0, "dy": 0.0}
    lam = np.clip(np.linalg.svd(qx.T @ qy, compute_uv=False), 0.0, 1.0 - 1e-12)
    mi = float(-0.5 * np.sum(np.log1p(-lam * lam)))
    bias = qx.shape[1] * qy.shape[1] / (2.0 * n)
    return {"mi": mi, "bias": bias, "mi_corrected": max(mi - bias, 0.0), "rho": float(lam.max()), "n": float(n),
            "dx": float(qx.shape[1]), "dy": float(qy.shape[1])}


# ── KSG ─────────────────────────────────────────────────────────────────────────────────────────────
def _count_within(a: np.ndarray, radius: np.ndarray) -> np.ndarray:
    """#{j != i : max-norm |a_j − a_i| < radius_i} (strict)."""
    n = a.shape[0]
    if a.shape[1] == 1:
        col = a[:, 0]
        srt = np.sort(col)
        hi = np.searchsorted(srt, col + radius, side="left")
        lo = np.searchsorted(srt, col - radius, side="right")
        return np.maximum(hi - lo - 1, 0)
    tree = cKDTree(a)
    r = np.nextafter(radius, 0.0)
    cnt = tree.query_ball_point(a, r, p=np.inf, return_length=True)
    return np.maximum(np.asarray(cnt).reshape(n) - 1, 0)


def _count_temporal(a: np.ndarray, radius: np.ndarray, w: int) -> np.ndarray:
    """#{j : 0 < |j − i| <= w, max-norm |a_j − a_i| < radius_i}: the temporal neighbours inside the ball."""
    n = a.shape[0]
    cnt = np.zeros(n, dtype=np.int64)
    for lag in range(1, min(w, n - 1) + 1):
        d = np.max(np.abs(a[lag:] - a[:-lag]), axis=1)
        cnt[: n - lag] += d < radius[: n - lag]
        cnt[lag:] += d < radius[lag:]
    return cnt


def ksg_local(
    x, y, k: int = 5, *, transform: str = "normal", theiler: int = 0, seed: int = DEFAULT_SEED
) -> np.ndarray:
    """
    Local terms iota_i = psi(k) + psi(N') − psi(n_x(i) + 1) − psi(n_y(i) + 1) of KSG algorithm 1; their mean is the
    estimate of I(X;Y) in nats. transform: "normal" (normal scores per column, default) or "none".

    theiler = w > 0 excludes, for every point, the samples within w time steps from the neighbour search and from
    the counts (N' = N − 2w): with serial dependence in BOTH series the temporal neighbours are also neighbours in
    space and a nearest-neighbour estimator reads that as dependence (Theiler correction).
    """
    xa, ya = _pair(x, y)
    n = xa.shape[0]
    w = int(theiler)
    if w < 0:
        raise MIInputError("theiler must be >= 0")
    if k < 1 or n <= k + 2 * w + 1:
        raise MIInputError(f"ksg: need k >= 1 and more than k + 2*theiler + 1 samples (n = {n}, k = {k}, w = {w})")
    if transform == "normal":
        xa, ya = normal_scores(xa, seed=seed), normal_scores(ya, seed=seed + 1)
    elif transform != "none":
        raise MIInputError("transform must be 'normal' or 'none'")
    z = np.hstack([xa, ya])
    tree = cKDTree(z)
    if w == 0:
        dist, _ = tree.query(z, k=k + 1, p=np.inf)
        eps = dist[:, k]
        nx, ny, n_eff = _count_within(xa, eps), _count_within(ya, eps), n
    else:
        dist, idx = tree.query(z, k=k + 2 * w + 1, p=np.inf)
        far = np.abs(idx - np.arange(n)[:, None]) > w
        pos = np.argmax(np.cumsum(far, axis=1) >= k, axis=1)  # column of the k-th admissible neighbour
        eps = dist[np.arange(n), pos]
        nx = np.maximum(_count_within(xa, eps) - _count_temporal(xa, eps, w), 0)
        ny = np.maximum(_count_within(ya, eps) - _count_temporal(ya, eps, w), 0)
        n_eff = n - 2 * w
    return digamma(k) + digamma(n_eff) - digamma(nx + 1.0) - digamma(ny + 1.0)


def ksg_mi(x, y, k: int = 5, **kw) -> float:
    """KSG estimate of I(X;Y) in nats (may be slightly negative: it is not clipped)."""
    return float(np.mean(ksg_local(x, y, k, **kw)))


def decorrelation_lag(a, *, max_lag: int = 50, threshold: float = 0.2) -> int:
    """
    Smallest lag L >= 0 such that, for every column of the normal scores, |acf(values)| and |acf(|values|)| at
    lags L+1 .. are below `threshold` at lag L + 1 (first crossing; capped at max_lag). 0 = already white.
    """
    v = normal_scores(_as2d(a, "a"))
    n = v.shape[0]
    top = min(max_lag, max(n // 4, 1))
    worst = 0
    for j in range(v.shape[1]):
        for series in (v[:, j], np.abs(v[:, j])):
            e = series - series.mean()
            den = float(e @ e)
            lag = 0
            if den > 0:
                while lag < top and abs(float(e[lag + 1:] @ e[: n - lag - 1]) / den) >= threshold:
                    lag += 1
            worst = max(worst, lag)
    return worst


def auto_theiler(x, y, *, max_lag: int = 50, threshold: float = 0.2) -> int:
    """Theiler window = min of the two decorrelation lags (temporal clustering needs persistence in BOTH series)."""
    return min(decorrelation_lag(x, max_lag=max_lag, threshold=threshold),
               decorrelation_lag(y, max_lag=max_lag, threshold=threshold))


# ── finite alphabets ────────────────────────────────────────────────────────────────────────────────
def _codes(a) -> Tuple[np.ndarray, int]:
    v = np.asarray(a)
    if v.ndim == 2:
        _, inv = np.unique(v, axis=0, return_inverse=True)
    else:
        _, inv = np.unique(v, return_inverse=True)
    inv = np.asarray(inv).reshape(-1)
    return inv, int(inv.max()) + 1 if inv.size else 0


def _plugin_mi(cx: np.ndarray, cy: np.ndarray, kx: int, ky: int) -> Tuple[float, int, int, int]:
    n = cx.size
    joint = np.bincount(cx * ky + cy, minlength=kx * ky).reshape(kx, ky).astype(float) / n
    px, py = joint.sum(axis=1), joint.sum(axis=0)
    m = joint > 0
    mi = float(np.sum(joint[m] * np.log(joint[m] / np.outer(px, py)[m])))
    return mi, int(m.sum()), int((px > 0).sum()), int((py > 0).sum())


def discrete_mi(x, y) -> Dict[str, float]:
    """
    Plug-in information of two discrete samples and its Miller–Madow correction:
    bias(plug-in) ~ (K_xy − K_x − K_y + 1) / (2n) with K = numbers of occupied cells; `mi` = max(plug-in − bias, 0).
    """
    cx, kx = _codes(x)
    cy, ky = _codes(y)
    if cx.size != cy.size or cx.size == 0:
        raise MIInputError("discrete_mi: two samples of the same positive length")
    plug, kxy, ox, oy = _plugin_mi(cx, cy, kx, ky)
    bias = (kxy - ox - oy + 1) / (2.0 * cx.size)
    return {"mi_plugin": plug, "bias": bias, "mi": max(plug - bias, 0.0), "n": float(cx.size)}


def discrete_mi_ci(
    x, y, *, block: Optional[int] = None, B: int = 500, seed: int = DEFAULT_SEED, level: float = 0.95
) -> Dict[str, float]:
    """
    Circular block bootstrap of the PAIRS for the plug-in information; basic (pivotal) interval
    [2 theta − q_hi, 2 theta − q_lo], which removes the plug-in bias; clipped at 0.
    """
    cx, kx = _codes(x)
    cy, ky = _codes(y)
    n = cx.size
    if n != cy.size or n < 2:
        raise MIInputError("discrete_mi_ci: two samples of the same length >= 2")
    b = default_block(n) if block is None else max(1, int(block))
    rng = np.random.default_rng(seed)
    theta = _plugin_mi(cx, cy, kx, ky)[0]
    boot = np.empty(B)
    for i in range(B):
        idx = circular_block_indices(n, b, rng)
        boot[i] = _plugin_mi(cx[idx], cy[idx], kx, ky)[0]
    a = (1.0 - level) / 2.0
    q = np.quantile(boot, [a, 1.0 - a])
    point = max(2.0 * theta - float(boot.mean()), 0.0)
    return {"mi_plugin": theta, "mi": point, "lo": max(2.0 * theta - float(q[1]), 0.0),
            "hi": max(2.0 * theta - float(q[0]), 0.0), "se": float(boot.std(ddof=1)), "block": float(b),
            "n": float(n)}


# ── tests against independence ──────────────────────────────────────────────────────────────────────
def permutation_null(
    stat: Callable[[np.ndarray, np.ndarray], float],
    x,
    y,
    *,
    n_perm: int = 200,
    block: Optional[int] = None,
    scheme: str = "block",
    seed: int = DEFAULT_SEED,
) -> Dict[str, object]:
    """
    Null distribution of `stat(x, y)` under independence, serial structure preserved.

    scheme "block": y is cut into blocks of length `block` which are permuted; "shift": y is circularly shifted
    by a random lag in [block, n − block]. p = (1 + #{null >= observed}) / (n_perm + 1) (one-sided).
    """
    xa, ya = _pair(x, y)
    n = xa.shape[0]
    b = default_block(n) if block is None else max(1, int(block))
    if scheme not in ("block", "shift"):
        raise MIInputError("scheme must be 'block' or 'shift'")
    if scheme == "shift" and n <= 2 * b:
        raise MIInputError("shift scheme: the sample is shorter than two blocks")
    rng = np.random.default_rng(seed)
    obs = float(stat(xa, ya))
    null = np.empty(n_perm)
    for i in range(n_perm):
        if scheme == "block":
            perm = block_permutation(n, b, rng)
        else:
            perm = (np.arange(n) + int(rng.integers(b, n - b + 1))) % n
        null[i] = float(stat(xa, ya[perm]))
    p = (1.0 + float(np.sum(null >= obs))) / (n_perm + 1.0)
    return {"observed": obs, "null_mean": float(null.mean()), "null_sd": float(null.std(ddof=1)) if n_perm > 1
            else float("nan"), "p_value": p, "n_perm": float(n_perm), "block": float(b), "null": null}


# ── the main entry point ────────────────────────────────────────────────────────────────────────────
MIN_BATCH = 100  # smallest window on which KSG (k = 5) is used


def default_blocks(n: int, theiler: int = 0) -> int:
    """Number of contiguous batches: about one per 1000 samples, between 4 and 12, each >= MIN_BATCH + 2w."""
    g = min(12, max(4, n // 1000))
    while g > 2 and n // g < MIN_BATCH + 2 * theiler:
        g -= 1
    return g


def batch_estimates(
    x, y, n_blocks: int, *, k: int = 5, theiler: int = 0, seed: int = DEFAULT_SEED
) -> Dict[str, np.ndarray]:
    """
    KSG on `n_blocks` contiguous batches. For batch g: `mi[g]` on the true pairs, `null[g]` on the pairs
    (x of batch g, y of batch g+1): the same serial structures with the dependence between them broken, i.e. the
    value the estimator takes under independence at that sample size. `diff = mi − null` is centred at the local
    information of the batch.
    """
    xa, ya = _pair(x, y)
    n = xa.shape[0]
    g = int(n_blocks)
    w = n // g if g > 0 else 0
    if g < 2 or w <= k + 2 * theiler + 1:
        raise MIInputError(f"batch_estimates: {n} samples cannot be cut into {g} batches for k = {k}, w = {theiler}")
    mi_g, null_g = np.empty(g), np.empty(g)
    for i in range(g):
        j = (i + 1) % g
        xs = xa[i * w: (i + 1) * w]
        mi_g[i] = ksg_mi(xs, ya[i * w: (i + 1) * w], k, theiler=theiler, seed=seed)
        null_g[i] = ksg_mi(xs, ya[j * w: (j + 1) * w], k, theiler=theiler, seed=seed)
    return {"mi": mi_g, "null": null_g, "diff": mi_g - null_g, "size": np.full(g, w)}


def estimate_mi(
    x,
    y,
    *,
    method: str = "ksg",
    k: int = 5,
    n_blocks: Optional[int] = None,
    theiler="auto",
    n_perm: int = 100,
    B: int = 500,
    level: float = 0.95,
    seed: int = DEFAULT_SEED,
) -> Dict[str, float]:
    """
    I(X;Y) in nats with an interval built on blocks, a block-permutation test and the null bias removed.

    method "ksg" (default)
        pooled   mi_raw = KSG on the whole sample (Theiler window `theiler`, "auto" = from the autocorrelations);
                 bias = mean of the estimator over `n_perm` circular shifts of y (serial structure of both series
                 intact, dependence broken); mi = mi_raw − bias; p_value from the same shifts.
        blocks   the sample is cut into `n_blocks` contiguous batches (default_blocks). se = sd(batch estimates)
                 / sqrt(G) (the variance of KSG scales like 1/n); [lo, hi] = mi -+ t_{G−1} se, clipped at 0.
        local    mi_local = mean over the batches of (estimate − cross-batch null): the AVERAGE LOCAL information
                 (Prop. 3.6: the pooled figure under-estimates it when one marginal is stationary), with its own
                 Student interval [lo_local, hi_local].
        The block bootstrap of the LOCAL TERMS (se_local_terms) is reported for the record only: it ignores the
        dependence between the local terms of neighbouring points and is too small (ratio ~0.75–0.85 to the true
        standard error on Gaussian data, see the tests); resampling the points themselves is not valid for a
        nearest-neighbour estimator (duplicates).
    method "gaussian"
        Gaussian copula (a lower bound of the information): circular block bootstrap of the pairs, basic interval.
    """
    xa, ya = _pair(x, y)
    n = xa.shape[0]
    q_lo = (1.0 - level) / 2.0
    out: Dict[str, float] = {"method": method, "n": float(n), "k": float(k)}
    if method == "ksg":
        w = auto_theiler(xa, ya) if theiler == "auto" else int(theiler)
        g = default_blocks(n, w) if n_blocks is None else int(n_blocks)
        if n < 2 * (MIN_BATCH + 2 * w) or n // g <= k + 2 * w + 1:
            raise MIInputError(f"estimate_mi: {n} samples are too few for KSG with a Theiler window of {w}")
        iota = ksg_local(xa, ya, k, theiler=w, seed=seed)
        raw = float(iota.mean())
        bt = batch_estimates(xa, ya, g, k=k, theiler=w, seed=seed)
        se = float(bt["mi"].std(ddof=1) / math.sqrt(g))
        tq = float(student_t.ppf(1.0 - q_lo, g - 1))
        d = bt["diff"]
        se_loc = float(d.std(ddof=1) / math.sqrt(g))

        def stat(u: np.ndarray, v: np.ndarray) -> float:
            return ksg_mi(u, v, k, theiler=w, seed=seed)

        block = max(default_block(n), 2 * w + 1)
        out.update(theiler=float(w), n_blocks=float(g), mi_local=float(d.mean()), se_local=se_loc,
                   lo_local=max(float(d.mean()) - tq * se_loc, 0.0), hi_local=max(float(d.mean()) + tq * se_loc, 0.0),
                   se_local_terms=block_bootstrap_mean(iota, block=block, B=B, seed=seed, level=level)["se"])
        analytic_bias = 0.0  # KSG is centred at 0 under independence; the batch nulls are too noisy to subtract
    elif method == "gaussian":
        gm = gaussian_mi(xa, ya, seed=seed)
        raw, analytic_bias = gm["mi"], gm["bias"]
        block = default_block(n)
        rng = np.random.default_rng(seed)
        xs, ys = normal_scores(xa, seed=seed), normal_scores(ya, seed=seed + 1)
        reps = np.empty(B)
        for i in range(B):
            idx = circular_block_indices(n, block, rng)
            reps[i] = gaussian_mi(xs[idx], ys[idx], copula=False)["mi"]
        qs = np.quantile(reps, [q_lo, 1.0 - q_lo])
        se = float(reps.std(ddof=1))
        tq = None
        basic = (2.0 * raw - float(qs[1]), 2.0 * raw - float(qs[0]))

        def stat(u: np.ndarray, v: np.ndarray) -> float:
            return gaussian_mi(u, v, seed=seed)["mi"]
    else:
        raise MIInputError("method must be 'ksg' or 'gaussian'")
    if n_perm > 0 and n > 2 * block:
        null = permutation_null(stat, xa, ya, n_perm=n_perm, block=block, scheme="shift", seed=seed + 7)
        bias, p = float(null["null_mean"]), float(null["p_value"])
        bias_se = float(null["null_sd"]) / math.sqrt(n_perm) if n_perm > 1 else 0.0
    else:
        bias, p, bias_se = analytic_bias, float("nan"), 0.0
    point = raw - bias
    if tq is not None:  # KSG: Student interval over the batches; the noise of the estimated bias is added
        se = math.sqrt(se * se + bias_se * bias_se)
        lo, hi = point - tq * se, point + tq * se
    else:  # Gaussian copula: the basic interval already removes the plug-in bias
        lo, hi = basic
        point = max(point, 0.0)
    out.update(mi_raw=raw, bias=bias, mi=point, lo=max(lo, 0.0), hi=max(hi, 0.0), se=se, mde=mde(se), p_value=p,
               block=float(block))
    return out


# ── local in time ───────────────────────────────────────────────────────────────────────────────────
def windowed_mi(
    x, y, window: int, *, step: Optional[int] = None, k: int = 5, theiler: int = 0, null: bool = True,
    seed: int = DEFAULT_SEED,
) -> Dict[str, np.ndarray]:
    """
    KSG on consecutive windows of `window` samples (step defaults to the window: disjoint windows): the local
    information I(t). Per window: `mi` (estimator), `null` (the same x window paired with the y of the NEXT
    window start, wrapped: the estimator under independence), `diff = mi − null`, `se` (Newey–West of the local
    terms: a lower bound of the standard error, see `estimate_mi`).
    """
    xa, ya = _pair(x, y)
    n = xa.shape[0]
    w = int(window)
    s = w if step is None else int(step)
    if w <= k + 2 * theiler + 1 or s < 1:
        raise MIInputError("windowed_mi: window too short or step < 1")
    starts = np.arange(0, n - w + 1, s)
    if starts.size == 0:
        raise MIInputError(f"windowed_mi: the sample ({n}) is shorter than one window ({w})")
    mi_w, se = np.empty(starts.size), np.empty(starts.size)
    nul = np.full(starts.size, np.nan)
    for i, a0 in enumerate(starts):
        xs = xa[a0: a0 + w]
        iota = ksg_local(xs, ya[a0: a0 + w], k, theiler=theiler, seed=seed)
        mi_w[i], se[i] = float(iota.mean()), newey_west_se(iota)
        if null and starts.size > 1:
            b0 = starts[(i + 1) % starts.size]
            nul[i] = ksg_mi(xs, ya[b0: b0 + w], k, theiler=theiler, seed=seed)
    return {"start": starts, "end": starts + w, "mi": mi_w, "null": nul, "diff": mi_w - nul, "se": se,
            "n": np.full(starts.size, w)}


def local_average_mi(
    x, y, window: int, *, k: int = 5, theiler: int = 0, level: float = 0.95, seed: int = DEFAULT_SEED
) -> Dict[str, float]:
    """
    Average local information (1/n) sum_t I_t: mean over disjoint windows of (estimate − cross-window null), with
    a Student interval over the windows (the windows are the blocks). Needs at least two windows.
    """
    w = windowed_mi(x, y, window, k=k, theiler=theiler, seed=seed)
    d = w["diff"]
    if d.size < 2:
        raise MIInputError("local_average_mi: at least two windows are needed")
    mean, se = float(d.mean()), float(d.std(ddof=1) / math.sqrt(d.size))
    q = float(student_t.ppf(0.5 + level / 2.0, d.size - 1))
    return {"mi": mean, "se": se, "lo": max(mean - q * se, 0.0), "hi": max(mean + q * se, 0.0),
            "windows": float(d.size), "window": float(window), "mde": mde(se)}


def adaptive_window_mi(
    x, y, windows: Sequence[int], *, end: Optional[int] = None, kappa: float = 2.0, k: int = 5, theiler: int = 0,
    se_inflation: float = 1.3, seed: int = DEFAULT_SEED,
) -> Dict[str, object]:
    """
    Lepski rule for the CURRENT local information (causal: trailing windows ending at `end`, exclusive).
    Candidates W_1 < W_2 < ...; the choice is the largest W_j such that for every shorter W_i
    |I_j − I_i| <= kappa sqrt(se_i^2 + se_j^2). Short windows: little bias, much variance; the rule keeps
    lengthening the window while the data do not contradict stationarity. The standard errors are the Newey–West
    errors of the local terms times `se_inflation` (they are too small by about that factor, see `estimate_mi`).
    """
    xa, ya = _pair(x, y)
    stop = xa.shape[0] if end is None else int(end)
    ws = sorted({int(w) for w in windows if k + 2 * theiler + 1 < int(w) <= stop})
    if not ws:
        raise MIInputError("adaptive_window_mi: no candidate window fits before `end`")
    est, ses = [], []
    for w in ws:
        iota = ksg_local(xa[stop - w: stop], ya[stop - w: stop], k, theiler=theiler, seed=seed)
        est.append(float(iota.mean()))
        ses.append(se_inflation * newey_west_se(iota))
    chosen = 0
    for j in range(1, len(ws)):
        ok = all(abs(est[j] - est[i]) <= kappa * math.sqrt(ses[i] ** 2 + ses[j] ** 2) for i in range(j))
        if not ok:
            break
        chosen = j
    return {"window": ws[chosen], "mi": est[chosen], "se": ses[chosen], "candidates": ws, "estimates": est,
            "ses": ses}


def kernel_local_terms(iota: Sequence[float], h: float, *, at: Optional[Sequence[float]] = None,
                       causal: bool = True) -> np.ndarray:
    """
    Kernel smoothing in time of local terms: sum_i K((t − i)/h) iota_i / sum_i K, exponential kernel, one-sided
    (causal, default) or two-sided. With POOLED local terms this estimates I_t − D(p_t || p_pooled) when the
    marginals are stationary: a lower bound of the local information, cheap, for diagnostics only.
    """
    v = np.asarray(iota, dtype=float)
    n = v.size
    if h <= 0 or n == 0:
        raise MIInputError("kernel_local_terms: h > 0 and a non-empty series are required")
    t = np.arange(n, dtype=float) if at is None else np.asarray(at, dtype=float)
    out = np.empty(t.size)
    idx = np.arange(n, dtype=float)
    for j, tj in enumerate(t):
        d = tj - idx
        wgt = np.exp(-np.abs(d) / h)
        if causal:
            wgt = np.where(d >= 0, wgt, 0.0)
        tot = wgt.sum()
        out[j] = float(wgt @ v / tot) if tot > 0 else float("nan")
    return out


# ── dimension reduction ─────────────────────────────────────────────────────────────────────────────
def reduce_features(x, y, m: int = 3, *, seed: int = DEFAULT_SEED) -> Dict[str, object]:
    """
    Explicit linear reduction of (n, d) features to at most m coordinates, on the normal scores:
      1. the regression direction of the (first) outcome on the features (all the Gaussian-copula information of a
         scalar outcome lives on it);
      2. the leading principal directions of the features orthogonal to it.
    Returns {"z": (n, m') reduced features, "weights": (d, m'), "kept": m'}. The directions are FITTED on the same
    sample: a test of independence must refit them inside every permutation (see `estimate_mi_reduced`).
    """
    xa, ya = _pair(x, y)
    n, d = xa.shape
    xs = normal_scores(xa, seed=seed)
    ys = normal_scores(ya, seed=seed + 1)[:, 0]
    xs = xs - xs.mean(axis=0)
    m_eff = max(1, min(int(m), d))
    w1, *_ = np.linalg.lstsq(xs, ys - ys.mean(), rcond=None)
    nrm = float(np.linalg.norm(w1))
    cols = []
    if nrm > 1e-12:
        cols.append(w1 / nrm)
    resid = xs if not cols else xs - np.outer(xs @ cols[0], cols[0])
    if len(cols) < m_eff:
        _, s, vt = np.linalg.svd(resid, full_matrices=False)
        for j in range(vt.shape[0]):
            if len(cols) >= m_eff or s[j] <= 1e-10 * max(s[0], 1e-300):
                break
            cols.append(vt[j])
    weights = np.column_stack(cols) if cols else np.zeros((d, 0))
    return {"z": xs @ weights, "weights": weights, "kept": weights.shape[1]}


def estimate_mi_reduced(
    x, y, m: int = 3, *, k: int = 5, n_blocks: Optional[int] = None, theiler="auto", n_perm: int = 100,
    level: float = 0.95, seed: int = DEFAULT_SEED,
) -> Dict[str, float]:
    """
    KSG after `reduce_features`, with the reduction REFITTED inside every permutation (so the p-value and the null
    bias account for the directions having been chosen on the same data). Interval: batches, as in `estimate_mi`
    (the reduction is fitted once on the whole sample: the over-fitting of the direction is in the null bias).
    """
    xa, ya = _pair(x, y)
    n = xa.shape[0]
    red = reduce_features(xa, ya, m, seed=seed)
    z = red["z"]
    w = auto_theiler(z, ya) if theiler == "auto" else int(theiler)
    base = estimate_mi(z, ya, k=k, n_blocks=n_blocks, theiler=w, n_perm=0, level=level, seed=seed)
    block = max(default_block(n), 2 * w + 1)

    def stat(u: np.ndarray, v: np.ndarray) -> float:
        return ksg_mi(reduce_features(u, v, m, seed=seed)["z"], v, k, theiler=w, seed=seed)

    out = dict(base)
    out["method"], out["kept"] = "ksg_reduced", float(red["kept"])
    if n_perm > 0 and n > 2 * block:
        null = permutation_null(stat, xa, ya, n_perm=n_perm, block=block, scheme="shift", seed=seed + 7)
        bias = float(null["null_mean"])
        tq = float(student_t.ppf(0.5 + level / 2.0, int(base["n_blocks"]) - 1))
        point = base["mi_raw"] - bias
        out.update(bias=bias, mi=point, lo=max(point - tq * base["se"], 0.0), hi=max(point + tq * base["se"], 0.0),
                   p_value=float(null["p_value"]))
    return out
