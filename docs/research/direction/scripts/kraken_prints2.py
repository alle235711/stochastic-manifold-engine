import json, sys, os
import numpy as np
# What the prints say about taker flow, the spread and passive fills (1-14 July 2026, before the holdout).
HOUR = 3_600_000
print("%-14s %6s %8s %9s %9s %10s %10s %10s %9s %9s" % ("symbol", "prints", "buy%", "USD/day", "med gap", "spread_med", "spread_q25", "mk1h(b/s)", "mkrSz$", "takers/d"))
for sym in sys.argv[2:]:
    els = json.load(open(os.path.join(sys.argv[1], sym + ".json")))
    r = []
    for x in els:
        ex = x["event"]["Execution"]["execution"]
        mo, to = ex["makerOrder"], ex["takerOrder"]
        r.append((x["timestamp"], 1.0 if to["direction"] == "Buy" else -1.0, float(ex["price"]), float(ex["markPrice"]), float(ex.get("usdValue") or 0), float(mo["quantity"]) * float(ex["price"]), hash(to["uid"]) % (10**9)))
    a = np.array(r, float)
    a = a[np.argsort(a[:, 0])]
    t, side, px, mk, usd, mkr, tid = a.T
    days = (t[-1] - t[0]) / (24 * HOUR)
    # spread proxy: last taker-buy price minus last taker-sell price (same mark neighbourhood), sampled at each print
    lb = ls = np.nan
    sp = []
    for i in range(len(a)):
        if side[i] > 0:
            lb, tb = px[i], t[i]
        else:
            ls, tsell = px[i], t[i]
        if np.isfinite(lb) and np.isfinite(ls) and abs(tb - tsell) < 2 * HOUR:
            sp.append((lb - ls) / mk[i])
    sp = np.array(sp)
    # 1-hour markout of the MAKER side against the mark: maker sold to a taker buy -> maker gains if the mark falls
    j = np.searchsorted(t, t + HOUR)
    ok = j < len(t)
    mo1h = np.full(len(t), np.nan)
    mo1h[ok] = -side[ok] * (mk[j[ok]] / mk[ok] - 1.0)          # maker's mark-to-mark P&L after 1 h (price leg only)
    edge = side * (px / mk - 1.0)                               # what the maker earned against the mark at the fill
    print("%-14s %6d %7.0f%% %9.0f %8.1fm %9.3f%% %9.3f%% %+.2f/%+.2f%% %9.0f %9.0f   maker edge at fill %.3f%%, +1h mark move for the maker %+.3f%% (net %.3f%%)" % (
        sym, len(a), 100 * (side > 0).mean(), usd.sum() / days, np.median(np.diff(t)) / 60000, 100 * np.median(sp) if len(sp) else float("nan"), 100 * np.quantile(sp, .25) if len(sp) else float("nan"),
        100 * np.nanmean(mo1h[side > 0]), 100 * np.nanmean(mo1h[side < 0]), np.median(mkr), len(set(tid.tolist())) / days, 100 * edge.mean(), 100 * np.nanmean(mo1h), 100 * (edge.mean() + np.nanmean(mo1h))))
