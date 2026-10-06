"""
reconstruction.py — grouping, diagonal averaging (Hankelization), w-corr.
================================================================================
For a group I of eigentriples, T_I = sum_{k in I} sigma_k U_k V_k^T is split
into the M blocks Y^(m) (L x K) and diagonally averaged:

    x~_m(n) = (1 / w_n) sum_{i + j = n} Y^(m)[i, j],
    w_n = min(n + 1, L, K, N - n),  n = 0..N-1.

Production path (vectorised, no loop over anti-diagonals, no np.add.at):
for a rank-one term the anti-diagonal sums are the full linear convolution

    sum_{i + j = n} U_k^(m)(i) V_k(j) = (U_k^(m) * V_k)(n),

computed in batch with real FFTs of length n_fft = next_fast_len(N) >=
L + K - 1 = N (no wrap-around). For a group the products
sigma_k U^_k V^_k are summed in the frequency domain BEFORE the inverse
transform, so a group costs one irfft per channel.

Completeness: the sum of all d elementary reconstructed components equals x
to machine precision.

w-correlation (multichannel): <a, b>_w = sum_m sum_n w_n a_m(n) b_m(n),
rho_w(i, j) = <RC_i, RC_j>_w / (||RC_i||_w ||RC_j||_w).

Closed forms (V orthonormal):
    zeta_m = sum_{k in S} sigma_k^2 ||U_k^(m)||^2 / ||X^(m)||_F^2
    l_m    = M ||U_1^(m)||^2           (mean 1 over the channels)

Costs: group O(M r N log N); elementary O(M r N log N) time and
O(M N r) memory, chunked over components by max_bytes.
"""

from __future__ import annotations

from typing import Iterator, Optional, Sequence, Tuple

import numpy as np
import scipy.fft as sfft
from numpy.lib.stride_tricks import as_strided

from .embedding import block_energy, check_budget, hankel_weights
from .types import FloatArray, MSSADecomposition, MSSAInputError, MIB


def fft_length(N: int) -> int:
    """Smallest fast real-FFT length >= N (= L + K - 1)."""
    return int(sfft.next_fast_len(int(N), real=True))


