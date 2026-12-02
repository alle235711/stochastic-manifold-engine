"""
audit/day_level.py — closed-form safe leverage per day at the registered (daily-low, simultaneous) extreme i_d, for every discovery day,
for the h=0 cells; tail rule R1 (gross cap); isolated-margin screening of every trade. Inputs reproduced by audit/h5_engine.py.

For day d with the positions filled on d (h=0): A_d = sum w (low_i/E_i - 1), B_d = sum w (low_i/E_i) mmr_i, mmr_i = 1/(2 maxLeverage_i) (today's meta)
L*_d(k) = 1/(k B_d - A_d) (inf if <= 0): liquidation event iff L > L*_d(1); buffered safe leverage with k = 1.5.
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
import h5_engine as E  # noqa: E402
from dsr_audit import nw_lag, nw_lrv  # noqa: E402

LO, HI = 19430, 20454


def hac_t(x):
    return float(x.mean() / math.sqrt(nw_lrv(x, nw_lag(x.size)) / x.size))


def per_day(p, f, cand_trades: pd.DataFrame, mmr: np.ndarray) -> pd.DataFrame:
    """cand_trades from E.run_cell (needs coin, entry, fill_open_ms)."""
    ci = {c: i for i, c in enumerate(p.coins)}
    rows = []
    for d, g in cand_trades.groupby(cand_trades.fill_open_ms // E.DAY_MS):
        bi = int((g.fill_open_ms.iloc[0] - p.t_open[0]) // E.DAY_MS)
        idx = np.array([ci[c] for c in g.coin])
        low = p.l[idx, bi]
        x = low / g.entry.to_numpy()
        A = float((1 / 20 * (x - 1)).sum())
        B = float((1 / 20 * x * mmr[idx]).sum())
        r = dict(day=int(d), n=len(g), A=A, B=B, xmin=float(x.min()))
        for k in (1.0, 1.5):
            den = k * B - A
            r[f"L_star_k{k}"] = float("inf") if den <= 0 else 1.0 / den
        rows.append(r)
    return pd.DataFrame(rows)


def main(raw: Path, derived: Path, funding: Path, out: Path) -> dict:
    p = E.load_inputs(raw)
    f = E.features(p)
    mmr = 1.0 / (2.0 * p.maxlev)
    fund = pd.read_parquet(funding)
    dd = pd.read_parquet(derived / "daily_discovery.parquet").drop_duplicates(["cell_id", "day"])
    res = {}
    for cell, spec, cid in (("C1", dict(k=2.5, tiers=[2], h=0), "7c4c23cf9923"), ("C3", dict(k=2.5, tiers=[1, 2], h=0), "5edeb4c12ef4")):
        res[cell] = {}
        for cap in (1.0, 0.5, 0.25):
            tr, daily, info = E.run_cell(p, f, **spec, fund=fund, cap=cap)
            d = daily[(daily.day >= LO) & (daily.day < HI)]
            net = d.net.to_numpy()
            pdy = per_day(p, f, tr, mmr)
            worst_day = d.loc[d.net.idxmin()]
            r = dict(trades=int(len(tr)), net_mean_pb=float(net.mean() * 1e4), net_t=hac_t(net), sharpe_ann=float(net.mean() / net.std(ddof=1) * math.sqrt(365)),
                     worst_day_net=float(net.min()), worst_day=str(pd.to_datetime(int(worst_day.day) * 86400, unit="s").date()),
                     best5_share=float(np.sort(net)[::-1][:5].sum() / net.sum()), net_mean_ex_top5_pb=float((net.sum() - np.sort(net)[::-1][:5].sum()) / net.size * 1e4),
                     L_star_k1_min=float(pdy["L_star_k1.0"].min()), L_star_k1_day=str(pd.to_datetime(int(pdy.loc[pdy["L_star_k1.0"].idxmin(), "day"]) * 86400, unit="s").date()),
                     L_star_k1_5_min=float(pdy["L_star_k1.5"].min()), n_days_Lstar_below_3=int((pdy["L_star_k1.0"] < 3).sum()),
                     n_days_Lstar_below_2=int((pdy["L_star_k1.0"] < 2).sum()), n_days_Lstar_below_1_5=int((pdy["L_star_k1.0"] < 1.5).sum()),
                     days_with_Lstar_below_3=[str(pd.to_datetime(int(x) * 86400, unit="s").date()) + f"({v:.2f})" for x, v in zip(pdy[pdy["L_star_k1.0"] < 3].day, pdy[pdy["L_star_k1.0"] < 3]["L_star_k1.0"])],
                     max_positions=int(pdy.n.max()), n_days_with_positions=int(len(pdy)))
            # isolated screening: min price ratio per trade, threshold by leverage
            ci = {c: i for i, c in enumerate(p.coins)}
            xs = []
            for _, t in tr.iterrows():
                bi = int((t.fill_open_ms - p.t_open[0]) // E.DAY_MS)
                xs.append(p.l[ci[t.coin], bi] / t.entry)
            xs = np.array(xs)
            mm = np.array([mmr[ci[c]] for c in tr.coin])
            r["isolated_trades_liquidated_by_L"] = {str(L): int((xs < np.maximum(0.0, (L - 1) / (L * (1 - mm)))).sum()) for L in (1.0, 1.4, 2.0, 3.0, 5.0)}
            r["isolated_min_ratio_over_trades"] = float(xs.min())
            if cap == 1.0:
                # consistency with the study's registered unit-book fields
                st = dd[dd.cell_id == cid].set_index("day")
                merged = pdy.set_index("day").join(st[["worst_intraday", "mm_max"]], how="left")
                merged["A_study"] = merged.worst_intraday
                r["compare_with_study_worst_intraday"] = dict(max_abs_diff_A_vs_worst=float((merged.A - merged.A_study).abs().max()),
                                                              study_worst_1010=float(st.loc[20371, "worst_intraday"]), mine_A_1010=float(pdy[pdy.day == 20371].A.iloc[0]))
            res[cell][str(cap)] = r
    out.write_text(json.dumps(res, indent=1, default=lambda o: o.item() if hasattr(o, "item") else str(o)))
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", type=Path, required=True)
    ap.add_argument("--derived", type=Path, required=True)
    ap.add_argument("--funding", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    r = main(a.raw, a.derived, a.funding, a.out)
    for cell, v in r.items():
        for cap, x in v.items():
            print(cell, cap, {k: x[k] for k in ("trades", "net_mean_pb", "net_t", "sharpe_ann", "worst_day_net", "L_star_k1_min", "L_star_k1_day", "n_days_Lstar_below_3", "n_days_Lstar_below_2")})
