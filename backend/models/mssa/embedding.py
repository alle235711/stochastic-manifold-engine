"""
embedding.py — block trajectory (Hankel) matrix, Broomhead–King stacking.
================================================================================
For a standardized panel x in R^{N x M} and a window 2 <= L <= N - 1,
K = N - L + 1, the Hankel block of channel m is

    X^(m)[i, j] = x_m(i + j),      0 <= i < L, 0 <= j < K,

and the block trajectory matrix stacks the blocks vertically:

    T = [X^(1); ...; X^(M)]  in R^{ML x K}.

Column j is the multichannel lagged vector ending at time j + L - 1, so it
only uses x(j), ..., x(j + L - 1) (column-wise causality).

Implementation: sliding_window_view (zero copy, shape (K, M, L)) ->
transpose(1, 2, 0) -> reshape(M*L, K): exactly one materialisation,
C-contiguous float64. Cost O(MLK) time and memory.

The Hankel weights w_n = #{(i, j): i + j = n} = min(n + 1, L, K, N - n)
are the multiplicities of x(n) in each block; ||X^(m)||_F^2 equals
sum_n w_n x_m(n)^2.
"""

from __future__ import annotations

from typing import Tuple

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from .types import FloatArray, MSSAInputError, MSSAResourceError

_F8 = 8


def as_panel(x: np.ndarray) -> FloatArray:
    """(N,) or (N, M) -> C-contiguous float64 (N, M)."""
    a = np.asarray(x, dtype=np.float64)
    if a.ndim == 1:
        a = a[:, None]
    if a.ndim != 2:
        raise MSSAInputError(f"expected a 1-D or 2-D panel, got {a.ndim}-D")
    return np.ascontiguousarray(a)


def dimensions(N: int, L: int, min_K: int = 2) -> Tuple[int, int]:
    """Validate the window and return (L, K).

    The analysis embedding needs 2 <= L <= N - 1 (K >= 2, min_K = 2); the
    break test window only needs K >= 1 (N_T >= L, min_K = 1).
    """
    if not isinstance(L, (int, np.integer)) or isinstance(L, bool):
        raise MSSAInputError(f"L must be an int, got {L!r}")
    hi = N - min_K + 1
    if L < 2 or L > hi:
        raise MSSAInputError(
            f"window length L = {L} must satisfy 2 <= L <= {hi} "
            f"(N = {N}, K >= {min_K})")
    return int(L), int(N - L + 1)


def trajectory_bytes(M: int, L: int, K: int) -> int:
    return _F8 * M * L * K


def check_budget(nbytes: int, max_bytes: int, what: str) -> None:
    if nbytes > max_bytes:
        raise MSSAResourceError(
            f"{what} needs {nbytes / 2**20:.1f} MiB > max_bytes = "
            f"{max_bytes / 2**20:.1f} MiB")


def trajectory_matrix(x: np.ndarray, L: int,
                      max_bytes: int | None = None) -> FloatArray:
    """Block trajectory matrix T (ML x K) of the panel x (N x M)."""
    xp = as_panel(x)
    N, M = xp.shape
    L, K = dimensions(N, L)
    if max_bytes is not None:
        check_budget(trajectory_bytes(M, L, K), max_bytes,
                     "trajectory matrix")
    win = sliding_window_view(xp, L, axis=0)            # (K, M, L), view
    T = win.transpose(1, 2, 0).reshape(M * L, K)        # one copy
    return np.ascontiguousarray(T)


def trajectory_stack(xs: np.ndarray, L: int, min_K: int = 2) -> FloatArray:
    """Batched trajectory matrices: (B, N, M) -> (B, ML, K), one copy."""
    a = np.asarray(xs, dtype=np.float64)
    if a.ndim != 3:
        raise MSSAInputError(f"expected (B, N, M), got shape {a.shape}")
    B, N, M = a.shape
    L, K = dimensions(N, L, min_K)
    win = sliding_window_view(a, L, axis=1)             # (B, K, M, L)
    T = win.transpose(0, 2, 3, 1).reshape(B, M * L, K)
    return np.ascontiguousarray(T)


def hankel_weights(N: int, L: int) -> FloatArray:
    """w_n = min(n + 1, L, K, N - n), n = 0..N-1 (float64)."""
    L, K = dimensions(N, L)
    n = np.arange(N, dtype=np.int64)
    w = np.minimum(np.minimum(n + 1, N - n), min(L, K))
    return w.astype(np.float64)


def block_energy(x: np.ndarray, L: int) -> FloatArray:
    """||X^(m)||_F^2 = sum_n w_n x_m(n)^2 for every channel, shape (M,)."""
    xp = as_panel(x)
    w = hankel_weights(xp.shape[0], L)
    return np.einsum("n,nm,nm->m", w, xp, xp)
