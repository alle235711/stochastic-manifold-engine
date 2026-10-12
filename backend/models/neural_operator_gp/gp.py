r"""
gp.py — cross-sectional GP likelihoods (§3.7).
================================================================================
Model, for every date $t$ (batched over a minibatch of dates):

.. math:: y_{\cdot,t+1}\mid Z_t\sim\mathcal N\big(0,\ K_t+\mathrm{diag}(\psi_t)
          \big),\quad K_t=[k(z_i(t),z_j(t))],\quad
          \psi_{i,t}=\mathrm{softplus}(q(z_i(t)))+10^{-4}.

**Exact path** ($N\le512$, the default): ``gpytorch.distributions.
MultivariateNormal(...).log_prob`` under ``max_cholesky_size(10**6)`` and
``fast_computations(False, False, False)``, i.e. a Cholesky
factorisation, never CG / Lanczos.

**SGPR path** ($N>512$ or forced): the collapsed bound of Titsias (2009)
with heteroscedastic noise $D=\mathrm{diag}(\psi)$,

.. math:: \mathcal L=\log\mathcal N(y\mid0,Q+D)-\tfrac12\sum_i
          (K_{ii}-Q_{ii})/\psi_i,\qquad Q=K_{nu}K_{uu}^{-1}K_{un},

in explicit linear algebra with the Woodbury identity: with
$K_{uu}=L_uL_u^\top$, $A=L_u^{-1}K_{un}$, $B=I_M+AD^{-1}A^\top=L_BL_B^\top$,
$c=L_B^{-1}AD^{-1}y$:

.. math:: \log|Q+D|=\textstyle\sum_i\ln\psi_i+2\sum_m\ln(L_B)_{mm},\qquad
          y^\top(Q+D)^{-1}y=y^\top D^{-1}y-c^\top c,\qquad
          Q_{ii}=\textstyle\sum_m A_{mi}^2,

cost $O(NM^2+M^3)$ per date. $M=64$ learnable inducing points in latent
space are shared across dates. If $K_{uu}$ is not numerically positive
definite a jitter $\delta I$ is added (doubling from
$10^{-10}\,\overline{\mathrm{diag}}\,K_{uu}$); the bound stays a valid
lower bound because it equals Titsias' bound for the inducing variables
$u+\varepsilon$, $\varepsilon\sim\mathcal N(0,\delta I)$.
"""

from __future__ import annotations

import math
from typing import Any, Optional, Tuple

import gpytorch
import torch
from torch import nn
from torch.nn import functional as F

from .kernels import NonStationaryPaciorekKernel, mlp
from .types import NOGPNumericalError, NOGPParams

LOG_2PI = math.log(2.0 * math.pi)


def exact_log_likelihood(y: torch.Tensor, K: torch.Tensor,
                         psi: torch.Tensor) -> torch.Tensor:
    r"""$\log\mathcal N(y\mid0,K+\mathrm{diag}\,\psi)$, (B, N) -> (B,)."""
    cov = K + torch.diag_embed(psi)
    with gpytorch.settings.max_cholesky_size(10 ** 6), \
            gpytorch.settings.fast_computations(False, False, False):
        mvn = gpytorch.distributions.MultivariateNormal(
            torch.zeros_like(y), cov, validate_args=False)
        return mvn.log_prob(y)


def _cholesky_with_jitter(A: torch.Tensor, max_tries: int = 8
                          ) -> Tuple[torch.Tensor, float]:
    L, info = torch.linalg.cholesky_ex(A)
    if not bool((info != 0).any()):
        return L, 0.0
    scale = float(torch.diagonal(A, dim1=-2, dim2=-1).mean().abs())
    jitter = 1e-10 * max(scale, 1e-300)
    eye = torch.eye(A.shape[-1], dtype=A.dtype, device=A.device)
    for _ in range(max_tries):
        L, info = torch.linalg.cholesky_ex(A + jitter * eye)
        if not bool((info != 0).any()):
            return L, jitter
        jitter *= 10.0
    raise NOGPNumericalError("K_uu is not positive definite even with "
                             f"jitter {jitter:.3g}")


