"""
audit/build_jobs.py — list of (coin, Binance symbol, day) needed for the minute-level reference path of the stress days:
for each stress day d and each of the three H5 cells, every trade open in the window [d, d+h+1) days (h = 0, 2, 0).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import h5_engine as E  # noqa: E402

CELLS = {"C1": dict(k=2.5, tiers=[2], h=0), "C2": dict(k=2.5, tiers=[2], h=2), "C3": dict(k=2.5, tiers=[1, 2], h=0)}


def binance_symbol(coin: str) -> str:
    return ("1000" + coin[1:] + "USDT") if (coin[0] == "k" and coin[1:].isupper()) else coin + "USDT"


def main(raw: Path, stress: Path, out_jobs: Path, out_trades: Path) -> None:
    p = E.load_inputs(raw)
    f = E.features(p)
    sd = [d["day"] for d in json.loads(stress.read_text())["stress_days"]]
    jobs, allt = set(), []
    for name, c in CELLS.items():
        tr, daily, info = E.run_cell(p, f, **c)
        tr["cell"] = name
        tr["fill_day"] = tr.fill_open_ms // E.DAY_MS
        tr["exit_day"] = tr.exit_close_ms // E.DAY_MS
        allt.append(tr)
        for d in sd:
            w = tr[(tr.fill_day <= d + c["h"]) & (tr.exit_day >= d)]
            for _, r in w.iterrows():
                for day in range(max(int(r.fill_day), d), min(int(r.exit_day), d + c["h"]) + 1):
                    jobs.add((r.coin, binance_symbol(r.coin), day))
    pd.concat(allt).to_parquet(out_trades)
    j = pd.DataFrame(sorted(jobs), columns=["coin", "sym", "day"])
    j["date"] = pd.to_datetime(j.day * 86400, unit="s").dt.strftime("%Y-%m-%d")
    assert (j.date < "2026-01-01").all()
    j.to_csv(out_jobs, index=False)
    print(len(j), "coin-days;", j.coin.nunique(), "coins")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]))
