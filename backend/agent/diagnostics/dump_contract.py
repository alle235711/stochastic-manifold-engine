"""
dump_contract.py — Phase 0.2: run every model entry point on real
DEFAULT_BASKET data, save the output key trees and the contract checks.
================================================================================
    cd backend && ../venv/bin/python -m agent.diagnostics.dump_contract

Writes docs/agent/phase0/<model>_keys.json (path, type, shape, example) and
docs/agent/phase0/contract_checks.json (runtimes, phi_0 positivity, vertex
eigenfunction extraction, CS convention, crossings). Snapshot: _data.AS_OF.
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict, List

import numpy as np

from agent.diagnostics._data import (
    AS_OF, DOCS_DIR, FX_SYMBOL, aligned, load_history, log_returns,
)
from models.metric_graph import run_metric_graph_spectrum
from models.metric_graph.graph import build_metric_graph_topology
from models.metric_graph.potential import corwin_schultz_daily
from models.quantum_dynamics import run_quantum_dynamics
from models.rough_volatility import run_rough_volatility
from models.wavelet_transform import run_wavelet_analysis
from models.wavelet_transform.cwt import cwt
from services.screener.basket import DEFAULT_BASKET

RV_LOOKBACK = 1260          # services.rough_volatility_service default
QD_LOOKBACK = 756           # services.quantum_dynamics_service default
MG_LOOKBACK = 252           # services.metric_graph_service default
WV_LOOKBACK = 504           # services.wavelet_service default


def _example(v: Any) -> Any:
    if isinstance(v, float):
        return float(f"{v:.6g}")
    if isinstance(v, str):
        return v[:80]
    return v


def key_tree(obj: Any, path: str = "") -> List[Dict[str, Any]]:
    """Flatten a JSON-like payload into (path, type, shape, example) rows."""
    rows: List[Dict[str, Any]] = []
    if isinstance(obj, dict):
        if path:
            rows.append({"path": path, "type": "dict",
                         "shape": [len(obj)], "example": sorted(obj)[:8]})
        for k, v in obj.items():
            rows += key_tree(v, f"{path}.{k}" if path else str(k))
        return rows
    if isinstance(obj, list):
        if obj and all(isinstance(x, dict) for x in obj):
            rows.append({"path": path, "type": "list[dict]",
                         "shape": [len(obj)], "example": None})
            rows += key_tree(obj[0], path + "[0]")
            return rows
        try:
            arr = np.asarray(obj, dtype=object)
            shape = list(arr.shape)
        except ValueError:
            shape = [len(obj)]
        flat = [x for x in np.asarray(obj, dtype=object).ravel()
                if x is not None][:3] if shape else []
        kinds = sorted({type(x).__name__ for x in flat}) or ["None"]
        rows.append({"path": path, "type": f"list[{'|'.join(kinds)}]",
                     "shape": shape,
                     "example": [_example(x) for x in flat]})
        return rows
    rows.append({"path": path, "type": type(obj).__name__, "shape": [],
                 "example": _example(obj)})
    return rows


def _save_keys(name: str, payload: Dict[str, Any],
               extra: Dict[str, Any]) -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    doc = {"model": name, "as_of": AS_OF, **extra,
           "keys": key_tree(payload)}
    (DOCS_DIR / f"{name}_keys.json").write_text(
        json.dumps(doc, indent=1, default=str))


def _timed(fn, *a, **k):
    t0 = time.perf_counter()
    out = fn(*a, **k)
    return out, time.perf_counter() - t0


def vertex_values(mg: Dict[str, Any]) -> Dict[str, Any]:
    """Signed eigenfunction values at the vertices from the arc samples.

    arcs[e] starts at u_e and ends at v_e (edge DOF sequence [u, interior,
    v]); every vertex appears in >= 1 edge. Returns values (modes x nV) and
    the max inconsistency of the same vertex seen from different edges.
    """
    edges = mg["graph"]["edges"]
    n_v = mg["graph"]["n_vertices"]
    vals, spread = [], 0.0
    for mode in mg["eigenfunction_samples"]:
        seen: Dict[int, List[float]] = {}
        for e, arc in zip(edges, mode["arcs"]):
            seen.setdefault(e["u"], []).append(arc[0])
            seen.setdefault(e["v"], []).append(arc[-1])
        row = np.array([np.mean(seen[i]) for i in range(n_v)])
        spread = max(spread, max(np.ptp(seen[i]) for i in range(n_v)))
        vals.append(row)
    return {"values": np.array(vals), "max_vertex_spread": float(spread)}


def main() -> None:
    frames = load_history(DEFAULT_BASKET + [FX_SYMBOL])
    checks: Dict[str, Any] = {"as_of": AS_OF, "basket": DEFAULT_BASKET}

    # ── rough volatility (per ticker, W = 252) ────────────────────────────
    rv_rows, rv_times, rv_payload = [], [], None
    for sym in DEFAULT_BASKET:
        df = frames[sym].iloc[-RV_LOOKBACK:]
        out, dt = _timed(run_rough_volatility, df["Open"].to_numpy(),
                         df["High"].to_numpy(), df["Low"].to_numpy(),
                         df["Close"].to_numpy(), {"window": 252})
        rv_times.append(dt)
        if sym == "SPY":
            rv_payload = out
        tr_r, tr_v = out["H_ret"]["trailing"], out["H_vol"]["trailing"]
        rv_rows.append({
            "ticker": sym, "status": out["status"], "seconds": round(dt, 2),
            "H_ret_trailing_last": tr_r["H"][-1],
            "SE_ret_trailing_last": tr_r["se"][-1],
            "H_vol_trailing_last": tr_v["H"][-1],
            "H_vol_identifiable_last": tr_v["identifiable"][-1],
            "H_vol_snr_last": tr_v["snr"][-1],
            "sigma_eps": out["diagnostics"]["sigma_eps"],
            "rv_alarm_H_vol_state_last": out["regimes"]["H_vol"]["state"][-1],
            "rv_alarm_H_ret_state_last": out["regimes"]["H_ret"]["state"][-1],
            "vol_of_vol_global": out["metrics"]["vol_of_vol"],
        })
    _save_keys("rough_volatility", rv_payload,
               {"ticker": "SPY", "lookback_days": RV_LOOKBACK,
                "params": {"window": 252}})
    checks["rough_volatility"] = {
        "per_ticker": rv_rows,
        "runtime_s": {"median": float(np.median(rv_times)),
                      "p95": float(np.percentile(rv_times, 95)),
                      "total": float(np.sum(rv_times))}}

    # ── wavelet (log-returns and |r|) ─────────────────────────────────────
    r_spy = np.diff(np.log(frames["SPY"]["Close"].to_numpy()))[-WV_LOOKBACK:]
    wv, dt_wv = _timed(run_wavelet_analysis, r_spy)
    wv_abs, dt_abs = _timed(run_wavelet_analysis, r_spy,
                            params={"series_mode": "abs_returns"})
    big_w, scales, periods, meta = cwt(r_spy)
    _save_keys("wavelet", wv, {"ticker": "SPY", "n": WV_LOOKBACK})
    _save_keys("wavelet_abs_returns", wv_abs,
               {"ticker": "SPY", "n": WV_LOOKBACK,
                "params": {"series_mode": "abs_returns"}})
    checks["wavelet"] = {
        "runtime_s": {"returns": dt_wv, "abs_returns": dt_abs},
        "pure_cwt": {"W_shape": list(big_w.shape), "W_dtype": str(
            big_w.dtype), "n_scales": int(scales.size),
            "s0": float(scales[0]), "s_max": float(scales[-1]),
            "meta_keys": sorted(meta)},
        "band_2_8_len": len(wv_abs["band_variance"]["2-8"]["series"]),
    }

    # ── quantum dynamics (16 assets, 252 calibration + 504 dynamics) ──────
    pan = aligned(frames, DEFAULT_BASKET)
    close = pan["Close"].iloc[-(QD_LOOKBACK + 1):]
    rets = log_returns(close)
    hi = pan["High"].loc[rets.index]
    lo = pan["Low"].loc[rets.index]
    cl = close.loc[rets.index]
    qd, dt_qd = _timed(run_quantum_dynamics, rets.to_numpy(), hi.to_numpy(),
                       lo.to_numpy(), cl.to_numpy(),
                       labels=list(rets.columns),
                       params={"sensitivity": False})
    qd_s, dt_qd_s = _timed(run_quantum_dynamics, rets.to_numpy(),
                           hi.to_numpy(), lo.to_numpy(), cl.to_numpy(),
                           labels=list(rets.columns),
                           params={"sensitivity": True})
    _save_keys("quantum_dynamics", qd,
               {"symbols": DEFAULT_BASKET, "lookback_days": QD_LOOKBACK,
                "params": {"sensitivity": False}})
    adi = qd["adiabatic"]
    checks["quantum_dynamics"] = {
        "status": qd["status"],
        "runtime_s": {"zoh_only": dt_qd, "with_magnus4": dt_qd_s},
        "n_vertices": qd["meta"]["N_v"], "nu": qd["meta"]["nu"],
        "fused_pairs": qd["meta"]["graph"]["fused_pairs"],
        "n_near_crossings": len(adi["near_crossings"]),
        "near_crossings_last_5": adi["near_crossings"][-5:],
        "ground_fidelity_last": adi["ground_fidelity"][-1],
        "tracked_off_ground_days": adi["tracked_off_ground_days"],
        "warnings": qd["warnings"],
    }

    # ── metric graph (252-day window, 6 sampled modes) ────────────────────
    close_mg = pan["Close"].iloc[-(MG_LOOKBACK + 1):]
    r_mg = log_returns(close_mg)
    hi_mg = pan["High"].loc[r_mg.index]
    lo_mg = pan["Low"].loc[r_mg.index]
    cl_mg = close_mg.loc[r_mg.index]
    mg, dt_mg = _timed(run_metric_graph_spectrum, r_mg.to_numpy(),
                       hi_mg.to_numpy(), lo_mg.to_numpy(), cl_mg.to_numpy(),
                       labels=list(r_mg.columns),
                       params={"n_sample_modes": 6})
    _save_keys("metric_graph", mg,
               {"symbols": DEFAULT_BASKET, "lookback_days": MG_LOOKBACK,
                "params": {"n_sample_modes": 6}})
    vv = vertex_values(mg)
    phi0 = vv["values"][0]
    phi0 = phi0 if phi0.sum() >= 0 else -phi0
    topo = build_metric_graph_topology(r_mg.to_numpy(), list(r_mg.columns))
    raw = np.corrcoef(r_mg.to_numpy().T)
    iu = np.triu_indices(raw.shape[0], 1)
    dup = [[r_mg.columns[i], r_mg.columns[j], round(float(raw[i, j]), 4)]
           for i, j in zip(*iu) if abs(raw[i, j]) > 0.95]
    cs = {s: corwin_schultz_daily(
        pan["High"][s].to_numpy()[-22:], pan["Low"][s].to_numpy()[-22:],
        pan["Close"][s].to_numpy()[-22:]) for s in DEFAULT_BASKET}
    checks["metric_graph"] = {
        "status": mg.get("status"), "runtime_s": dt_mg,
        "E_0_to_5": mg["spectrum"]["extrapolated"][:6],
        "multiplicities_0_to_5": mg["spectrum"]["multiplicities"][:6],
        "n_vertices": mg["graph"]["n_vertices"],
        "vertex_labels": mg["graph"]["vertex_labels"],
        "phi0_vertex_values": phi0.tolist(),
        "phi0_strictly_positive": bool(np.all(phi0 > 0)),
        "phi0_min": float(phi0.min()),
        "vertex_value_max_spread_across_edges": vv["max_vertex_spread"],
        "edge_lengths": sorted(e["length"] for e in mg["graph"]["edges"]),
        "corr_clipped_shape": list(np.shape(topo["corr_clipped"])),
        "pairs_abs_corr_gt_0.95": dup,
        "contracted_pairs": mg["graph"]["contracted_pairs"],
        "cs_daily_last21": {s: {"n": int(v.size),
                                "n_nan": int(np.isnan(v).sum()),
                                "n_zero": int(np.sum(v == 0)),
                                "mean_bps": float(np.nanmean(v) * 1e4)}
                            for s, v in cs.items()},
    }

    # ── data ──────────────────────────────────────────────────────────────
    fx = frames[FX_SYMBOL]
    _save_keys("data", {"ohlcv_columns": list(frames["SPY"].columns),
                        "spy_last_row": frames["SPY"].iloc[-1].to_dict(),
                        "eurusd_last_row": fx.iloc[-1].to_dict()},
               {"symbols": DEFAULT_BASKET + [FX_SYMBOL]})
    checks["data"] = {
        s: {"first": str(frames[s].index[0].date()),
            "last": str(frames[s].index[-1].date()),
            "rows": int(len(frames[s])),
            "zero_volume_rows": int((frames[s]["Volume"] == 0).sum())}
        for s in DEFAULT_BASKET + [FX_SYMBOL]}
    (DOCS_DIR / "contract_checks.json").write_text(
        json.dumps(checks, indent=1, default=str))
    print(json.dumps({
        "rv_runtime": checks["rough_volatility"]["runtime_s"],
        "wv_runtime": checks["wavelet"]["runtime_s"],
        "qd_runtime": checks["quantum_dynamics"]["runtime_s"],
        "mg_runtime": dt_mg,
        "phi0_positive": checks["metric_graph"]["phi0_strictly_positive"],
        "phi0_min": checks["metric_graph"]["phi0_min"],
        "vertex_spread": vv["max_vertex_spread"],
        "n_crossings": checks["quantum_dynamics"]["n_near_crossings"],
        "dup_pairs": dup,
    }, indent=1, default=str))


if __name__ == "__main__":
    main()
