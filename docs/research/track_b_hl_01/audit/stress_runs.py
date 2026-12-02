"""
audit/stress_runs.py — minute-level bracket of the mark on the 30 stress days of results/stress_days.json (registered in B0/B2).

For cells C1, C3 (h=0) with gross cap in {1, 0.5, 0.25} and C2 (h=2, cap 1): for every stress day, the positions of the cell open in
[d, d+h], the scenarios ref / i_d / i_4h / ii (+ sensitivities ref_mark, ref_index), the closed-form safe leverage L*(k) and the cross-margin
liquidation outcome on a leverage grid for the two ends of the bracket (ref and i_d).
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

SPECS = {"C1": dict(k=2.5, tiers=[2], h=0), "C2": dict(k=2.5, tiers=[2], h=2), "C3": dict(k=2.5, tiers=[1, 2], h=0)}
LGRID = np.round(np.arange(0.25, 10.01, 0.25), 2)
SCEN = ("ref", "i_d", "i_4h", "ii", "ref_mark", "ref_index")


def load_cex(dirpath: Path) -> pd.DataFrame:
    parts = [pd.read_parquet(f, columns=["coin", "kind", "open_time", "low"]) for f in sorted(dirpath.glob("binance_1m_stress_part*.parquet"))]
    extra = dirpath.parent / "cex" / "binance_1m.parquet"
    if extra.exists():
        parts.append(pd.read_parquet(extra, columns=["coin", "kind", "open_time", "low"]))
    c = pd.concat(parts, ignore_index=True).drop_duplicates(["coin", "kind", "open_time"])
    c["coin"] = c["coin"].astype("category")
    c["kind"] = c["kind"].astype("category")
    return c


def main(raw1d: Path, raw4h: Path, cexdir: Path, stress: Path, funding: Path, out: Path) -> dict:
    p = E.load_inputs(raw1d)
    f = E.features(p)
    fund = pd.read_parquet(funding)
    cex = load_cex(cexdir)
    d1 = pd.read_parquet(raw1d / "candles_1d.parquet")
    h4 = pd.read_parquet(raw4h / "candles_4h.parquet")
    meta = json.loads((raw1d / "meta.json").read_text())
    maxlev = {u["name"]: float(u["maxLeverage"]) for u in meta["universe"]}
    szd = {u["name"]: float(u["szDecimals"]) for u in meta["universe"]}
    tick_of = lambda coin, Ep: float(E.tick_size(np.array([Ep]), np.array([szd[coin]]))[0])  # noqa: E731
    sd = json.loads(stress.read_text())["stress_days"]
    res: dict = {}
    jobs = [("C1", c) for c in (1.0, 0.5, 0.25)] + [("C3", c) for c in (1.0, 0.5, 0.25)] + [("C2", 1.0)]
    for cell, cap in jobs:
        spec = SPECS[cell]
        tr, daily, _ = E.run_cell(p, f, **spec, fund=fund, cap=cap)
        tr["fill_day"] = tr.fill_open_ms // E.DAY_MS
        tr["exit_day"] = tr.exit_close_ms // E.DAY_MS
        res.setdefault(cell, {})[str(cap)] = {}
        for s in sd:
            d, h = s["day"], spec["h"]
            pos = tr[(tr.fill_day <= d + h) & (tr.exit_day >= d)].reset_index(drop=True)
            key = s["date"]
            if pos.empty:
                res[cell][str(cap)][key] = dict(n_positions=0)
                continue
            w = M.Window(d - 1, d + h + 2, cex, h4, d1)
            P = M.build_paths(w, pos, maxlev, tick_of)
            r = dict(n_positions=len(P), n_without_cex=int(sum(not q["has_cex"] for q in P)), coins_without_cex=[q["coin"] for q in P if not q["has_cex"]],
                     has_4h=bool(d >= 19952), L=LGRID.tolist(), L_star={}, eq={})
            for scen in SCEN:
                A, B = M.A_B(P, scen)
                r["L_star"][scen] = {f"k{k}": M.L_star(A, B, k)[0] for k in (1.0, 1.5, 2.0 / 3.0)}
                if scen in ("ref", "i_d"):
                    outs = [M.liquidation_outcome(P, A, B, float(L), exit_scen="i_d" if scen == "i_d" else "i_4h") for L in LGRID]
                    r["eq"][scen] = [o["equity_final"] if o["liquidated"] else None for o in outs]
                    r["eq"][scen + "_backstop"] = [o.get("backstop") if o["liquidated"] else None for o in outs]
            # isolated: per-position min price ratio per scenario
            iso = {}
            for scen in ("ref", "i_d", "i_4h", "ii"):
                xs = []
                for q in P:
                    mk = {"ref": "mask", "ii": "mask", "i_d": "maskd", "i_4h": "mask4"}[scen]
                    pr = np.where(q[mk], q[scen], np.nan)
                    xs.append(float(np.nanmin(pr) / q["E"]) if np.isfinite(pr).any() else None)
                iso[scen] = dict(ratio=xs, mmr=[q["mmr"] for q in P])
            r["isolated"] = iso
            res[cell][str(cap)][key] = r
        print(cell, cap, "done", flush=True)
    out.write_text(json.dumps(res, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for a in ("raw1d", "raw4h", "cexdir", "stress", "funding", "out"):
        ap.add_argument("--" + a, type=Path, required=True)
    a = ap.parse_args()
    main(a.raw1d, a.raw4h, a.cexdir, a.stress, a.funding, a.out)
