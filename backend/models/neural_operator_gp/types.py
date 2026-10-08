r"""
types.py — typed contracts of the nogp package (pure Python, no torch).
================================================================================
Frozen, slotted dataclasses for the parameters and the numpy-only results,
the exception hierarchy, canonical JSON and the SHA-256 parameter hash.

Exception hierarchy::

    NOGPError(Exception)
      NOGPInputError(NOGPError, ValueError)          bad data
      NOGPParamError(NOGPError, ValueError)          bad / inconsistent params
      NOGPResourceError(NOGPError, RuntimeError)     memory budget exceeded
      NOGPNumericalError(NOGPError, ArithmeticError) factorisation failures
      NOGPDependencyError(NOGPError, ImportError)    torch/gpytorch missing
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass
from typing import Any, Dict, Mapping, Optional, Tuple

import numpy as np

NOGP_VERSION = "nogp.v1"
CALIBRATION_STATUS = "uncalibrated"
MIB = 2 ** 20
N_INPUT_CHANNELS = 2            # c_0: y and the standardised ln sigma_hat
ML_MISSING_REASON = ("torch/gpytorch not installed "
                     "(backend/requirements-ml.txt)")


class NOGPError(Exception):
    """Base class of every nogp error."""


class NOGPInputError(NOGPError, ValueError):
    """The data cannot be analysed (non-finite, too short, ...)."""


class NOGPParamError(NOGPError, ValueError):
    """A parameter is out of range or inconsistent with another."""


class NOGPResourceError(NOGPError, RuntimeError):
    """A single allocation would exceed the configured memory budget."""


class NOGPNumericalError(NOGPError, ArithmeticError):
    """A factorisation failed (matrix not numerically positive definite)."""


class NOGPDependencyError(NOGPError, ImportError):
    """The optional ML extra (torch / gpytorch) is not installed."""


# ----------------------------------------------------------------- helpers --

def _json_default(o: Any) -> Any:
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return float(o)
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, tuple):
        return list(o)
    raise TypeError(f"not JSON serialisable: {type(o)!r}")


def canonical_json(obj: Any) -> str:
    """Deterministic JSON (sorted keys, no whitespace)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      allow_nan=True, default=_json_default)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def json_safe(obj: Any) -> Any:
    """Recursively convert to plain JSON types; NaN / inf become None."""
    if obj is None or isinstance(obj, (bool, str)):
        return obj
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, (int, np.integer)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        v = float(obj)
        return v if math.isfinite(v) else None
    if isinstance(obj, np.ndarray):
        return json_safe(obj.tolist())
    if isinstance(obj, Mapping):
        return {str(k): json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [json_safe(v) for v in obj]
    raise TypeError(f"not JSON serialisable: {type(obj)!r}")


def _check_int(name: str, v: Any, lo: Optional[int] = None,
               hi: Optional[int] = None) -> None:
    if isinstance(v, bool) or not isinstance(v, (int, np.integer)):
        raise NOGPParamError(f"{name} must be an int, got {v!r}")
    if lo is not None and v < lo:
        raise NOGPParamError(f"{name} must be >= {lo}, got {v}")
    if hi is not None and v > hi:
        raise NOGPParamError(f"{name} must be <= {hi}, got {v}")


def _check_float(name: str, v: Any, lo: float, hi: float,
                 lo_open: bool = False, hi_open: bool = False) -> None:
    if isinstance(v, bool) or not isinstance(
            v, (int, float, np.integer, np.floating)):
        raise NOGPParamError(f"{name} must be a number, got {v!r}")
    x = float(v)
    if not math.isfinite(x):
        raise NOGPParamError(f"{name} must be finite, got {v!r}")
    if (x <= lo if lo_open else x < lo) or (x >= hi if hi_open else x > hi):
        raise NOGPParamError(f"{name} out of range: {v}")


# -------------------------------------------------------------- parameters --

EVAL_ONLY_FIELDS = frozenset({"hac_lag", "granger_lags", "granger_q",
                              "granger_boot", "baseline_window",
                              "max_bytes"})


@dataclass(frozen=True, slots=True)
class NOGPParams:
    r"""All hyper-parameters of the model (master prompt §3).

    Data (§3.1): ``window`` $P$, EWMA $\lambda$ and burn-in. Static graph
    (§3.2): ``graph_window`` days, symmetric kNN with ``knn_k``. Hybrid
    Laplacian (§3.3): embedding $d_e$. Filter (§3.4): Chebyshev order $K$
    and the frequency band edges. Encoder (§3.5): $c$ channels, layers,
    $d_z$. Kernel (§3.6): MLP width, $\epsilon_\Sigma$, the floor of
    $\sigma$ and the bound $c$ of the raw MLP outputs ($c\tanh(\cdot/c)$).
    GP (§3.7): $\psi$ floor, exact-path limit, inducing points. Training
    (§3.8), evaluation / directions (§3.9-3.10) and the memory budget.
    """

    # 3.1 data and causal features
    window: int = 21
    ewma_lambda: float = 0.94
    ewma_burn_in: int = 20
    logvol_window: int = 252
    # 3.2 static graph
    graph_window: int = 252
    knn_k: int = 5
    # 3.3 hybrid Laplacian
    embed_dim: int = 8
    embed_hidden: int = 32
    # 3.4 spectral filter
    cheb_order: int = 6
    band_low: float = 2.0 / 3.0
    band_high: float = 4.0 / 3.0
    # 3.5 encoder
    channels: int = 32
    n_layers: int = 2
    latent_dim: int = 4
    lift_hidden: int = 32
    # 3.6 kernel
    kernel_hidden: int = 32
    eps_sigma: float = 1e-6
    sigma_floor: float = 1e-6
    raw_clip: float = 10.0
    # 3.7 GP
    psi_floor: float = 1e-4
    psi_hidden: int = 32
    exact_max_n: int = 512
    n_inducing: int = 64
    force_sgpr: bool = False
    # 3.8 training
    split_train: float = 0.6
    split_val: float = 0.2
    embargo: Optional[int] = None          # None -> window (P)
    batch_dates: int = 32
    lr: float = 1e-3
    weight_decay: float = 1e-4
    max_epochs: int = 200
    patience: int = 20
    n_seeds: int = 5
    base_seed: int = 20261008
    # 3.9 / 3.10 evaluation and directions
    baseline_window: int = 252
    hac_lag: int = 5
    granger_lags: int = 2
    granger_q: float = 0.10
    granger_boot: int = 20
    # resources
    max_bytes: int = 256 * MIB

    def __post_init__(self) -> None:
        _check_int("window", self.window, lo=2)
        _check_float("ewma_lambda", self.ewma_lambda, 0.0, 1.0,
                     lo_open=True, hi_open=True)
        _check_int("ewma_burn_in", self.ewma_burn_in, lo=1)
        _check_int("logvol_window", self.logvol_window, lo=2)
        _check_int("graph_window", self.graph_window, lo=10)
        _check_int("knn_k", self.knn_k, lo=1)
        _check_int("embed_dim", self.embed_dim, lo=1)
        _check_int("embed_hidden", self.embed_hidden, lo=1)
        _check_int("cheb_order", self.cheb_order, lo=0)
        _check_float("band_low", self.band_low, 0.0, 2.0, lo_open=True,
                     hi_open=True)
        _check_float("band_high", self.band_high, float(self.band_low), 2.0,
                     lo_open=True, hi_open=True)
        _check_int("channels", self.channels, lo=1)
        _check_int("n_layers", self.n_layers, lo=0)
        _check_int("latent_dim", self.latent_dim, lo=1)
        _check_int("lift_hidden", self.lift_hidden, lo=1)
        _check_int("kernel_hidden", self.kernel_hidden, lo=1)
        _check_float("eps_sigma", self.eps_sigma, 0.0, 1.0, lo_open=True)
        _check_float("sigma_floor", self.sigma_floor, 0.0, 1.0, lo_open=True)
        _check_float("raw_clip", self.raw_clip, 0.0, 1e3, lo_open=True)
        _check_float("psi_floor", self.psi_floor, 0.0, 1.0, lo_open=True)
        _check_int("psi_hidden", self.psi_hidden, lo=1)
        _check_int("exact_max_n", self.exact_max_n, lo=1)
        _check_int("n_inducing", self.n_inducing, lo=1)
        _check_float("split_train", self.split_train, 0.0, 1.0,
                     lo_open=True, hi_open=True)
        _check_float("split_val", self.split_val, 0.0, 1.0, lo_open=True,
                     hi_open=True)
        if self.split_train + self.split_val >= 1.0:
            raise NOGPParamError("split_train + split_val must be < 1")
        if self.embargo is not None:
            _check_int("embargo", self.embargo, lo=0)
        _check_int("batch_dates", self.batch_dates, lo=1)
        _check_float("lr", self.lr, 0.0, 1.0, lo_open=True)
        _check_float("weight_decay", self.weight_decay, 0.0, 1.0)
        _check_int("max_epochs", self.max_epochs, lo=1)
        _check_int("patience", self.patience, lo=1)
        _check_int("n_seeds", self.n_seeds, lo=1)
        _check_int("base_seed", self.base_seed, lo=0)
        _check_int("baseline_window", self.baseline_window, lo=10)
        _check_int("hac_lag", self.hac_lag, lo=0)
        _check_int("granger_lags", self.granger_lags, lo=1)
        _check_int("granger_boot", self.granger_boot, lo=0)
        _check_float("granger_q", self.granger_q, 0.0, 1.0, lo_open=True,
                     hi_open=True)
        _check_int("max_bytes", self.max_bytes, lo=MIB)

    # ------------------------------------------------------------ derived --

    @property
    def embargo_days(self) -> int:
        """Embargo between blocks; the prompt fixes it at $P$ days."""
        return self.window if self.embargo is None else int(self.embargo)

    @property
    def split_test(self) -> float:
        return 1.0 - self.split_train - self.split_val

    @property
    def n_features(self) -> int:
        """Flattened window size $c_0 P$."""
        return N_INPUT_CHANNELS * self.window

    def seeds(self) -> Tuple[int, ...]:
        """The ensemble seeds, a deterministic function of base_seed."""
        return tuple(self.base_seed + 1000 * s for s in range(self.n_seeds))

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def params_hash(self) -> str:
        """SHA-256 of the canonical JSON of every field."""
        return sha256_hex(canonical_json(self.to_dict()))

    def model_hash(self) -> str:
        """SHA-256 of the fields that determine the trained model and the
        test block (evaluation-only and resource fields excluded): two
        checkpoints with the same model hash on the same panel are the same
        model, so their test block may be evaluated only once."""
        d = {k: v for k, v in self.to_dict().items()
             if k not in EVAL_ONLY_FIELDS}
        return sha256_hex(canonical_json(d))


def coerce_params(p: Any) -> NOGPParams:
    if p is None:
        return NOGPParams()
    if isinstance(p, NOGPParams):
        return p
    try:
        return NOGPParams(**dict(p))
    except TypeError as exc:
        raise NOGPParamError(str(exc)) from exc


# ----------------------------------------------------------------- results --

def read_only(a: Any, dtype: Any = np.float64) -> np.ndarray:
    """C-contiguous copy (when needed) with the write flag cleared."""
    arr = np.array(a, dtype=dtype, copy=True, order="C")
    arr.setflags(write=False)
    return arr


@dataclass(frozen=True, slots=True)
class StaticGraph:
    r"""Static adjacency $A_s$ (§3.2) and how it was built.

    ``adjacency`` is symmetric, non-negative, with a zero diagonal and
    connected support; ``edges`` is the boolean support (kNN $\cup$ MST).
    """

    adjacency: np.ndarray
    edges: np.ndarray
    tau: float
    corr_clipped: np.ndarray
    n_edges: int
    n_mst_edges: int
    n_knn_edges: int
    window_start: int
    window_end: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "adjacency", read_only(self.adjacency))
        object.__setattr__(self, "edges", read_only(self.edges, np.bool_))
        object.__setattr__(self, "corr_clipped",
                           read_only(self.corr_clipped))

    @property
    def n_nodes(self) -> int:
        return int(self.adjacency.shape[0])

    def degree(self) -> np.ndarray:
        return self.adjacency.sum(axis=1)
