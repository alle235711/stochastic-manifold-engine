"""audit/ref_max.py — D2: L* of 2025-10-10 with the mark at the HIGH end max(O, C3) of the median-of-three interval."""
import json, sys
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parent))
import h5_engine as E, liq_model as M  # noqa: E401
from run_window import day_num  # noqa: E402

SP = Path(sys.argv[1])
cex = pd.read_parquet(SP / "cex/binance_1m.parquet"); tr = pd.read_parquet(SP / "cex/trades_all.parquet")
d1 = pd.read_parquet(SP / "raw22/candles_1d.parquet"); h4 = pd.read_parquet(SP / "raw4h/candles_4h.parquet")
meta = json.loads((SP / "raw22/meta.json").read_text())
szd = {u["name"]: float(u["szDecimals"]) for u in meta["universe"]}; ml = {u["name"]: float(u["maxLeverage"]) for u in meta["universe"]}
d = day_num("2025-10-10"); out = {}
for cell in ("C1", "C3"):
    t = tr[(tr.cell == cell) & ((tr.fill_open_ms // E.DAY_MS) == d)].reset_index(drop=True)
    w = M.Window(d - 1, d + 2, cex, h4, d1)
    P = M.build_paths(w, t, ml, lambda c, Ep: float(E.tick_size(np.array([Ep]), np.array([szd[c]]))[0]))
    for p in P:
        if p["has_cex"]:
            p["ref_max"] = np.maximum(w.cex_series(p["coin"], "index"), w.cex_series(p["coin"], "last"))
        else:
            p["ref_max"] = p["i_d"].copy()
    M_masks = {"ref_max": "mask"}
    A, B = M.A_B(P, "ref_max", mask_key="mask")
    out[cell] = dict(L_star_ref_max=M.L_star(A, B, 1.0)[0], L_star_ref=M.L_star(*M.A_B(P, "ref"), 1.0)[0], L_star_i_d=M.L_star(*M.A_B(P, "i_d"), 1.0)[0])
Path("results/ref_max.json").write_text(json.dumps(out, indent=1)); print(out)
