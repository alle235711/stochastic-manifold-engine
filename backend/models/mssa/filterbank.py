"""
filterbank.py — projections onto ST-EOFs without materialising T.
================================================================================
For an EOF U_k with channel blocks U_k^(m) (length L) and a panel x (N, M):

    (U_k^T T)_j = sum_m sum_i U_k^(m)(i) x_m(i + j),   j = 0..K-1,

i.e. the valid cross-correlation of x_m with U_k^(m), summed over channels
(the Plaut–Vautard filter-bank view of M-SSA). With n_fft >= N:

    (U_k^T T)_j = irfft( sum_m rfft(x_m) * conj(rfft(U_k^(m))) )[j],

and no wrap-around occurs for j <= K - 1 because i + j <= N - 1 < n_fft.
The channel sum is taken in the frequency domain (einsum "bfm,mfk->bfk"),
so one irfft per (series, component) remains. Cost O(B M N log N +
B M F r) for B series and r components, against O(B r M L K) for the
explicit product.

Used by the Monte Carlo data-basis diagnostic (projection of surrogates on
the data ST-EOFs) and to validate T^T U_k = sigma_k V_k and E_out.
"""

from __future__ import annotations

import numpy as np
import scipy.fft as sfft

from .reconstruction import fft_length
from .types import FloatArray, MSSAInputError


class FilterBank:
    """Precomputed conj(rfft(U_k^(m))) for repeated projections."""

    def __init__(self, U_blocks: np.ndarray, N: int,
                 fft_workers: int = 1) -> None:
        Ub = np.asarray(U_blocks, dtype=np.float64)
        if Ub.ndim != 3:
            raise MSSAInputError(f"U_blocks must be (M, L, r), got "
                                 f"{Ub.shape}")
        self.M, self.L, self.r = Ub.shape
        self.N = int(N)
        if self.L > self.N - 1:
            raise MSSAInputError("L must be <= N - 1")
        self.K = self.N - self.L + 1
        self.n_fft = fft_length(self.N)
        self.workers = int(fft_workers)
        self._Uc = np.conj(sfft.rfft(Ub, n=self.n_fft, axis=1,
                                     workers=self.workers))   # (M, F, r)

    @property
    def n_freq(self) -> int:
        return self.n_fft // 2 + 1

    def bytes_per_series(self) -> int:
        F = self.n_freq
        return 16 * F * self.M + 16 * F * self.r + 8 * self.n_fft * self.r

    def project(self, xs: np.ndarray) -> FloatArray:
        """(B, N, M) or (N, M) -> U^T T, shape (B, K, r) or (K, r)."""
        a = np.asarray(xs, dtype=np.float64)
        single = a.ndim == 2
        if single:
            a = a[None]
        if a.ndim != 3 or a.shape[1:] != (self.N, self.M):
            raise MSSAInputError(f"expected (B, {self.N}, {self.M}), "
                                 f"got {np.asarray(xs).shape}")
        X = sfft.rfft(a, n=self.n_fft, axis=1, workers=self.workers)
        prod = np.einsum("bfm,mfr->bfr", X, self._Uc, optimize=True)
        out = sfft.irfft(prod, n=self.n_fft, axis=1,
                         workers=self.workers)[:, :self.K, :]
        return out[0] if single else out

    def energies(self, xs: np.ndarray) -> FloatArray:
        """||U_k^T T||^2 per series and component: (B, r) or (r,)."""
        p = self.project(xs)
        return np.einsum("...jk,...jk->...k", p, p)
