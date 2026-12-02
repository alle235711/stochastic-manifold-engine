"""audit/mmr_sensitivity.py — L*(1010) of C1/C3 with the maintenance-margin rate x0.5, x1, x2 (registered in B1)."""
import json, sys
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
import h5_engine as E, liq_model as M  # noqa: E401
from run_window import day_num  # noqa: E402

def main(cexp, trades, raw1d, raw4h, out):
    cex = pd.read_parquet(cexp); tr = pd.read_parquet(trades)
    d1 = pd.read_parquet(raw1d / "candles_1d.parquet"); h4 = pd.read_parquet(raw4h / "candles_4h.parquet")
    meta = json.loads((raw1d / "meta.json").read_text())
    szd = {u["name"]: float(u["szDecimals"]) for u in meta["universe"]}
    base = {u["name"]: float(u["maxLeverage"]) for u in meta["universe"]}
    d = day_num("2025-10-10")
    res = {}
    for cell in ("C1", "C3"):
        t = tr[(tr.cell == cell) & ((tr.fill_open_ms // E.DAY_MS) == d)].reset_index(drop=True)
        w = M.Window(d - 1, d + 2, cex, h4, d1)
        tick_of = lambda coin, Ep: float(E.tick_size(np.array([Ep]), np.array([szd[coin]]))[0])  # noqa: E731
        res[cell] = {}
        for lab, f in (("mmr_x0.5", 2.0), ("mmr_x1", 1.0), ("mmr_x2", 0.5)):
            ml = {c: v * f for c, v in base.items()}
            P = M.build_paths(w, t, ml, tick_of)
            res[cell][lab] = {s: M.L_star(*M.A_B(P, s), 1.0)[0] for s in ("ref", "i_d", "ref_index")}
    Path(out).write_text(json.dumps(res, indent=1)); print(json.dumps(res, indent=1))

if __name__ == "__main__":
    a = sys.argv
    main(Path(a[1]), Path(a[2]), Path(a[3]), Path(a[4]), a[5])
