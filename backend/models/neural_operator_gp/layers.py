r"""
layers.py — HG-GFNO layer and encoder (§3.5).
================================================================================
Layer:

.. math:: X^{(l+1)}=\mathrm{GELU}\big(X^{(l)}W^{(l)}_{loc}
          +\mathcal K^{(l)}_{L(t)}(X^{(l)})+b^{(l)}\big),

with $\mathcal K$ the Chebyshev filter $W(\lambda)$ of §3.4 evaluated on the
hybrid Laplacian $L(t)$ (spatial path).

Encoder (``HGGFNOEncoder``):

1. per-node lifting MLP on the flattened window $X_{i,t}\in\mathbb R^{c_0P}$
   to $c=32$ channels;
2. ``n_layers`` = 2 HG-GFNO layers sharing the same $L(t)$, computed once
   per date by ``HybridGraphLaplacian`` from the raw windows and $A_s$;
3. a linear projection to the latent $z_i(t)\in\mathbb R^{d_z}$, $d_z=4$.

Every map is node-wise or a graph operator, so the encoder is permutation
equivariant: permuting the nodes of $X$ and of $A_s$ permutes $z$. No
discretisation invariance is claimed (the universe is a finite set); it is
the parametrisation $W(\lambda)$ that makes the filter transferable across
graphs. ``LinearEncoder`` is the ablation without HG-GFNO
($z$ = linear projection of the window).
"""

from __future__ import annotations

from typing import Any, Tuple

import torch
from torch import nn
from torch.nn import functional as F

from .graph import HybridGraphLaplacian
from .spectral import ChebyshevGraphFilter
from .types import NOGPParams

DT = torch.float64


class HGGFNO_Layer(nn.Module):
    r"""$X\mapsto\mathrm{GELU}(XW_{loc}+\mathcal K_L(X)+b)$."""

    def __init__(self, channels: int, order: int = 6, dtype: Any = DT
                 ) -> None:
        super().__init__()
        self.local = nn.Linear(channels, channels, bias=False, dtype=dtype)
        self.filter = ChebyshevGraphFilter(channels, channels, order,
                                           dtype=dtype)
        self.bias = nn.Parameter(torch.zeros(channels, dtype=dtype))

    def forward(self, L: torch.Tensor, X: torch.Tensor) -> torch.Tensor:
        return F.gelu(self.local(X) + self.filter(L, X) + self.bias)


class HGGFNOEncoder(nn.Module):
    r"""Lifting $\to$ HG-GFNO layers on $L(t)$ $\to$ latent projection."""

    def __init__(self, params: NOGPParams, gamma_init: float = 0.01,
                 dtype: Any = DT) -> None:
        super().__init__()
        f_in = params.n_features
        self.laplacian = HybridGraphLaplacian(
            f_in, params.embed_dim, params.embed_hidden,
            gamma_init=gamma_init, dtype=dtype)
        self.lift = nn.Sequential(
            nn.Linear(f_in, params.lift_hidden, dtype=dtype), nn.GELU(),
            nn.Linear(params.lift_hidden, params.channels, dtype=dtype))
        self.layers = nn.ModuleList(
            HGGFNO_Layer(params.channels, params.cheb_order, dtype)
            for _ in range(params.n_layers))
        self.project = nn.Linear(params.channels, params.latent_dim,
                                 dtype=dtype)

    def graph(self, X: torch.Tensor, A_static: torch.Tensor
              ) -> Tuple[torch.Tensor, torch.Tensor]:
        """$(L(t), A(t))$ from windows (..., N, c0, P) and $A_s$."""
        return self.laplacian(X.flatten(-2), A_static)

    def forward(self, X: torch.Tensor, A_static: torch.Tensor,
                return_graph: bool = False) -> Any:
        x_flat = X.flatten(-2)
        L, A = self.laplacian(x_flat, A_static)
        H = self.lift(x_flat)
        for layer in self.layers:
            H = layer(L, H)
        z = self.project(H)
        return (z, L, A) if return_graph else z


class LinearEncoder(nn.Module):
    r"""Ablation without HG-GFNO: $z_i(t)=W\,\mathrm{vec}(X_{i,t})+b$."""

    def __init__(self, params: NOGPParams, dtype: Any = DT) -> None:
        super().__init__()
        self.project = nn.Linear(params.n_features, params.latent_dim,
                                 dtype=dtype)

    def forward(self, X: torch.Tensor, A_static: torch.Tensor,
                return_graph: bool = False) -> Any:
        z = self.project(X.flatten(-2))
        return (z, None, None) if return_graph else z
