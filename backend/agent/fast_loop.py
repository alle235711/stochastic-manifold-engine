"""
agent/fast_loop.py — Fast Loop: models -> Feature Compiler -> books C and A.
================================================================================
Model options (approved):
  * rough volatility per ticker on the history from the common anchor
    (GATE-0 D8), W = 252, alarm thresholds calibrated for W = 252 (D2);
  * quantum dynamics on the last 756 aligned returns, ZOH only (Magnus-4
    check off), crossing eigenvectors returned (D5);
  * metric graph on the last 252 returns: service defaults for the gap
    (GAP_Z), Lambda = 0 with 6 sampled modes for the clusters (D3);
  * GAP_Z reference: gaps every 21 sessions over the previous 756 (36
    points, current excluded), taken from the feature store and rebuilt
    retroactively when missing.
The model suite is injectable (tests replace it with cheap fakes).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from agent.config import AgentConfig
from agent.feature_store import FeatureStore
from models.allocation.allocator import AllocatorParams, data_gate, propose
from models.allocation.compiler import (
    COMPILER_VERSION, CompilerParams, MarketSlice, compile_cycle,
    features_as_dict,
)
from models.allocation.graph_features import spectral_gap


def model_params(cfg: AgentConfig) -> Dict[str, Any]:
    th = cfg.features.alarm_thresholds
    return {
        "rough": {"window": cfg.features.rough_vol_window, "z_in": th.z_in,
                  "m": th.m, "z_out": th.z_out},
        "rough_anchor": str(cfg.features.rough_vol_history_anchor),
        "qd": {"sensitivity": cfg.features.qd_sensitivity,
               "return_crossing_vectors": True},
        "qd_rows": 756,
        "graph": {},
        "cluster_graph": {"Lambda": cfg.features.cluster_graph_lambda,
                          "n_sample_modes": 6},
        "graph_rows": 252,
        "gap_ref_step": cfg.operations.gap_z_ref_step,
        "gap_ref_points": cfg.operations.gap_z_ref_points,
    }


def models_hash(params: Dict[str, Any]) -> str:
    blob = json.dumps({"params": params, "compiler": COMPILER_VERSION},
                      sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


class LiveModels:
    """The repository's pure models with the approved options."""

    def rough(self, df: pd.DataFrame, params: Dict[str, Any]):
        from models.rough_volatility import run_rough_volatility
        return run_rough_volatility(df["Open"].to_numpy(),
                                    df["High"].to_numpy(),
                                    df["Low"].to_numpy(),
                                    df["Close"].to_numpy(), params)

    def qd(self, r, h, lo, c, labels, params):
        from models.quantum_dynamics import run_quantum_dynamics
        return run_quantum_dynamics(r, h, lo, c, labels=labels,
                                    params=params)

    def graph(self, r, h, lo, c, labels, params):
        from models.metric_graph import run_metric_graph_spectrum
        return run_metric_graph_spectrum(r, h, lo, c, labels=labels,
                                         params=params)


def aligned(bars: Dict[str, pd.DataFrame], symbols: List[str]):
    """Common-date panel: closes/highs/lows and log-returns (rows 1..)."""
    idx = None
    for s in symbols:
        idx = bars[s].index if idx is None else idx.intersection(
            bars[s].index)
    idx = idx.sort_values()
    cl = pd.DataFrame({s: bars[s]["Close"].reindex(idx) for s in symbols})
    hi = pd.DataFrame({s: bars[s]["High"].reindex(idx) for s in symbols})
    lo = pd.DataFrame({s: bars[s]["Low"].reindex(idx) for s in symbols})
    ret = np.log(cl / cl.shift(1)).iloc[1:]
    return ret, hi.iloc[1:], lo.iloc[1:], cl.iloc[1:]


def _window(ret, hi, lo, cl, end: int, rows: int):
    sl = slice(max(0, end - rows + 1), end + 1)
    return (ret.iloc[sl].to_numpy(), hi.iloc[sl].to_numpy(),
            lo.iloc[sl].to_numpy(), cl.iloc[sl].to_numpy())


@dataclass
class FastLoopResult:
    compiled: Dict[str, Any]
    doc: Dict[str, Any]
    allocation: Optional[Dict[str, Any]]
    gate: Dict[str, Any]
    data_session: Optional[str]


def gap_reference(store: FeatureStore, models, ret, hi, lo, cl,
                  labels: List[str], p: Dict[str, Any], mh: str
                  ) -> List[Optional[float]]:
    """Gaps at t - 21k, k = 36..1 (rebuilt and persisted when missing)."""
    n = len(ret)
    out = []
    for k in range(p["gap_ref_points"], 0, -1):
        end = n - 1 - k * p["gap_ref_step"]
        if end < p["graph_rows"] - 1:
            continue
        d = str(ret.index[end].date())
        present, val = store.scalar(d, "gap", COMPILER_VERSION, mh)
        if not present:
            pay = models.graph(*_window(ret, hi, lo, cl, end,
                                        p["graph_rows"]), labels,
                               p["graph"])
            val = spectral_gap(pay)
            store.put_scalar(d, "gap", val, COMPILER_VERSION, mh)
        out.append(val)
    return out


