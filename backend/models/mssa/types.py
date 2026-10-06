"""
types.py — typed contracts of the M-SSA package (pure, no I/O).
================================================================================
Every public contract is a frozen, slotted dataclass validated in
``__post_init__``; arrays stored in results are made read-only. Parameters
hash to a canonical SHA-256 so results, references and feature vectors can
be tied to the exact configuration that produced them.

Exception hierarchy:
    MSSAError(Exception)
      MSSAInputError(MSSAError, ValueError)     bad data (NaN, P <= 0, ...)
      MSSAParamError(MSSAError, ValueError)     bad / inconsistent parameters
      MSSAResourceError(MSSAError, RuntimeError) memory budget exceeded
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from typing import (Any, Dict, Literal, Mapping, Optional, Tuple, Union,
                    get_args)

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]
IntArray = NDArray[np.int64]
BoolArray = NDArray[np.bool_]

Transform = Literal["log_price", "log_return", "level"]
Standardize = Literal["zscore", "scale", "demean", "none"]
NoiseMethod = Literal["montecarlo", "cumulative_energy"]
NullModel = Literal["ar1"]
MCBasis = Literal["own"]
ComponentKind = Literal["trend", "oscillatory", "signal_other", "noise"]

MSSA_VERSION = "mssa.v1"
COVARIANCE_ESTIMATOR = "broomhead_king"
CALIBRATION_STATUS = "uncalibrated"
MIB = 2 ** 20


class MSSAError(Exception):
    """Base class of every M-SSA error."""


class MSSAInputError(MSSAError, ValueError):
    """The data cannot be analysed (non-finite, P <= 0, too short, ...)."""


class MSSAParamError(MSSAError, ValueError):
    """A parameter is out of range or inconsistent with another."""


class MSSAResourceError(MSSAError, RuntimeError):
    """A single allocation would exceed the configured memory budget."""


# ----------------------------------------------------------------- helpers --

def canonical_json(obj: Any) -> str:
    """Deterministic JSON (sorted keys, no whitespace, repr floats)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      allow_nan=True, default=_json_default)


def _json_default(o: Any) -> Any:
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, tuple):
        return list(o)
    raise TypeError(f"not JSON serialisable: {type(o)!r}")


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_only(a: Any, dtype: Any = np.float64) -> np.ndarray:
    """A C-contiguous copy-on-need array with the write flag cleared."""
    arr = np.ascontiguousarray(a, dtype=dtype)
    if arr.flags.writeable and arr.base is not None and not arr.flags.owndata:
        arr = arr.copy()
    arr.setflags(write=False)
    return arr


def json_safe(obj: Any) -> Any:
    """Recursively convert to plain JSON types; NaN / inf become None."""
    if obj is None or isinstance(obj, (bool, str)):
        return obj
    if isinstance(obj, (np.bool_,)):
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


def _check_literal(name: str, value: Any, lit: Any) -> None:
    allowed = get_args(lit)
    if value not in allowed:
        raise MSSAParamError(f"{name} must be one of {allowed}, got {value!r}")


def _check_int(name: str, value: Any, lo: Optional[int] = None,
               hi: Optional[int] = None) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)):
        raise MSSAParamError(f"{name} must be an int, got {value!r}")
    if lo is not None and value < lo:
        raise MSSAParamError(f"{name} must be >= {lo}, got {value}")
    if hi is not None and value > hi:
        raise MSSAParamError(f"{name} must be <= {hi}, got {value}")


def _check_float(name: str, value: Any, lo: float, hi: float,
                 lo_open: bool = False, hi_open: bool = False) -> None:
    if isinstance(value, bool) or not isinstance(
            value, (int, float, np.integer, np.floating)):
        raise MSSAParamError(f"{name} must be a number, got {value!r}")
    v = float(value)
    if not math.isfinite(v):
        raise MSSAParamError(f"{name} must be finite, got {value!r}")
    bad_lo = v <= lo if lo_open else v < lo
    bad_hi = v >= hi if hi_open else v > hi
    if bad_lo or bad_hi:
        lb = "(" if lo_open else "["
        rb = ")" if hi_open else "]"
        raise MSSAParamError(f"{name} must lie in {lb}{lo}, {hi}{rb}, "
                             f"got {value}")


