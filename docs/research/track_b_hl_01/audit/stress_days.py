"""
audit/stress_days.py — stress-day set of the audit (definition registered in registry_audit.jsonl line 1, B0, BEFORE this run):

  m_t = cross-sectional median over the coins eligible at the decision bar t-1 (study eligibility, h5_engine.features) and with
        n_t > 0, of ln(low_t / close_{t-1}); stress days = the floor(0.03 T) days with the lowest m_t over the T discovery days
        (2023-03-14 .. 2025-12-31); an episode = a maximal run of consecutive stress days. Strategy P&L is not used.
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

LO, HI = 19430, 20454  # discovery day numbers [lo, hi)


def main(raw: Path, out: Path) -> dict:
    p = E.load_inputs(raw)
    f = E.features(p)
    nc, nb = p.shape
    days = (p.t_open // E.DAY_MS).astype(int)
    m = np.full(nb, np.nan)
    cnt = np.zeros(nb, int)
    for t in range(1, nb):
        el = f["eligible"][:, t - 1] & np.isfinite(p.c[:, t - 1]) & (p.n[:, t] > 0) & np.isfinite(p.l[:, t])
        if el.sum() >= 5:
            m[t] = np.median(np.log(p.l[el, t] / p.c[el, t - 1]))
            cnt[t] = int(el.sum())
    sel = (days >= LO) & (days < HI) & np.isfinite(m)
    T = int(((days >= LO) & (days < HI)).sum())
    k = int(np.floor(0.03 * T))
    order = np.argsort(np.where(sel, m, np.inf))
    stress = sorted(int(days[i]) for i in order[:k])
    # episodes
    eps, cur = [], [stress[0]]
    for d in stress[1:]:
        if d == cur[-1] + 1:
            cur.append(d)
        else:
            eps.append(cur)
            cur = [d]
    eps.append(cur)
    thr = float(np.sort(m[sel])[k - 1])
    res = dict(T=T, k=k, threshold_m=thr, n_episodes=len(eps),
               stress_days=[dict(day=d, date=str(pd.to_datetime(d * 86400, unit="s").date()), m=float(m[np.where(days == d)[0][0]]),
                                 n_coins=int(cnt[np.where(days == d)[0][0]])) for d in stress],
               episodes=[[str(pd.to_datetime(d * 86400, unit="s").date()) for d in e] for e in eps],
               m_quantiles=dict(zip(("min", "q01", "q05", "median"), np.nanquantile(m[sel], [0, .01, .05, .5]).tolist())))
    out.write_text(json.dumps(res, indent=1))
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args()
    r = main(a.raw, a.out)
    print(r["T"], r["k"], r["threshold_m"], r["n_episodes"])
    for d in r["stress_days"]:
        print(d["date"], round(d["m"], 4), d["n_coins"])
    print(r["episodes"])
