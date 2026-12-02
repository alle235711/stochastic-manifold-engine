"""
audit/run_window.py — evaluate the liquidation model (liq_model.py) on one window and the three H5 cells.
    python run_window.py --day 2025-10-10 --pre 1 --post 2 --cex FILE --trades trades_all.parquet ...
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import h5_engine as E  # noqa: E402
import liq_model as M  # noqa: E402

H_OF = {"C1": 0, "C2": 2, "C3": 0}
LEVS = [1.0, 1.4, 2.0, 3.0, 5.0]


def day_num(s: str) -> int:
    return int(pd.Timestamp(s, tz="UTC").value // 10**6 // E.DAY_MS)


def evaluate(day: str, cex: pd.DataFrame, trades_all: pd.DataFrame, panel_d: pd.DataFrame, panel_4h: pd.DataFrame, meta: dict, szd: dict, cells=("C1", "C2", "C3")) -> dict:
    d = day_num(day)
    maxlev = {u["name"]: float(u["maxLeverage"]) for u in meta["universe"]}
    out = {}
    for cell in cells:
        h = H_OF[cell]
        tr = trades_all[trades_all.cell == cell]
        tr = tr[((tr.fill_open_ms // E.DAY_MS) <= d + h) & ((tr.exit_close_ms // E.DAY_MS) >= d)]
        if tr.empty:
            out[cell] = dict(n_positions=0)
            continue
        w = M.Window(d - 1, d + h + 2, cex, panel_4h, panel_d)  # one day of margin before for the fill-bar search
        tick_of = lambda coin, Ep: float(E.tick_size(np.array([Ep]), np.array([szd[coin]]))[0])  # noqa: E731
        P = M.build_paths(w, tr.reset_index(drop=True), maxlev, tick_of)
        res = dict(n_positions=len(P), n_without_cex=int(sum(not p["has_cex"] for p in P)), coins_without_cex=[p["coin"] for p in P if not p["has_cex"]],
                   fill_how={k: int(v) for k, v in pd.Series([p["how"] for p in P]).value_counts().items()})
        # initial-margin limit: full book of the window
        inv = sum(1.0 / 20 / maxlev[p["coin"]] for p in P)
        res["L_max_initial_margin_window"] = 1.0 / inv if inv > 0 else None
        scen_res = {}
        for scen in ("ref", "i_d", "i_4h", "ii", "ref_mark", "ref_index"):
            A, B = M.A_B(P, scen)
            r = {}
            for k in (1.0, 1.5, 2.0 / 3.0):
                Ls, j = M.L_star(A, B, k)
                r[f"L_star_k{round(k, 3)}"] = Ls
                if k == 1.0:
                    r["minute_of_binding"] = str(pd.to_datetime(w.t_min[j], unit="ms"))
                    r["A_at_binding"], r["B_at_binding"] = float(A[j]), float(B[j])
            r["unit_book_min_A"] = float(A.min())
            r["by_leverage"] = {str(L): M.liquidation_outcome(P, A, B, L, exit_scen="i_d" if scen == "i_d" else "i_4h") for L in LEVS + ([res["L_max_initial_margin_window"]] if res["L_max_initial_margin_window"] else [])}
            scen_res[scen] = r
        res["scenarios"] = scen_res
        # isolated: per position, minimum price ratio over its open interval at each scenario
        iso = {}
        for scen in ("ref", "i_d", "i_4h", "ii", "ref_mark", "ref_index"):
            xs = []
            for p in P:
                mk = {"ref": "mask", "ii": "mask", "i_d": "maskd", "i_4h": "mask4", "ref_mark": "mask", "ref_index": "mask"}[scen]
                pr = np.where(p[mk], p[scen], np.nan)
                xs.append(float(np.nanmin(pr) / p["E"]) if np.isfinite(pr).any() else np.nan)
            iso[scen] = dict(min_ratio=xs, coins=[p["coin"] for p in P], mmr=[p["mmr"] for p in P])
            iso[scen]["n_liq_by_leverage"] = {str(L): int(sum(1 for x, pp in zip(xs, P) if np.isfinite(x) and x < M.isolated_threshold(L, pp["mmr"]))) for L in LEVS}
        res["isolated"] = iso
        out[cell] = res
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", required=True)
    ap.add_argument("--cex", type=Path, required=True)
    ap.add_argument("--trades", type=Path, required=True)
    ap.add_argument("--raw1d", type=Path, required=True)
    ap.add_argument("--raw4h", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    cex = pd.read_parquet(a.cex)
    tr = pd.read_parquet(a.trades)
    pd_ = pd.read_parquet(a.raw1d / "candles_1d.parquet")
    p4 = pd.read_parquet(a.raw4h / "candles_4h.parquet")
    meta = json.loads((a.raw1d / "meta.json").read_text())
    szd = {u["name"]: float(u["szDecimals"]) for u in meta["universe"]}
    res = evaluate(a.day, cex, tr, pd_, p4, meta, szd)
    a.out.write_text(json.dumps(res, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    for cell, r in res.items():
        print("=====", cell, r.get("n_positions"), r.get("coins_without_cex"))
        if "scenarios" in r:
            for s, v in r["scenarios"].items():
                print(s, {k: (round(x, 3) if isinstance(x, float) else x) for k, x in v.items() if k.startswith("L_star")}, v["minute_of_binding"])
