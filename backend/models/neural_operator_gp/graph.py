r"""
graph.py — static correlation graph (§3.2) and hybrid Laplacian (§3.3).
================================================================================
Static graph $A_s$ (numpy, no torch), estimated on the $W_g=252$ days
strictly before the first training day:

1. sample correlation of $y$, cleaned by Marchenko–Pastur
   (``models.metric_graph.graph.clip_correlation_mp``, $q=N/W_g$);
2. distance $d_{ij}=\sqrt{2(1-\rho_{ij})}$ (``correlation_distance``);
3. edges: symmetric kNN ($k=5$, union of the two directions)
   $\cup$ MST (Kruskal, ``mst_plus_extra_edges`` with $m=0$);
4. weights $w_{ij}=\exp(-d_{ij}^2/\tau^2)$ with $\tau$ the median of $d$
   over the edges.

The MST spans every node, so the support is connected (asserted).

Hybrid Laplacian (torch, ``HybridGraphLaplacian``): per-node embedding
$e_i(t)=\phi(X_{i,t})\in\mathbb R^{d_e}$ (an MLP on the flattened window),

.. math::
   \tilde A_{ij}(t)=\mathrm{softplus}\big(\langle e_i,e_j\rangle/\sqrt{d_e}
   \big)\ (i\ne j),\quad \tilde A_{ii}=0,\qquad
   A(t)=A_s+\gamma\tilde A(t),\ \gamma=\mathrm{softplus}(\gamma_{raw}),

.. math::
   D(t)=\mathrm{diag}(A(t)\mathbf 1),\qquad
   L(t)=I-D^{-1/2}A(t)D^{-1/2}.

$A(t)$ is symmetric, non-negative, zero on the diagonal and connected
because $A_s$ is, hence $D>0$, $L$ is symmetric with spectrum in $[0,2]$
and $\lambda_1=0$ is simple with eigenvector $\propto D^{1/2}\mathbf 1$.
With $\gamma=0$ the operator is exactly the static Laplacian
$L_s=I-D_s^{-1/2}A_sD_s^{-1/2}$. Symmetry is exact in floating point:
the Gram matrix is symmetrised and the normalisation uses the symmetric
outer product $D^{-1/2}\mathbf 1\mathbf 1^\top D^{-1/2}$.
"""

from __future__ import annotations

import math
from typing import Any, Tuple

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components

from models.metric_graph.graph import (clip_correlation_mp,
                                       correlation_distance,
                                       mst_plus_extra_edges)

from .types import (NOGPInputError, NOGPNumericalError, NOGPParamError,
                    StaticGraph)


# ------------------------------------------------------------ static graph --

def is_connected(adjacency: np.ndarray) -> bool:
    """True if the support of ``adjacency`` is one connected component."""
    a = np.asarray(adjacency)
    n_comp, _ = connected_components(csr_matrix(a > 0), directed=False)
    return int(n_comp) == 1


def knn_edges(dist: np.ndarray, k: int) -> np.ndarray:
    """Symmetric kNN support: union of $i\\to$ its $k$ nearest and back."""
    d = np.asarray(dist, dtype=np.float64)
    n = d.shape[0]
    if not 1 <= k <= n - 1:
        raise NOGPParamError(f"knn_k must lie in [1, {n - 1}], got {k}")
    dd = d.copy()
    np.fill_diagonal(dd, np.inf)
    order = np.argsort(dd, axis=1, kind="stable")[:, :k]
    mask = np.zeros((n, n), dtype=bool)
    mask[np.repeat(np.arange(n), k), order.ravel()] = True
    return mask | mask.T


def mst_edges(dist: np.ndarray) -> np.ndarray:
    """Boolean support of the Kruskal MST (deterministic ties)."""
    n = dist.shape[0]
    mst = mst_plus_extra_edges(np.asarray(dist, dtype=np.float64), 0)
    mask = np.zeros((n, n), dtype=bool)
    if mst["edges"]:
        ij = np.array([(e[0], e[1]) for e in mst["edges"]], dtype=np.int64)
        mask[ij[:, 0], ij[:, 1]] = True
        mask[ij[:, 1], ij[:, 0]] = True
    return mask


