"""
rmt.py — small pure Random-Matrix-Theory helpers shared across models.
================================================================================
Extracted from models/quantum_graph_spectrum.py so the same Marchenko–Pastur
noise-level estimate can be reused by models/metric_graph/graph.py without
duplicating it (and without importing the heavier spectrum module). The
behaviour is byte-identical to the original inline computation — see the
regression test in tests/test_rmt_bulk_variance.py.
"""

from __future__ import annotations

import numpy as np


def estimate_bulk_variance(
    eigenvalues,
    exclude_top_frac: float = 0.08,
    floor: float = 0.05,
) -> float:
    """Marchenko–Pastur bulk variance σ²: mean of the noise-bulk eigenvalues.

    The top ~`exclude_top_frac` (at least one) eigenvalues — the market/sector
    modes above the MP edge — are dropped and σ² is the mean of the rest,
    floored at `floor`. Input may be in any order; a length-0 bulk falls back
    to 1.0 before the floor (matching the original quantum_graph_spectrum code).
    """
    ev = np.sort(np.asarray(eigenvalues, dtype=np.float64))[::-1]   # descending
    n = ev.size
    skip = max(1, int(round(n * exclude_top_frac)))
    bulk = ev[skip:]
    sigma2 = float(np.mean(bulk)) if bulk.size else 1.0
    return max(sigma2, floor)


def marchenko_pastur_edges(q: float, sigma2: float):
    """(λ₋, λ₊) = σ²(1∓√q)² — the support edges of the MP noise bulk."""
    root = np.sqrt(q)
    return sigma2 * (1.0 - root) ** 2, sigma2 * (1.0 + root) ** 2
