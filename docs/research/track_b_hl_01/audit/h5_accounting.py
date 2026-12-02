"""
audit/h5_accounting.py — net accounting of the H5 cells from raw candles + fundingHistory rows (point 1, 'contabilità').
Registered in A0: three days drawn with seed 20261202 among the days with >= 1 accepted trade of C1 (excluding 2025-10-10) + 2025-10-10;
equality of the daily net P&L on a 1000.00 USDC capital to 0.005 USDC.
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

CELLS = {"C1": dict(id="7c4c23cf9923", k=2.5, tiers=[2], h=0), "C2": dict(id="cc60bef4e2c2", k=2.5, tiers=[2], h=2),
         "C3": dict(id="5edeb4c12ef4", k=2.5, tiers=[1, 2], h=0)}
CAP = 1000.0


def main(raw: Path, derived: Path, funding: Path, out: Path) -> dict:
    p = E.load_inputs(raw)
    f = E.features(p)
    fund = pd.read_parquet(funding)
    dd = pd.read_parquet(derived / "daily_discovery.parquet").drop_duplicates(["cell_id", "day"])
    res = {"funding_rows": int(len(fund)), "cells": {}}
    day1010 = int(pd.Timestamp("2025-10-10", tz="UTC").value // 10**6 // E.DAY_MS)
    for name, c in CELLS.items():
        tr, daily, info = E.run_cell(p, f, k=c["k"], tiers=c["tiers"], h=c["h"], fund=fund)
        ref_tr = pd.read_parquet(derived / f"trades_discovery_{c['id']}.parquet")
        ref = dd[dd.cell_id == c["id"]].set_index("day")
        mine = daily.set_index("day").reindex(ref.index).fillna(0.0)
        m = tr.merge(ref_tr, on=["coin", "fill_open_ms"], suffixes=("_a", "_s"))
        diff = (mine.net - ref.net).abs()
        r = dict(max_abs_daily_net=float(diff.max()), n_days_diff_gt_1e9=int((diff > 1e-9).sum()), max_abs_daily_funding=float((mine.funding - ref.funding).abs().max()),
                 max_abs_trade_funding=float((m.funding_a - m.funding_s).abs().max()), max_abs_trade_net=float((m.net_a - m.net_s).abs().max()),
                 net_mean_mine=float(mine.net.mean()), net_mean_study=float(ref.net.mean()), funding_mean_mine=float(mine.funding.mean()),
                 funding_mean_study=float(ref.funding.mean()), n_trades_mine=int(len(tr)), n_trades_study=int(len(ref_tr)))
        if name == "C1":
            days_with = sorted(set((tr.fill_open_ms // E.DAY_MS).astype(int)) - {day1010})
            pick = sorted(np.random.default_rng(20261202).choice(days_with, size=3, replace=False).tolist()) + [day1010]
            tab = []
            for d in pick:
                tt = tr[(tr.fill_open_ms // E.DAY_MS) == d]
                pnl_trades = (tt.net / 20.0 * CAP).round(2)
                tab.append(dict(day=d, date=str(pd.to_datetime(d * 86400, unit="s").date()), n_trades=int(len(tt)),
                                pnl_usdc_mine=round(float(mine.net.get(d, 0.0)) * CAP, 4), pnl_usdc_study=round(float(ref.net.get(d, 0.0)) * CAP, 4),
                                abs_diff_usdc=round(abs(float(mine.net.get(d, 0.0)) - float(ref.net.get(d, 0.0))) * CAP, 6),
                                equal_to_the_cent=bool(round(float(mine.net.get(d, 0.0)) * CAP, 2) == round(float(ref.net.get(d, 0.0)) * CAP, 2)),
                                sum_of_rounded_trade_pnl_usdc=float(pnl_trades.sum()),
                                components_usdc=dict(gross=round(float(mine.gross.get(d, 0.0)) * CAP, 4), fee=round(float(mine.fee.get(d, 0.0)) * CAP, 4),
                                                     slip=round(float(mine.slip.get(d, 0.0)) * CAP, 4), funding=round(float(mine.funding.get(d, 0.0)) * CAP, 4)),
                                trades=tt[["coin", "entry", "close_exit", "gross", "slip_cost", "fee_in", "fee_out", "funding", "net"]].round(6).to_dict("records")))
            r["three_days_plus_1010"] = tab
        res["cells"][name] = r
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
    for k, v in r["cells"].items():
        print(k, {a_: b for a_, b in v.items() if a_ != "three_days_plus_1010"})
    for t in r["cells"]["C1"]["three_days_plus_1010"]:
        print({a_: b for a_, b in t.items() if a_ != "trades"})
