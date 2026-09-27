"""
graph.py — build a metric graph from asset correlations.
================================================================================
Pipeline (exact order):
  1. Pearson correlation ρ̂ from aligned log-returns (N ≥ 5, T ≥ 60).
  2. Marchenko–Pastur clipping (default on): replace the noise-bulk eigenvalues
     (≤ λ₊ = σ²(1+√q)²) by their mean (trace-preserving), reconstruct,
     symmetrise, rescale to a unit diagonal, clip to [−1, 1]. σ² from the shared
     models.rmt.estimate_bulk_variance.
  3. Distance d = √(2(1 − ρ)), 1 − ρ floored at 0.
  4. MST on the complete graph — Kruskal on an explicit edge list with
     deterministic (distance, i, j) tie-breaking, so zero distances are handled
     (scipy's MST would treat them as missing edges).
  5. Add the m = ⌈N/5⌉ smallest non-tree edges (configurable; m = 0 → MST only).
  6. Contract edges shorter than δ = 0.02 AFTER sparsification via union-find,
     keeping the resulting multi-edges and self-loops; β_1 is preserved.
  7. Components, and a MetricGraph-ready topology with fused-member labels.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np

from models.rmt import estimate_bulk_variance, marchenko_pastur_edges


# ── union-find ────────────────────────────────────────────────────────────────
class _UF:
    def __init__(self, n: int):
        self.p = list(range(n))

    def find(self, x: int) -> int:
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a: int, b: int) -> bool:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        # deterministic: attach larger root under smaller
        lo, hi = (ra, rb) if ra < rb else (rb, ra)
        self.p[hi] = lo
        return True


# ── step 2: Marchenko–Pastur clipping ────────────────────────────────────────
def clip_correlation_mp(corr: np.ndarray, q: float):
    """Trace-preserving MP bulk clipping → (clipped correlation, σ², λ₊)."""
    w, V = np.linalg.eigh(corr)
    sigma2 = estimate_bulk_variance(w)
    _lam_minus, lam_plus = marchenko_pastur_edges(q, sigma2)
    bulk = w <= lam_plus
    w_clipped = w.copy()
    if np.any(bulk):
        w_clipped[bulk] = float(np.mean(w[bulk]))     # trace preserved
    C = (V * w_clipped) @ V.T
    C = 0.5 * (C + C.T)                                # symmetrise
    d = np.sqrt(np.clip(np.diag(C), 1e-12, None))
    C = C / np.outer(d, d)                             # unit diagonal
    C = np.clip(C, -1.0, 1.0)
    np.fill_diagonal(C, 1.0)
    return C, float(sigma2), float(lam_plus)


# ── step 3: distance ──────────────────────────────────────────────────────────
def correlation_distance(corr: np.ndarray) -> np.ndarray:
    return np.sqrt(2.0 * np.clip(1.0 - corr, 0.0, None))


# ── steps 4–5: MST + extra edges ─────────────────────────────────────────────
def mst_plus_extra_edges(dist: np.ndarray, m: int) -> Dict[str, Any]:
    """Kruskal MST + the m smallest non-tree edges (deterministic ties)."""
    n = dist.shape[0]
    pairs = [(float(dist[i, j]), i, j) for i in range(n) for j in range(i + 1, n)]
    pairs.sort()                                       # by (distance, i, j)
    uf = _UF(n)
    tree: List[tuple] = []
    nontree: List[tuple] = []
    for d, i, j in pairs:
        if uf.union(i, j):
            tree.append((i, j, d))
        else:
            nontree.append((i, j, d))
    extra = nontree[:max(0, int(m))]
    edges = tree + extra
    return {"edges": edges, "n_tree": len(tree), "n_extra": len(extra)}


# ── step 6: contraction of short edges ───────────────────────────────────────
def contract_short_edges(n: int, u, v, lengths, delta: float) -> Dict[str, Any]:
    """Union-find contraction of edges shorter than δ (β_1-preserving).

    A short edge that first connects two blobs is a *merging* edge and is
    removed; a short edge whose endpoints are already merged is *redundant* and
    kept (it becomes a self-loop). Long edges are always kept and remapped, and
    a long edge whose endpoints get merged elsewhere also becomes a self-loop.
    """
    u = np.asarray(u, dtype=np.int64)
    v = np.asarray(v, dtype=np.int64)
    lengths = np.asarray(lengths, dtype=np.float64)
    E = u.size

    order = sorted(range(E), key=lambda e: (lengths[e], u[e], v[e]))
    uf = _UF(n)
    keep = np.ones(E, dtype=bool)
    fused_pairs: List[List[int]] = []
    for e in order:
        if lengths[e] < delta:
            if uf.union(int(u[e]), int(v[e])):
                keep[e] = False                        # merging short edge → drop
                fused_pairs.append([int(u[e]), int(v[e])])
            # else: redundant short edge → keep (self-loop)

    # compress super-vertex labels
    roots = np.array([uf.find(i) for i in range(n)], dtype=np.int64)
    uniq = sorted(set(roots.tolist()))
    remap = {r: k for k, r in enumerate(uniq)}
    new_index = np.array([remap[r] for r in roots], dtype=np.int64)
    n_new = len(uniq)

    members: List[List[int]] = [[] for _ in range(n_new)]
    for orig in range(n):
        members[new_index[orig]].append(orig)

    ku = new_index[u[keep]]
    kv = new_index[v[keep]]
    klen = lengths[keep]
    return {
        "n_vertices": n_new,
        "u": ku,
        "v": kv,
        "lengths": klen,
        "members": members,
        "new_index": new_index,
        "fused_pairs": fused_pairs,
        # original edge index of each surviving edge (aligned with ku/kv/klen),
        # so callers can tell tree edges from added ones after contraction.
        "kept_index": np.where(keep)[0],
    }


# ── full pipeline ─────────────────────────────────────────────────────────────
def build_metric_graph_topology(
    returns: np.ndarray,
    labels: Optional[List[str]] = None,
    *,
    mp_clip: bool = True,
    m: Optional[int] = None,
    delta: float = 0.02,
) -> Dict[str, Any]:
    """Correlation → clip → distance → MST(+m) → contract → topology dict."""
    R = np.asarray(returns, dtype=np.float64)
    T, N = R.shape
    if N < 5 or T < 60:
        raise ValueError(f"need N>=5 and T>=60, got N={N}, T={T}")
    if labels is None:
        labels = [f"A{i}" for i in range(N)]

    corr = np.corrcoef(R.T)
    if not np.all(np.isfinite(corr)):
        corr = np.nan_to_num(corr, nan=0.0)
        np.fill_diagonal(corr, 1.0)

    q = N / T
    if mp_clip:
        corr_c, sigma2, lam_plus = clip_correlation_mp(corr, q)
    else:
        corr_c, sigma2, lam_plus = corr, float("nan"), float("nan")

    dist = correlation_distance(corr_c)
    if m is None:
        m = int(np.ceil(N / 5))
    sparse = mst_plus_extra_edges(dist, m)
    edges = sparse["edges"]
    u = np.array([e[0] for e in edges], dtype=np.int64)
    v = np.array([e[1] for e in edges], dtype=np.int64)
    lengths = np.array([e[2] for e in edges], dtype=np.float64)

    contracted = contract_short_edges(N, u, v, lengths, delta)
    new_index = contracted["new_index"]

    # super-vertex member labels
    member_labels: List[List[str]] = []
    vertex_labels: List[str] = []
    for grp in contracted["members"]:
        names = [labels[i] for i in grp]
        member_labels.append(names)
        vertex_labels.append("+".join(names) if len(names) > 1 else names[0])

    L_bar = float(np.mean(contracted["lengths"])) if contracted["lengths"].size else 0.0
    # tree/added flag per surviving edge (original index < n_tree ⇒ MST edge)
    is_tree = contracted["kept_index"] < sparse["n_tree"]

    return {
        "N": N,
        "T": T,
        "q": float(q),
        "corr_clipped": corr_c,
        "sigma2": sigma2,
        "lam_plus": lam_plus,
        "mp_clip": bool(mp_clip),
        "n_tree": sparse["n_tree"],
        "n_extra": sparse["n_extra"],
        "m": int(m),
        "delta": float(delta),
        "n_vertices": contracted["n_vertices"],
        "u": contracted["u"],
        "v": contracted["v"],
        "lengths": contracted["lengths"],
        "is_tree": is_tree,
        "L_bar": L_bar,
        "members": contracted["members"],
        "member_labels": member_labels,
        "vertex_labels": vertex_labels,
        "new_index": new_index,
        "fused_pairs": contracted["fused_pairs"],
    }