def static_graph(y_window: np.ndarray, knn_k: int = 5,
                 window_start: int = 0) -> StaticGraph:
    r"""$A_s$ from a (W, N) window of standardised returns (§3.2)."""
    y = np.asarray(y_window, dtype=np.float64)
    if y.ndim != 2:
        raise NOGPInputError(f"expected (W, N) returns, got {y.shape}")
    W, N = y.shape
    if N < knn_k + 1 or W < 10:
        raise NOGPInputError(f"need N >= knn_k + 1 = {knn_k + 1} assets and "
                             f"W >= 10 days, got W={W}, N={N}")
    # W <= N is allowed: the rank-deficient sample correlation has its
    # zero eigenvalues in the MP bulk, which the clipping replaces by the
    # bulk mean (q = N/W > 1), so the cleaned matrix is positive definite
    if not np.all(np.isfinite(y)):
        raise NOGPInputError("non-finite returns in the graph window")
    if np.any(np.std(y, axis=0) <= 0.0):
        raise NOGPInputError("zero-variance asset in the graph window")
    corr = np.corrcoef(y.T)
    corr_c, _sigma2, _lam_plus = clip_correlation_mp(corr, N / W)
    dist = correlation_distance(corr_c)
    knn = knn_edges(dist, knn_k)
    mst = mst_edges(dist)
    edges = knn | mst
    np.fill_diagonal(edges, False)
    d_e = dist[np.triu(edges, 1)]
    tau = float(np.median(d_e))
    if not (math.isfinite(tau) and tau > 0.0):
        raise NOGPNumericalError(f"degenerate edge-length scale tau={tau}")
    w = np.exp(-(dist / tau) ** 2)
    A = np.where(edges, w, 0.0)
    A = 0.5 * (A + A.T)
    np.fill_diagonal(A, 0.0)
    if not is_connected(A):                       # MST spans: cannot happen
        raise NOGPNumericalError("static graph is not connected")
    return StaticGraph(
        adjacency=A, edges=edges, tau=tau, corr_clipped=corr_c,
        n_edges=int(np.triu(edges, 1).sum()),
        n_mst_edges=int(np.triu(mst, 1).sum()),
        n_knn_edges=int(np.triu(knn, 1).sum()),
        window_start=int(window_start), window_end=int(window_start + W))


def normalized_laplacian_np(adjacency: np.ndarray) -> np.ndarray:
    r"""$I-D^{-1/2}AD^{-1/2}$ (numpy), exactly symmetric for symmetric A."""
    A = np.asarray(adjacency, dtype=np.float64)
    d = A.sum(axis=-1)
    if np.any(d <= 0.0):
        raise NOGPNumericalError("isolated node (zero degree)")
    dinv = 1.0 / np.sqrt(d)
    outer = dinv[..., :, None] * dinv[..., None, :]
    n = A.shape[-1]
    return np.eye(n) - A * outer


# --------------------------------------------------------- torch operators --
# torch is imported lazily: importing this module (static graph, numpy
# Laplacian) never loads torch.

def _require_torch() -> Any:
    try:
        import torch
    except ImportError as exc:                     # pragma: no cover
        from .types import ML_MISSING_REASON, NOGPDependencyError
        raise NOGPDependencyError(ML_MISSING_REASON) from exc
    return torch


def normalized_laplacian(adjacency: Any) -> Any:
    r"""$I-D^{-1/2}AD^{-1/2}$ for a (..., N, N) torch tensor.

    The normalisation multiplies $A$ by the exactly symmetric outer
    product of $D^{-1/2}\mathbf 1$, so $L$ is exactly symmetric whenever
    $A$ is.
    """
    torch = _require_torch()
    d = adjacency.sum(dim=-1)
    dinv = torch.rsqrt(d)
    outer = dinv.unsqueeze(-1) * dinv.unsqueeze(-2)
    n = adjacency.shape[-1]
    eye = torch.eye(n, dtype=adjacency.dtype, device=adjacency.device)
    return eye - adjacency * outer