def _component_chunks(idx: np.ndarray, per_comp: int,
                      max_bytes: int) -> Iterator[np.ndarray]:
    rc = max(1, int(max_bytes // max(2 * per_comp, 1)))
    for a in range(0, idx.size, rc):
        yield idx[a:a + rc]


def _per_component_bytes(M: int, N: int, n_fft: int) -> int:
    F = n_fft // 2 + 1
    return M * F * 16 + F * 16 + 2 * M * n_fft * 8 + M * N * 8


def group_reconstruction(dec: MSSADecomposition, idx: Sequence[int],
                         fft_workers: int = 1,
                         max_bytes: int = 128 * MIB) -> FloatArray:
    """Diagonal averaging of sum_{k in idx} sigma_k U_k V_k^T, (M, N)."""
    M, L, N = dec.M, dec.L, dec.N
    ix = np.asarray(sorted(set(int(i) for i in idx)), dtype=np.int64)
    if ix.size == 0:
        return np.zeros((M, N))
    if ix[0] < 0 or ix[-1] >= dec.d:
        raise MSSAInputError(f"component index out of range [0, {dec.d})")
    n_fft = fft_length(N)
    Ub = dec.U_blocks()
    acc = np.zeros((M, n_fft // 2 + 1), dtype=np.complex128)
    for ch in _component_chunks(ix, _per_component_bytes(M, N, n_fft),
                                max_bytes):
        Uh = sfft.rfft(Ub[:, :, ch], n=n_fft, axis=1, workers=fft_workers)
        Vh = sfft.rfft(dec.V[:, ch] * dec.singular_values[ch], n=n_fft,
                       axis=0, workers=fft_workers)
        acc += np.einsum("mfr,fr->mf", Uh, Vh, optimize=True)
    out = sfft.irfft(acc, n=n_fft, axis=1, workers=fft_workers)[:, :N]
    return out / hankel_weights(N, L)[None, :]


def elementary_reconstruction(dec: MSSADecomposition, idx: Sequence[int],
                              fft_workers: int = 1,
                              max_bytes: int = 128 * MIB) -> FloatArray:
    """Elementary reconstructed components RC_k, shape (M, N, len(idx))."""
    M, L, N = dec.M, dec.L, dec.N
    ix = np.asarray([int(i) for i in idx], dtype=np.int64)
    if ix.size and (ix.min() < 0 or ix.max() >= dec.d):
        raise MSSAInputError(f"component index out of range [0, {dec.d})")
    check_budget(8 * M * N * max(ix.size, 1), max_bytes,
                 "elementary reconstructed components")
    n_fft = fft_length(N)
    w = hankel_weights(N, L)
    Ub = dec.U_blocks()
    out = np.empty((M, N, ix.size))
    pos = 0
    for ch in _component_chunks(ix, _per_component_bytes(M, N, n_fft),
                                max_bytes):
        Uh = sfft.rfft(Ub[:, :, ch], n=n_fft, axis=1, workers=fft_workers)
        Vh = sfft.rfft(dec.V[:, ch] * dec.singular_values[ch], n=n_fft,
                       axis=0, workers=fft_workers)
        rc = sfft.irfft(Uh * Vh[None, :, :], n=n_fft, axis=1,
                        workers=fft_workers)[:, :N, :]
        out[:, :, pos:pos + ch.size] = rc / w[None, :, None]
        pos += ch.size
    return out


def hankelize(Y: np.ndarray, M: int, L: int,
              max_bytes: int = 128 * MIB) -> FloatArray:
    """General diagonal averaging of Y (ML x K) -> (M, N), vectorised.

    Skew-stride construction: Z (M, L, N) zero, W = Z viewed with row
    stride N + 1 so that W[m, i, j] is Z[m, i, i + j]; W = Y; the column
    sums of Z are the anti-diagonal sums. No loop, no np.add.at.
    """
    Y = np.asarray(Y, dtype=np.float64)
    if Y.ndim != 2 or Y.shape[0] != M * L:
        raise MSSAInputError(f"Y must be ({M * L}, K), got {Y.shape}")
    K = Y.shape[1]
    N = L + K - 1
    check_budget(8 * M * L * N, max_bytes, "hankelize buffer")
    Z = np.zeros((M, L, N))
    s = Z.itemsize
    W = as_strided(Z, shape=(M, L, K), strides=(L * N * s, (N + 1) * s, s),
                   writeable=True)
    W[...] = Y.reshape(M, L, K)
    return Z.sum(axis=1) / hankel_weights(N, L)[None, :]


def w_inner(a: np.ndarray, b: np.ndarray, w: np.ndarray) -> float:
    """<a, b>_w = sum_m sum_n w_n a_m(n) b_m(n) for (M, N) arrays."""
    return float(np.einsum("mn,n,mn->", a, w, b, optimize=True))


def wcorr_matrix(rc: np.ndarray, w: np.ndarray) -> FloatArray:
    """rho_w over the components of rc (M, N, r) -> (r, r)."""
    G = np.einsum("mnk,n,mnl->kl", rc, w, rc, optimize=True)
    nrm = np.sqrt(np.clip(np.diag(G), 0.0, None))
    with np.errstate(divide="ignore", invalid="ignore"):
        rho = G / np.outer(nrm, nrm)
    rho[~np.isfinite(rho)] = np.nan
    return rho


def adjacent_wcorr(dec: MSSADecomposition, n: int, fft_workers: int = 1,
                   max_bytes: int = 128 * MIB) -> FloatArray:
    """rho_w(k, k + 1) for k = 0..n-2, chunked with one-component overlap."""
    n = int(min(n, dec.d))
    if n < 2:
        return np.zeros(0)
    M, N = dec.M, dec.N
    w = hankel_weights(N, dec.L)
    per = 8 * M * N + _per_component_bytes(M, N, fft_length(N))
    step = max(2, int(max_bytes // max(2 * per, 1)))
    out = np.empty(n - 1)
    prev: Optional[np.ndarray] = None
    start = 0
    while start < n:
        stop = min(n, start + step)
        rc = elementary_reconstruction(dec, range(start, stop), fft_workers,
                                       max_bytes)
        if prev is not None:
            rc = np.concatenate([prev[:, :, None], rc], axis=2)
            base = start - 1
        else:
            base = start
        num = np.einsum("mnk,n,mnk->k", rc[:, :, :-1], w, rc[:, :, 1:],
                        optimize=True)
        sq = np.einsum("mnk,n,mnk->k", rc, w, rc, optimize=True)
        den = np.sqrt(np.clip(sq[:-1], 0, None) * np.clip(sq[1:], 0, None))
        with np.errstate(divide="ignore", invalid="ignore"):
            out[base:base + num.size] = np.where(den > 0, num / den, np.nan)
        prev = rc[:, :, -1].copy()
        start = stop
    return out


def block_norms_sq(dec: MSSADecomposition) -> FloatArray:
    """||U_k^(m)||^2, shape (M, d); columns sum to 1 over m."""
    Ub = dec.U_blocks()
    return np.einsum("mlk,mlk->mk", Ub, Ub)


def channel_signal_share(dec: MSSADecomposition, signal: Sequence[int],
                         x: np.ndarray) -> FloatArray:
    """zeta_m in [0, 1]: fraction of ||X^(m)||_F^2 captured by the signal."""
    ix = np.asarray(list(signal), dtype=np.int64)
    num = (block_norms_sq(dec)[:, ix] @ (dec.singular_values[ix] ** 2)
           if ix.size else np.zeros(dec.M))
    den = block_energy(x, dec.L)
    with np.errstate(divide="ignore", invalid="ignore"):
        z = np.where(den > 0, num / den, np.nan)
    return np.clip(z, 0.0, 1.0)


def mode1_loading_rel(dec: MSSADecomposition) -> FloatArray:
    """l_m = M ||U_1^(m)||^2 (mean exactly 1 over the channels)."""
    if dec.d == 0:
        return np.full(dec.M, np.nan)
    return dec.M * block_norms_sq(dec)[:, 0]


def split_blocks(T: np.ndarray, M: int, L: int) -> Tuple[np.ndarray, ...]:
    """The M (L x K) blocks of a stacked matrix (views)."""
    return tuple(T[m * L:(m + 1) * L] for m in range(M))