Bars = Dict[str, pd.DataFrame]


def run_fast_loop(as_of: str, cfg: AgentConfig, bars: Bars, models,
                  store: FeatureStore) -> FastLoopResult:
    symbols = list(cfg.universe.symbols)
    p = model_params(cfg)
    mh = models_hash(p)
    anchor = pd.Timestamp(p["rough_anchor"])
    market = {s: MarketSlice(bars[s]["Open"].to_numpy(),
                             bars[s]["High"].to_numpy(),
                             bars[s]["Low"].to_numpy(),
                             bars[s]["Close"].to_numpy(),
                             bars[s]["Volume"].to_numpy(),
                             str(bars[s].index[-1].date()))
              for s in symbols}
    rough = {}
    for s in symbols:
        hist = bars[s].loc[bars[s].index >= anchor]
        rough[s] = models.rough(hist, p["rough"]) if len(hist) else None
    ret, hi, lo, cl = aligned(bars, symbols)
    n = len(ret)
    qd = models.qd(*_window(ret, hi, lo, cl, n - 1, p["qd_rows"]), symbols,
                   p["qd"])
    win = _window(ret, hi, lo, cl, n - 1, p["graph_rows"])
    g_now = models.graph(*win, symbols, p["graph"])
    g_cl = models.graph(*win, symbols, p["cluster_graph"])
    store.put_scalar(as_of, "gap", spectral_gap(g_now), COMPILER_VERSION, mh)
    ref = gap_reference(store, models, ret, hi, lo, cl, symbols, p, mh) \
        if cfg.features.gap_z_enabled else None
    lab = cfg.labels
    cp = CompilerParams(
        horizon=cfg.parameters.h, sigma1_window=cfg.computation.sigma1_window,
        adv_window=cfg.computation.adv_window, cs_window=cfg.costs.cs_window,
        nu_window=cfg.haircuts.nu_window,
        nu_quantile=cfg.haircuts.nu_quantile, l_qd=cfg.operations.l_qd,
        qd_pairs=("all_tracked_pairs" if cfg.features.qd_crossing_pairs
                  == "all_tracked_pairs" else "ground_pair"),
        gap_z_enabled=cfg.features.gap_z_enabled,
        gap_z_points=cfg.operations.gap_z_ref_points,
        alarm_source=cfg.features.rv_alarm_source,
        spread_floor_bps=cfg.costs.spread_floor_bps,
        k_min=cfg.computation.cluster_k_min,
        k_max=cfg.computation.cluster_k_max,
        hf_band=tuple(float(x) for x in cfg.haircuts.hf_band),
        hf_window=cfg.haircuts.hf_window,
        hf_threshold=cfg.haircuts.hf_energy_z,
        labels={"mode_stress_elevated": lab.mode_stress_elevated,
                "mode_stress_high": lab.mode_stress_high,
                "illiq_mid_bps": lab.illiq_mid_bps,
                "illiq_high_bps": lab.illiq_high_bps,
                "lz_exp_high": lab.lz_exp_high, "gap_z_high": lab.gap_z_high})
    compiled = compile_cycle(as_of, symbols, market, rough, qd, g_now, g_cl,
                             ref, aligned_returns=ret.to_numpy(), p=cp)
    doc = features_as_dict(compiled)
    store.put_cycle(doc, mh)
    gate = data_gate(compiled["features"], compiled["global"],
                     compiled["data_session"], as_of)
    allocation = None
    if gate["ok"]:
        pr, hc, ex = cfg.parameters, cfg.haircuts, cfg.exposure
        allocation = propose(symbols, compiled["features"],
                             compiled["global"], AllocatorParams(
                                 tau_max=pr.tau_max, s_ref=pr.s_ref,
                                 kappa_h=pr.kappa_h, kappa_c=pr.kappa_c,
                                 g_min=pr.g_min, a=ex.a, b=ex.b,
                                 haircut_rv_alarm=hc.rv_alarm,
                                 haircut_nu=hc.nu_top_decile,
                                 haircut_lz=hc.lz_exp_high,
                                 haircut_hf=hc.hf_energy,
                                 lz_threshold=hc.lz_exp_threshold,
                                 hf_threshold=hc.hf_energy_z))
    return FastLoopResult(compiled, doc, allocation, gate,
                          compiled["data_session"])