def balanced_gamma(adjacency: np.ndarray) -> float:
    r"""Initial $\gamma$ that balances the static and adaptive degrees.

    With a zero Gram entry $\tilde A_{ij}=\mathrm{softplus}(0)=\ln 2$, so
    $\gamma_0=\overline{\deg}(A_s)/((N-1)\ln 2)$ makes the adaptive part
    contribute, at initialisation, as much degree as the static graph on
    average. A small fixed value (e.g. 0.01) sits where
    $d\gamma/d\gamma_{raw}=\mathrm{sigmoid}(\gamma_{raw})\approx\gamma$ is
    tiny, so $\gamma$ cannot move and the operator stays static.
    """
    A = np.asarray(adjacency, dtype=np.float64)
    n = A.shape[0]
    if n < 2:
        raise NOGPParamError("need at least two nodes")
    return float(A.sum(1).mean() / ((n - 1) * math.log(2.0)))


def inverse_softplus(x: float) -> float:
    """$\\mathrm{softplus}^{-1}(x)=\\ln(e^x-1)$, stable for large x."""
    if x <= 0.0:
        raise NOGPParamError("softplus^{-1} needs x > 0")
    return float(x + math.log(-math.expm1(-x)))


def _make_hybrid_class() -> Any:
    torch = _require_torch()
    from torch import nn
    from torch.nn import functional as F

    class HybridGraphLaplacian(nn.Module):
        r"""$L(t)=I-D^{-1/2}(A_s+\gamma\tilde A(t))D^{-1/2}$ (§3.3).

        ``forward(x_flat, A_static)`` takes the flattened node windows
        (..., N, F) and $A_s$ (N, N) and returns ``(L, A)``, both
        (..., N, N). $\phi$ is an MLP with one GELU hidden layer.
        """

        def __init__(self, in_features: int, embed_dim: int = 8,
                     hidden: int = 32, gamma_init: float = 0.01,
                     dtype: Any = None) -> None:
            super().__init__()
            dt = torch.float64 if dtype is None else dtype
            self.embed_dim = int(embed_dim)
            self.phi = nn.Sequential(
                nn.Linear(in_features, hidden, dtype=dt), nn.GELU(),
                nn.Linear(hidden, embed_dim, dtype=dt))
            self.gamma_raw = nn.Parameter(
                torch.tensor(inverse_softplus(gamma_init), dtype=dt))

        @property
        def gamma(self) -> Any:
            return F.softplus(self.gamma_raw)

        def embeddings(self, x_flat: Any) -> Any:
            return self.phi(x_flat)

        def adaptive_adjacency(self, x_flat: Any) -> Any:
            r"""$\tilde A$: symmetric, $\ge 0$, zero diagonal."""
            e = self.phi(x_flat)
            g = e @ e.transpose(-1, -2) / math.sqrt(self.embed_dim)
            g = 0.5 * (g + g.transpose(-1, -2))
            n = g.shape[-1]
            off = 1.0 - torch.eye(n, dtype=g.dtype, device=g.device)
            return F.softplus(g) * off

        def adjacency(self, x_flat: Any, A_static: Any) -> Any:
            return A_static + self.gamma * self.adaptive_adjacency(x_flat)

        def forward(self, x_flat: Any, A_static: Any) -> Tuple[Any, Any]:
            A = self.adjacency(x_flat, A_static)
            return normalized_laplacian(A), A

    HybridGraphLaplacian.__module__ = __name__
    HybridGraphLaplacian.__qualname__ = "HybridGraphLaplacian"
    return HybridGraphLaplacian


_LAZY_CLASSES: dict = {}


def __getattr__(name: str) -> Any:
    """PEP 562: build ``HybridGraphLaplacian`` (torch) on first access."""
    if name == "HybridGraphLaplacian":
        if name not in _LAZY_CLASSES:
            _LAZY_CLASSES[name] = _make_hybrid_class()
        return _LAZY_CLASSES[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
