"""
descriptive.py — Phase 0.4 descriptive (non-decisional) diagnostics.
================================================================================
    cd backend && ../venv/bin/python -m agent.diagnostics.descriptive

1. data history and the replay window;
2. rough volatility on the replay window: identifiability, cross-sectional
   empirical-Bayes tau^2 and shrinkage factors (blueprint §2.2);
3. inverse-vol core: weights, w_max binding, ex-ante vol (MP-clipped Sigma),
   sigma* binding, resulting gross, notional exposure (TQQQ, SOXL x3);
4. quantum dynamics on 12 monthly dates of the last year: S_QD, P_hat/P_LZ,
   runtime;
5. runtimes per model and per cycle, replay feature cost.
Writes docs/agent/phase0/descriptive.json. Seeds: none needed (no sampling).

Definitions used here (the Compiler will implement them in Phase 2):
  * P_hat of a near-crossing at dynamics index k: start from the tracked
    ground state phi_0(t_{k-1}), apply the model's ZOH steps
    exp(-i H_{k-1} nu), exp(-i H_k nu) and measure the population of the
    tracked level 1 at t_{k+1}.
  * P_LZ = exp(-pi Delta_min^2 / (2 v)), with v from
    Delta(tau)^2 = Delta_min^2 + v^2 (tau - tau_k)^2 on the neighbouring days
    (tau step = nu).
"""

from __future__ import annotations

import json
import time
from typing import Any, Dict

import numpy as np
import pandas as pd

from agent.diagnostics._data import (
    AS_OF, DOCS_DIR, aligned, first_common_date, load_history, log_returns,
)
from models.metric_graph import run_metric_graph_spectrum
from models.metric_graph.graph import build_metric_graph_topology
from models.quantum_dynamics import run_quantum_dynamics
from models.quantum_dynamics.adiabatic import track_levels
from models.quantum_dynamics.hamiltonian import h0_from_returns
from models.quantum_dynamics.potential import build_potential_series
from models.quantum_dynamics.timegrid import (
    ZOHProvider, tau_grid, time_scale,
)
from models.rough_volatility import run_rough_volatility
from models.wavelet_transform import run_wavelet_analysis
from services.screener.basket import DEFAULT_BASKET

CUTOFF = "2024-09-19"
H = 21
W_RV = 252
WARMUP = 252                   # rough vol W=252 needs 252 + W valid days
GAP_Z_HISTORY = 756 + 252      # 36 gap samples over 756 sessions + window
W_MAX = 0.10
SIGMA_STAR = 0.15
LEVERAGE = {"TQQQ": 3.0, "SOXL": 3.0}
L_QD = 21


def eb_shrink(h: np.ndarray, se: np.ndarray, ident: np.ndarray):
    """Blueprint §2.2 empirical Bayes on rho = 2^{2H-1} - 1."""
    rho = 2.0 ** (2.0 * h - 1.0) - 1.0
    se_rho = 2.0 * np.log(2.0) * 2.0 ** (2.0 * h - 1.0) * se
    ok = ident & np.isfinite(rho) & np.isfinite(se_rho)
    tau2 = 0.0
    if ok.sum() >= 5:
        tau2 = max(0.0, float(np.var(rho[ok], ddof=1)
                              - np.mean(se_rho[ok] ** 2)))
    f = np.where(ok, tau2 / (tau2 + se_rho ** 2), np.nan)
    h_tilde = np.where(ok, 0.5 + f * (h - 0.5), 0.5)
    return tau2, f, h_tilde


def _arr(values) -> np.ndarray:
    return np.array([np.nan if x is None else x for x in values], dtype=float)


def rough_vol_panel(frames, start: str) -> Dict[str, Any]:
    out, times = {}, []
    for s in DEFAULT_BASKET:
        df = frames[s].loc[frames[s].index >= pd.Timestamp(start)]
        t0 = time.perf_counter()
        rv = run_rough_volatility(df["Open"].to_numpy(),
                                  df["High"].to_numpy(),
                                  df["Low"].to_numpy(),
                                  df["Close"].to_numpy(), {"window": W_RV})
        times.append(time.perf_counter() - t0)
        tr, tv = rv["H_ret"]["trailing"], rv["H_vol"]["trailing"]
        out[s] = pd.DataFrame({
            "H": _arr(tr["H"]), "se": _arr(tr["se"]),
            "H_vol": _arr(tv["H"]),
            "vol_ident": np.array(tv["identifiable"], dtype=bool),
            "vol_alarm": np.array(rv["regimes"]["H_vol"]["state"]) != 0,
            "ret_alarm": np.array(rv["regimes"]["H_ret"]["state"]) != 0,
        }, index=df.index)
    return {"frames": out, "times": times}


