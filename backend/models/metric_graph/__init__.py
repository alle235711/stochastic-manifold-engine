"""
metric_graph — Schrödinger operator H = -d²/dx² + V on a metric graph of
correlations. Pure math (no I/O); the OHLCV plumbing lives in
services/metric_graph_service.py.

Phase 1 exposes the exact reference solver (core + secular); fem/eigensolver
(phase 2) and potential/graph/observables + run_metric_graph_spectrum (phase 3)
are added on top.
"""

from .core import MetricGraph, POTENTIAL_EDGE_CONSTANT, POTENTIAL_LINEAR
from .secular import secular_spectrum, vertex_matrix, vertex_sigma
from .fem import assemble, mesh_elements, FemSystem
from .eigensolver import solve_fem, solve_metric_graph, default_h

__all__ = [
    "MetricGraph",
    "POTENTIAL_EDGE_CONSTANT",
    "POTENTIAL_LINEAR",
    "secular_spectrum",
    "vertex_matrix",
    "vertex_sigma",
    "assemble",
    "mesh_elements",
    "FemSystem",
    "solve_fem",
    "solve_metric_graph",
    "default_h",
]
