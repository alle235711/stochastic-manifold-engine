"""Discovery-only ancillary magnitudes for the funding-extreme cells with the repository's own event definition
(strict inequality vs the expanding own quantile, 24 h declustering). No post-event return is computed."""
import sys, json
import numpy as np, pandas as pd
from research.datakit.loader import load
from crypto.events import extreme_flags, decluster
from crypto.f1.carry import normalize_settlement_ms
H = 3_600_000
kp = load("klines_perp", period="discovery")[["symbol", "open_time", "open"]]
ks = load("klines_spot", period="discovery")[["symbol", "open_time", "open", "close"]]
kpc = load("klines_perp", period="discovery")[["symbol", "open_time", "close"]]
op = {s: g.set_index("open_time")["open"] for s, g in kp.groupby("symbol")}
os_ = {s: g.set_index("open_time")["open"] for s, g in ks.groupby("symbol")}
# twin identity: hourly close-to-close correlation >= 0.9 on >= 200 obs (F1 rule)
cp = {s: g.set_index("open_time")["close"] for s, g in kpc.groupby("symbol")}
cs = {s: g.set_index("open_time")["close"] for s, g in ks.groupby("symbol")}
twin = set()
for s in os_:
    if s in cp:
        a, b = np.log(cp[s]).diff(), np.log(cs[s]).diff()
        j = pd.concat([a, b], axis=1, keys=["a", "b"]).dropna()
        if len(j) >= 200 and j["a"].corr(j["b"]) >= 0.9:
            twin.add(s)
fu = load("funding", period="discovery").sort_values(["symbol", "calc_time"])
rows = []
for s, g in fu.groupby("symbol"):
    ct = normalize_settlement_ms(g["calc_time"].to_numpy(np.int64))
    rt = g["last_funding_rate"].to_numpy(float)
    if len(rt) < 280:
        continue
    entry = (ct // H) * H + 1 * H
    for p in (1.0, 5.0):
        hi, lo = extreme_flags(rt, p / 100.0, min_history=270, mode="expanding")
        for tail, flag in (("hi", hi), ("lo", lo)):
            idx = np.flatnonzero(flag)
            keep = [idx[j] for j in decluster(ct[idx].tolist(), 24 * H)]
            for i in keep:
                b = np.nan
                if s in twin and entry[i] in op[s].index and entry[i] in os_[s].index:
                    b = float(np.log(op[s].at[entry[i]]) - np.log(os_[s].at[entry[i]]))
                rows.append((f"p{int(p)}_{tail}", s, int(ct[i]), int(entry[i]), float(rt[i]),
                             float(g["funding_interval_hours"].iloc[i]), b))
ev = pd.DataFrame(rows, columns=["cell", "symbol", "ts", "entry", "rate", "interval_h", "entry_basis"])
out = {"n_twins": len(twin)}
for name, g in ev.groupby("cell"):
    day = g.entry // 86_400_000
    per_day = g.groupby(day).size()
    q = lambda x, a: float(x.quantile(a))
    gb = g.dropna(subset=["entry_basis"])
    out[name] = dict(
        n_events=int(len(g)), n_symbols=int(g.symbol.nunique()), n_event_days=int(len(per_day)),
        mean_per_event_day=float(per_day.mean()), max_in_a_day=int(per_day.max()),
        sum_m2_over_n=float((per_day ** 2).sum() / per_day.sum()),
        rate_q10=q(g.rate, .1), rate_q25=q(g.rate, .25), rate_median=q(g.rate, .5), rate_q75=q(g.rate, .75),
        rate_q90=q(g.rate, .9), frac_rate_negative=float((g.rate < 0).mean()),
        n_with_twin=int(len(gb)), basis_q05=q(gb.entry_basis, .05), basis_q10=q(gb.entry_basis, .1),
        basis_q25=q(gb.entry_basis, .25), basis_median=q(gb.entry_basis, .5), basis_q75=q(gb.entry_basis, .75),
        basis_q90=q(gb.entry_basis, .9), basis_mean=float(gb.entry_basis.mean()),
        frac_basis_negative=float((gb.entry_basis < 0).mean()),
        by_year={int(y): int(c) for y, c in pd.to_datetime(g.entry, unit="ms").dt.year.value_counts().sort_index().items()},
        interval_counts={str(k): int(v) for k, v in g.interval_h.value_counts().items()})
    print(name, json.dumps(out[name]), flush=True)
json.dump(out, open(sys.argv[1], "w"), indent=1)
