r"""
training.py — temporal split, optimisation, early stopping, ensemble (§3.8).
================================================================================
**Pre-registered temporal split.** Over the $n$ samples that have a target,
with an embargo of $E=P$ days between blocks:

.. math:: u=n-2E,\quad n_{tr}=\mathrm{round}(0.6u),\quad
          n_{va}=\mathrm{round}(0.2u),\quad n_{te}=u-n_{tr}-n_{va},

train $=[0,n_{tr})$, val $=[n_{tr}+E,\,n_{tr}+E+n_{va})$,
test $=[n_{tr}+2E+n_{va},\,n)$. A validation window of $P$ days therefore
never overlaps a training target, and likewise for test. The static graph
is estimated on the $W_g$ days strictly before the first training day.

**Optimisation.** Loss $-\frac1{B_tN}\sum_{t\in\text{batch}}\log
p(y_{\cdot,t+1}\mid Z_t)$ on minibatches of $B_t=32$ dates (exact GP
likelihood), Adam (lr $10^{-3}$, weight decay $10^{-4}$, coupled L2), at
most 200 epochs, early stopping on the mean validation log-likelihood per
date and asset with patience 20; the best weights are restored. The test
block is never passed to the training routine; the indices actually read
are recorded and checked.

**Ensemble.** 5 independent seeds; $\bar K_t=\frac15\sum_sK^{(s)}_t$ (PSD
as a mean of PSD matrices) and $\bar\psi_t=\frac15\sum_s\psi^{(s)}_t$; no
seed selection.

**Determinism.** ``torch.manual_seed`` and
``torch.use_deterministic_algorithms(True)`` (restored on exit); the
minibatch order comes from a seeded ``torch.Generator``.

**Ablations** (§3.9). ``RBFHeadModel``: the latent and $\psi$ of a trained
model are frozen and a stationary ``ScaleKernel(RBFKernel)`` is fitted on
the same latent with the same discipline. ``encoder_kind="linear"``: the
latent is a linear projection of the window (no HG-GFNO).
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import math
import time
from dataclasses import dataclass, field
from typing import (Any, Callable, Dict, Iterator, List, Optional, Sequence,
                    Tuple)

import gpytorch
import numpy as np
import torch
from torch import nn

from .gp import LatentGP, exact_log_likelihood
from .graph import balanced_gamma, static_graph
from .layers import HGGFNOEncoder, LinearEncoder
from .preprocessing import NOGPDataset
from .types import NOGPInputError, NOGPParams, StaticGraph, read_only

DT = torch.float64
Logger = Optional[Callable[[str], None]]


# ------------------------------------------------------------------ split --

@dataclass(frozen=True, slots=True)
class TemporalSplit:
    """Sample positions of the three blocks (all with a target)."""

    train: np.ndarray
    val: np.ndarray
    test: np.ndarray
    embargo: int
    n_samples: int

    def __post_init__(self) -> None:
        for name in ("train", "val", "test"):
            object.__setattr__(self, name,
                               read_only(getattr(self, name), np.int64))

    def check(self) -> None:
        if min(self.train.size, self.val.size, self.test.size) < 1:
            raise NOGPInputError("empty block in the temporal split")
        if not (self.train[-1] + self.embargo < self.val[0]
                and self.val[-1] + self.embargo < self.test[0]):
            raise NOGPInputError("embargo violated")

    def to_dict(self) -> Dict[str, Any]:
        def rng(a: np.ndarray) -> List[int]:
            return [int(a[0]), int(a[-1])]
        return {"train": rng(self.train), "val": rng(self.val),
                "test": rng(self.test), "embargo": self.embargo,
                "n_samples": self.n_samples}


def temporal_split(n: int, params: NOGPParams) -> TemporalSplit:
    """60/20/20 split of ``n`` samples with an embargo of ``P`` samples."""
    E = params.embargo_days
    u = n - 2 * E
    n_tr = int(round(params.split_train * u))
    n_va = int(round(params.split_val * u))
    n_te = u - n_tr - n_va
    if min(n_tr, n_va, n_te) < 1:
        raise NOGPInputError(f"not enough samples ({n}) for the split")
    tr = np.arange(0, n_tr)
    va = np.arange(n_tr + E, n_tr + E + n_va)
    te = np.arange(n_tr + 2 * E + n_va, n)
    sp = TemporalSplit(train=tr, val=va, test=te, embargo=E, n_samples=n)
    sp.check()
    return sp


# ------------------------------------------------------------------ models --

class NOGPModel(nn.Module):
    """Encoder (HG-GFNO or linear) + Paciorek–Schervish latent GP."""

    def __init__(self, params: NOGPParams, encoder_kind: str = "hggfno",
                 gamma_init: float = 0.01) -> None:
        super().__init__()
        self.params = params
        self.encoder_kind = encoder_kind
        if encoder_kind == "hggfno":
            self.encoder: nn.Module = HGGFNOEncoder(params, gamma_init)
        elif encoder_kind == "linear":
            self.encoder = LinearEncoder(params)
        else:
            raise ValueError(f"unknown encoder {encoder_kind!r}")
        self.gp = LatentGP(params, force_sgpr=params.force_sgpr)

    def latent(self, X: torch.Tensor, A: torch.Tensor) -> torch.Tensor:
        return self.encoder(X, A)

    def covariance_from_latent(self, z: torch.Tensor
                               ) -> Tuple[torch.Tensor, torch.Tensor]:
        return self.gp.covariance(z)

    def log_likelihood(self, X: torch.Tensor, A: torch.Tensor,
                       Y: torch.Tensor) -> torch.Tensor:
        return self.gp.log_likelihood(self.latent(X, A), Y)

    def trainable(self) -> Iterator[nn.Parameter]:
        return (p for p in self.parameters() if p.requires_grad)


class RBFHeadModel(nn.Module):
    """Ablation: frozen latent and psi of ``base``, stationary RBF kernel."""

    def __init__(self, base: NOGPModel) -> None:
        super().__init__()
        self.base = copy.deepcopy(base)
        for p in self.base.parameters():
            p.requires_grad_(False)
        self.kernel = gpytorch.kernels.ScaleKernel(
            gpytorch.kernels.RBFKernel()).to(DT)
        self.kernel.base_kernel.lengthscale = torch.tensor(1.0, dtype=DT)
        self.kernel.outputscale = torch.tensor(1.0, dtype=DT)
        self.params = base.params

    def latent(self, X: torch.Tensor, A: torch.Tensor) -> torch.Tensor:
        with torch.no_grad():
            return self.base.latent(X, A)

    def covariance_from_latent(self, z: torch.Tensor
                               ) -> Tuple[torch.Tensor, torch.Tensor]:
        K = self.kernel(z).to_dense()
        with torch.no_grad():
            psi = self.base.gp.psi_net(z)
        return K, psi

    def log_likelihood(self, X: torch.Tensor, A: torch.Tensor,
                       Y: torch.Tensor) -> torch.Tensor:
        K, psi = self.covariance_from_latent(self.latent(X, A))
        return exact_log_likelihood(Y, K, psi)

    def trainable(self) -> Iterator[nn.Parameter]:
        return iter(self.kernel.parameters())


def count_parameters(model: nn.Module, trainable_only: bool = True,
                     n_assets: Optional[int] = None) -> int:
    """Parameter count; with ``n_assets`` the inducing points are left out
    when the GP of ``model`` takes the exact path for that N (unused)."""
    ps = model.trainable() if hasattr(model, "trainable") \
        else model.parameters()
    if not trainable_only:
        ps = model.parameters()
    skip = set()
    gp = getattr(model, "gp", None)
    if n_assets is not None and gp is not None \
            and not gp.use_sgpr(int(n_assets)):
        skip.add(id(gp.inducing))
    return int(sum(p.numel() for p in ps if id(p) not in skip))


# ------------------------------------------------------------ determinism --

@contextlib.contextmanager
def deterministic(seed: int) -> Iterator[None]:
    """Seed torch and enable deterministic algorithms (restored on exit)."""
    prev = torch.are_deterministic_algorithms_enabled()
    torch.use_deterministic_algorithms(True)
    torch.manual_seed(int(seed))
    try:
        yield
    finally:
        torch.use_deterministic_algorithms(prev)


# ---------------------------------------------------------------- training --

@dataclass
class TrainHistory:
    """Per-epoch losses, the early-stopping state and the indices read."""

    seed: int
    train_loss: List[float] = field(default_factory=list)
    val_ll: List[float] = field(default_factory=list)
    best_epoch: int = -1
    best_val_ll: float = -math.inf
    epochs_run: int = 0
    stopped_early: bool = False
    n_params: int = 0
    seconds: float = 0.0
    touched_train: List[int] = field(default_factory=list)
    touched_val: List[int] = field(default_factory=list)
    # fingerprints of the target rows actually read (audit of the data,
    # not of the indices): blake2b-64 of each Y row's bytes
    read_train_fp: List[str] = field(default_factory=list)
    read_val_fp: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {"seed": self.seed, "train_loss": self.train_loss,
                "val_ll": self.val_ll, "best_epoch": self.best_epoch,
                "best_val_ll": self.best_val_ll,
                "epochs_run": self.epochs_run,
                "stopped_early": self.stopped_early,
                "n_params": self.n_params, "seconds": self.seconds}


def row_fingerprints(Y: torch.Tensor) -> List[str]:
    """blake2b-64 hex digest of every row of a 2-D float64 tensor."""
    arr = np.ascontiguousarray(Y.detach().numpy())
    return [hashlib.blake2b(r.tobytes(), digest_size=8).hexdigest()
            for r in arr]


def _mean_ll(model: nn.Module, X: torch.Tensor, A: torch.Tensor,
             Y: torch.Tensor, batch: int) -> float:
    """Mean log-likelihood per date and asset, no gradient."""
    tot, n = 0.0, 0
    with torch.no_grad():
        for a in range(0, X.shape[0], batch):
            ll = model.log_likelihood(X[a:a + batch], A, Y[a:a + batch])
            tot += float(ll.sum())
            n += ll.shape[0]
    return tot / (n * Y.shape[-1])


def train_model(model: nn.Module, X: torch.Tensor, Y: torch.Tensor,
                A: torch.Tensor, train_pos: np.ndarray, val_pos: np.ndarray,
                params: NOGPParams, seed: int, log: Logger = None,
                max_epochs: Optional[int] = None) -> TrainHistory:
    r"""Adam + early stopping on the validation block.

    ``X``, ``Y`` hold only the samples the routine may read (train and
    validation); ``train_pos`` / ``val_pos`` index into them. Returns the
    history; ``model`` ends with the best validation weights.
    """
    hist = TrainHistory(seed=int(seed))
    t0 = time.perf_counter()
    epochs = params.max_epochs if max_epochs is None else int(max_epochs)
    with deterministic(seed):
        opt = torch.optim.Adam(list(model.trainable()), lr=params.lr,
                               weight_decay=params.weight_decay)
        gen = torch.Generator().manual_seed(int(seed))
        Xv = X[torch.as_tensor(val_pos)]
        Yv = Y[torch.as_tensor(val_pos)]
        tr = torch.as_tensor(train_pos)
        best_state = copy.deepcopy(model.state_dict())
        bad = 0
        hist.n_params = count_parameters(model, n_assets=Y.shape[-1])
        seen_tr, seen_va = set(), set(int(i) for i in val_pos)
        fp_tr: set = set()
        fp_va = row_fingerprints(Yv)                 # what _mean_ll reads
        for epoch in range(epochs):
            model.train()
            order = tr[torch.randperm(tr.numel(), generator=gen)]
            losses = []
            for a in range(0, order.numel(), params.batch_dates):
                idx = order[a:a + params.batch_dates]
                seen_tr.update(int(i) for i in idx)
                Yb = Y[idx]
                fp_tr.update(row_fingerprints(Yb))
                opt.zero_grad()
                ll = model.log_likelihood(X[idx], A, Yb)
                loss = -ll.sum() / (idx.numel() * Y.shape[-1])
                loss.backward()
                opt.step()
                losses.append(float(loss.detach()))
            model.eval()
            v = _mean_ll(model, Xv, A, Yv, params.batch_dates)
            hist.train_loss.append(float(np.mean(losses)))
            hist.val_ll.append(v)
            hist.epochs_run = epoch + 1
            if v > hist.best_val_ll:
                hist.best_val_ll, hist.best_epoch = v, epoch
                best_state = copy.deepcopy(model.state_dict())
                bad = 0
            else:
                bad += 1
            if log is not None:
                log(f"seed {seed} epoch {epoch + 1}: train "
                    f"{hist.train_loss[-1]:.5f} val {v:.5f}")
            if bad >= params.patience:
                hist.stopped_early = True
                break
        model.load_state_dict(best_state)
    hist.touched_train = sorted(seen_tr)
    hist.touched_val = sorted(seen_va)
    hist.read_train_fp = sorted(fp_tr)
    hist.read_val_fp = sorted(set(fp_va))
    hist.seconds = time.perf_counter() - t0
    return hist


# ---------------------------------------------------------------- ensemble --

@dataclass
class EnsembleFit:
    """Trained seeds, their histories, the split and the static graph."""

    params: NOGPParams
    models: List[nn.Module]
    histories: List[TrainHistory]
    split: TemporalSplit
    graph: StaticGraph
    encoder_kind: str = "hggfno"
    gamma_init: Optional[float] = None

    @property
    def A_static(self) -> torch.Tensor:
        return torch.tensor(np.array(self.graph.adjacency), dtype=DT)

    def n_params(self) -> int:
        return count_parameters(self.models[0],
                                n_assets=self.graph.adjacency.shape[0])


def dataset_tensors(ds: NOGPDataset) -> Tuple[torch.Tensor, torch.Tensor]:
    return (torch.tensor(np.array(ds.X), dtype=DT),
            torch.tensor(np.array(ds.target), dtype=DT))


def graph_for(ds: NOGPDataset, params: NOGPParams) -> StaticGraph:
    """$A_s$ on the $W_g$ days strictly before the first training day."""
    a, b = ds.graph_rows(0)
    if a < ds.burn_in:
        raise NOGPInputError("graph window overlaps the EWMA burn-in")
    return static_graph(ds.y[a:b], params.knn_k, window_start=a)


def fit_ensemble(ds: NOGPDataset, params: NOGPParams,
                 encoder_kind: str = "hggfno",
                 seeds: Optional[Sequence[int]] = None, log: Logger = None,
                 max_epochs: Optional[int] = None) -> EnsembleFit:
    """Train one model per seed on the pre-registered split."""
    n_target = int(np.sum(ds.has_target()))
    if n_target != ds.n_samples - 1 and n_target != ds.n_samples:
        raise NOGPInputError("targets must be contiguous from the start")
    split = temporal_split(n_target, params)
    graph = graph_for(ds, params)
    X, Y = dataset_tensors(ds)
    allowed = np.concatenate([split.train, split.val])
    Xa, Ya = X[torch.as_tensor(allowed)], Y[torch.as_tensor(allowed)]
    tr_pos = np.arange(split.train.size)
    va_pos = np.arange(split.train.size, allowed.size)
    A = torch.tensor(np.array(graph.adjacency), dtype=DT)
    gamma0 = balanced_gamma(graph.adjacency)
    models, hists = [], []
    for seed in (params.seeds() if seeds is None else seeds):
        with deterministic(seed):
            model = NOGPModel(params, encoder_kind, gamma0)
            if model.gp.use_sgpr(ds.n_assets):
                # inducing points: a seeded subset of the initial latents
                # of at most batch_dates TRAINING dates (never validation
                # or test), encoded in one minibatch-sized pass
                g = torch.Generator().manual_seed(int(seed))
                pick = torch.randperm(tr_pos.size, generator=g)
                rows = torch.as_tensor(tr_pos)[pick[:params.batch_dates]]
                with torch.no_grad():
                    z0 = model.latent(Xa[rows], A)
                model.gp.init_inducing(z0, g)
        h = train_model(model, Xa, Ya, A, tr_pos, va_pos, params, seed,
                        log, max_epochs)
        # map positions back to sample indices for the audit trail
        h.touched_train = [int(allowed[i]) for i in h.touched_train]
        h.touched_val = [int(allowed[i]) for i in h.touched_val]
        models.append(model.eval())
        hists.append(h)
    return EnsembleFit(params=params, models=models, histories=hists,
                       split=split, graph=graph, encoder_kind=encoder_kind,
                       gamma_init=gamma0)


def fit_rbf_ablation(fit: EnsembleFit, ds: NOGPDataset, log: Logger = None,
                     max_epochs: Optional[int] = None) -> EnsembleFit:
    """Stationary RBF kernel on the frozen latent of every seed."""
    X, Y = dataset_tensors(ds)
    sp = fit.split
    allowed = np.concatenate([sp.train, sp.val])
    Xa, Ya = X[torch.as_tensor(allowed)], Y[torch.as_tensor(allowed)]
    tr_pos = np.arange(sp.train.size)
    va_pos = np.arange(sp.train.size, allowed.size)
    models, hists = [], []
    for base, h0 in zip(fit.models, fit.histories):
        with deterministic(h0.seed):
            m = RBFHeadModel(base)
        h = train_model(m, Xa, Ya, fit.A_static, tr_pos, va_pos, fit.params,
                        h0.seed, log, max_epochs)
        h.touched_train = [int(allowed[i]) for i in h.touched_train]
        h.touched_val = [int(allowed[i]) for i in h.touched_val]
        models.append(m.eval())
        hists.append(h)
    return EnsembleFit(params=fit.params, models=models, histories=hists,
                       split=sp, graph=fit.graph, encoder_kind="rbf_head")


# --------------------------------------------------------------- inference --

@torch.no_grad()
def predict(models: Sequence[nn.Module], X: torch.Tensor, A: torch.Tensor,
            batch: int = 32, with_graph: bool = False) -> Dict[str, Any]:
    r"""Ensemble $\bar K_t$, $\bar\psi_t$ (numpy) for every row of ``X``.

    With ``with_graph`` also the per-seed latents and the mean adjacency
    $\bar A(t)=\frac1S\sum_sA^{(s)}(t)$ (HG-GFNO encoders only).
    """
    n = X.shape[0]
    N = X.shape[1]
    S = len(models)
    Kbar = np.zeros((n, N, N))
    psibar = np.zeros((n, N))
    zs: List[np.ndarray] = []
    Abar = np.zeros((n, N, N)) if with_graph else None
    for m in models:
        zm = np.zeros((n, N, m.params.latent_dim))
        for a in range(0, n, batch):
            xb = X[a:a + batch]
            if with_graph and hasattr(m, "encoder") and \
                    m.encoder_kind == "hggfno":
                z, _L, Ab = m.encoder(xb, A, return_graph=True)
                Abar[a:a + batch] += Ab.numpy() / S
            else:
                z = m.latent(xb, A)
            K, psi = m.covariance_from_latent(z)
            Kbar[a:a + batch] += K.numpy() / S
            psibar[a:a + batch] += psi.numpy() / S
            zm[a:a + batch] = z.numpy()
        zs.append(zm)
    out: Dict[str, Any] = {"K": Kbar, "psi": psibar, "z": zs}
    if with_graph:
        out["A"] = Abar
    return out
