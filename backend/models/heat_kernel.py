"""
heat_kernel.py — Module 3: Heat Kernel Graph Propagator
================================================================================
Propagates geometric "stress" across the peer-basket correlation graph using the
heat equation on graphs:

    ∂u/∂t = -L · u(t)        ⇒        u(t) = exp(-t·L) · u(0)

  L          : normalized graph Laplacian  L = I - D^{-1/2} W D^{-1/2}
  u(0)        : initial heat — obstruction_index per asset in the basket
  exp(-t·L)   : heat kernel via eigendecomposition of L (symmetric ⇒ eigh)

High heat at peer j after diffusion = geometric stress propagating toward j.
Lead/lag is inferred from the heat-kernel response time anchor → peer.

This module is pure-math: graph weights, labels, anchor and the initial heat
vector are passed in (the route layer fetches market data and obstruction).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence

import numpy as np
from scipy.linalg import eigh

DEFAULT_DIFFUSION_TIMES = (0.5, 1.0, 2.0, 5.0)
CORR_THRESHOLD = 0.4


def build_correlation_graph(
    returns: np.ndarray,
    threshold: float = CORR_THRESHOLD,
) -> np.ndarray:
    """
    Build a thresholded absolute-correlation weight matrix W from a (T x n) array
    of aligned log-returns. Edge (i,j) exists iff |corr| > threshold; w_ij=|corr|.
    Self-weights are zero.
    """
    returns = np.asarray(returns, dtype=np.float64)
    if returns.ndim != 2 or returns.shape[1] < 2:
        return np.zeros((returns.shape[1] if returns.ndim == 2 else 0,) * 2)
    corr = np.corrcoef(returns.T)
    if not np.all(np.isfinite(corr)):
        corr = np.nan_to_num(corr, nan=0.0)
    W = np.abs(corr)
    np.fill_diagonal(W, 0.0)
    W[W <= threshold] = 0.0
    return W


def _normalized_laplacian(W: np.ndarray) -> np.ndarray:
    n = W.shape[0]
    deg = W.sum(axis=1)
    deg_safe = np.where(deg > 1e-12, deg, 1.0)
    d_inv_sqrt = 1.0 / np.sqrt(deg_safe)
    Dis = np.diag(d_inv_sqrt)
    L = np.eye(n) - Dis @ W @ Dis
    # symmetrize against round-off
    return 0.5 * (L + L.T)


def propagate_heat(
    W: np.ndarray,
    labels: Sequence[str],
    anchor: str,
    u0: np.ndarray,
    *,
    diffusion_times: Sequence[float] = DEFAULT_DIFFUSION_TIMES,
) -> Dict[str, Any]:
    """
    Propagate heat u(0) across the graph defined by W and return the evolution,
    a lead/lag ranking, and a cross-asset systemic risk score.
    """
    labels = [str(l).upper() for l in labels]
    anchor = str(anchor).upper()
    n = len(labels)
    times = list(diffusion_times)

    if n < 2 or W.size == 0:
        return {
            "diffusion_times": times,
            "heat_evolution": {labels[i]: [float(u0[i])] * len(times) for i in range(n)} if n else {},
            "lead_lag_ranking": [],
            "cross_asset_risk_score": float(np.mean(u0)) if n else 0.0,
            "labels": labels,
            "anchor": anchor,
            "degraded": True,
            "warnings": ["Insufficient graph connectivity for heat propagation."],
        }

    u0 = np.asarray(u0, dtype=np.float64).ravel()
    if u0.size != n:
        u0 = np.full(n, 0.5)
    u0 = np.nan_to_num(u0, nan=0.5)

    L = _normalized_laplacian(W)
    evals, evecs = eigh(L)                          # L symmetric PSD
    evals = np.clip(evals, 0.0, None)

    # heat kernel application u(t) = Q exp(-tΛ) Q^T u0
    qt_u0 = evecs.T @ u0
    heat_evolution: Dict[str, List[float]] = {lab: [] for lab in labels}
    u_at_time: Dict[float, np.ndarray] = {}
    for t in times:
        ut = evecs @ (np.exp(-t * evals) * qt_u0)
        ut = np.clip(ut, 0.0, None)
        u_at_time[t] = ut
        for i, lab in enumerate(labels):
            heat_evolution[lab].append(round(float(ut[i]), 6))

    # lead/lag via diffusion distance (Coifman-Lafon): peers closer to the anchor
    # in diffusion geometry respond sooner. Robust + differentiated for any graph.
    anchor_idx = labels.index(anchor) if anchor in labels else int(np.argmax(u0))
    t_lag = 1.0
    dist_w = np.exp(-2.0 * t_lag * evals)            # diffusion-distance spectral weights
    dists = np.zeros(n)
    for j in range(n):
        if j == anchor_idx:
            continue
        diff = evecs[anchor_idx, :] - evecs[j, :]
        dists[j] = float(np.sqrt(np.sum(dist_w * diff ** 2)))
    max_d = float(np.max(dists)) if np.max(dists) > 1e-12 else 1.0
    lead_lag: List[Dict[str, Any]] = []
    for j, lab in enumerate(labels):
        if j == anchor_idx:
            continue
        # scale the smallest→largest diffusion distance into (0, max(times)] days
        t_resp = float(max(times)) * dists[j] / max_d
        direction = "FOLLOWS" if u0[anchor_idx] >= u0[j] else "LEADS"
        lead_lag.append({
            "ticker": lab,
            "lag_estimate_days": round(t_resp, 3),
            "direction": direction,
            "heat_t5": round(float(u_at_time[max(times)][j]), 6),
        })
    lead_lag.sort(key=lambda d: d["lag_estimate_days"])

    cross_asset_risk = float(np.mean(u_at_time[max(times)]))

    return {
        "diffusion_times": [round(float(t), 3) for t in times],
        "heat_evolution": heat_evolution,
        "lead_lag_ranking": lead_lag,
        "cross_asset_risk_score": round(cross_asset_risk, 6),
        "labels": labels,
        "anchor": anchor,
        "initial_heat": {labels[i]: round(float(u0[i]), 6) for i in range(n)},
        "n_edges": int(np.count_nonzero(W) // 2),
        "degraded": False,
    }