def qd_crossing_stats(rets: pd.DataFrame, hi, lo, cl) -> Dict[str, Any]:
    """run_quantum_dynamics + P_hat / P_LZ of its near-crossings."""
    labels = list(rets.columns)
    t0 = time.perf_counter()
    qd = run_quantum_dynamics(rets.to_numpy(), hi.to_numpy(), lo.to_numpy(),
                              cl.to_numpy(), labels=labels,
                              params={"sensitivity": False})
    dt = time.perf_counter() - t0
    if qd["status"] != "ok":
        return {"status": qd["status"], "seconds": dt}
    # rebuild the same Hamiltonian sequence with the model's pure functions
    order = sorted(range(len(labels)), key=lambda i: labels[i])
    lab = [labels[i] for i in order]
    R = rets.to_numpy()[:, order]
    Hi, Lo, Cl = (a.to_numpy()[:, order] for a in (hi, lo, cl))
    topo, h0 = h0_from_returns(R, lab, calib_days=252)
    nu = time_scale(h0["lambda2"], 21.0)
    V, _pm = build_potential_series(Hi, Lo, Cl, topo["members"],
                                    calib_days=252, eps_bar=h0["eps_bar"])
    n_dyn = R.shape[0] - 252
    zoh = ZOHProvider(h0["H0"], V, tau_grid(n_dyn, nu))
    E, Phi = zoh.eigensystems()
    tr = track_levels(E, Phi, 4)
    vec = tr["vectors"]
    gaps = tr["energies"][:, 1] - tr["energies"][:, 0]
    rows = []
    for c in qd["adiabatic"]["near_crossings"]:
        k = c["index"]
        psi = vec[k - 1][:, 0].astype(np.complex128)
        for n in (k - 1, k):
            e, p = E[n], Phi[n]
            psi = p @ (np.exp(-1j * e * nu) * (p.conj().T @ psi))
        p_hat = float(abs(np.vdot(vec[k + 1][:, 1], psi)) ** 2)
        d_min = gaps[k]
        v2 = (0.5 * (gaps[k - 1] ** 2 + gaps[k + 1] ** 2) - d_min ** 2)
        v = np.sqrt(max(v2, 0.0)) / nu
        p_lz = float(np.exp(-np.pi * d_min ** 2 / (2.0 * v))) if v > 0 \
            else 0.0
        rows.append({"index": k, "days_from_end": n_dyn - 1 - k,
                     "gap_min": float(d_min), "A_max": c["A_max"],
                     "v": float(v), "P_LZ": p_lz, "P_hat": p_hat,
                     "ratio": p_hat / p_lz if p_lz > 0 else None})
    recent = [r for r in rows if r["days_from_end"] < L_QD]
    return {"status": "ok", "seconds": dt, "n_crossings": len(rows),
            "S_QD": max((r["P_hat"] for r in recent), default=0.0),
            "recent": recent, "all": rows,
            "ground_fidelity_last": qd["adiabatic"]["ground_fidelity"][-1]}


