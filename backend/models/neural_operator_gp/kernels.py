r"""
kernels.py — non-stationary Paciorek–Schervish kernel (§3.6).
================================================================================
With $S=\tfrac12(\Sigma(z)+\Sigma(z'))$,

.. math::
   k(z,z')=\sigma(z)\sigma(z')\,|\Sigma(z)|^{1/4}|\Sigma(z')|^{1/4}|S|^{-1/2}
   \exp\!\big(-(z-z')^\top S^{-1}(z-z')\big).

It is positive semi-definite for any SPD field $\Sigma(\cdot)$ and any
positive $\sigma(\cdot)$ (Paciorek & Schervish 2006; the $\sigma\sigma'$
factor is a congruence by a positive diagonal). With $\Sigma\equiv2\ell^2I$
and constant $\sigma$ it is $\sigma^2\exp(-\|z-z'\|^2/2\ell^2)$, i.e.
$\sigma^2$ times GPyTorch's ``RBFKernel(lengthscale=ℓ)``.

Parametrisation (``SigmaField``):

* $\Sigma(z)=L_\Sigma(z)L_\Sigma(z)^\top+\epsilon_\Sigma I$,
  $\epsilon_\Sigma=10^{-6}$, $L_\Sigma$ lower triangular from an MLP
  $g$ (2 hidden layers of 32, GELU) whose raw outputs $o$ are bounded as
  $c\tanh(o/c)$ ($c=10$, approved decision for test 17) before the
  diagonal goes through ``softplus``. Hence
  $\|\Sigma\|_2\le\|L_\Sigma\|_F^2+\epsilon_\Sigma$ is bounded and the
  computed $\lambda_{\min}(\Sigma)\ge\epsilon_\Sigma-8\,d\,u\,\|\Sigma\|_2$
  even for extreme inputs;
* $\sigma(z)=\mathrm{softplus}(h(z))+10^{-6}$, $h$ an MLP.

The last layers are zero-initialised with biases giving
$\Sigma=2\ell_0^2I$, $\sigma=\sigma_0$: training starts from the
stationary kernel.

Computation: per pair, a batched Cholesky of the $d\times d$ matrix $S$,
unrolled over the matrix indices (loops over $d$ only, everything else
vectorised over the pairs and the batch), its log-determinant and the
triangular solve for the quadratic form, in row chunks sized by
``max_bytes`` so that no (B, N, N, d, d) tensor is ever materialised.
The value is assembled as $\sigma\sigma'\exp(\tfrac14\ln|\Sigma|+
\tfrac14\ln|\Sigma'|-\tfrac12\ln|S|-q)$, which makes the diagonal
exactly $\sigma^2$; ``diag=True`` returns $\sigma(z)^2$ directly.
"""

from __future__ import annotations

import math
from typing import Any, Callable, List, Optional, Tuple

import torch
from gpytorch.kernels import Kernel
from torch import nn
from torch.nn import functional as F
from torch.utils.checkpoint import checkpoint

from .graph import inverse_softplus
from .types import (MIB, NOGPNumericalError, NOGPParamError,
                    NOGPResourceError)

FieldFn = Callable[[torch.Tensor], Tuple[torch.Tensor, torch.Tensor]]


def mlp(d_in: int, hidden: int, d_out: int, n_hidden: int = 2,
        dtype: Any = torch.float64) -> nn.Sequential:
    """Linear-GELU stack with ``n_hidden`` hidden layers of ``hidden``."""
    layers: List[nn.Module] = []
    width = d_in
    for _ in range(n_hidden):
        layers += [nn.Linear(width, hidden, dtype=dtype), nn.GELU()]
        width = hidden
    layers.append(nn.Linear(width, d_out, dtype=dtype))
    return nn.Sequential(*layers)


def small_cholesky(get: Callable[[int, int], torch.Tensor], d: int
                   ) -> List[List[Optional[torch.Tensor]]]:
    r"""Cholesky–Banachiewicz of a batch of $d\times d$ SPD matrices.

    ``get(i, j)`` returns the (i, j) entries over the batch (i >= j).
    Returns the lower factor as nested lists of batch tensors. Loops run
    over the matrix indices only.
    """
    Lf: List[List[Optional[torch.Tensor]]] = [[None] * d for _ in range(d)]
    for i in range(d):
        for j in range(i + 1):
            s = get(i, j)
            for k in range(j):
                s = s - Lf[i][k] * Lf[j][k]
            if i == j:
                Lf[i][i] = torch.sqrt(s)
            else:
                Lf[i][j] = s / Lf[j][j]
    return Lf