def sgpr_bound(y: torch.Tensor, Kuu: torch.Tensor, Kun: torch.Tensor,
               kdiag: torch.Tensor, psi: torch.Tensor
               ) -> torch.Tensor:
    r"""Titsias' collapsed bound with heteroscedastic noise, (B,).

    ``y`` (B, N), ``Kuu`` (M, M) or (B, M, M), ``Kun`` (B, M, N),
    ``kdiag`` $=\mathrm{diag}\,K$ (B, N), ``psi`` (B, N).
    """
    Lu, _jitter = _cholesky_with_jitter(Kuu)
    if Lu.dim() == 2:
        Lu = Lu.expand(Kun.shape[:-2] + Lu.shape)
    A = torch.linalg.solve_triangular(Lu, Kun, upper=False)     # (B, M, N)
    Ad = A / psi.unsqueeze(-2)
    M = A.shape[-2]
    eye = torch.eye(M, dtype=A.dtype, device=A.device)
    B = eye + Ad @ A.transpose(-1, -2)
    LB, info = torch.linalg.cholesky_ex(B)
    if bool((info != 0).any()):
        raise NOGPNumericalError("I + A D^-1 A^T is not positive definite")
    c = torch.linalg.solve_triangular(
        LB, (Ad @ y.unsqueeze(-1)), upper=False).squeeze(-1)
    n = y.shape[-1]
    logdet = torch.log(psi).sum(-1) + 2.0 * torch.log(
        torch.diagonal(LB, dim1=-2, dim2=-1)).sum(-1)
    quad = (y * y / psi).sum(-1) - (c * c).sum(-1)
    qdiag = (A * A).sum(-2)
    trace = ((kdiag - qdiag) / psi).sum(-1)
    return -0.5 * (n * LOG_2PI + logdet + quad) - 0.5 * trace


class PsiNet(nn.Module):
    r"""Idiosyncratic variance $\psi=\mathrm{softplus}(q(z))+\psi_{floor}$."""

    def __init__(self, latent_dim: int, hidden: int = 32,
                 floor: float = 1e-4, init_psi: float = 0.5,
                 dtype: Any = torch.float64) -> None:
        super().__init__()
        self.floor = float(floor)
        self.q = mlp(latent_dim, hidden, 1, n_hidden=1, dtype=dtype)
        with torch.no_grad():
            self.q[-1].weight.zero_()
            self.q[-1].bias.fill_(math.log(math.expm1(init_psi - floor)))

    def forward(self, z: torch.Tensor) -> torch.Tensor:
        return F.softplus(self.q(z)).squeeze(-1) + self.floor


class LatentGP(nn.Module):
    r"""Paciorek–Schervish kernel + $\psi$ network on the latent $z$.

    ``log_likelihood(z, y)`` uses the exact path when
    $N\le$ ``exact_max_n`` and ``force_sgpr`` is False, otherwise the SGPR
    bound with ``n_inducing`` learnable inducing points (initialised by
    ``init_inducing``).
    """

    def __init__(self, params: NOGPParams, latent_dim: Optional[int] = None,
                 force_sgpr: bool = False) -> None:
        super().__init__()
        d = int(params.latent_dim if latent_dim is None else latent_dim)
        self.params = params
        self.kernel = NonStationaryPaciorekKernel(
            d, hidden=params.kernel_hidden, eps_sigma=params.eps_sigma,
            raw_clip=params.raw_clip, sigma_floor=params.sigma_floor,
            max_bytes=params.max_bytes)
        self.psi_net = PsiNet(d, params.psi_hidden, params.psi_floor)
        self.force_sgpr = bool(force_sgpr)
        self.inducing = nn.Parameter(
            torch.zeros(params.n_inducing, d, dtype=torch.float64))
        self.register_buffer("inducing_ready", torch.tensor(False))

    @torch.no_grad()
    def init_inducing(self, z_pool: torch.Tensor,
                      generator: Optional[torch.Generator] = None) -> None:
        """Inducing points = a seeded random subset of pooled latents."""
        flat = z_pool.reshape(-1, z_pool.shape[-1])
        idx = torch.randperm(flat.shape[0], generator=generator)
        take = idx[: self.inducing.shape[0]]
        self.inducing.copy_(flat[take])
        self.inducing_ready.fill_(True)

    def covariance(self, z: torch.Tensor
                   ) -> Tuple[torch.Tensor, torch.Tensor]:
        """$(K_t,\\psi_t)$ for latents (..., N, d)."""
        return self.kernel.matrix(z), self.psi_net(z)

    def use_sgpr(self, n: int) -> bool:
        return self.force_sgpr or n > self.params.exact_max_n

    def log_likelihood(self, z: torch.Tensor, y: torch.Tensor
                       ) -> torch.Tensor:
        """Per-date log-likelihood (exact) or SGPR bound, (B,)."""
        psi = self.psi_net(z)
        if not self.use_sgpr(z.shape[-2]):
            return exact_log_likelihood(y, self.kernel.matrix(z), psi)
        if not bool(self.inducing_ready):
            raise NOGPNumericalError("SGPR path: call init_inducing first")
        u = self.inducing
        Kuu = self.kernel.forward(u, u)
        Kun = self.kernel.forward(u.expand(z.shape[:-2] + u.shape), z)
        kdiag = self.kernel.forward(z, z, diag=True)
        return sgpr_bound(y, Kuu, Kun, kdiag, psi)
