"""
preprocessing.py — input validation, transformation and standardization.
================================================================================
Panel P in R_{>0}^{N_raw x M}, rows in strictly increasing time order.

transform:
    log_price   y_m(n) = ln P_m(n)                       (default)
    log_return  y_m(n) = ln P_m(n) - ln P_m(n - 1),       N = N_raw - 1
    level       y = P (identity; tests only)

standardize (mu_m, s_m with ddof = 1 on the analysis window only):
    zscore  x = (y - mu) / s        scale  x = y / s   (mu stored as 0)
    demean  x = y - mu  (s = 1)     none   x = y       (mu = 0, s = 1)

The inverse map is y = mu + s * x. M-SSA is not scale invariant: without
standardization the highest-variance channel dominates the ST-EOFs.

No interpolation: a non-finite value, P <= 0 (log transforms) or a
non-monotone index raise MSSAInputError; channels with zero variance under
zscore / scale raise MSSAInputError listing them (the service drops them).
"""

from __future__ import annotations

from typing import Optional, Sequence, Tuple

import numpy as np

from .types import (FloatArray, MSSAInputError, Preprocessed, Standardize,
                    Transform)

_ZERO_VAR_REL = 1e-12


def validate_index(index: Optional[np.ndarray], n_rows: int) -> None:
    """The time index must be strictly increasing (and match the rows)."""
    if index is None:
        return
    idx = np.asarray(index)
    if idx.shape[0] != n_rows:
        raise MSSAInputError(f"index has {idx.shape[0]} entries for "
                             f"{n_rows} rows")
    if idx.size > 1:
        steps = np.diff(idx)
        ok = steps > np.zeros_like(steps)
        if not bool(np.all(ok)):
            first = int(np.argmin(ok))
            raise MSSAInputError(f"index is not strictly increasing at "
                                 f"row {first + 1}")


def transform_panel(P: np.ndarray, transform: Transform) -> FloatArray:
    """Validate the price panel and apply the transform (N_raw, M) -> y."""
    a = np.asarray(P, dtype=np.float64)
    if a.ndim == 1:
        a = a[:, None]
    if a.ndim != 2 or a.shape[0] < 2 or a.shape[1] < 1:
        raise MSSAInputError(f"expected a (N, M) panel, got {a.shape}")
    if not np.all(np.isfinite(a)):
        bad = np.argwhere(~np.isfinite(a))[0]
        raise MSSAInputError(f"non-finite value at row {bad[0]}, "
                             f"channel {bad[1]}")
    if transform == "level":
        return np.ascontiguousarray(a)
    if np.any(a <= 0):
        bad = np.argwhere(a <= 0)[0]
        raise MSSAInputError(f"non-positive price at row {bad[0]}, "
                             f"channel {bad[1]} (log transform)")
    lp = np.log(a)
    if transform == "log_price":
        return lp
    if transform == "log_return":
        return np.ascontiguousarray(np.diff(lp, axis=0))
    raise MSSAInputError(f"unknown transform {transform!r}")


def standard_stats(y: np.ndarray, mode: Standardize
                   ) -> Tuple[FloatArray, FloatArray]:
    """(mu, s) over the time axis (-2); works on (N, M) and (B, N, M)."""
    a = np.asarray(y, dtype=np.float64)
    shape = a.shape[:-2] + a.shape[-1:]
    if mode == "none":
        return np.zeros(shape), np.ones(shape)
    mean = a.mean(axis=-2)
    if mode == "demean":
        return mean, np.ones(shape)
    sd = a.std(axis=-2, ddof=1)
    if mode == "zscore":
        return mean, sd
    if mode == "scale":
        return np.zeros(shape), sd
    raise MSSAInputError(f"unknown standardize mode {mode!r}")


def zero_variance_channels(y: np.ndarray, s: np.ndarray,
                           mode: Standardize) -> np.ndarray:
    if mode not in ("zscore", "scale"):
        return np.zeros(np.asarray(s).shape, dtype=bool)
    ref = np.maximum(1.0, np.max(np.abs(y), axis=-2))
    return ~(np.isfinite(s) & (s > _ZERO_VAR_REL * ref))


def apply_standard(y: np.ndarray, mu: np.ndarray, s: np.ndarray
                   ) -> FloatArray:
    """(y - mu) / s, broadcasting over the time axis."""
    return (np.asarray(y) - np.expand_dims(mu, -2)) / np.expand_dims(s, -2)


def preprocess(P: np.ndarray, transform: Transform, standardize: Standardize,
               analysis_length: Optional[int] = None,
               channels: Optional[Sequence[str]] = None,
               index: Optional[np.ndarray] = None) -> Preprocessed:
    """Validate, transform, cut to the analysis window, standardize."""
    a = np.asarray(P, dtype=np.float64)
    validate_index(index, a.shape[0] if a.ndim >= 1 else 0)
    y = transform_panel(a, transform)
    if analysis_length is not None:
        if analysis_length > y.shape[0]:
            raise MSSAInputError(
                f"analysis_length = {analysis_length} exceeds the "
                f"{y.shape[0]} available points")
        y = y[-analysis_length:]
    y = np.ascontiguousarray(y)
    mu, s = standard_stats(y, standardize)
    zero = zero_variance_channels(y, s, standardize)
    if np.any(zero):
        names = [str(channels[i]) if channels is not None else str(i)
                 for i in np.flatnonzero(zero)]
        raise MSSAInputError(f"zero-variance channel(s) under "
                             f"{standardize}: {', '.join(names)}")
    x = apply_standard(y, mu, s)
    return Preprocessed(x=x, y=y, mu=mu, scale=s, transform=transform,
                        standardize=standardize)


def preprocess_transformed(y: np.ndarray, standardize: Standardize
                           ) -> Tuple[FloatArray, FloatArray, FloatArray]:
    """Standardize an already-transformed batch (B, N, M) with its own
    statistics (surrogate pipeline); zero variance -> scale 1."""
    mu, s = standard_stats(y, standardize)
    s = np.where(np.isfinite(s) & (s > 0), s, 1.0)
    return apply_standard(y, mu, s), mu, s
