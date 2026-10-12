r"""
preprocessing.py — causal returns, EWMA scale and window features (§3.1).
================================================================================
Pure numpy (no torch). For a price panel
$P\in\mathbb R_{>0}^{T_{raw}\times N}$:

* log-returns $r_{i,t}=\ln(P_{i,t}/P_{i,t-1})$, $t=0,\dots,T-1$;
* the EWMA variance of ``models.rough_volatility.proxies.ewma_standardize``
  ($\lambda=0.94$, burn-in $b=20$): seed $v_{b-1}=\frac1b\sum_{s<b}r_s^2$,
  $v_t=\lambda v_{t-1}+(1-\lambda)r_t^2$ for $t\ge b$, so that

  .. math:: \hat\sigma_t=\sqrt{v_t},\qquad y_{i,t}=r_{i,t}/\hat\sigma_{i,t-1}
            \quad(t\ge b).

  ``ewma_standardize`` only returns $y$; the same recursion is evaluated
  here so that $\hat\sigma$ is available too. It is a sequential
  recursion over dates (preprocessing, outside any minibatch) vectorised
  over assets with exactly the same elementwise operations as the
  reference (``scipy.signal.lfilter`` is not used: it contracts the update
  into a fused multiply-add and differs by one ulp). A test checks $y$
  bit for bit against ``ewma_standardize``;
* the causally standardised log-scale: the window of date $t$ is
  standardised with the rolling mean $m_{i,t}$ and standard deviation
  $s_{i,t}$ (ddof 1) of $\ln\hat\sigma_{i,t-W_\ell+1},\dots,
  \ln\hat\sigma_{i,t}$ ($W_\ell=252$), i.e. statistics known at $t$,
  applied to every lag of the window. A rolling (not expanding) window
  makes the features of a date independent of where the downloaded
  history starts (up to the geometrically vanishing EWMA seed);
* the node input $X_{i,t}\in\mathbb R^{c_0\times P}$, $c_0=2$, $P=21$:
  channel 0 is $y_{i,t-P+1},\dots,y_{i,t}$ and channel 1 is
  $(\ln\hat\sigma_{i,t-\ell}-m_{i,t})/s_{i,t}$ in the same chronological
  order; it uses data up to $t$ only;
* the target $y_{\cdot,t+1}$ and the scale $S_t=\mathrm{diag}(\hat\sigma_t)$
  that maps it back to raw returns, $r_{t+1}=S_ty_{t+1}$.

Samples start at $t_0=b+W_g$ ($W_g=252$) so that the static graph of §3.2
can be estimated on $y_{t_0-W_g},\dots,y_{t_0-1}$, strictly before the
first training day.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from .types import N_INPUT_CHANNELS, NOGPInputError, NOGPParams, read_only


def log_returns(closes: np.ndarray) -> np.ndarray:
    """$r_t=\\ln(P_t/P_{t-1})$ of a (T_raw, N) panel of positive prices."""
    p = np.asarray(closes, dtype=np.float64)
    if p.ndim != 2 or p.shape[0] < 3 or p.shape[1] < 1:
        raise NOGPInputError(f"expected a (T, N) price panel, got {p.shape}")
    if not np.all(np.isfinite(p)) or np.any(p <= 0.0):
        raise NOGPInputError("prices must be finite and > 0")
    lp = np.log(p)
    return lp[1:] - lp[:-1]


def ewma_scale(r: np.ndarray, lam: float = 0.94, burn_in: int = 20
               ) -> Tuple[np.ndarray, np.ndarray]:
    r"""Causal EWMA scale of every column of ``r`` (T, N).

    Returns ``(y, sigma)`` with ``sigma[t]`` $=\hat\sigma_t=\sqrt{v_t}$
    (NaN for $t<b-1$) and ``y[t]`` $=r_t/\hat\sigma_{t-1}$ for $t\ge b$
    (NaN before, and where $\hat\sigma_{t-1}=0$), exactly as
    ``ewma_standardize``.
    """
    r = np.asarray(r, dtype=np.float64)
    if r.ndim == 1:
        r = r[:, None]
    T, N = r.shape
    y = np.full((T, N), np.nan)
    sigma = np.full((T, N), np.nan)
    if T <= burn_in:
        return y, sigma
    # seed: per-column mean along a contiguous axis, the same pairwise
    # summation order as the 1-D reference (axis-0 reductions differ)
    var = np.mean(np.ascontiguousarray(r[:burn_in].T) ** 2, axis=1)
    sigma[burn_in - 1] = np.sqrt(var)
    for t in range(burn_in, T):                 # the reference's operations
        pos = var > 0.0
        with np.errstate(divide="ignore", invalid="ignore"):
            y[t] = np.where(pos, r[t] / np.sqrt(var), np.nan)
        var = lam * var + (1.0 - lam) * r[t] ** 2
        sigma[t] = np.sqrt(var)
    return y, sigma


def rolling_standardize(x: np.ndarray, window: int, start: int
                        ) -> Tuple[np.ndarray, np.ndarray]:
    r"""Causal rolling mean and sd (ddof 1) of ``x[t-window+1..t]``.

    Rows with fewer than ``window`` values since ``start`` are NaN. The
    sums are taken around the column means of the **first** window
    ``x[start:start+window]`` to limit cancellation — every output row
    $t\ge$ ``start + window - 1`` depends on rows $\le t$ only, bit for
    bit (a full-sample centring would leak future values through
    rounding); differences of cumulative sums give every window at once
    (no loop over dates).
    """
    x = np.asarray(x, dtype=np.float64)
    T = x.shape[0]
    mean = np.full_like(x, np.nan)
    sd = np.full_like(x, np.nan)
    if window < 2 or T - start < window:
        return mean, sd
    ref = x[start:start + window].mean(axis=0)
    c = x[start:] - ref
    z = np.zeros((1,) + c.shape[1:])
    s1 = np.concatenate([z, np.cumsum(c, axis=0)])
    s2 = np.concatenate([z, np.cumsum(c * c, axis=0)])
    w1 = s1[window:] - s1[:-window]
    w2 = s2[window:] - s2[:-window]
    m = w1 / window
    var = np.maximum((w2 - w1 * m) / (window - 1.0), 0.0)
    first = start + window - 1
    mean[first:] = ref + m
    sd[first:] = np.sqrt(var)
    return mean, sd


@dataclass(frozen=True, slots=True)
class NOGPDataset:
    r"""Causal features, targets and scales of a price panel (§3.1).

    Arrays indexed by the return axis $t=0..T-1$: ``returns``, ``y``,
    ``sigma``. Arrays indexed by sample $s$ (date ``sample_index[s]``):
    ``X`` (n, N, 2, P), ``target`` $y_{\cdot,t+1}$ (NaN for the last
    sample when $t+1$ is not observed yet) and ``scale`` $\hat\sigma_t$.
    """

    tickers: Tuple[str, ...]
    dates: Tuple[str, ...]
    returns: np.ndarray
    y: np.ndarray
    sigma: np.ndarray
    sample_index: np.ndarray
    X: np.ndarray
    target: np.ndarray
    scale: np.ndarray
    window: int
    graph_window: int
    burn_in: int

    def __post_init__(self) -> None:
        for name in ("returns", "y", "sigma", "X", "target", "scale"):
            object.__setattr__(self, name, read_only(getattr(self, name)))
        object.__setattr__(self, "sample_index",
                           read_only(self.sample_index, np.int64))

    @property
    def n_samples(self) -> int:
        return int(self.sample_index.size)

    @property
    def n_assets(self) -> int:
        return int(self.y.shape[1])

    def sample_dates(self) -> Tuple[str, ...]:
        return tuple(self.dates[t] for t in self.sample_index)

    def has_target(self) -> np.ndarray:
        return np.all(np.isfinite(self.target), axis=1)

    def graph_rows(self, first_sample: int = 0) -> Tuple[int, int]:
        """[start, end) rows of ``y`` strictly before sample ``first``."""
        t0 = int(self.sample_index[first_sample])
        return t0 - self.graph_window, t0


def window_features(y: np.ndarray, sigma: np.ndarray, window: int,
                    sample_index: np.ndarray, burn_in: int,
                    logvol_window: int = 252) -> np.ndarray:
    r"""$X_{i,t}$ for every requested $t$: (n, N, 2, P), causal."""
    T, N = y.shape
    idx = np.asarray(sample_index, dtype=np.int64)
    lo = burn_in - 1 + max(window, logvol_window) - 1
    if idx.size and (idx.min() < lo or idx.max() >= T):
        raise NOGPInputError("sample dates outside the feature range")
    ls = np.log(sigma)
    m, s = rolling_standardize(ls, logvol_window, burn_in - 1)
    yw = sliding_window_view(y, window, axis=0)        # (T-P+1, N, P)
    lw = sliding_window_view(ls, window, axis=0)
    first = idx - (window - 1)
    X = np.empty((idx.size, N, N_INPUT_CHANNELS, window))
    X[:, :, 0, :] = yw[first]
    with np.errstate(divide="ignore", invalid="ignore"):
        X[:, :, 1, :] = (lw[first] - m[idx][:, :, None]) / s[idx][:, :, None]
    return X


def build_dataset(closes: np.ndarray, params: NOGPParams,
                  tickers: Optional[Sequence[str]] = None,
                  dates: Optional[Sequence[str]] = None) -> NOGPDataset:
    r"""Returns, EWMA scale, windows and targets of a (T_raw, N) panel.

    ``dates`` (length $T_{raw}$, ISO strings) label the price rows; the
    return axis carries ``dates[1:]``. Raises ``NOGPInputError`` if the
    history is too short or a scale is not positive.
    """
    p = np.asarray(closes, dtype=np.float64)
    r = log_returns(p)
    T, N = r.shape
    tick = tuple(str(t) for t in (tickers if tickers is not None
                                  else [f"A{i}" for i in range(N)]))
    if len(tick) != N:
        raise NOGPInputError("tickers do not match the columns")
    if dates is None:
        rdates = tuple(str(i) for i in range(1, T + 1))
    else:
        if len(dates) != p.shape[0]:
            raise NOGPInputError("dates do not match the price rows")
        rdates = tuple(str(d) for d in dates[1:])
    b, P, W = params.ewma_burn_in, params.window, params.graph_window
    t_first = b + max(W, params.logvol_window)
    if t_first > T - 1:
        raise NOGPInputError(
            f"need more than {t_first + 1} returns (burn-in {b} + graph "
            f"window {W}), got {T}")
    y, sigma = ewma_scale(r, params.ewma_lambda, b)
    used = sigma[b - 1:]
    if not np.all(np.isfinite(used)) or np.any(used <= 0.0):
        bad = sorted({tick[j] for j in np.argwhere(~(used > 0.0))[:, 1]})
        raise NOGPInputError(f"non-positive EWMA scale for {bad}")
    if not np.all(np.isfinite(y[b:])):
        raise NOGPInputError("non-finite standardised returns")
    idx = np.arange(t_first, T, dtype=np.int64)
    X = window_features(y, sigma, P, idx, b, params.logvol_window)
    if not np.all(np.isfinite(X)):
        raise NOGPInputError("non-finite window features")
    target = np.full((idx.size, N), np.nan)
    target[:-1] = y[idx[:-1] + 1]
    return NOGPDataset(
        tickers=tick, dates=rdates, returns=r, y=y, sigma=sigma,
        sample_index=idx, X=X, target=target, scale=sigma[idx],
        window=P, graph_window=W, burn_in=b)
