"""
fgn.py — discrete fractional Gaussian noise: spectral density and an exact
Davies-Harte generator.
================================================================================
Spectral density of unit-variance discrete fGn, in the convention
gamma(k) = (1/2 pi) INT_{-pi}^{pi} S(lam) e^{i k lam} dlam:

    S_H(lam) = 2 sin(pi H) Gamma(2H+1) (1 - cos lam)
               * sum_{k in Z} |lam + 2 pi k|^{-2H-1}

The lattice sum is evaluated EXACTLY with the Hurwitz zeta function: for
u = |lam| / 2 pi in (0, 1/2],

    sum_k |lam + 2 pi k|^{-a} = (2 pi)^{-a} [zeta(a, u) + zeta(a, 1 - u)].

This replaces the K = 400 truncation + midpoint tail correction of the
original specification (approved deviation): the truncation leaves a
lam-dependent error (4.5e-10 relative at H = 1/2), and a grid-mean
normalisation either breaks the white-noise identity at H = 1/2 (S(0) = 0
counted in the mean: 1/(N_pad - 1)) or the fine-grid autocovariance at
H <= 1/2 (mean taken over non-DC points: 1/M at k = 0). With the exact sum
and the analytic unit-variance constant, S_{1/2} == 1 on every non-DC point
(to ~1e-15), i.e. mean 1 over the non-DC points, and the grid mean is 1 up
to the Riemann error of the cusp at lam = 0 (negligible for H <= 1/2;
~1e-3 at H = 0.7, absorbed in the amplitude A by the estimators because the
Morlet filter vanishes at lam = 0). (1 - cos lam) is evaluated as
2 sin^2(lam/2), identical but free of cancellation. S(0) = 0 by convention.

On the FFT grid lam_k = 2 pi k / N_pad (wrapped to (-pi, pi], the grid of
the wavelet CWT at dt = 1) the spectrum is fgn_spectrum_on_grid().

Autocovariance of unit-variance fGn:
    gamma(k) = 1/2 (|k+1|^{2H} - 2|k|^{2H} + |k-1|^{2H}).

Davies-Harte: circulant embedding of size 2n of gamma(0..n); its eigenvalues
must be non-negative (checked to -1e-10) and the samples have EXACTLY the
fGn covariance. For H > 1/2 the circulant eigenvalues, not the sampled
density, are the exact spectral object on a finite grid.
"""

from __future__ import annotations

from typing import Optional

import numpy as np
from scipy.special import gamma as gamma_fn
from scipy.special import zeta

EIG_TOL = 1e-10


def fft_grid(n_pad: int) -> np.ndarray:
    """lam_k = 2 pi k / N_pad, minus 2 pi for k > N_pad/2 (CWT grid, dt=1)."""
    k = np.arange(n_pad)
    lam = 2.0 * np.pi * k / n_pad
    return np.where(k > n_pad // 2, lam - 2.0 * np.pi, lam)


def fgn_spectrum(lam, hurst) -> np.ndarray:
    """Unit-variance fGn spectral density S_H(lam), with S(0) = 0.

    hurst may be a scalar (result shaped like lam, raveled) or a 1-D array
    (result shaped (len(hurst), len(lam))). S is 2 pi-periodic and even, so
    lam is folded into [0, pi] and each distinct value is evaluated once.
    """
    scalar_h = np.ndim(hurst) == 0
    hs = np.atleast_1d(np.asarray(hurst, dtype=np.float64))
    if np.any((hs <= 0.0) | (hs >= 1.0)):
        raise ValueError("H must lie in (0, 1)")
    lam = np.asarray(lam, dtype=np.float64).ravel()
    folded = np.abs(np.mod(lam + np.pi, 2.0 * np.pi) - np.pi)
    uniq, inv = np.unique(folded, return_inverse=True)

    expo = (2.0 * hs + 1.0)[:, None]
    const = (2.0 * np.sin(np.pi * hs) * gamma_fn(2.0 * hs + 1.0))[:, None]
    out_u = np.zeros((hs.size, uniq.size))
    pos = uniq > 0.0
    u = uniq[pos][None, :] / (2.0 * np.pi)
    lattice = (2.0 * np.pi) ** (-expo) * (zeta(expo, u) + zeta(expo, 1.0 - u))
    out_u[:, pos] = const * 2.0 * np.sin(np.pi * u) ** 2 * lattice
    out = out_u[:, inv]
    return out[0] if scalar_h else out


def fgn_spectrum_on_grid(n_pad: int, hurst) -> np.ndarray:
    """S_H on the N_pad FFT grid (unit variance, S(0) = 0)."""
    return fgn_spectrum(fft_grid(n_pad), hurst)


def fgn_autocov(k, hurst: float) -> np.ndarray:
    """gamma(k) = 1/2 (|k+1|^{2H} - 2|k|^{2H} + |k-1|^{2H})."""
    k = np.abs(np.asarray(k, dtype=np.float64))
    h2 = 2.0 * float(hurst)
    return 0.5 * (np.abs(k + 1.0) ** h2 - 2.0 * k ** h2
                  + np.abs(k - 1.0) ** h2)


def circulant_eigenvalues(n: int, hurst: float) -> np.ndarray:
    """Eigenvalues of the size-2n circulant embedding of gamma(0..n)."""
    g = fgn_autocov(np.arange(n + 1), hurst)
    row = np.concatenate([g, g[-2:0:-1]])
    eig = np.real(np.fft.fft(row))
    if eig.min() < -EIG_TOL:
        raise ValueError(
            f"circulant embedding not PSD: min eigenvalue {eig.min():.3e}")
    return np.clip(eig, 0.0, None)


def davies_harte(n: int, hurst: float, rng=None,
                 size: Optional[int] = None) -> np.ndarray:
    """Exact unit-variance fGn of length n (shape (size, n) if size given).

    X = FFT(sqrt(eig/M) xi) with xi complex standard normal (E|xi|^2 = 1);
    Re X has covariance gamma/2, so sqrt(2) Re X[:n] is exact fGn.
    """
    rng = np.random.default_rng(rng)
    eig = circulant_eigenvalues(int(n), hurst)
    m = eig.size
    reps = 1 if size is None else int(size)
    xi = (rng.standard_normal((reps, m))
          + 1j * rng.standard_normal((reps, m))) / np.sqrt(2.0)
    x = np.fft.fft(np.sqrt(eig / m)[None, :] * xi, axis=1)
    out = np.sqrt(2.0) * np.real(x[:, :n])
    return out[0] if size is None else out
