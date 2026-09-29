"""
services.pde_surface_service — space-time density surface u(X, T) from the
existing Fokker–Planck solver.
================================================================================
models.fokker_planck.solve_fokker_planck (Chang–Cooper / Crank–Nicolson for
the drift–diffusion part, exact multiplicative Merton jump operator via Strang
splitting) returns the density only at the end of its horizon and at the
days 1/5/21. The solver is left untouched: this service calls it once per
horizon d = 1 … n_days (each call returns p(x, d) as its final state on its
own adaptive grid) and resamples every column onto a common price grid that
spans the longest horizon. Per-day statistics (mean, quantiles, P(up)) are
computed on each solve's native grid, before any resampling.
"""

from __future__ import annotations

from typing import Any, Dict, List

import numpy as np

from models.fokker_planck import DEFAULT_N, N_SUBSTEPS, TRADING_DAYS, solve_fokker_planck
from models.parameter_field import ParameterField

EQUATION = ("∂p/∂t = −∂ₓ[κ(θ − x) p] + ∂²ₓ[½ σ² x² p] + λ (Tᵀp − p)")
QUANTILE_LEVELS = (0.05, 0.25, 0.5, 0.75, 0.95)


def _trapz(y: np.ndarray, x: np.ndarray) -> float:
    return float(np.sum(0.5 * (y[1:] + y[:-1]) * np.diff(x)))


def _cdf(x: np.ndarray, p: np.ndarray) -> np.ndarray:
    inc = 0.5 * (p[1:] + p[:-1]) * np.diff(x)
    c = np.concatenate([[0.0], np.cumsum(inc)])
    total = c[-1]
    return c / total if total > 0 else c


def _day_stats(x: np.ndarray, p: np.ndarray, price: float) -> Dict[str, Any]:
    mass = _trapz(p, x)
    pn = p / mass if mass > 0 else p
    cdf = _cdf(x, pn)
    # strictly increasing abscissa for the inverse CDF
    keep = np.concatenate([[True], np.diff(cdf) > 0])
    qs = {f"q{int(round(level * 100)):02d}": float(np.interp(level, cdf[keep], x[keep]))
          for level in QUANTILE_LEVELS}
    return {
        "mean": _trapz(x * pn, x),
        "prob_up": float(1.0 - np.interp(price, x, cdf)),
        **qs,
    }


def fp_density_surface(
    field: ParameterField,
    *,
    horizon: str = "medium",
    n_days: int = 21,
    n_x: int = 121,
    grid_points: int = DEFAULT_N,
) -> Dict[str, Any]:
    """Density surface U[i][j] = p(X_i, T_j) for T_j = 1 … n_days trading days.

    Each column comes from an independent solve with total_days = T_j, so the
    column is the solver's own end-of-horizon density (no extra dynamics).
    Columns are linearly resampled onto X (the grid of the longest horizon,
    thinned to n_x points) and renormalised to unit mass on X.
    """
    n_days = int(max(1, n_days))
    price = float(field.current_price)
    solves: List[Dict[str, Any]] = [
        solve_fokker_planck(field, horizon=horizon, N=int(grid_points), total_days=d)
        for d in range(1, n_days + 1)
    ]

    x_last = np.asarray(solves[-1]["x_grid"], dtype=np.float64)
    X = np.linspace(float(x_last[0]), float(x_last[-1]), int(n_x))

    columns: List[np.ndarray] = []
    stats: List[Dict[str, Any]] = []
    for d, res in enumerate(solves, start=1):
        x_d = np.asarray(res["x_grid"], dtype=np.float64)
        p_d = np.clip(np.asarray(res["pdf_t21"], dtype=np.float64), 0.0, None)
        stats.append({"T": d, **_day_stats(x_d, p_d, price)})
        u = np.interp(X, x_d, p_d, left=0.0, right=0.0)
        mass = _trapz(u, X)
        columns.append(u / mass if mass > 0 else u)

    U = np.stack(columns, axis=1)                      # (n_x, n_days)
    pf = solves[-1].get("parameter_field") or {}
    warnings = list(solves[-1].get("warnings") or [])
    return {
        "status": "ok",
        "X": [round(float(v), 6) for v in X],
        "T": list(range(1, n_days + 1)),
        "U": [[round(float(v), 8) for v in row] for row in U],
        "stats": [{k: (round(float(v), 6) if isinstance(v, float) else v)
                   for k, v in s.items()} for s in stats],
        "current_price": round(price, 6),
        "meta": {
            "equation": EQUATION,
            "scheme": "Chang–Cooper + Crank–Nicolson, salto di Merton (Strang)",
            "method": ("una soluzione indipendente per ogni orizzonte d = 1…n_days; "
                       "colonne ricampionate sulla griglia dell'orizzonte più lungo"),
            "sigma": pf.get("sigma"),
            "mu": pf.get("mu"),
            "kappa": pf.get("kappa"),
            "theta": pf.get("theta"),
            "lambda_j": pf.get("lambda_j"),
            "dx": round(float(X[1] - X[0]), 6) if X.size > 1 else None,
            "dt": round(1.0 / (TRADING_DAYS * N_SUBSTEPS), 8),
            "grid_points": int(grid_points),
            "horizon": horizon,
            "degraded": bool(solves[-1].get("degraded")),
        },
        "parameter_field": pf,
        "warnings": warnings,
    }
