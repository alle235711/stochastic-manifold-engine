import json, sys, os
import numpy as np
CUT = "2026-08-01T00:00:00Z"
liq = json.load(open(sys.argv[1]))
tiers = {"A >=1e6": (1e6, 1e12), "B 1e5-1e6": (1e5, 1e6), "C 1e4-1e5": (1e4, 1e5), "D 1e3-1e4": (1e3, 1e4)}
for name, (lo, hi) in tiers.items():
    acs = {1: [], 3: [], 7: []}; slopes = []; sign_keep = []; n = 0
    for r in liq:
        s, tradfi, vol = r[0], r[1], r[2]
        if tradfi or not (lo <= vol < hi):
            continue
        rates = [x for x in json.load(open(os.path.join(sys.argv[2], s + ".json")))["rates"] if x["timestamp"] < CUT]
        v = np.array([x["relativeFundingRate"] for x in rates], float) * 24      # per-day equivalent, hourly samples
        nd = v.size // 24
        if nd < 60:
            continue
        d = v[: nd * 24].reshape(nd, 24).mean(1)                                 # daily mean funding (per day)
        n += 1
        for L in acs:
            a, b = d[:-L], d[L:]
            if a.std() > 0 and b.std() > 0:
                acs[L].append(np.corrcoef(a, b)[0, 1])
        x, y = d[:-3], np.array([d[i + 1:i + 4].mean() for i in range(nd - 3)])   # next-3-day mean on today's mean
        slopes.append(np.cov(x, y, bias=True)[0, 1] / x.var())
        big = np.abs(x) > 0.003
        if big.sum() > 5:
            sign_keep.append(((np.sign(x[big]) * y[big]).mean(), np.abs(x[big]).mean(), big.mean()))
    sk = np.array(sign_keep) if sign_keep else np.zeros((0, 3))
    print("%-10s n=%3d  autocorr of daily funding: lag1 %.2f  lag3 %.2f  lag7 %.2f | slope(next 3d mean on today) %.2f | when |today|>0.3%%/d (%.0f%% of days): today |f| %.3f%%/d -> next-3d signed-in-direction %.3f%%/d" % (
        name, n, np.median(acs[1]), np.median(acs[3]), np.median(acs[7]), np.median(slopes), 100 * (sk[:, 2].mean() if len(sk) else 0),
        100 * (sk[:, 1].mean() if len(sk) else 0), 100 * (sk[:, 0].mean() if len(sk) else 0)))