def _logdet_and_solve(Lf: List[List[Optional[torch.Tensor]]],
                      rhs: Optional[List[torch.Tensor]], d: int
                      ) -> Tuple[torch.Tensor, Optional[torch.Tensor]]:
    """log|S| and the quadratic form $r^\\top S^{-1}r$ from the factor."""
    logdet = 2.0 * sum(torch.log(Lf[i][i]) for i in range(d))
    if rhs is None:
        return logdet, None
    w: List[torch.Tensor] = []
    for i in range(d):
        s = rhs[i]
        for k in range(i):
            s = s - Lf[i][k] * w[k]
        w.append(s / Lf[i][i])
    q = sum(wi * wi for wi in w)
    return logdet, q


def spd_logdet(Sig: torch.Tensor) -> torch.Tensor:
    """log-determinant of a batch of small SPD matrices (..., d, d)."""
    d = Sig.shape[-1]
    Lf = small_cholesky(lambda i, j: Sig[..., i, j], d)
    return _logdet_and_solve(Lf, None, d)[0]


def paciorek_matrix(z1: torch.Tensor, z2: torch.Tensor,
                    Sig1: torch.Tensor, Sig2: torch.Tensor,
                    s1: torch.Tensor, s2: torch.Tensor,
                    max_bytes: int = 256 * MIB) -> torch.Tensor:
    r"""$[k(z_{1,a},z_{2,b})]_{ab}$ for (..., n, d) and (..., m, d) inputs.

    ``Sig*`` are (..., n|m, d, d) SPD matrices, ``s*`` (..., n|m) positive
    amplitudes. Row chunks keep the per-chunk working set below
    ``max_bytes``. Under autograd the intermediates of every chunk would
    stay saved until backward; when their total exceeds ``max_bytes``
    each chunk is wrapped in ``torch.utils.checkpoint`` (recomputed in
    backward), so only the chunk outputs are kept.
    """
    d = z1.shape[-1]
    n, m = z1.shape[-2], z2.shape[-2]
    batch = torch.broadcast_shapes(z1.shape[:-2], z2.shape[:-2])
    nb = int(math.prod(batch)) if batch else 1
    ld1 = spd_logdet(Sig1)
    ld2 = spd_logdet(Sig2)
    amp2 = s2.unsqueeze(-2)
    # tensors per row: S entries, factor, rhs, solve (also what autograd
    # saves per row: about 3d^2 + 6d + 24 arrays of (nb, m) float64)
    per_row = nb * m * 8 * (3 * d * d + 6 * d + 24)
    if per_row > max_bytes:
        raise NOGPResourceError(
            f"one kernel row needs {per_row / MIB:.1f} MiB, above "
            f"max_bytes = {max_bytes / MIB:.1f} MiB")
    grad = torch.is_grad_enabled() and any(
        t.requires_grad for t in (z1, z2, Sig1, Sig2, s1, s2))
    recompute = grad and n * per_row > max_bytes
    # with recomputation a chunk's forward and its backward coexist, so a
    # chunk gets half of the budget
    rows = max(1, int(max_bytes // (per_row * (2 if recompute else 1))))

    def block(a: int, b: int, z1c: torch.Tensor, S1c: torch.Tensor,
              ld1c: torch.Tensor, s1c: torch.Tensor, z2_: torch.Tensor,
              Sig2_: torch.Tensor, ld2_: torch.Tensor,
              amp2_: torch.Tensor) -> torch.Tensor:
        S1 = S1c[..., :, None, :, :]
        S2 = Sig2_[..., None, :, :, :]
        r = z1c[..., :, None, :] - z2_[..., None, :, :]
        Lf = small_cholesky(lambda i, j: 0.5 * (S1[..., i, j] + S2[..., i, j]),
                            d)
        ldS, q = _logdet_and_solve(Lf, [r[..., i] for i in range(d)], d)
        expo = (0.25 * ld1c[..., :, None] + 0.25 * ld2_[..., None, :]
                - 0.5 * ldS - q)
        return s1c[..., :, None] * amp2_ * torch.exp(expo)

    out = []
    for a in range(0, n, rows):
        b = min(n, a + rows)
        args = (a, b, z1[..., a:b, :], Sig1[..., a:b, :, :], ld1[..., a:b],
                s1[..., a:b], z2, Sig2, ld2, amp2)
        if recompute:
            out.append(checkpoint(block, *args, use_reentrant=False))
        else:
            out.append(block(*args))
    K = torch.cat(out, dim=-2) if len(out) > 1 else out[0]
    if not torch.isfinite(K).all():
        raise NOGPNumericalError("non-finite Paciorek kernel entries "
                                 "(S not numerically positive definite)")
    return K


class SigmaField(nn.Module):
    r"""$z\mapsto(\Sigma(z),\sigma(z))$, bounded MLP parametrisation."""

    def __init__(self, input_dim: int, hidden: int = 32,
                 eps_sigma: float = 1e-6, raw_clip: float = 10.0,
                 sigma_floor: float = 1e-6, init_lengthscale: float = 1.0,
                 init_sigma: float = 1.0, dtype: Any = torch.float64
                 ) -> None:
        super().__init__()
        d = int(input_dim)
        self.d = d
        self.eps_sigma = float(eps_sigma)
        self.raw_clip = float(raw_clip)
        self.sigma_floor = float(sigma_floor)
        n_tri = d * (d + 1) // 2
        self.g = mlp(d, hidden, n_tri, dtype=dtype)
        self.h = mlp(d, hidden, 1, dtype=dtype)
        rows, cols = torch.tril_indices(d, d)
        self.register_buffer("tri_rows", rows, persistent=False)
        self.register_buffer("tri_cols", cols, persistent=False)
        self.register_buffer("is_diag", rows == cols, persistent=False)
        # start from Sigma = 2 l0^2 I and sigma = sigma0 (stationary)
        diag_target = math.sqrt(max(2.0 * init_lengthscale ** 2
                                    - self.eps_sigma, 1e-300))
        raw_diag = inverse_softplus(diag_target)
        if abs(raw_diag) >= self.raw_clip:
            raise NOGPParamError("init_lengthscale outside the bounded range")
        bias = torch.zeros(n_tri, dtype=dtype)
        bias[rows == cols] = self.raw_clip * math.atanh(raw_diag
                                                        / self.raw_clip)
        with torch.no_grad():
            self.g[-1].weight.zero_()
            self.g[-1].bias.copy_(bias)
            self.h[-1].weight.zero_()
            self.h[-1].bias.fill_(inverse_softplus(init_sigma
                                                   - self.sigma_floor))

    def factor(self, z: torch.Tensor) -> torch.Tensor:
        """$L_\\Sigma(z)$ (..., d, d), lower triangular, positive diagonal."""
        c = self.raw_clip
        raw = c * torch.tanh(self.g(z) / c)
        vals = torch.where(self.is_diag, F.softplus(raw), raw)
        L = z.new_zeros(z.shape[:-1] + (self.d, self.d))
        L[..., self.tri_rows, self.tri_cols] = vals
        return L

    def forward(self, z: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        L = self.factor(z)
        eye = torch.eye(self.d, dtype=z.dtype, device=z.device)
        Sig = L @ L.transpose(-1, -2) + self.eps_sigma * eye
        Sig = 0.5 * (Sig + Sig.transpose(-1, -2))
        sigma = F.softplus(self.h(z)).squeeze(-1) + self.sigma_floor
        return Sig, sigma

    def lengthscale(self, z: torch.Tensor) -> torch.Tensor:
        r"""Isotropic-equivalent length $\sqrt{\mathrm{tr}\,\Sigma/(2d)}$."""
        Sig, _ = self.forward(z)
        tr = torch.diagonal(Sig, dim1=-2, dim2=-1).sum(-1)
        return torch.sqrt(tr / (2.0 * self.d))


class NonStationaryPaciorekKernel(Kernel):
    r"""GPyTorch kernel $k(z,z')$ of Paciorek & Schervish (2006), §3.6.

    ``field`` defaults to a ``SigmaField``; any module or callable
    returning ``(Sigma (..., n, d, d), sigma (..., n))`` can be passed
    (used by the tests to impose a given SPD field).
    """

    has_lengthscale = False

    def __init__(self, input_dim: int, hidden: int = 32,
                 eps_sigma: float = 1e-6, raw_clip: float = 10.0,
                 sigma_floor: float = 1e-6, max_bytes: int = 256 * MIB,
                 init_lengthscale: float = 1.0, init_sigma: float = 1.0,
                 field: Optional[FieldFn] = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.input_dim = int(input_dim)
        self.max_bytes = int(max_bytes)
        if field is None:
            field = SigmaField(input_dim, hidden, eps_sigma, raw_clip,
                               sigma_floor, init_lengthscale, init_sigma)
        self.field = field

    def forward(self, x1: torch.Tensor, x2: torch.Tensor,
                diag: bool = False, last_dim_is_batch: bool = False,
                **params: Any) -> torch.Tensor:
        if last_dim_is_batch:
            raise NotImplementedError("last_dim_is_batch is not supported")
        Sig1, s1 = self.field(x1)
        if diag:
            return s1 * s1
        if x2 is x1:
            Sig2, s2 = Sig1, s1
        else:
            Sig2, s2 = self.field(x2)
        return paciorek_matrix(x1, x2, Sig1, Sig2, s1, s2, self.max_bytes)

    def matrix(self, z: torch.Tensor) -> torch.Tensor:
        """Dense $K=[k(z_i,z_j)]$ for (..., n, d) (bypasses lazy tensors)."""
        return self.forward(z, z)
