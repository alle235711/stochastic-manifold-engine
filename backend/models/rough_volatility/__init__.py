"""
rough_volatility — Hurst exponents of returns and of log-volatility via the
Morlet CWT of models.wavelet_transform. Pure math, no I/O.

Prices are NEVER modelled as fBM (Rogers 1997): both exponents are estimated
on INCREMENTS — H_ret on log-returns, H_vol on first differences of the
estimated log-volatility (range-based proxy, see proxies.py).
"""

from .proxies import (
    PROXIES, PARKINSON, GARMAN_KLASS, ROGERS_SATCHELL, proxy_variance,
    log_vol_proxy, proxy_increments, proxy_noise, proxy_noise_sd,
    ewma_standardize,
)
from .fgn import (
    fft_grid, fgn_spectrum, fgn_spectrum_on_grid, fgn_autocov,
    circulant_eigenvalues, davies_harte,
)

__all__ = [
    "PROXIES", "PARKINSON", "GARMAN_KLASS", "ROGERS_SATCHELL",
    "proxy_variance", "log_vol_proxy", "proxy_increments", "proxy_noise",
    "proxy_noise_sd", "ewma_standardize", "fft_grid",
    "fgn_spectrum", "fgn_spectrum_on_grid", "fgn_autocov",
    "circulant_eigenvalues", "davies_harte",
]
