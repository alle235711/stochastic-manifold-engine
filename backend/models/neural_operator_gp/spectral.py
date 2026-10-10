r"""
spectral.py — tensor Chebyshev filter, graph Fourier transform, bands (§3.4).
================================================================================
Filter as a function of the eigenvalue,

.. math:: W(\lambda)=\sum_{k=0}^{K}\Theta_k\,T_k(\lambda-1),\qquad
          \Theta_k\in\mathbb R^{c_{out}\times c_{in}},\ K=6,

with $T_k$ the Chebyshev polynomials of the first kind. Since
$\operatorname{spec}(L)\subset[0,2]$, the map $\lambda\mapsto\lambda-1$ sends
it exactly into $[-1,1]$.

* **Spatial evaluation** (training path, differentiable, no eigh): with
  $M=L-I$, $T_0X=X$, $T_1X=MX$, $T_{k+1}X=2MT_kX-T_{k-1}X$ and
  $Y=\sum_k(T_kX)\Theta_k^\top$; only (N, N) x (N, c) products are formed,
  never the matrices $T_k(L)$. Cost $O(KN^2c)$.
* **Spectral evaluation** (analysis only, ``torch.no_grad``):
  $L=U\Lambda U^\top$ (``torch.linalg.eigh``), $\hat X=U^\top X$,
  $\hat Y_m=W(\lambda_m)\hat X_m$, $Y=U\hat Y$.

The two coincide because $T_k(L-I)=U\,T_k(\Lambda-I)\,U^\top$. The spectral
result depends on $\lambda$ only, hence it is invariant to signs and to
rotations of the basis inside degenerate eigenspaces.

Graph Fourier analysis: spectrum $\lambda(t)$, gap $\lambda_2(t)$, and the
energy shares of a signal $x$ in the bands low $[0,\tfrac23)$, mid
$[\tfrac23,\tfrac43)$, high $[\tfrac43,2]$ (low = smooth on the graph,
systemic; high = idiosyncratic / dislocations).
"""

from __future__ import annotations

import math
from typing import Any, Tuple

import torch
from torch import nn


def chebyshev_apply(L: torch.Tensor, X: torch.Tensor,
                    theta: torch.Tensor) -> torch.Tensor:
    r"""$\sum_k T_k(L-I)X\,\Theta_k^\top$ by the three-term recursion.

    ``L`` (..., N, N), ``X`` (..., N, c_in), ``theta`` (K+1, c_out, c_in).
    """
    K = theta.shape[0] - 1
    t_prev = X
    Y = X @ theta[0].transpose(0, 1)
    if K == 0:
        return Y
    t_cur = L @ X - X
    Y = Y + t_cur @ theta[1].transpose(0, 1)
    for k in range(2, K + 1):
        t_next = 2.0 * (L @ t_cur - t_cur) - t_prev
        Y = Y + t_next @ theta[k].transpose(0, 1)
        t_prev, t_cur = t_cur, t_next
    return Y


def chebyshev_response(lam: torch.Tensor, theta: torch.Tensor
                       ) -> torch.Tensor:
    r"""$W(\lambda)$ per eigenvalue: (..., N) -> (..., N, c_out, c_in)."""
    x = (lam - 1.0)[..., None, None]
    K = theta.shape[0] - 1
    t_prev = torch.ones_like(x)
    W = t_prev * theta[0]
    if K == 0:
        return W
    t_cur = x
    W = W + t_cur * theta[1]
    for k in range(2, K + 1):
        t_next = 2.0 * x * t_cur - t_prev
        W = W + t_next * theta[k]
        t_prev, t_cur = t_cur, t_next
    return W


@torch.no_grad()
def graph_fourier_basis(L: torch.Tensor
                        ) -> Tuple[torch.Tensor, torch.Tensor]:
    """Ascending eigenvalues and orthonormal eigenvectors of symmetric L."""
    lam, U = torch.linalg.eigh(L)
    return lam, U


