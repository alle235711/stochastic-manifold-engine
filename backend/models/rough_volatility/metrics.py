"""
metrics.py — fractional scaling metrics from the Hurst estimates.
================================================================================
Horizon factor (returns): under self-similar increments the tau-day return
sd scales as tau^{H_ret}, i.e. tau^{H_ret - 1/2} times the square-root-of-
time rule. Delta method: se_factor = factor * ln(tau) * SE(H_ret); the
interval is factor +- 1.96 se_factor.

Vol-of-vol (log-volatility): with nu = sqrt(A) from the "theoretical" H_vol
fit (A = variance of the daily increments of log-volatility),

    Var(x_{t+tau} - x_t) = nu^2 tau^{2 H_vol}.

Returned as null when H_vol is not identifiable.

Fractional (Nuzman-Poor) forecasting is deliberately NOT implemented here
(phase 2).
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Sequence

import numpy as np

HORIZONS = (5, 21)
Z95 = 1.96


def horizon_factors(h_ret: float, se_ret: float,
                    horizons: Sequence[int] = HORIZONS) -> Dict[str, Any]:
    """tau^{H - 1/2} with delta-method SE and 95% interval, per horizon."""
    out: Dict[str, Any] = {}
    for tau in horizons:
        if not (np.isfinite(h_ret) and np.isfinite(se_ret)):
            out[str(tau)] = None
            continue
        factor = float(tau ** (h_ret - 0.5))
        se_f = float(factor * np.log(tau) * se_ret)
        out[str(tau)] = {"factor": factor, "se": se_f,
                         "ci95": [factor - Z95 * se_f, factor + Z95 * se_f]}
    return out


def vol_of_vol(a_hat: float, h_vol: float, identifiable: bool,
               horizons: Sequence[int] = HORIZONS) -> Optional[Dict[str, Any]]:
    """nu = sqrt(A) and Var(x_{t+tau} - x_t) = nu^2 tau^{2H}; None if not
    identifiable."""
    if not identifiable or not (np.isfinite(a_hat) and np.isfinite(h_vol)):
        return None
    nu = float(np.sqrt(a_hat))
    var = {str(tau): float(nu ** 2 * tau ** (2.0 * h_vol))
           for tau in horizons}
    return {"nu": nu, "H_vol": float(h_vol), "var_log_vol_change": var,
            "sd_log_vol_change": {k: float(np.sqrt(v))
                                  for k, v in var.items()}}
