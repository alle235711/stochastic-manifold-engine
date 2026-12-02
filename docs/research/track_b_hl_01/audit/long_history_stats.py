"""
audit/long_history_stats.py — stress-day frequency of the Binance-basket statistic m^B_t on 2020-2022 versus the discovery window
(see long_history.py). Descriptive: the crash frequency only, no edge.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

LO, HI = 19430, 20454  # discovery days


def main(parq: Path, out: Path) -> dict:
    d = pd.read_parquet(parq)
    d = d.drop_duplicates(["sym", "day"])
    piv_l = d.pivot(index="day", columns="sym", values="l")
    piv_c = d.pivot(index="day", columns="sym", values="c")
    days = piv_l.index.to_numpy()
    prev_c = piv_c.shift(1)
    # history requirement: a coin counts at t only if it has a close at t-1 and >= 30 earlier closes
    cnt = piv_c.notna().cumsum().shift(1)
    ok = prev_c.notna() & (cnt >= 30) & piv_l.notna()
    m = np.log(piv_l / prev_c).where(ok)
    mB = m.median(axis=1, skipna=True)
    n_coins = ok.sum(axis=1)
    mB = mB.where(n_coins >= 5)
    disc = mB[(mB.index >= LO) & (mB.index < HI)].dropna()
    k = int(np.floor(0.03 * len(disc)))
    thr = float(np.sort(disc.to_numpy())[k - 1])
    hist = mB[(mB.index >= 18262) & (mB.index < 19358)].dropna()   # 2020-01-01 .. 2022-12-31
    hist_years = {str(y): mB[(mB.index >= int(pd.Timestamp(f"{y}-01-01", tz="UTC").timestamp() // 86400)) & (mB.index < int(pd.Timestamp(f"{y+1}-01-01", tz="UTC").timestamp() // 86400))].dropna() for y in range(2020, 2026)}
    res = dict(basket_coins=int(piv_c.shape[1]), threshold_m=thr, discovery_days=int(len(disc)), discovery_share=float((disc <= thr).mean()),
               discovery_stress_days=int((disc <= thr).sum()),
               hist_days=int(len(hist)), hist_stress_days=int((hist <= thr).sum()), hist_share=float((hist <= thr).mean()),
               hist_per_year=float((hist <= thr).mean() * 365.0), discovery_per_year=float((disc <= thr).mean() * 365.0),
               by_year={y: dict(days=int(len(v)), stress_days=int((v <= thr).sum()), per_year=float((v <= thr).mean() * 365.0)) for y, v in hist_years.items()},
               min_m_hist=float(hist.min()), min_m_discovery=float(disc.min()),
               hist_stress_dates=[str(pd.to_datetime(int(i) * 86400, unit="s").date()) for i in hist[hist <= thr].index],
               ncoins_median_hist=float(n_coins[(n_coins.index >= 18262) & (n_coins.index < 19358)].median()))
    out.write_text(json.dumps(res, indent=1))
    return res


if __name__ == "__main__":
    r = main(Path(sys.argv[1]), Path(sys.argv[2]))
    print({k: v for k, v in r.items() if k != "hist_stress_dates"})
    print(r["hist_stress_dates"])
