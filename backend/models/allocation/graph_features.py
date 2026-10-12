"""
graph_features.py — metric graph -> GAP_Z, clusters, Sigma_1, ILLIQ
(blueprint §2.5). Pure.
================================================================================
GAP_Z (enabled by the GATE-0 pre-registered test): gap = E_1 - E_0 of the
metric graph with the service defaults (Lambda = 1); z against the gaps
sampled every 21 sessions over the previous 756 (36 points, current
excluded; the reference series is built and persisted by the agent).

Clusters (GATE-0 D3: on the Lambda = 0 graph, where phi_0 is constant):
ground-state-transform embedding y_v = (u_1(v)/phi_0(v), ...,
u_{k-1}(v)/phi_0(v)); k = argmax_{k in 2..5} log(E_k / E_{k-1}) (stop-2
decision: the log-ratio neutralises the n^2 Weyl growth of metric-graph
eigenvalues that biases the absolute eigengap towards large k);
scipy.cluster.vq.kmeans2 with minit "++", 20 seeded restarts, minimum
distortion kept; canonical labels C1, C2, ... ordered by the smallest member
position in the universe. phi_0 <= 0 on any vertex -> clusters None (the
gate then applies no cluster budget and a risk_event is recorded).

Sigma_1 = D_1 C_clip D_1 with D_1 = diag(sigma_hat_1) and the
Marchenko-Pastur clipped correlation of build_metric_graph_topology.
CS: mean of the daily Corwin-Schultz spreads (negatives already 0) over the
last 21 sessions; the effective spread max(5 bps, CS) feeds costs and ILLIQ.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
from scipy.cluster.vq import kmeans2

from models.metric_graph.graph import build_metric_graph_topology
from models.metric_graph.potential import corwin_schultz_daily

from .costs import effective_spread
from .features import (
    DISABLED, FAILED, UNAVAILABLE, Feature, gap_z_label, illiq_label,
    missing,
)

N_RESTARTS = 20


def vertex_values(payload: Dict[str, Any]) -> np.ndarray:
    """Signed eigenfunction values at the vertices (modes x n_vertices).

    Arc samples run [u_e, interior, v_e] (edge DOF order), so the first and
    last samples of every arc are the endpoint vertex values.
    """
    edges = payload["graph"]["edges"]
    n_v = payload["graph"]["n_vertices"]
    rows = []
    for mode in payload["eigenfunction_samples"]:
        v = np.full(n_v, np.nan)
        for e, arc in zip(edges, mode["arcs"]):
            v[e["u"]], v[e["v"]] = arc[0], arc[-1]
        rows.append(v)
    return np.array(rows)


def spectral_gap(payload: Optional[Dict[str, Any]]) -> Optional[float]:
    if not payload or payload.get("status") != "ok":
        return None
    lam = payload["spectrum"]["extrapolated"]
    return float(lam[1] - lam[0])


def gap_z(gap_now: Optional[float], reference: Optional[Sequence[float]],
          enabled: bool = True, n_points: int = 36,
          high: float = 2.0) -> Feature:
    """z of the current gap against its 36-point reference."""
    unit = "z"
    if not enabled:
        return missing("GAP_Z", unit, DISABLED)
    if gap_now is None:
        return missing("GAP_Z", unit, FAILED)
    ref = [float(x) for x in (reference or []) if x is not None]
    if len(ref) < n_points:
        return missing("GAP_Z", unit, UNAVAILABLE)
    ref = ref[-n_points:]
    sd = float(np.std(ref, ddof=1))
    if not sd > 0:
        return missing("GAP_Z", unit, UNAVAILABLE)
    z = (float(gap_now) - float(np.mean(ref))) / sd
    return Feature("GAP_Z", z, unit, reliable=True,
                   label=gap_z_label(z, high))


def log_ratio_k(eigenvalues: Sequence[float], k_min: int = 2,
                k_max: int = 5) -> Optional[int]:
    """argmax_{k in [k_min, k_max]} log(E_k / E_{k-1}) (E_{k-1} > 0)."""
    e = np.asarray(eigenvalues, dtype=float)
    best, best_k = -np.inf, None
    for k in range(k_min, min(k_max, e.size - 1) + 1):
        if not (e[k - 1] > 0 and e[k] > 0):
            continue
        val = math.log(e[k] / e[k - 1])
        if val > best:
            best, best_k = val, k
    return best_k


def spectral_clusters(payload: Optional[Dict[str, Any]],
                      tickers: List[str], seed: int = 20260928,
                      k_min: int = 2, k_max: int = 5,
                      restarts: int = N_RESTARTS) -> Dict[str, Any]:
    """Cluster labels per ticker (C1..Ck) or None with the reason."""
    if not payload or payload.get("status") != "ok":
        return {"labels": None, "k": None, "reason": "model_failed"}
    e = payload["spectrum"]["extrapolated"]
    k = log_ratio_k(e, k_min, k_max)
    vals = vertex_values(payload)
    members = payload["graph"]["vertex_members"]
    if k is None or vals.shape[0] < k or not np.all(np.isfinite(vals)):
        return {"labels": None, "k": k, "reason": "spectrum_unusable"}
    phi0 = vals[0] if np.sum(vals[0]) >= 0 else -vals[0]
    if not np.all(phi0 > 0):
        return {"labels": None, "k": k, "reason": "phi0_not_positive"}
    k = min(k, len(members))
    y = (vals[1:k] / phi0).T
    best = None
    for r in range(int(restarts)):
        cent, lab = kmeans2(y, k, minit="++", seed=int(seed) + r)
        dist = float(np.sum((y - cent[lab]) ** 2))
        if best is None or dist < best[0]:
            best = (dist, lab)
    order = {t: i for i, t in enumerate(tickers)}
    raw = {m: int(best[1][v]) for v, mem in enumerate(members)
           for m in mem}
    first = {}
    for m, c in raw.items():
        pos = order.get(m, len(order) + sorted(raw).index(m))
        first[c] = min(first.get(c, pos), pos)
    canon = {c: f"C{i + 1}" for i, c in enumerate(sorted(first,
                                                         key=first.get))}
    labels = {t: canon[raw[t]] if t in raw else None for t in tickers}
    return {"labels": labels, "k": k, "reason": None,
            "distortion": best[0]}


def clipped_correlation(returns, labels: Optional[List[str]] = None
                        ) -> np.ndarray:
    """Marchenko-Pastur clipped correlation (build_metric_graph_topology)."""
    return np.asarray(build_metric_graph_topology(
        np.asarray(returns, dtype=float), labels)["corr_clipped"])


def daily_covariance(sigma1, corr_clip) -> np.ndarray:
    """Sigma_1 = D_1 C_clip D_1 (daily)."""
    d = np.asarray(sigma1, dtype=float)
    return np.outer(d, d) * np.asarray(corr_clip, dtype=float)


def cs_mean(high, low, close, window: int = 21) -> Optional[float]:
    """Mean daily Corwin-Schultz spread over the last `window` pairs."""
    h, lo, c = (np.asarray(a, dtype=float)[-(window + 1):]
                for a in (high, low, close))
    s = corwin_schultz_daily(h, lo, c)
    s = s[np.isfinite(s)]
    return float(np.mean(s)) if s.size else None


def illiq_feature(cs: Optional[float], floor_bps: float = 5.0,
                  mid: float = 10.0, high: float = 30.0) -> Feature:
    """ILLIQ as the effective spread in bps with its label."""
    if cs is None:
        return missing("ILLIQ", "bps", UNAVAILABLE)
    sp = effective_spread(cs, floor_bps) * 1e4
    return Feature("ILLIQ", sp, "bps", reliable=True,
                   label=illiq_label(sp, mid, high))