@torch.no_grad()
def spectral_apply_basis(lam: torch.Tensor, U: torch.Tensor,
                         X: torch.Tensor, theta: torch.Tensor
                         ) -> torch.Tensor:
    r"""$U\,[W(\lambda_m)\hat X_m]_m$ with $\hat X=U^\top X$."""
    Xh = U.transpose(-1, -2) @ X
    W = chebyshev_response(lam, theta)
    Yh = torch.einsum("...nij,...nj->...ni", W, Xh)
    return U @ Yh


@torch.no_grad()
def spectral_apply(L: torch.Tensor, X: torch.Tensor,
                   theta: torch.Tensor) -> torch.Tensor:
    """Spectral evaluation of the filter through ``torch.linalg.eigh``."""
    lam, U = graph_fourier_basis(L)
    return spectral_apply_basis(lam, U, X, theta)


def gft(U: torch.Tensor, x: torch.Tensor) -> torch.Tensor:
    r"""Graph Fourier transform $\hat x=U^\top x$ of node signals.

    ``x`` (..., N) with the nodes on the last axis; ``U`` (..., N, N)
    broadcasts against the leading axes of ``x``.
    """
    return (x.unsqueeze(-2) @ U).squeeze(-2)


def igft(U: torch.Tensor, xh: torch.Tensor) -> torch.Tensor:
    r"""Inverse transform $x=U\hat x$ (``xh`` (..., N))."""
    return (xh.unsqueeze(-2) @ U.transpose(-1, -2)).squeeze(-2)


@torch.no_grad()
def band_energy_shares(lam: torch.Tensor, U: torch.Tensor, x: torch.Tensor,
                       low: float = 2.0 / 3.0, high: float = 4.0 / 3.0
                       ) -> torch.Tensor:
    r"""Energy shares of ``x`` (..., N) in [0,low), [low,high), [high,2].

    Returns (..., 3) summing to 1; NaN where $\|x\|=0$.
    """
    e = gft(U, x) ** 2
    lo = lam < low
    hi = lam >= high
    mid = ~(lo | hi)
    tot = e.sum(dim=-1, keepdim=True)
    parts = torch.stack([(e * lo).sum(-1), (e * mid).sum(-1),
                         (e * hi).sum(-1)], dim=-1)
    return torch.where(tot > 0, parts / tot,
                       torch.full_like(parts, math.nan))


@torch.no_grad()
def spectral_summary(L: torch.Tensor, x: torch.Tensor,
                     low: float = 2.0 / 3.0, high: float = 4.0 / 3.0
                     ) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor,
                                torch.Tensor]:
    """(lambda, U, spectral gap lambda_2, band shares of x) for every date."""
    lam, U = graph_fourier_basis(L)
    return lam, U, lam[..., 1], band_energy_shares(lam, U, x, low, high)


class ChebyshevGraphFilter(nn.Module):
    r"""$\mathcal K_L(X)=\sum_k T_k(L-I)X\Theta_k^\top$ (spatial path).

    $\Theta$ is initialised i.i.d. $\mathcal N(0,1/(c_{in}(K+1)))$ so the
    output variance does not grow with $K$.
    """

    def __init__(self, c_in: int, c_out: int, order: int = 6,
                 dtype: Any = None) -> None:
        super().__init__()
        dt = torch.float64 if dtype is None else dtype
        std = 1.0 / math.sqrt(c_in * (order + 1))
        self.theta = nn.Parameter(
            torch.randn(order + 1, c_out, c_in, dtype=dt) * std)

    @property
    def order(self) -> int:
        return int(self.theta.shape[0] - 1)

    def forward(self, L: torch.Tensor, X: torch.Tensor) -> torch.Tensor:
        return chebyshev_apply(L, X, self.theta)

    def spectral(self, L: torch.Tensor, X: torch.Tensor) -> torch.Tensor:
        return spectral_apply(L, X, self.theta)

    def response(self, lam: torch.Tensor) -> torch.Tensor:
        return chebyshev_response(lam, self.theta)