def main() -> None:
    frames = load_history(DEFAULT_BASKET)
    res: Dict[str, Any] = {"as_of": AS_OF, "cutoff": CUTOFF}

    # 1. history ----
    c16 = first_common_date(frames, DEFAULT_BASKET)
    pan = aligned(frames, DEFAULT_BASKET, start=str(c16.date()))
    dates = pan["Close"].index
    start_i = 252 + WARMUP
    replay = dates[start_i:]
    res["history"] = {
        "first_common_date_16": str(c16.date()),
        "sessions_common": int(len(dates)),
        "replay_start": str(replay[0].date()),
        "replay_sessions": int(len(replay)),
        "replay_start_with_gap_z": (str(dates[GAP_Z_HISTORY].date())
                                    if len(dates) > GAP_Z_HISTORY else None),
        "sessions_after_cutoff": int(np.sum(replay > pd.Timestamp(CUTOFF))),
        "first_session_after_cutoff": str(
            replay[replay > pd.Timestamp(CUTOFF)][0].date()),
    }

    # 2. rough volatility ----
    rv = rough_vol_panel(frames, str(c16.date()))
    hmat = pd.DataFrame({s: rv["frames"][s]["H"] for s in DEFAULT_BASKET})
    semat = pd.DataFrame({s: rv["frames"][s]["se"] for s in DEFAULT_BASKET})
    vid = pd.DataFrame({s: rv["frames"][s]["vol_ident"]
                        for s in DEFAULT_BASKET})
    valm = pd.DataFrame({s: rv["frames"][s]["vol_alarm"]
                         for s in DEFAULT_BASKET})
    hmat, semat, vid, valm = (m.reindex(replay) for m in
                              (hmat, semat, vid, valm))
    ret_ident = (semat <= 0.10) & hmat.notna()
    tau2s, fs = [], []
    for t in replay:
        tau2, f, _ht = eb_shrink(hmat.loc[t].to_numpy(),
                                 semat.loc[t].to_numpy(),
                                 ret_ident.loc[t].to_numpy())
        tau2s.append(tau2)
        fs += [x for x in f if np.isfinite(x)]
    tau2s = np.array(tau2s)
    res["rough_vol"] = {
        "H_ret_identifiable_fraction": float(ret_ident.to_numpy().mean()),
        "H_vol_identifiable_fraction": float(vid.fillna(False).to_numpy(
            dtype=bool).mean()),
        "H_vol_alarm_on_fraction": float(valm.fillna(False).to_numpy(
            dtype=bool).mean()),
        "tau2_positive_fraction": float(np.mean(tau2s > 0)),
        "tau2_median": float(np.median(tau2s)),
        "shrinkage_factor_median": float(np.median(fs)) if fs else None,
        "shrinkage_factor_median_when_tau2_pos": float(np.median(
            [x for x in fs if x > 0])) if any(x > 0 for x in fs) else None,
        "median_se_H_ret": float(np.nanmedian(semat.to_numpy())),
        "cross_sectional_sd_H_ret_median": float(np.nanmedian(
            hmat.std(axis=1, ddof=1))),
        "runtime_s": {"median": float(np.median(rv["times"])),
                      "p95": float(np.percentile(rv["times"], 95))},
    }

    # 3. core ----
    rets = log_returns(pan["Close"])
    core_rows, mg_times = [], []
    month_ends = list(range(len(dates) - 1, start_i - 1, -21))[::-1]
    for i in month_ends:
        t = dates[i]
        r252 = rets.loc[:t].iloc[-252:]
        sig1 = rets.loc[:t].iloc[-63:].std(ddof=1).to_numpy()
        _tau2, _f, h_t = eb_shrink(hmat.loc[t].to_numpy(),
                                   semat.loc[t].to_numpy(),
                                   ret_ident.loc[t].to_numpy())
        sig_h = sig1 * H ** h_t
        w = (1.0 / sig_h) / np.sum(1.0 / sig_h)
        t0 = time.perf_counter()
        corr = build_metric_graph_topology(r252.to_numpy(),
                                           list(r252.columns))["corr_clipped"]
        mg_times.append(time.perf_counter() - t0)
        cov = np.outer(sig1, sig1) * corr
        wb = np.minimum(w, W_MAX)
        vol = float(np.sqrt(252.0 * wb @ cov @ wb))
        alpha = min(1.0, SIGMA_STAR / vol)
        wf = alpha * wb
        lev = np.array([LEVERAGE.get(s, 1.0) for s in DEFAULT_BASKET])
        core_rows.append({
            "date": str(t.date()),
            "vol_core_unclipped": float(np.sqrt(252.0 * w @ cov @ w)),
            "vol_box": vol, "sigma_star_binding": vol > SIGMA_STAR,
            "gross": float(wf.sum()), "notional": float(np.sum(wf * lev)),
            "n_wmax_binding": int(np.sum(w > W_MAX)),
            "weights": dict(zip(DEFAULT_BASKET, np.round(w, 4).tolist())),
        })
    last = core_rows[-1]
    res["core"] = {
        "current_date": last["date"],
        "current_weights": last["weights"],
        "current_n_wmax_binding": last["n_wmax_binding"],
        "monthly": [{k: r[k] for k in ("date", "vol_core_unclipped",
                                       "vol_box", "gross", "notional",
                                       "n_wmax_binding")}
                    for r in core_rows],
        "sigma_star_binding_fraction": float(np.mean(
            [r["sigma_star_binding"] for r in core_rows])),
        "mean_gross": float(np.mean([r["gross"] for r in core_rows])),
        "mean_notional": float(np.mean([r["notional"] for r in core_rows])),
        "median_vol_box": float(np.median([r["vol_box"]
                                           for r in core_rows])),
    }

    # 4. quantum dynamics on 12 monthly dates -------------------------------
    qd_rows = []
    for i in month_ends[-12:]:
        idx = rets.index[:i][-756:]
        s = qd_crossing_stats(rets.loc[idx], pan["High"].loc[idx],
                              pan["Low"].loc[idx], pan["Close"].loc[idx])
        s["date"] = str(dates[i].date())
        qd_rows.append(s)
    ratios = [r["ratio"] for q in qd_rows for r in q.get("all", [])
              if r["ratio"] is not None]
    res["quantum_dynamics"] = {
        "per_date": [{k: q.get(k) for k in (
            "date", "status", "seconds", "n_crossings", "S_QD",
            "ground_fidelity_last")} | {"recent": q.get("recent")}
            for q in qd_rows],
        "ratio_P_hat_over_P_LZ": {
            "n": len(ratios),
            "quantiles": (np.percentile(ratios, [0, 25, 50, 75, 100])
                          .tolist() if ratios else None),
            "fraction_outside_0.5_2": (float(np.mean(
                [(x < 0.5) or (x > 2) for x in ratios])) if ratios
                else None)},
        "runtime_s": {"median": float(np.median(
            [q["seconds"] for q in qd_rows])), "p95": float(np.percentile(
                [q["seconds"] for q in qd_rows], 95))},
    }

    # 5. runtimes ----
    r_spy = rets["SPY"].to_numpy()[-504:]
    wv_t = []
    for _ in range(5):
        t0 = time.perf_counter()
        run_wavelet_analysis(r_spy)
        wv_t.append(time.perf_counter() - t0)
    mg_full = []
    for i in month_ends[-6:]:
        idx = rets.index[:i][-252:]
        t0 = time.perf_counter()
        run_metric_graph_spectrum(
            rets.loc[idx].to_numpy(), pan["High"].loc[idx].to_numpy(),
            pan["Low"].loc[idx].to_numpy(), pan["Close"].loc[idx].to_numpy(),
            labels=list(rets.columns), params={"n_sample_modes": 6})
        mg_full.append(time.perf_counter() - t0)
    rv_med = res["rough_vol"]["runtime_s"]["median"]
    per_cycle = (16 * rv_med + res["quantum_dynamics"]["runtime_s"]["median"]
                 + float(np.median(mg_full)) + 32 * float(np.median(wv_t)))
    n_replay = res["history"]["replay_sessions"]
    res["runtime"] = {
        "wavelet_s_median": float(np.median(wv_t)),
        "metric_graph_s": {"median": float(np.median(mg_full)),
                           "p95": float(np.percentile(mg_full, 95))},
        "topology_only_s_median": float(np.median(mg_times)),
        "cycle_estimate_s": per_cycle,
        "replay_recompute_per_date_hours": per_cycle * n_replay / 3600.0,
        "replay_trailing_once_rough_vol_s": float(np.sum(rv["times"])),
        "replay_other_models_per_date_hours": (
            per_cycle - 16 * rv_med) * n_replay / 3600.0,
    }
    (DOCS_DIR / "descriptive.json").write_text(
        json.dumps(res, indent=1, default=str))
    summary = {k: v for k, v in res.items() if k != "core"}
    summary["core"] = {k: v for k, v in res["core"].items()
                       if k != "monthly"}
    for q in summary["quantum_dynamics"]["per_date"]:
        q.pop("recent", None)
    print(json.dumps(summary, indent=1, default=str))


if __name__ == "__main__":
    main()
