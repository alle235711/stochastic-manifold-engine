"""
compiler.py — Feature Compiler of the execution agent (blueprint §2.1-2.5).
Pure: the agent fetches the data and runs the models; this module only turns
their payloads and the market slices into scalar features.
================================================================================
Output of compile_cycle():
  * features[ticker][name] -> Feature   (S_H, S_C, VOL_H, RV_ALARM, NU_TOP,
                                         LZ_EXP, ILLIQ, HF_Z)
  * global[name] -> Feature             (MODE_STRESS, GAP_Z)
  * clusters                            (labels per ticker or None + reason)
  * risk                                inputs of the risk gate only (daily
                                         Sigma_1, effective spreads, ADV,
                                         last closes): they are NOT features
                                         and never reach the prompt
  * data_gate, diagnostics              (scalars)
No array ever appears among the features; None is never replaced by 0.

Market-derived quantities (approved computation choices):
    sigma_hat_1 = sd (ddof 1) of the last 63 close-to-close log-returns
    S_{t-h,t}   = sum of the last h = 21 log-returns
    ADV         = mean(Close * Volume) over the last 21 sessions
    CS          = mean daily Corwin-Schultz spread over the last 21 sessions
S_C and HF_Z use the log-returns (and |r|) of the last N = 504 sessions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

from .cwt_signal import cycle_signal, extrapolated_sum, hf_energy_z
from .features import (
    DISABLED, FAILED, NOT_SIGNIFICANT, UNAVAILABLE, Feature,
    directional_label, missing,
)
from .graph_features import (
    clipped_correlation, cs_mean, daily_covariance, gap_z, illiq_feature,
    spectral_clusters, spectral_gap,
)
from .costs import effective_spread
from .qd_features import qd_features
from .rough import (
    RoughInputs, extract_rough, nu_top_decile, rough_features,
)

COMPILER_VERSION = "compiler-v1"


@dataclass(frozen=True)
class MarketSlice:
    """Daily bars of one ticker, oldest first, ending at `last_session`."""
    open: Sequence[float]
    high: Sequence[float]
    low: Sequence[float]
    close: Sequence[float]
    volume: Sequence[float]
    last_session: str


@dataclass(frozen=True)
class CompilerParams:
    horizon: int = 21
    sigma1_window: int = 63
    adv_window: int = 21
    cs_window: int = 21
    cwt_n: int = 504
    hf_band: tuple = (2.0, 8.0)
    hf_window: int = 252
    hf_threshold: float = 2.0
    nu_window: int = 252
    nu_quantile: float = 0.9
    l_qd: int = 21
    qd_pairs: str = "all_tracked_pairs"
    gap_z_enabled: bool = True
    gap_z_points: int = 36
    alarm_source: str = "H_vol"
    spread_floor_bps: float = 5.0
    cluster_seed: int = 20260928
    k_min: int = 2
    k_max: int = 5
    cov_window: int = 252
    labels: Dict[str, float] = field(default_factory=lambda: {
        "mode_stress_elevated": 0.2, "mode_stress_high": 0.5,
        "illiq_mid_bps": 10.0, "illiq_high_bps": 30.0,
        "lz_exp_high": 2.0, "gap_z_high": 2.0})


def log_returns(close) -> np.ndarray:
    c = np.asarray(close, dtype=float)
    return np.diff(np.log(c))


def sigma1(close, window: int = 63) -> Optional[float]:
    r = log_returns(close)
    if r.size < window:
        return None
    s = float(np.std(r[-window:], ddof=1))
    return s if np.isfinite(s) and s > 0 else None


def past_sum(close, horizon: int = 21) -> Optional[float]:
    r = log_returns(close)
    if r.size < horizon:
        return None
    s = float(np.sum(r[-horizon:]))
    return s if np.isfinite(s) else None


def adv_usd(close, volume, window: int = 21) -> Optional[float]:
    c = np.asarray(close, dtype=float)[-window:]
    v = np.asarray(volume, dtype=float)[-window:]
    if c.size < window:
        return None
    a = float(np.mean(c * v))
    return a if np.isfinite(a) and a > 0 else None


def _flag(name: str, value: Optional[bool]) -> Feature:
    if value is None:
        return missing(name, "flag", UNAVAILABLE)
    return Feature(name, 1.0 if value else 0.0, "flag", reliable=True,
                   label="ON" if value else "OFF")


def _cycle_feature(res: Dict[str, Any]) -> Feature:
    if res.get("value") is None:
        status = res.get("status") or NOT_SIGNIFICANT
        return missing("S_C", "z/21d", status)
    v = float(res["value"])
    return Feature("S_C", v, "z/21d", reliable=True,
                   label=directional_label(v))


def _hf_feature(res: Dict[str, Any], threshold: float) -> Feature:
    if res.get("value") is None:
        return missing("HF_Z", "z", res.get("status") or UNAVAILABLE)
    v = float(res["value"])
    return Feature("HF_Z", v, "z", reliable=True,
                   label="high" if v > threshold else "normal")


def ticker_parts(close, rough_payload: Optional[Dict[str, Any]],
                 p: CompilerParams = CompilerParams()) -> Dict[str, Any]:
    """Per-ticker model work (T1 of the v2 engine): rough-volatility scalars
    and the CWT results with a unit sigma_h (rescaled by scale_cycle once the
    cross-sectional shrinkage has fixed sigma_h). Only the last nu_window
    points of the nu history are kept (all nu_top_decile reads)."""
    ri = extract_rough(rough_payload, p.alarm_source)
    ri = RoughInputs(ri.h_ret, ri.se_ret, ri.rv_alarm, ri.nu_now,
                     list(ri.nu_history)[-p.nu_window:], ri.status)
    r = log_returns(close)[-p.cwt_n:]
    if r.size >= p.cwt_n:
        cyc = cycle_signal(r, 1.0, p.horizon)
        hf = hf_energy_z(np.abs(r), p.hf_band, p.hf_window)
    else:
        cyc = {"value": None, "status": UNAVAILABLE}
        hf = {"value": None, "status": UNAVAILABLE}
    return {"rough": ri, "cycle": cyc, "hf": hf}


def scale_cycle(cyc: Dict[str, Any], sigma_h: Optional[float],
                horizon: int) -> Dict[str, Any]:
    """cycle_signal(r, sigma_h) from its unit-sigma result (same formula)."""
    if cyc.get("value") is None:
        return cyc
    if sigma_h is None or not sigma_h > 0:
        return {**cyc, "value": None, "status": UNAVAILABLE}
    total = extrapolated_sum(cyc["phi"], cyc["omega"], cyc["sigma_omega"],
                             int(cyc["L"]), horizon)
    return {**cyc, "value": cyc["A"] / float(sigma_h) * total,
            "status": "ok"}


def compile_cycle(as_of: str, tickers: List[str],
                  market: Mapping[str, MarketSlice],
                  rough_payloads: Mapping[str, Optional[Dict[str, Any]]],
                  qd_payload: Optional[Dict[str, Any]],
                  graph_payload: Optional[Dict[str, Any]],
                  cluster_payload: Optional[Dict[str, Any]],
                  gap_reference: Optional[Sequence[float]],
                  aligned_returns=None,
                  p: CompilerParams = CompilerParams()) -> Dict[str, Any]:
    """Scalar features + gate inputs for one cycle (see module docstring)."""
    parts = {t: ticker_parts(market[t].close, rough_payloads.get(t), p)
             for t in tickers}
    return compile_from_parts(as_of, tickers, market, parts, qd_payload,
                              graph_payload, cluster_payload, gap_reference,
                              aligned_returns, p)


def compile_from_parts(as_of: str, tickers: List[str],
                       market: Mapping[str, MarketSlice],
                       parts: Mapping[str, Optional[Dict[str, Any]]],
                       qd_payload: Optional[Dict[str, Any]],
                       graph_payload: Optional[Dict[str, Any]],
                       cluster_payload: Optional[Dict[str, Any]],
                       gap_reference: Optional[Sequence[float]],
                       aligned_returns=None,
                       p: CompilerParams = CompilerParams()
                       ) -> Dict[str, Any]:
    """compile_cycle on precomputed per-ticker parts (ticker_parts). A
    ticker whose part is missing (timeout, crashed worker) gets every
    model feature None with the part's reason as status."""
    lab = p.labels
    s1 = {t: sigma1(market[t].close, p.sigma1_window) for t in tickers}
    ps = {t: past_sum(market[t].close, p.horizon) for t in tickers}
    lost = {t: (parts.get(t) or {}).get("reason", FAILED) for t in tickers
            if parts.get(t) is None or "rough" not in parts[t]}
    rough_in = {t: (RoughInputs(None, None, None, None, [], lost[t])
                    if t in lost else parts[t]["rough"]) for t in tickers}
    rough = rough_features(tickers, rough_in, s1, ps, p.horizon)
    for t in lost:
        rough["features"][t].update(
            S_H=missing("S_H", "z/21d", lost[t]),
            RV_ALARM=missing("RV_ALARM", "flag", lost[t]))
    qd = qd_features(qd_payload, tickers, p.l_qd, p.qd_pairs,
                     lab["mode_stress_elevated"], lab["mode_stress_high"],
                     lab["lz_exp_high"])
    feats: Dict[str, Dict[str, Feature]] = {}
    cycle_diag: Dict[str, Any] = {}
    spreads, advs, closes = [], [], []
    for t in tickers:
        f = dict(rough["features"][t])
        m = market[t]
        if t in lost:
            cyc = {"value": None, "status": lost[t]}
            hf = {"value": None, "status": lost[t]}
        else:
            cyc = scale_cycle(parts[t]["cycle"], f["VOL_H"].value,
                              p.horizon)
            hf = parts[t]["hf"]
        f["S_C"] = _cycle_feature(cyc)
        f["HF_Z"] = _hf_feature(hf, p.hf_threshold)
        ri = rough_in[t]
        f["NU_TOP"] = _flag("NU_TOP", nu_top_decile(
            ri.nu_now, ri.nu_history, p.nu_window, p.nu_quantile))
        f["LZ_EXP"] = qd["LZ_EXP"][t]
        cs = cs_mean(m.high, m.low, m.close, p.cs_window)
        f["ILLIQ"] = illiq_feature(cs, p.spread_floor_bps,
                                   lab["illiq_mid_bps"],
                                   lab["illiq_high_bps"])
        feats[t] = f
        spreads.append(effective_spread(cs, p.spread_floor_bps))
        advs.append(adv_usd(m.close, m.volume, p.adv_window))
        closes.append(float(np.asarray(m.close, dtype=float)[-1]))
        cycle_diag[t] = {k: cyc.get(k)
                         for k in ("p_min", "p_star", "period", "status")}
    gap_now = spectral_gap(graph_payload)
    glob = {
        "MODE_STRESS": qd["MODE_STRESS"],
        "GAP_Z": gap_z(gap_now, gap_reference, p.gap_z_enabled,
                       p.gap_z_points, lab["gap_z_high"]),
    }
    clusters = spectral_clusters(cluster_payload, tickers, p.cluster_seed,
                                 p.k_min, p.k_max)
    sig_vec = [s1[t] for t in tickers]
    cov, cov_status = None, "ok"
    if aligned_returns is None or any(s is None for s in sig_vec):
        cov_status = "unavailable"
    else:
        rr = np.asarray(aligned_returns, dtype=float)[-p.cov_window:]
        try:
            cov = daily_covariance(sig_vec, clipped_correlation(rr, tickers))
        except ValueError:
            cov_status = FAILED
    sessions = {market[t].last_session for t in tickers}
    data_session = sessions.pop() if len(sessions) == 1 else None
    return {
        "as_of": as_of,
        "compiler_version": COMPILER_VERSION,
        "tickers": list(tickers),
        "features": feats,
        "global": glob,
        "clusters": clusters,
        "data_session": data_session,
        "risk": {"sigma_daily": cov, "sigma_status": cov_status,
                 "spreads": spreads, "adv_usd": advs, "closes": closes,
                 "sigma1": sig_vec},
        "diagnostics": {
            "rough": rough["diagnostics"], "qd": qd["diagnostics"],
            "gap": gap_now, "cycle": cycle_diag,
            "gap_z_disabled": glob["GAP_Z"].status == DISABLED},
    }


def features_as_dict(compiled: Dict[str, Any]) -> Dict[str, Any]:
    """JSON-ready view of the features (scalars only) for storage/prompt."""
    return {
        "as_of": compiled["as_of"],
        "compiler_version": compiled["compiler_version"],
        "features": {t: {n: f.to_dict() for n, f in fs.items()}
                     for t, fs in compiled["features"].items()},
        "global": {n: f.to_dict() for n, f in compiled["global"].items()},
        "clusters": compiled["clusters"].get("labels"),
        "cluster_k": compiled["clusters"].get("k"),
        "cluster_reason": compiled["clusters"].get("reason"),
    }