class _Hashable:
    """Mixin: canonical dict and SHA-256 of a parameter dataclass."""

    __slots__ = ()

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)  # type: ignore[call-overload]

    def params_hash(self) -> str:
        return sha256_hex(canonical_json(self.to_dict()))


# -------------------------------------------------------------- parameters --

@dataclass(frozen=True, slots=True)
class MSSAParams(_Hashable):
    """Static M-SSA analysis parameters (see docs/mssa/MSSA_NOTES.md §3)."""

    window_length: int = 63
    transform: Transform = "log_price"
    standardize: Standardize = "zscore"
    analysis_length: Optional[int] = None
    noise_method: NoiseMethod = "montecarlo"
    null_model: NullModel = "ar1"
    mc_basis: MCBasis = "own"
    n_surrogates: int = 199
    alpha: float = 0.05
    mc_components: int = 20
    mc_data_diagnostic: bool = True
    energy_threshold: float = 0.90
    pair_eig_rel_tol: float = 0.20
    pair_wcorr_min: float = 0.50
    phi_max: float = 0.99
    n_wcorr: int = 20
    seed: int = 20261006
    max_bytes: int = 128 * MIB
    fft_workers: int = 1

    def __post_init__(self) -> None:
        _check_int("window_length", self.window_length, lo=2)
        _check_literal("transform", self.transform, Transform)
        _check_literal("standardize", self.standardize, Standardize)
        if self.analysis_length is not None:
            _check_int("analysis_length", self.analysis_length,
                       lo=self.window_length + 1)
        _check_literal("noise_method", self.noise_method, NoiseMethod)
        _check_literal("null_model", self.null_model, NullModel)
        _check_literal("mc_basis", self.mc_basis, MCBasis)
        _check_int("n_surrogates", self.n_surrogates, lo=0)
        _check_float("alpha", self.alpha, 0.0, 0.5, lo_open=True)
        _check_int("mc_components", self.mc_components, lo=1)
        if not isinstance(self.mc_data_diagnostic, bool):
            raise MSSAParamError("mc_data_diagnostic must be a bool")
        _check_float("energy_threshold", self.energy_threshold, 0.0, 1.0,
                     lo_open=True)
        _check_float("pair_eig_rel_tol", self.pair_eig_rel_tol, 0.0, 1.0,
                     hi_open=True)
        _check_float("pair_wcorr_min", self.pair_wcorr_min, -1.0, 1.0)
        _check_float("phi_max", self.phi_max, 0.0, 1.0, lo_open=True,
                     hi_open=True)
        _check_int("n_wcorr", self.n_wcorr, lo=1)
        _check_int("seed", self.seed, lo=0)
        _check_int("max_bytes", self.max_bytes, lo=MIB)
        _check_int("fft_workers", self.fft_workers, lo=1)
        if self.noise_method == "montecarlo":
            if self.n_surrogates < 1:
                raise MSSAParamError(
                    "noise_method='montecarlo' needs n_surrogates >= 1")
            if 1.0 / (self.n_surrogates + 1) > self.alpha:
                raise MSSAParamError(
                    f"1/(n_surrogates+1) = {1.0 / (self.n_surrogates + 1):.4g}"
                    f" > alpha = {self.alpha}: the Monte Carlo test could "
                    f"never reject; use n_surrogates >= "
                    f"{math.ceil(1.0 / self.alpha) - 1}")

    @property
    def integrated(self) -> bool:
        """True when the null is a random walk (log-price input)."""
        return self.transform == "log_price"


