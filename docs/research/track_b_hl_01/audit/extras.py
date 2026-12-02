"""audit/extras.py — D1: depth sensitivity of L* on 2025-10-10 and the bootstrap with the edge shrunk for selection."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import final_analysis as FA  # noqa: E402
import growth as G  # noqa: E402
import h5_engine as E  # noqa: E402
import liq_model as M  # noqa: E402
from run_window import day_num  # noqa: E402


def depth(cexp, trades, raw1d, raw4h):
    cex = pd.read_parquet(cexp)
    tr = pd.read_parquet(trades)
    d1 = pd.read_parquet(raw1d / "candles_1d.parquet")
    h4 = pd.read_parquet(raw4h / "candles_4h.parquet")
    meta = json.loads((raw1d / "meta.json").read_text())
    szd = {u["name"]: float(u["szDecimals"]) for u in meta["universe"]}
    ml = {u["name"]: float(u["maxLeverage"]) for u in meta["universe"]}
    d = day_num("2025-10-10")
    out = {}
    for cell in ("C1", "C3"):
        t = tr[(tr.cell == cell) & ((tr.fill_open_ms // E.DAY_MS) == d)].reset_index(drop=True)
        w = M.Window(d - 1, d + 2, cex, h4, d1)
        P = M.build_paths(w, t, ml, lambda coin, Ep: float(E.tick_size(np.array([Ep]), np.array([szd[coin]]))[0]))
        out[cell] = {}
        for scen in ("ref", "i_d"):
            A, B = M.A_B(P, scen)
            mk = {"ref": "mask", "i_d": "maskd"}[scen]
            W = sum(np.where(p[mk] & np.isfinite(p[scen]), 1 / 20, 0.0) for p in P)
            out[cell][scen] = {}
            for s in (0.0, 0.05, 0.10, 0.20, 0.30):
                As = (1 - s) * (A + W) - W
                Bs = (1 - s) * B
                g = (Bs - As).max()
                out[cell][scen][str(s)] = 1.0 / g if g > 0 else float("inf")
    return out


def shrunk_boot(raw1d, funding, stress_runs, long_hist, dsr_json):
    p = E.load_inputs(raw1d)
    f = E.features(p)
    mmr = 1.0 / (2.0 * p.maxlev)
    fund = pd.read_parquet(funding)
    st = json.loads(stress_runs.read_text())
    rate = json.loads(long_hist.read_text())["hist_per_year"]
    dj = json.loads(dsr_json.read_text())
    n_pr = dj["n_eff"]["participation_ratio"]
    res = {}
    for cell, spec in FA.SPECS.items():
        for cap in (1.0, 0.5):
            tab = G.build_day_tables(p, f, spec, cap, fund, mmr, st[cell][str(cap)])
            r = tab["r"].copy()
            T = r.size
            sr = r.mean() / r.std(ddof=1)
            sr0 = math.sqrt(1.0 / (T - 1)) * G.emax(n_pr)
            sr_sh = max(0.0, sr - sr0)
            delta = r.mean() - r.mean() * (sr_sh / sr)
            tab["r"] = r - delta
            kel = G.kelly_closes(tab["r"])
            Lsafe = {e: float(np.min(tab["Ls_pess" if e == "pess" else "Ls_ref"][1.5])) for e in ("pess", "ref")}
            res[f"{cell}_cap{cap}"] = dict(sr_hat_ann=float(sr * math.sqrt(365)), sr_shrunk_ann=float(sr_sh * math.sqrt(365)), shift_per_day=float(delta),
                                          kelly_closes_shrunk=kel, L_safe_pess=Lsafe["pess"], sims={})
            for name, L in {"L=1.0": 1.0, "L=1.4(study)": 1.4, "f0.25": min(0.25 * kel, Lsafe["pess"]), "f0.5": min(0.5 * kel, Lsafe["pess"]), "L_safe_pess": Lsafe["pess"]}.items():
                rho = G.day_returns(tab, L, "pess")
                res[f"{cell}_cap{cap}"]["sims"][name] = dict(L=float(L), base=G.simulate(rho), stress=G.simulate_stressed(tab, L, "pess", rate))
    return res


if __name__ == "__main__":
    SP = Path(sys.argv[1])
    out = dict(depth=depth(SP / "cex/binance_1m.parquet", SP / "cex/trades_all.parquet", SP / "raw22", SP / "raw4h"),
               shrunk=shrunk_boot(SP / "raw22", SP / "raw/funding_trades.parquet", Path("results/stress_runs.json"), Path("results/long_history.json"), Path("results/dsr_audit.json")))
    Path("results/extras.json").write_text(json.dumps(out, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    print(json.dumps(out["depth"], indent=1))
    for k, v in out["shrunk"].items():
        print(k, {a: (round(b, 3) if isinstance(b, float) else b) for a, b in v.items() if a != "sims"})
        for n, s in v["sims"].items():
            print("   ", n, round(s["L"], 3), "P(x2)", round(s["base"]["p_x2"], 3), "P(<.5)", round(s["base"]["p_below_half"], 3), "med", round(s["base"]["median"], 2), "| stress P(x2)", round(s["stress"]["p_x2"], 3), "P(<.5)", round(s["stress"]["p_below_half"], 3), "Pliq", round(s["stress"]["p_liquidation"], 3))
