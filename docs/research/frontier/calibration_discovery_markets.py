"""Ancillary orders of magnitude on the DISCOVERY window only (no post-event returns are computed)."""
import os, sys, json
import numpy as np, pandas as pd
from research.datakit.loader import load

out = {}
uni = load("universe")
out["n_universe"] = int(len(uni))
H = 3_600_000
# ---- perp klines: hourly log returns (close to close) on the hourly grid
kp = load("klines_perp", period="discovery")[["symbol", "open_time", "open", "close", "quote_volume"]]
print("perp rows", len(kp), "symbols", kp.symbol.nunique(), flush=True)
out["n_perp_symbols_discovery"] = int(kp.symbol.nunique())
cl = kp.pivot(index="open_time", columns="symbol", values="close").sort_index()
op = kp.pivot(index="open_time", columns="symbol", values="open").sort_index()
full = np.arange(cl.index.min(), cl.index.max() + H, H)
cl = cl.reindex(full); op = op.reindex(full)
r = np.log(cl).diff()
yr = pd.to_datetime(cl.index, unit="ms", utc=True).year
res = {}
for y in sorted(set(yr)):
    ry = r[yr == y]
    ok = ry.notna().mean() > 0.9
    ry = ry.loc[:, ok]
    sd = ry.std()
    n = ry.shape[1]
    z = (ry - ry.mean()) / sd
    zbar = z.mean(axis=1)
    cnt = z.notna().sum(axis=1)
    # average pairwise correlation from the variance of the cross-sectional mean of standardised returns
    v = float(np.nanvar(zbar[cnt >= max(5, 0.8 * n)]))
    rho = (v - 1.0 / n) / (1 - 1.0 / n)
    # daily
    rd = np.log(cl[yr == y].loc[:, ok]).iloc[::24].diff()
    zd = (rd - rd.mean()) / rd.std()
    vd = float(np.nanvar(zd.mean(axis=1)))
    res[int(y)] = dict(n_symbols=int(n), median_hourly_sd=float(sd.median()), q25=float(sd.quantile(.25)),
                       q75=float(sd.quantile(.75)), avg_pairwise_corr_hourly=float(rho),
                       avg_pairwise_corr_daily=float((vd - 1.0 / n) / (1 - 1.0 / n)),
                       median_daily_sd=float(rd.std().median()))
out["perp_by_year"] = res
print(json.dumps(res, indent=1), flush=True)
# ---- spot twins: correlation, basis level and basis change
ks = load("klines_spot", period="discovery")[["symbol", "open_time", "open", "close"]]
print("spot rows", len(ks), "symbols", ks.symbol.nunique(), flush=True)
cs = ks.pivot(index="open_time", columns="symbol", values="close").reindex(full)
os_ = ks.pivot(index="open_time", columns="symbol", values="open").reindex(full)
common = [s for s in cs.columns if s in cl.columns]
rows = []
for s in common:
    a = np.log(cl[s]); b = np.log(cs[s])
    ra, rb = a.diff(), b.diff()
    m = ra.notna() & rb.notna()
    if m.sum() < 2000:
        continue
    c = float(np.corrcoef(ra[m], rb[m])[0, 1])
    beta = (np.log(op[s]) - np.log(os_[s]))
    db = beta.diff()
    rows.append(dict(symbol=s, corr=c, n=int(m.sum()), sd_r=float(ra[m].std()), basis_sd=float(beta.std()),
                     basis_med=float(beta.median()), dbasis_sd=float(db.std()),
                     dbasis_mad=float((db - db.median()).abs().median() * 1.4826)))
tw = pd.DataFrame(rows)
good = tw[tw["corr"] >= 0.9]
out["spot_twins"] = dict(n_with_spot=int(len(tw)), n_corr_ge_0p9=int(len(good)),
                         median_corr=float(good["corr"].median()), median_sd_r=float(good.sd_r.median()),
                         median_basis_sd=float(good.basis_sd.median()), median_dbasis_sd=float(good.dbasis_sd.median()),
                         median_dbasis_mad=float(good.dbasis_mad.median()),
                         median_abs_basis_med=float(good.basis_med.abs().median()))
print(json.dumps(out["spot_twins"], indent=1), flush=True)
# ---- funding: extreme-negative events (expanding own 1st percentile, min history 270), counts and clustering,
#      and the ENTRY basis (a state at the decision time; NOT an outcome)
fu = load("funding", period="discovery")
fu = fu.sort_values(["symbol", "calc_time"])
ev = []
good_set = set(good.symbol)
for s, g in fu.groupby("symbol"):
    x = g["last_funding_rate"].to_numpy(); t = g["calc_time"].to_numpy()
    if len(x) < 300:
        continue
    for pct, name in ((1, "p1_lo"), (99, "p99_hi")):
        # expanding percentile of the PAST observations only
        srt = []
        import bisect
        flags = np.zeros(len(x), bool)
        for i in range(len(x)):
            if i >= 270:
                q = np.percentile(srt, pct)
                flags[i] = (x[i] <= q) if pct < 50 else (x[i] >= q)
            bisect.insort(srt, x[i])
        for i in np.nonzero(flags)[0]:
            ts = int(round(t[i] / 1000.0)) * 1000
            entry = ((ts + H - 1) // H) * H  # first hourly bar opening at or after the settlement
            b = np.nan
            if s in good_set and entry in op.index:
                b = float(np.log(op.at[entry, s]) - np.log(os_.at[entry, s]))
            ev.append((name, s, ts, entry, float(x[i]), b))
ev = pd.DataFrame(ev, columns=["cell", "symbol", "ts", "entry", "rate", "entry_basis"])
for name, g in ev.groupby("cell"):
    day = g.entry // 86_400_000
    per_day = g.groupby(day).size()
    d = dict(n_events=int(len(g)), n_symbols=int(g.symbol.nunique()), n_days_with_events=int(len(per_day)),
             mean_events_per_event_day=float(per_day.mean()), max_events_in_a_day=int(per_day.max()),
             herfindahl_days=float(((per_day / per_day.sum()) ** 2).sum()),
             effective_days=float(1 / ((per_day / per_day.sum()) ** 2).sum()),
             rate_median=float(g.rate.median()), rate_q10=float(g.rate.quantile(.1)), rate_q90=float(g.rate.quantile(.9)),
             n_with_spot_basis=int(g.entry_basis.notna().sum()),
             entry_basis_q10=float(g.entry_basis.quantile(.1)), entry_basis_q25=float(g.entry_basis.quantile(.25)),
             entry_basis_median=float(g.entry_basis.median()), entry_basis_q75=float(g.entry_basis.quantile(.75)),
             entry_basis_q90=float(g.entry_basis.quantile(.9)),
             frac_basis_negative=float((g.entry_basis.dropna() < 0).mean()),
             by_year={int(y): int(c) for y, c in pd.to_datetime(g.entry, unit="ms").dt.year.value_counts().sort_index().items()})
    out["events_" + name] = d
    print(name, json.dumps(d, indent=1), flush=True)
json.dump(out, open(sys.argv[1], "w"), indent=1)