@dataclass(frozen=True, slots=True)
class MSSABreakParams(_Hashable):
    """Structural-break parameters (docs/mssa/MSSA_NOTES.md §3.6).

    Defaults are those of PRESET_DAILY and are NOT calibrated.
    """

    base_length: int = 252
    test_length: int = 84
    gap: int = 0
    break_rank: int = 3
    break_stride: int = 1
    z_window: int = 252
    z_min_obs: int = 63
    z_in: float = 2.0
    z_out: float = 1.0
    m: int = 3

    def __post_init__(self) -> None:
        _check_int("base_length", self.base_length, lo=4)
        _check_int("test_length", self.test_length, lo=2)
        _check_int("gap", self.gap, lo=0)
        _check_int("break_rank", self.break_rank, lo=1)
        _check_int("break_stride", self.break_stride, lo=1)
        _check_int("z_window", self.z_window, lo=2)
        _check_int("z_min_obs", self.z_min_obs, lo=2, hi=self.z_window)
        _check_float("z_in", self.z_in, 0.0, 1e6, lo_open=True)
        # the alarm runs on z+ = max(z, 0) >= 0: a negative z_out could
        # never be crossed and the alarm would only end on a NaN
        _check_float("z_out", self.z_out, 0.0, float(self.z_in),
                     hi_open=True)
        _check_int("m", self.m, lo=1)

    def validate_against(self, window_length: int) -> None:
        """Cross-checks with L: N_T >= L and N_B >= 2L."""
        if self.test_length < window_length:
            raise MSSAParamError(
                f"test_length ({self.test_length}) must be >= L "
                f"({window_length})")
        if self.base_length < 2 * window_length:
            raise MSSAParamError(
                f"base_length ({self.base_length}) must be >= 2L "
                f"({2 * window_length})")

    @property
    def history_needed(self) -> int:
        """Bars before the first evaluable instant (inclusive span)."""
        return self.base_length + self.gap + self.test_length


@dataclass(frozen=True, slots=True)
class MSSAPreset:
    """A named, uncalibrated (N, L, break) configuration."""

    name: str
    params: MSSAParams
    break_params: MSSABreakParams
    calibration_status: str = CALIBRATION_STATUS


PRESET_DAILY = MSSAPreset(
    name="daily",
    params=MSSAParams(window_length=63, analysis_length=252),
    break_params=MSSABreakParams(base_length=252, test_length=84, gap=0,
                                 z_window=252, z_min_obs=63),
)
PRESET_H60 = MSSAPreset(
    name="h60",
    params=MSSAParams(window_length=35, analysis_length=280),
    break_params=MSSABreakParams(base_length=280, test_length=49, gap=0,
                                 z_window=140, z_min_obs=35),
)


def coerce_params(params: Union[MSSAParams, Mapping[str, Any], None]
                  ) -> MSSAParams:
    if params is None:
        return MSSAParams()
    if isinstance(params, MSSAParams):
        return params
    try:
        return MSSAParams(**dict(params))
    except TypeError as exc:
        raise MSSAParamError(str(exc)) from exc


def coerce_break_params(bp: Union[MSSABreakParams, Mapping[str, Any], None]
                        ) -> Optional[MSSABreakParams]:
    if bp is None or isinstance(bp, MSSABreakParams):
        return bp
    try:
        return MSSABreakParams(**dict(bp))
    except TypeError as exc:
        raise MSSAParamError(str(exc)) from exc


# ----------------------------------------------------------------- results --

def _freeze_fields(obj: Any, names: Tuple[str, ...],
                   dtype: Any = np.float64) -> None:
    for n in names:
        v = getattr(obj, n)
        if v is not None:
            object.__setattr__(obj, n, read_only(v, dtype))


@dataclass(frozen=True, slots=True)
class Preprocessed:
    """The standardized panel x (N, M) and the inverse map y = mu + s*x."""

    x: FloatArray
    y: FloatArray
    mu: FloatArray
    scale: FloatArray
    transform: Transform
    standardize: Standardize

    def __post_init__(self) -> None:
        _freeze_fields(self, ("x", "y", "mu", "scale"))


@dataclass(frozen=True, slots=True)
class MSSADecomposition:
    """Thin SVD T = U diag(s) V^T of the block trajectory matrix.

    eigenvalues = s^2 / K are those of the lag-covariance C = T T^T / K.
    """

    singular_values: FloatArray
    eigenvalues: FloatArray
    U: FloatArray
    V: FloatArray
    energy_share: FloatArray
    total_energy: float
    numerical_rank: int
    svd_driver: str
    M: int
    L: int
    K: int

    def __post_init__(self) -> None:
        _freeze_fields(self, ("singular_values", "eigenvalues", "U", "V",
                              "energy_share"))

    @property
    def d(self) -> int:
        return int(self.singular_values.size)

    @property
    def N(self) -> int:
        return self.L + self.K - 1

    def U_blocks(self) -> FloatArray:
        """U reshaped to (M, L, d): block m holds the lags of channel m."""
        return self.U.reshape(self.M, self.L, self.d)


