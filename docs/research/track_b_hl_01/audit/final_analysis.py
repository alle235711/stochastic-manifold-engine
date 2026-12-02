"""
audit/final_analysis.py — points 4-6 driver: tail rules (gross cap), Kelly/leverage rules, block bootstrap with the liquidation model at both ends
of the bracket, stress-frequency scenario, power. Registered in B0/B2 (registry_audit.jsonl lines 1, 3).
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import growth as G  # noqa: E402
import h5_engine as E  # noqa: E402
import power as PW  # noqa: E402
from dsr_audit import nw_lag, nw_lrv  # noqa: E402

SPECS = {"C1": dict(k=2.5, tiers=[2], h=0), "C3": dict(k=2.5, tiers=[1, 2], h=0)}
LGRID = np.round(np.arange(0.05, 10.0001, 0.05), 2)


def hac_t(x):
    return float(x.mean() / math.sqrt(nw_lrv(x, nw_lag(x.size)) / x.size))


def m_star_liq(tab, end):
    best, bm = -np.inf, 0.0
    for L in LGRID:
        rho = G.day_returns(tab, float(L), end)
        if np.isnan(rho).any() or np.any(1 + rho <= 0):
            break  # the log growth is -inf from the first leverage with a ruin day on
        g = float(np.mean(np.log1p(rho)))
        if g > best:
            best, bm = g, float(L)
    return bm


def main(raw1d: Path, funding: Path, stress_runs: Path, long_hist: Path, dsr_json: Path, out: Path) -> dict:
    p = E.load_inputs(raw1d)
    f = E.features(p)
    mmr = 1.0 / (2.0 * p.maxlev)
    fund = pd.read_parquet(funding)
    st = json.loads(stress_runs.read_text())
    lh = json.loads(long_hist.read_text())
    dj = json.loads(dsr_json.read_text())
    rate = lh["hist_per_year"]
    res: dict = {"long_history_rate_per_year": rate, "discovery_rate_per_year": lh["discovery_per_year"], "cells": {}}
    series = {}
    for cell, spec in SPECS.items():
        res["cells"][cell] = {}
        for cap in (1.0, 0.5, 0.25):
            tab = G.build_day_tables(p, f, spec, cap, fund, mmr, st[cell][str(cap)])
            r = tab["r"]
            series[(cell, cap)] = r
            kel = G.kelly_closes(r)
            Lsafe = {e: float(np.min(tab["Ls_pess" if e == "pess" else "Ls_ref"][1.5])) for e in ("pess", "ref")}
            Lstar = {e: float(np.min(tab["Ls_pess" if e == "pess" else "Ls_ref"][1.0])) for e in ("pess", "ref")}
            i10 = tab["date"].index("2025-10-10")
            ex = np.ones(len(r), bool)
            ex[i10] = False
            Lstar_ex = {e: float(np.min(tab["Ls_pess" if e == "pess" else "Ls_ref"][1.0][ex])) for e in ("pess", "ref")}
            entry = dict(net_mean_pb=float(r.mean() * 1e4), net_t=hac_t(r), sharpe_ann=float(r.mean() / r.std(ddof=1) * math.sqrt(365)),
                         worst_day=float(r.min()), kelly_closes=kel, m_star_liq={e: m_star_liq(tab, e) for e in ("pess", "ref")},
                         L_star_k1=Lstar, L_safe_k1_5=Lsafe, L_star_k1_without_1010=Lstar_ex,
                         n_stress_days_with_positions=int(tab["is_stress"].sum()), sims={})
            Ls = {"L=1.0": 1.0, "L=1.4(study)": 1.4}
            for fr in (0.25, 0.5):
                for e in ("pess", "ref"):
                    Ls[f"f{fr}_safe{e}"] = float(min(fr * kel, Lsafe[e]))
            entry["rules_L"] = Ls
            for name, L in Ls.items():
                for market in ("pess", "ref"):
                    rho = G.day_returns(tab, L, market)
                    s = G.simulate(rho, n_paths=10000)
                    sx = G.simulate(np.delete(rho, i10), n_paths=10000)  # labelled: conditional on no crash in the year
                    ss = G.simulate_stressed(tab, L, market, rate)
                    entry["sims"][f"{name}@{market}"] = dict(L=L, market=market, base=s, conditional_no_1010=sx, long_history_stress=ss,
                                                           liquidation_days=int(np.isnan(rho).sum()))
            res["cells"][cell][str(cap)] = entry
            print(cell, cap, "done", flush=True)
    # ---- power -------------------------------------------------------------------------------------------------------
    n_pr = dj["n_eff"]["participation_ratio"]
    n_mc = dj["mc_null_max"]["implied_N"]
    res["power"] = PW.run({"C1_cap1": series[("C1", 1.0)], "C1_cap0.5": series[("C1", 0.5)], "C3_cap1": series[("C3", 1.0)]}, n_pr, n_mc)
    out.write_text(json.dumps(res, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for a in ("raw1d", "funding", "stress_runs", "long_hist", "dsr_json", "out"):
        ap.add_argument("--" + a.replace("_", "-"), type=Path, required=True, dest=a)
    a = ap.parse_args()
    main(a.raw1d, a.funding, a.stress_runs, a.long_hist, a.dsr_json, a.out)
