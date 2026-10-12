"""
response.py — exact expected Morlet-CWT power of the model components.
================================================================================
For a series of length N transformed by models.wavelet_transform.cwt (grid
N_pad = next_pow2_pad(N)), the expected interior power at scale s_j is the
exact filter response (wavelet_transform.significance.expected_power)

    E_j = (1/N_pad) sum_k |psihat(s_j w_k)|^2 S_k.

Two tables per (N, dj, scale grid), cached:

  * E_fgn[h, j]  for unit-variance fGn, S = S_H (fgn.py), on the Hurst grid
                 H = 0.01, 0.02, ..., 0.99;
  * E_eps[j]     for differenced unit-variance white noise, S = 2(1 - cos w)
                 (variance 2): the response to Delta eps of a proxy noise eps
                 with Var(eps) = 1.

So E[|W|^2] = A E_fgn(H) + sigma_eps^2 E_eps for increments a*fGn_H + D eps
with A = a^2.
"""

from __future__ import annotations

from typing import Any, Dict, Tuple

import numpy as np

from models.wavelet_transform.cwt import next_pow2_pad
from models.wavelet_transform.significance import expected_power

from .fgn import fft_grid, fgn_spectrum_on_grid

H_GRID = np.round(np.arange(1, 100) * 0.01, 2)
H_STEP = 0.01

_CACHE: Dict[Tuple, Dict[str, np.ndarray]] = {}
_CACHE_MAX = 32


def response_tables(n: int, scales, dj: float = 0.125) -> Dict[str, Any]:
    """{"h_grid", "E_fgn" (99, J), "E_eps" (J,), "N_pad"} for cwt(length n).

    Cached per (N, dj, scale grid); the returned arrays are read-only.
    """
    scales = np.asarray(scales, dtype=np.float64)
    key = (int(n), float(dj), scales.tobytes())
    hit = _CACHE.get(key)
    if hit is not None:
        return hit
    n_pad = next_pow2_pad(int(n))
    e_fgn = expected_power(scales, n_pad, fgn_spectrum_on_grid(n_pad, H_GRID))
    lam = fft_grid(n_pad)
    e_eps = expected_power(scales, n_pad, 4.0 * np.sin(0.5 * lam) ** 2)
    for arr in (e_fgn, e_eps):
        arr.setflags(write=False)
    out = {"h_grid": H_GRID, "E_fgn": e_fgn, "E_eps": e_eps,
           "N_pad": n_pad}
    if len(_CACHE) >= _CACHE_MAX:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = out
    return out