@dataclass(frozen=True, slots=True)
class ComponentSpectrum:
    """Dominant frequency, period and kind of every eigentriple.

    Frequencies are computed for the first ``n_classified`` components only
    (NaN beyond, kind 'noise'); periods are in bars (inf for f = 0).
    """

    dominant_freq: FloatArray
    period: FloatArray
    kind: Tuple[ComponentKind, ...]
    pairs: Tuple[Tuple[int, int], ...]
    adjacent_wcorr: FloatArray
    n_classified: int
    frequency_resolution: float

    def __post_init__(self) -> None:
        _freeze_fields(self, ("dominant_freq", "period", "adjacent_wcorr"))


@dataclass(frozen=True, slots=True)
class MonteCarloTest:
    """Monte Carlo SSA against the AR(1) / random-walk-AR(1) null.

    Decision: ordered eigenvalues of each surrogate's own decomposition,
    fixed-sequence procedure at level alpha (k_signal leading components).
    The data-basis projection (Allen & Smith 1996) is a diagnostic only.
    """

    lambda_data: FloatArray
    lambda_null_own: FloatArray
    lambda_null_quantile: FloatArray
    p_value_own: FloatArray
    lambda_null_data: Optional[FloatArray]
    p_value_data: Optional[FloatArray]
    k_signal: int
    alpha: float
    n_surrogates: int
    null_phi: FloatArray
    null_sigma: FloatArray
    null_mean: FloatArray
    null_corr: FloatArray
    integrated: bool

    def __post_init__(self) -> None:
        _freeze_fields(self, ("lambda_data", "lambda_null_own",
                              "lambda_null_quantile", "p_value_own",
                              "lambda_null_data", "p_value_data",
                              "null_phi", "null_sigma", "null_mean",
                              "null_corr"))


@dataclass(frozen=True, slots=True)
class MSSAReconstruction:
    """Grouped reconstructions in standardized units, shape (M, N).

    signal = trend + oscillatory + signal_other and noise = x - signal, so
    signal + noise = x exactly (up to rounding).
    """

    trend: FloatArray
    oscillatory: FloatArray
    signal_other: FloatArray
    signal: FloatArray
    noise: FloatArray
    mu: FloatArray
    scale: FloatArray

    def __post_init__(self) -> None:
        _freeze_fields(self, ("trend", "oscillatory", "signal_other",
                              "signal", "noise", "mu", "scale"))

    def to_transform_units(self) -> Dict[str, FloatArray]:
        """Back to the transformed scale y = mu + s * x.

        The level mu is attached to ``trend`` and ``signal``; oscillatory,
        other and noise parts are deviations (scaled only), so
        signal + noise = y and trend + oscillatory + signal_other = signal.
        """
        mu = self.mu[:, None]
        s = self.scale[:, None]
        return {"trend": mu + s * self.trend,
                "oscillatory": s * self.oscillatory,
                "signal_other": s * self.signal_other,
                "signal": mu + s * self.signal,
                "noise": s * self.noise}


@dataclass(frozen=True, slots=True)
class BreakSeries:
    """Causal structural-break statistics at the evaluated instants."""

    eval_idx: IntArray
    S: FloatArray
    e_in: FloatArray
    e_out: FloatArray
    delta_explained: FloatArray
    delta_eta: FloatArray
    subspace_dist: FloatArray
    energy_ratio: FloatArray
    z: FloatArray
    alarm_state: IntArray
    channel_contrib: FloatArray
    identifiable: BoolArray
    svd_fallback_idx: IntArray
    rank: int
    calibration_status: str = CALIBRATION_STATUS

    def __post_init__(self) -> None:
        _freeze_fields(self, ("S", "e_in", "e_out", "delta_explained",
                              "delta_eta", "subspace_dist", "energy_ratio",
                              "z", "channel_contrib"))
        _freeze_fields(self, ("eval_idx", "alarm_state", "svd_fallback_idx"),
                       dtype=np.int64)
        _freeze_fields(self, ("identifiable",), dtype=np.bool_)

    def __len__(self) -> int:
        return int(self.eval_idx.size)

    def to_dict(self, last: Optional[int] = None) -> Dict[str, Any]:
        sl = slice(-last, None) if last else slice(None)
        return json_safe({
            "eval_idx": self.eval_idx[sl], "S": self.S[sl],
            "e_in": self.e_in[sl], "e_out": self.e_out[sl],
            "delta_explained": self.delta_explained[sl],
            "delta_eta": self.delta_eta[sl],
            "subspace_dist": self.subspace_dist[sl],
            "energy_ratio": self.energy_ratio[sl], "z": self.z[sl],
            "alarm_state": self.alarm_state[sl],
            "channel_contrib_last": (self.channel_contrib[-1]
                                     if len(self) else []),
            "n_evaluated": len(self), "rank": self.rank,
            "svd_fallback_idx": self.svd_fallback_idx,
            "calibration_status": self.calibration_status})


