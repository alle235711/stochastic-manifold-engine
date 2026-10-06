"""
features.py — the M-SSA vector contract for Fast-Pulse and the Governor LLM.
================================================================================
Opt-in adapter, NOT wired into the Elfo v2 cycle (frozen epoch, protocol v3):
it defines a versioned, ordered, dimensionless vector and pure builders.

Schema "mssa.v1" (all quantities are fractions, ratios, counts, z-scores,
flags or periods in bars; never prices, levels, dates or tickers):

  global  mssa_signal_share, mssa_trend_share, mssa_osc_share,
          mssa_noise_share, mssa_n_signal, mssa_leading_share,
          mssa_dominant_period_bars, mssa_break_s, mssa_break_z,
          mssa_break_alarm, mssa_delta_explained, mssa_subspace_dist,
          mssa_energy_ratio
  asset   mssa_signal_share_i, mssa_mode1_loading_rel_i,
          mssa_break_contrib_i

Formats:
  to_array()            float64 vector in schema order, NaN for None, + mask
                        (the layout of models/pulse/detectors.py arrays)
  asset_matrix(tickers) (M, 3) rows in the requested order
  to_features()         models.allocation.features.Feature list: explicit
                        units, None with a status, deterministic labels,
                        tag "mssa_risk_context" — a NON-directional
                        (risk / context) family, so by construction it can
                        never support an ADD (rule P2)
  to_llm_payload()      anonymous ids only (^A\\d{3}$), rounded values,
                        ordinal labels; asset rows can be emitted in chunks
                        (the Governor v2 sends chunks of 20 ids)

Label edges are declared, deterministic and UNCALIBRATED.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import (Any, Dict, Iterable, List, Mapping, Optional, Sequence,
                    Tuple, Union)

import numpy as np

from models.allocation.features import (DISABLED, NOT_IDENTIFIABLE,
                                        NOT_SIGNIFICANT, OK, UNAVAILABLE,
                                        Feature)

from .analysis import analyze
from .breaks import (break_reference, break_series, first_evaluable,
                     z_from_reference)
from .preprocessing import transform_panel
from .types import (CALIBRATION_STATUS, MSSA_VERSION, BoolArray, FloatArray,
                    MSSABreakParams, MSSABreakReference, MSSAInputError,
                    MSSAParamError, MSSAParams, MSSAResult, canonical_json,
                    coerce_break_params, coerce_params, json_safe,
                    read_only, sha256_hex)

MSSA_SCHEMA_VERSION = "mssa.v1"
MSSA_FAMILY = "risk_context"
MSSA_FEATURE_TAG = "mssa_risk_context"
MSSA_GLOBAL_SCHEMA: Tuple[str, ...] = (
    "mssa_signal_share", "mssa_trend_share", "mssa_osc_share",
    "mssa_noise_share", "mssa_n_signal", "mssa_leading_share",
    "mssa_dominant_period_bars", "mssa_break_s", "mssa_break_z",
    "mssa_break_alarm", "mssa_delta_explained", "mssa_subspace_dist",
    "mssa_energy_ratio")
MSSA_ASSET_SCHEMA: Tuple[str, ...] = (
    "mssa_signal_share_i", "mssa_mode1_loading_rel_i",
    "mssa_break_contrib_i")
MSSA_UNITS: Dict[str, str] = {
    "mssa_signal_share": "fraction", "mssa_trend_share": "fraction",
    "mssa_osc_share": "fraction", "mssa_noise_share": "fraction",
    "mssa_n_signal": "count", "mssa_leading_share": "fraction",
    "mssa_dominant_period_bars": "bars", "mssa_break_s": "ratio",
    "mssa_break_z": "robust_z", "mssa_break_alarm": "flag",
    "mssa_delta_explained": "fraction", "mssa_subspace_dist": "fraction",
    "mssa_energy_ratio": "ratio", "mssa_signal_share_i": "fraction",
    "mssa_mode1_loading_rel_i": "ratio", "mssa_break_contrib_i": "fraction"}
MSSA_DECIMALS: Dict[str, int] = {
    "mssa_signal_share": 3, "mssa_trend_share": 3, "mssa_osc_share": 3,
    "mssa_noise_share": 3, "mssa_n_signal": 0, "mssa_leading_share": 3,
    "mssa_dominant_period_bars": 1, "mssa_break_s": 2, "mssa_break_z": 2,
    "mssa_break_alarm": 0, "mssa_delta_explained": 3,
    "mssa_subspace_dist": 3, "mssa_energy_ratio": 2,
    "mssa_signal_share_i": 3, "mssa_mode1_loading_rel_i": 3,
    "mssa_break_contrib_i": 3}
MSSA_LABEL_EDGES: Dict[str, Any] = {
    "structure": {"weak_below": 0.2, "moderate_below": 0.5},
    "break": "alarm if the one-sided alarm state is +1, elevated if "
             "z >= z_in, normal otherwise",
    "calibration_status": CALIBRATION_STATUS,
}
ANON_ID_RE = re.compile(r"A[0-9]{3}")      # used with fullmatch (ASCII)
_STATUSES = (OK, NOT_IDENTIFIABLE, NOT_SIGNIFICANT, DISABLED, UNAVAILABLE)


def _opt(x: Any) -> Optional[float]:
    if x is None:
        return None
    v = float(x)
    return v if math.isfinite(v) else None


@dataclass(frozen=True, slots=True)
class MSSAFeatureVector:
    """Ordered global values (+ statuses) and the per-asset matrix."""

    values: Tuple[Optional[float], ...]
    statuses: Tuple[str, ...]
    asset_values: FloatArray
    channels: Tuple[str, ...]
    z_in: float
    params_hash: str
    break_params_hash: Optional[str]
    schema_version: str = MSSA_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if len(self.values) != len(MSSA_GLOBAL_SCHEMA):
            raise MSSAParamError("values do not match MSSA_GLOBAL_SCHEMA")
        if len(self.statuses) != len(MSSA_GLOBAL_SCHEMA):
            raise MSSAParamError("statuses do not match MSSA_GLOBAL_SCHEMA")
        for v, s in zip(self.values, self.statuses):
            if s not in _STATUSES:
                raise MSSAParamError(f"unknown status {s!r}")
            if (v is None) == (s == OK):
                raise MSSAParamError("None needs a status and a value "
                                     "needs status 'ok'")
            if v is not None and not math.isfinite(v):
                raise MSSAParamError("non-finite value; use None")
        av = np.asarray(self.asset_values, dtype=np.float64)
        if av.shape != (len(self.channels), len(MSSA_ASSET_SCHEMA)):
            raise MSSAParamError(f"asset_values must be (M, "
                                 f"{len(MSSA_ASSET_SCHEMA)})")
        object.__setattr__(self, "asset_values", read_only(av))

    # ------------------------------------------------------------ access --

    def get(self, name: str) -> Optional[float]:
        return self.values[MSSA_GLOBAL_SCHEMA.index(name)]

    def status(self, name: str) -> str:
        return self.statuses[MSSA_GLOBAL_SCHEMA.index(name)]

    def to_array(self) -> Tuple[FloatArray, BoolArray]:
        arr = np.array([np.nan if v is None else v for v in self.values],
                       dtype=np.float64)
        return arr, np.isfinite(arr)

    def asset_matrix(self, tickers: Optional[Sequence[str]] = None
                     ) -> FloatArray:
        if tickers is None:
            return np.array(self.asset_values)
        pos = {c: i for i, c in enumerate(self.channels)}
        missing = [t for t in tickers if t not in pos]
        if missing:
            raise MSSAParamError(f"unknown channel(s): {missing}")
        return np.array(self.asset_values[[pos[t] for t in tickers]])

    # ----------------------------------------------------------- labels --

    def labels(self) -> Dict[str, Optional[str]]:
        sig = self.get("mssa_signal_share")
        if sig is None:
            structure = None
        elif sig < MSSA_LABEL_EDGES["structure"]["weak_below"]:
            structure = "weak"
        elif sig < MSSA_LABEL_EDGES["structure"]["moderate_below"]:
            structure = "moderate"
        else:
            structure = "strong"
        z = self.get("mssa_break_z")
        alarm = self.get("mssa_break_alarm")
        if alarm == 1.0:
            brk: Optional[str] = "alarm"
        elif z is None:
            brk = None
        elif z >= self.z_in:
            brk = "elevated"
        else:
            brk = "normal"
        return {"structure": structure, "break": brk}

    def to_features(self) -> List[Feature]:
        lab = self.labels()
        out = []
        for name, v, s in zip(MSSA_GLOBAL_SCHEMA, self.values,
                              self.statuses):
            label = (lab["structure"] if name == "mssa_signal_share" else
                     lab["break"] if name in ("mssa_break_s",
                                              "mssa_break_z",
                                              "mssa_break_alarm") else None)
            out.append(Feature(name=name, value=v, unit=MSSA_UNITS[name],
                               label=label, status=s, tag=MSSA_FEATURE_TAG))
        return out

    def asset_features(self, channel: str) -> List[Feature]:
        row = self.asset_matrix([channel])[0]
        out = []
        for name, v in zip(MSSA_ASSET_SCHEMA, row):
            val = _opt(v)
            out.append(Feature(name=name, value=val, unit=MSSA_UNITS[name],
                               status=OK if val is not None else UNAVAILABLE,
                               tag=MSSA_FEATURE_TAG))
        return out

    # -------------------------------------------------------------- LLM --

    def to_llm_payload(self, id_by_ticker: Mapping[str, str],
                       asset_ids: Optional[Iterable[str]] = None
                       ) -> Dict[str, Any]:
        """Anonymous, rounded payload; no tickers, dates or prices."""
        ids = _validate_ids(id_by_ticker, self.channels)
        by_id = {ids[c]: i for i, c in enumerate(self.channels)}
        if asset_ids is None:
            wanted = sorted(by_id)
        else:
            wanted = list(asset_ids)
            unknown = [a for a in wanted if a not in by_id]
            if unknown:
                raise MSSAParamError(f"unknown anonymous id(s): {unknown}")
        pairs = zip(MSSA_GLOBAL_SCHEMA, self.values)
        glob = {n: _round(n, v) for n, v in pairs}
        assets = []
        for aid in wanted:
            row = self.asset_values[by_id[aid]]
            item: Dict[str, Any] = {"id": aid}
            for n, v in zip(MSSA_ASSET_SCHEMA, row):
                item[n] = _round(n, _opt(v))
            assets.append(item)
        return {"schema": self.schema_version, "family": MSSA_FAMILY,
                "global": glob, "labels": self.labels(), "assets": assets}

    def llm_payload_chunks(self, id_by_ticker: Mapping[str, str],
                           size: int = 20) -> List[Dict[str, Any]]:
        ids = sorted(_validate_ids(id_by_ticker, self.channels).values())
        return [self.to_llm_payload(id_by_ticker, ids[a:a + size])
                for a in range(0, len(ids), size)]

    # ------------------------------------------------------------- misc --

    def to_dict(self) -> Dict[str, Any]:
        return json_safe({
            "schema": self.schema_version, "family": MSSA_FAMILY,
            "global": dict(zip(MSSA_GLOBAL_SCHEMA, self.values)),
            "statuses": dict(zip(MSSA_GLOBAL_SCHEMA, self.statuses)),
            "labels": self.labels(), "label_edges": MSSA_LABEL_EDGES,
            "asset_schema": list(MSSA_ASSET_SCHEMA),
            "assets": {c: dict(zip(MSSA_ASSET_SCHEMA, row))
                       for c, row in zip(self.channels, self.asset_values)},
            "content_hash": self.content_hash()})

    def content_hash(self) -> str:
        body = {"schema": self.schema_version, "version": MSSA_VERSION,
                "values": list(self.values), "statuses": list(self.statuses),
                "assets": json_safe(self.asset_values),
                "channels": list(self.channels), "z_in": self.z_in,
                "params_hash": self.params_hash,
                "break_params_hash": self.break_params_hash}
        return sha256_hex(canonical_json(body))


def _round(name: str, v: Optional[float]) -> Union[int, float, None]:
    if v is None:
        return None
    k = MSSA_DECIMALS[name]
    return int(round(v)) if k == 0 else round(float(v), k)


def _validate_ids(id_by_ticker: Mapping[str, str],
                  channels: Sequence[str]) -> Dict[str, str]:
    out = {}
    for c in channels:
        if c not in id_by_ticker:
            raise MSSAParamError(f"no anonymous id for channel {c!r}")
        aid = str(id_by_ticker[c])
        if not ANON_ID_RE.fullmatch(aid):
            raise MSSAParamError(f"id {aid!r} is not anonymous (^A\\d{{3}}$)")
        out[c] = aid
    if len(set(out.values())) != len(out):
        raise MSSAParamError("anonymous ids must be unique")
    return out


# ----------------------------------------------------------- builders --

def _leading_pair_period(res: MSSAResult) -> Optional[float]:
    S = set(res.signal_set)
    for a, b in res.spectrum.pairs:
        if a in S and b in S:
            return _opt(res.spectrum.period[a])
    return None


def build_feature_vector(res: MSSAResult, brk: Optional[Dict[str, Any]],
                         z_in: float, break_status: str = DISABLED
                         ) -> MSSAFeatureVector:
    """Assemble the vector from a static result and the latest break
    values ({'S', 'z', 'alarm', 'delta_explained', 'subspace_dist',
    'energy_ratio', 'contrib' (M,)}) or None (break_status explains)."""
    e = res.energy
    period = _leading_pair_period(res)
    vals: Dict[str, Optional[float]] = {
        "mssa_signal_share": _opt(e["eta_signal"]),
        "mssa_trend_share": _opt(e["eta_trend"]),
        "mssa_osc_share": _opt(e["eta_osc"]),
        "mssa_noise_share": _opt(e["eta_noise"]),
        "mssa_n_signal": float(len(res.signal_set)),
        "mssa_leading_share": _opt(e["eta_leading"]),
        "mssa_dominant_period_bars": period,
    }
    stat: Dict[str, str] = {k: OK if v is not None else NOT_IDENTIFIABLE
                            for k, v in vals.items()}
    if period is None:
        stat["mssa_dominant_period_bars"] = NOT_SIGNIFICANT
    brk_names = {"mssa_break_s": "S", "mssa_break_z": "z",
                 "mssa_break_alarm": "alarm",
                 "mssa_delta_explained": "delta_explained",
                 "mssa_subspace_dist": "subspace_dist",
                 "mssa_energy_ratio": "energy_ratio"}
    M = len(res.channels)
    contrib = np.full(M, np.nan)
    for name, key in brk_names.items():
        if brk is None:
            vals[name], stat[name] = None, break_status
            continue
        v = _opt(brk.get(key))
        vals[name] = v
        if v is not None:
            stat[name] = OK
        elif key == "S":
            stat[name] = NOT_IDENTIFIABLE
        else:
            stat[name] = UNAVAILABLE
    if brk is not None and brk.get("contrib") is not None:
        contrib = np.asarray(brk["contrib"], dtype=np.float64)
    assets = np.column_stack([res.channel_signal_share,
                              res.mode1_loading_rel, contrib])
    return MSSAFeatureVector(
        values=tuple(vals[n] for n in MSSA_GLOBAL_SCHEMA),
        statuses=tuple(stat[n] for n in MSSA_GLOBAL_SCHEMA),
        asset_values=assets, channels=res.channels, z_in=float(z_in),
        params_hash=res.params.params_hash(),
        break_params_hash=(res.break_params.params_hash()
                           if res.break_params else None))


def feature_vector_from_result(res: MSSAResult) -> MSSAFeatureVector:
    """Vector from analyze(); break values = last evaluated instant."""
    bp = res.break_params
    z_in = bp.z_in if bp is not None else MSSABreakParams().z_in
    if res.breaks is None:
        status = DISABLED if bp is None else UNAVAILABLE
        return build_feature_vector(res, None, z_in, status)
    bs = res.breaks
    if len(bs) == 0:
        return build_feature_vector(res, None, z_in, UNAVAILABLE)
    brk = {"S": bs.S[-1], "z": bs.z[-1], "alarm": float(bs.alarm_state[-1]),
           "delta_explained": bs.delta_explained[-1],
           "subspace_dist": bs.subspace_dist[-1],
           "energy_ratio": bs.energy_ratio[-1],
           "contrib": bs.channel_contrib[-1]}
    return build_feature_vector(res, brk, z_in)


# ------------------------------------------------ EOD reference / pulse --

@dataclass(frozen=True, slots=True)
class MSSAPulseSnapshot:
    """Latest-bar vector for Fast-Pulse (bar_end_utc never reaches the
    LLM payload, which is built from feature_vector.to_llm_payload)."""

    bar_end_utc: str
    global_vector: FloatArray
    global_mask: BoolArray
    asset_matrix: FloatArray
    tickers: Tuple[str, ...]
    schema_version: str
    reference_hash: str
    feature_vector: MSSAFeatureVector

    def __post_init__(self) -> None:
        object.__setattr__(self, "global_vector",
                           read_only(self.global_vector))
        object.__setattr__(self, "global_mask",
                           read_only(self.global_mask, np.bool_))
        object.__setattr__(self, "asset_matrix", read_only(self.asset_matrix))


def eod_reference(values: np.ndarray,
                  params: Union[MSSAParams, Mapping[str, Any]],
                  break_params: Union[MSSABreakParams, Mapping[str, Any]],
                  channels: Optional[Sequence[str]] = None,
                  index: Optional[np.ndarray] = None
                  ) -> Tuple[MSSAResult, MSSABreakReference]:
    """Full analysis with breaks, then the frozen reference (median / MAD
    of the last W values of S, raw k*, pairs, parameter hashes)."""
    p = coerce_params(params)
    bp = coerce_break_params(break_params)
    if bp is None:
        raise MSSAParamError("break_params are required for a reference")
    res = analyze(values, p, channels, bp, index)
    if res.breaks is None:
        raise MSSAInputError("no break series computed")
    ref = break_reference(res.breaks, p, bp, int(res.meta["k_star"]),
                          res.spectrum.pairs)
    return res, ref


def pulse_snapshot(values: np.ndarray,
                   params: Union[MSSAParams, Mapping[str, Any]],
                   break_params: Union[MSSABreakParams, Mapping[str, Any]],
                   reference: MSSABreakReference,
                   channels: Optional[Sequence[str]] = None,
                   index: Optional[np.ndarray] = None,
                   bar_end_utc: str = "") -> MSSAPulseSnapshot:
    """Latest closed bar only: static decomposition of the current window
    with the frozen k*, S_t at the last m bars standardized with the
    frozen median / MAD. Alarm = the entry rule (z >= z_in on the last m
    evaluations, spaced by break_stride as at EOD); the exit hysteresis
    needs the history, which lives at EOD."""
    p = coerce_params(params)
    bp = coerce_break_params(break_params)
    if bp is None:
        raise MSSAParamError("break_params are required")
    if (reference.params_hash != p.params_hash()
            or reference.break_params_hash != bp.params_hash()):
        raise MSSAParamError("the reference was built with different "
                             "parameters")
    res = analyze(values, p, channels, None, index,
                  signal_rank_override=reference.k_signal)
    y = transform_panel(np.asarray(values, dtype=np.float64), p.transform)
    N = y.shape[0]
    t0 = first_evaluable(bp)
    h = bp.break_stride
    last = [N - 1 - j * h for j in reversed(range(bp.m))]
    last = [t for t in last if t >= t0]
    if not last:
        raise MSSAInputError("not enough history for one break evaluation")
    need = sorted(set(last) | {t - h for t in last if t - h >= t0})
    bs = break_series(y, p, bp, eval_idx=need)
    pos = [need.index(t) for t in last]
    z_last = z_from_reference(bs.S[pos], reference)
    alarm = float(len(last) == bp.m and np.all(np.isfinite(z_last))
                  and np.all(z_last >= bp.z_in))
    brk = {"S": bs.S[-1], "z": z_last[-1], "alarm": alarm,
           "delta_explained": bs.delta_explained[-1],
           "subspace_dist": bs.subspace_dist[-1],
           "energy_ratio": bs.energy_ratio[-1],
           "contrib": bs.channel_contrib[-1]}
    res = _with_break_params(res, bp)
    fv = build_feature_vector(res, brk, bp.z_in)
    arr, mask = fv.to_array()
    return MSSAPulseSnapshot(
        bar_end_utc=str(bar_end_utc), global_vector=arr, global_mask=mask,
        asset_matrix=fv.asset_matrix(), tickers=res.channels,
        schema_version=MSSA_SCHEMA_VERSION,
        reference_hash=reference.reference_hash(), feature_vector=fv)


def _with_break_params(res: MSSAResult, bp: MSSABreakParams) -> MSSAResult:
    """Same static result, tagged with the break parameters used."""
    import dataclasses
    return dataclasses.replace(res, break_params=bp)
