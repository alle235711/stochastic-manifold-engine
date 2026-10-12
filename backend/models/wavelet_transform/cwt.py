"""
cwt.py — continuous Morlet wavelet transform via FFT (Torrence & Compo 1998).
================================================================================
    W_n(s) = ifft( fft(x_pad) * conj(psihat(s w_k)) )[n]
    psihat(s w) = (2 pi s / dt)^{1/2} psihat0(s w)

Uses numpy's FFT convention (1/N_pad in the inverse). x is demeaned and
zero-padded to N_pad = 2^ceil(log2(2N)) before transforming; the result is
truncated back to n < N. Angular frequencies wrap to negatives for k > N_pad/2
(Nyquist bin k = N_pad/2 kept positive). With this normalisation white noise
has expected power sigma^2 at the interior scales.

Inverse (T&C eq. 11) and total variance (eq. 14) use the two distinct constants
C_delta (reconstruction) and C_energy (energy).
"""

from __future__ import annotations

from typing import Any, Dict, Tuple

import numpy as np

from .morlet import PSI0_ZERO, OMEGA0_DEFAULT, c_delta, c_energy, morlet_ft
from .scales import make_scales, scale_to_period


def _angular_frequencies(n_pad: int, dt: float) -> np.ndarray:
    """ω_k = 2πk/(N_pad δt) for k ≤ N_pad/2, minus 2π/δt for k > N_pad/2."""
    k = np.arange(n_pad)
    omega = 2.0 * np.pi * k / (n_pad * dt)
    omega = np.where(k > n_pad // 2, omega - 2.0 * np.pi / dt, omega)
    return omega


def next_pow2_pad(n: int) -> int:
    """N_pad = 2^⌈log₂(2N)⌉."""
    return 1 << int(np.ceil(np.log2(2 * n)))


def cwt(
    x,
    dt: float = 1.0,
    dj: float = 0.125,
    series_mode: str = "returns",
    omega0: float = OMEGA0_DEFAULT,
    pad_factor: int = 2,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, Dict[str, Any]]:
    """Morlet CWT of a 1-D series.

    series_mode: "returns" uses x as-is; "abs_returns" transforms x -> |x|.
    Returns (W[J+1, N] complex, scales, periods, meta) with meta holding N_pad,
    sigma^2 (ddof=0 of the demeaned series), the mean, and the extended W over
    N_pad ("W_ext") plus the FFT "X" and "omega" for the exact-identity tests.
    """
    x = np.asarray(x, dtype=np.float64)
    if series_mode == "abs_returns":
        x = np.abs(x)
    n = x.size
    mean = float(x.mean())
    xd = x - mean
    sigma2 = float(np.mean(xd ** 2))                       # variance, ddof=0

    n_pad = 1 << int(np.ceil(np.log2(pad_factor * n)))
    xpad = np.zeros(n_pad, dtype=np.float64)
    xpad[:n] = xd
    big_x = np.fft.fft(xpad)
    omega = _angular_frequencies(n_pad, dt)

    scales = make_scales(n, dt, dj, omega0)
    j1 = scales.size
    w_ext = np.empty((j1, n_pad), dtype=np.complex128)
    for i, s in enumerate(scales):
        psi_hat = np.sqrt(2.0 * np.pi * s / dt) * morlet_ft(s * omega, omega0)
        w_ext[i] = np.fft.ifft(big_x * np.conj(psi_hat))
    big_w = w_ext[:, :n]

    periods = scale_to_period(scales, omega0)
    meta = {
        "N": n, "N_pad": n_pad, "sigma2": sigma2, "mean": mean,
        "dt": dt, "dj": dj, "omega0": omega0, "series_mode": series_mode,
        "W_ext": w_ext, "X": big_x, "omega": omega,
    }
    return big_w, scales, periods, meta


def icwt(big_w, scales, dt: float = 1.0, dj: float = 0.125,
         omega0: float = OMEGA0_DEFAULT) -> np.ndarray:
    """x_n = (dj dt^{1/2}/(C_delta psi0(0))) sum_j Re W_n(s_j)/s_j^{1/2}."""
    big_w = np.asarray(big_w, dtype=np.complex128)
    scales = np.asarray(scales, dtype=np.float64)
    pref = dj * np.sqrt(dt) / (c_delta(omega0) * PSI0_ZERO)
    contrib = np.real(big_w) / np.sqrt(scales)[:, None]
    return pref * contrib.sum(axis=0)


def wavelet_variance(big_w, scales, dt: float = 1.0, dj: float = 0.125,
                     omega0: float = OMEGA0_DEFAULT) -> float:
    """Total variance (dj dt/(C_energy N)) sum_n sum_j |W_n(s_j)|^2/s_j."""
    big_w = np.asarray(big_w, dtype=np.complex128)
    scales = np.asarray(scales, dtype=np.float64)
    n = big_w.shape[1]
    power = (np.abs(big_w) ** 2) / scales[:, None]
    return float(dj * dt / (c_energy(omega0) * n) * power.sum())