@dataclass(frozen=True, slots=True)
class MSSABreakReference:
    """EOD-frozen reference read by the intraday snapshot."""

    median: float
    mad: float
    n_obs: int
    k_signal: int
    pairs: Tuple[Tuple[int, int], ...]
    params_hash: str
    break_params_hash: str
    calibration_status: str = CALIBRATION_STATUS

    def to_dict(self) -> Dict[str, Any]:
        return json_safe(asdict(self))

    def reference_hash(self) -> str:
        return sha256_hex(canonical_json(asdict(self)))


@dataclass(frozen=True, slots=True)
class MSSAResult:
    """Everything the static analysis produces (plus optional breaks)."""

    params: MSSAParams
    break_params: Optional[MSSABreakParams]
    channels: Tuple[str, ...]
    preprocessed: Preprocessed
    decomposition: MSSADecomposition
    spectrum: ComponentSpectrum
    monte_carlo: Optional[MonteCarloTest]
    signal_set: Tuple[int, ...]
    energy: Dict[str, float]
    reconstruction: MSSAReconstruction
    wcorr: FloatArray
    channel_signal_share: FloatArray
    mode1_loading_rel: FloatArray
    breaks: Optional[BreakSeries]
    meta: Dict[str, Any]
    warnings: Tuple[str, ...] = field(default_factory=tuple)
    caveats: Tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        _freeze_fields(self, ("wcorr", "channel_signal_share",
                              "mode1_loading_rel"))

    @property
    def k_signal(self) -> int:
        return len(self.signal_set)

    def to_dict(self, max_components: Optional[int] = None,
                max_breaks: Optional[int] = None,
                include_reconstruction: bool = False) -> Dict[str, Any]:
        """JSON-safe payload (NaN / inf -> None); arrays optionally cut."""
        dec, sp = self.decomposition, self.spectrum
        nc = dec.d if max_components is None else min(dec.d, max_components)
        mc = self.monte_carlo
        out: Dict[str, Any] = {
            "status": "ok",
            "meta": self.meta,
            "params": self.params.to_dict(),
            "break_params": (self.break_params.to_dict()
                             if self.break_params else None),
            "channels": list(self.channels),
            "dimensions": {"N": dec.N, "M": dec.M, "L": dec.L, "K": dec.K,
                           "d": dec.d, "numerical_rank": dec.numerical_rank},
            "spectrum": {
                "singular_values": dec.singular_values[:nc],
                "eigenvalues": dec.eigenvalues[:nc],
                "energy_share": dec.energy_share[:nc],
                "total_energy": dec.total_energy,
                "dominant_freq": sp.dominant_freq[:nc],
                "period_bars": sp.period[:nc],
                "kind": list(sp.kind[:nc]),
                "pairs": [list(p) for p in sp.pairs],
                "adjacent_wcorr": sp.adjacent_wcorr[:max(nc - 1, 0)],
                "n_classified": sp.n_classified,
                "frequency_resolution": sp.frequency_resolution,
            },
            "signal_set": list(self.signal_set),
            "k_signal": self.k_signal,
            "energy": self.energy,
            "monte_carlo": None if mc is None else {
                "lambda_data": mc.lambda_data,
                "lambda_null_quantile": mc.lambda_null_quantile,
                "p_value_own": mc.p_value_own,
                "p_value_data": mc.p_value_data,
                "k_signal": mc.k_signal, "alpha": mc.alpha,
                "n_surrogates": mc.n_surrogates,
                "null_phi": mc.null_phi, "null_sigma": mc.null_sigma,
                "integrated": mc.integrated},
            "wcorr": self.wcorr,
            "channel_signal_share": self.channel_signal_share,
            "mode1_loading_rel": self.mode1_loading_rel,
            "breaks": (self.breaks.to_dict(last=max_breaks)
                       if self.breaks is not None else None),
            "warnings": list(self.warnings),
            "caveats": list(self.caveats),
        }
        if include_reconstruction:
            out["reconstruction"] = self.reconstruction.to_transform_units()
        return json_safe(out)
