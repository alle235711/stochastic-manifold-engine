"""Discovery-only ancillary magnitudes of the perp-spot log basis (unconditional; no event outcome is computed).

Run from backend/ of a checkout that has research.datakit (branch claude/eager-feynman-nsa51g):
    PYTHONPATH=. DATAKIT_ROOT=<explore_v1> python calibration_discovery_basis.py out.json
"""
import json
import sys

import numpy as np
import pandas as pd
from research.datakit.loader import load

H = 3_600_000
kp = load("klines_perp", period="discovery")[["symbol", "open_time", "open", "close"]]
ks = load("klines_spot", period="discovery")[["symbol", "open_time", "open", "close"]]
rows = []
for s, gs in ks.groupby("symbol"):
    gp = kp[kp.symbol == s]
    if gp.empty:
        continue
    j = gp.set_index("open_time")[["open", "close"]].join(gs.set_index("open_time")[["open", "close"]],
                                                           how="inner", lsuffix="_p", rsuffix="_s")
    if len(j) < 4000:
        continue
    full = np.arange(j.index.min(), j.index.max() + H, H)
    j = j.reindex(full)
    ra, rb = np.log(j.close_p).diff(), np.log(j.close_s).diff()
    m = ra.notna() & rb.notna()
    if m.sum() < 2000 or np.corrcoef(ra[m], rb[m])[0, 1] < 0.9:
        continue
    b = np.log(j.open_p) - np.log(j.open_s)
    med = b.median()
    mad = (b - med).abs().median() * 1.4826
    bw = b.clip(med - 10 * mad, med + 10 * mad)  # winsorised: a handful of bad ticks dominate the raw moments
    x = bw - bw.mean()

    def ac(lag):
        a, c = x.iloc[:-lag], x.shift(-lag).iloc[:-lag]
        k = a.notna() & c.notna()
        return float(np.corrcoef(a[k], c[k])[0, 1]) if k.sum() > 500 else np.nan

    d24 = bw.diff(24)
    r24 = np.log(j.open_p).diff(24)
    rows.append(dict(symbol=s, n=int(b.notna().sum()), basis_median=float(med), basis_mad_sd=float(mad),
                     ac1=ac(1), ac8=ac(8), ac24=ac(24), ac72=ac(72), sd_d24=float(d24.std()),
                     sd_r24=float(r24.std()), ratio_sd=float(d24.std() / r24.std())))
tw = pd.DataFrame(rows)
out = {"n_twins": int(len(tw))}
for c in ("basis_median", "basis_mad_sd", "ac1", "ac8", "ac24", "ac72", "sd_d24", "sd_r24", "ratio_sd"):
    out[c] = {"q25": float(tw[c].quantile(.25)), "median": float(tw[c].median()), "q75": float(tw[c].quantile(.75))}
json.dump(out, open(sys.argv[1], "w"), indent=1)
print(json.dumps(out, indent=1))
