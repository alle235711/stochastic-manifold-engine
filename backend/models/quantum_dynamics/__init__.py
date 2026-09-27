"""
quantum_dynamics — unitary evolution i dψ/dτ = (H₀ + V(τ))ψ on the
correlation metric graph. Pure math (no I/O).

hamiltonian (H₀ from the metric-graph topology), potential (causal
Corwin–Schultz V(t)) and timegrid (ν, τ grid, H(τ) providers).
"""

from .hamiltonian import build_h0, h0_from_returns
from .potential import build_potential_series, rolling_cs_illiquidity
from .timegrid import LinearProvider, ZOHProvider, tau_grid, time_scale

__all__ = [
    "build_h0",
    "h0_from_returns",
    "build_potential_series",
    "rolling_cs_illiquidity",
    "LinearProvider",
    "ZOHProvider",
    "tau_grid",
    "time_scale",
]
