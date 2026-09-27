"""
morlet.py — Morlet wavelet (omega0 = 6) in time/Fourier domains + constants.
================================================================================
Torrence & Compo (1998). Analytic Morlet:

    psi0(eta)  = pi^-1/4 e^{i w0 eta} e^{-eta^2/2}
    psihat0(w) = pi^-1/4 H(w) e^{-(w-w0)^2/2},  H(w)=1 (w>0), H(w)=0 (w<=0)

The Morlet is NOT exactly admissible: psihat0(0) = pi^-1/4 e^{-w0^2/2}
~ 1.1e-8, not 0. The zero-frequency leakage is annihilated two ways here:
the Heaviside H(0)=0 zeroes the DC filter tap, and the CWT removes the series
mean before transforming. So the reconstruction/energy identities hold to
machine precision despite the non-admissibility.

Fourier factor lam_F = 4 pi / (w0 + sqrt(2 + w0^2)) ~ 1.0330, so the period is
P(s) = lam_F * s.

Reconstruction/energy constants — TWO of them (they differ by ~1.6%, so the
single T&C compromise 0.776 is NOT used):

    C_delta  = (sqrt(2 pi) / (2 ln2)) * INT e^{-(u-w0)^2/2}/u du  ~ 0.77844
    C_energy = (sqrt(pi) / ln2)       * INT e^{-(u-w0)^2}/u du    ~ 0.76636

Both integrals run over [0.5, w0+10], NOT from 0: the non-admissible Morlet
makes INT_0^inf diverge logarithmically at u->0, but the contribution below
u=0.5 is < 1e-6 relative, so the truncated integral is the physically correct
(mean-removed) constant.
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np
from scipy.integrate import quad

OMEGA0_DEFAULT = 6.0
PSI0_ZERO = float(np.pi ** -0.25)      # psi0(0) = pi^-1/4
E_FOLDING = float(np.sqrt(2.0))        # COI e-folding time = sqrt(2)*s
GAMMA = 2.32                           # decorrelation length (global-spectrum)
DELTA_J0 = 0.60                        # scale-avg decorrelation (band dof)
CDELTA_TC = 0.776                      # T&C single compromise (reference only)

_QUAD_LO = 0.5


def fourier_factor(omega0: float = OMEGA0_DEFAULT) -> float:
    """lam_F such that period = lam_F * scale."""
    return 4.0 * np.pi / (omega0 + np.sqrt(2.0 + omega0 ** 2))


def morlet_ft(omega, omega0: float = OMEGA0_DEFAULT) -> np.ndarray:
    """psihat0(w) — analytic (one-sided): zero for w <= 0 (H(0)=0)."""
    omega = np.asarray(omega, dtype=np.float64)
    out = (np.pi ** -0.25) * np.exp(-0.5 * (omega - omega0) ** 2)
    return np.where(omega > 0.0, out, 0.0)


def morlet_time(eta, omega0: float = OMEGA0_DEFAULT) -> np.ndarray:
    """psi0(eta) in the time domain (complex)."""
    eta = np.asarray(eta, dtype=np.complex128)
    return (np.pi ** -0.25) * np.exp(1j * omega0 * eta) * np.exp(
        -0.5 * eta ** 2)


@lru_cache(maxsize=16)
def c_delta(omega0: float = OMEGA0_DEFAULT) -> float:
    """Reconstruction constant C_delta (quadrature on [0.5, w0+10])."""
    val, _ = quad(lambda u: np.exp(-0.5 * (u - omega0) ** 2) / u,
                  _QUAD_LO, omega0 + 10.0)
    return float((np.sqrt(2.0 * np.pi) / (2.0 * np.log(2.0))) * val)


@lru_cache(maxsize=16)
def c_energy(omega0: float = OMEGA0_DEFAULT) -> float:
    """Energy/variance constant C_energy (quadrature on [0.5, w0+10])."""
    val, _ = quad(lambda u: np.exp(-(u - omega0) ** 2) / u,
                  _QUAD_LO, omega0 + 10.0)
    return float((np.sqrt(np.pi) / np.log(2.0)) * val)
