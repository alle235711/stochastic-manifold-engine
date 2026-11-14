import json, sys, urllib.request, datetime as dt
import numpy as np
# Does Kraken's hourly relative funding equal (average premium of the mark over the index) / 8, and for which hour?
# 1-minute candles of mark and index (public charts API), June 2026 (before the holdout), a few thin perpetuals.
A, B = 1780272000, 1781481600        # 2026-06-01 .. 2026-06-15 UTC
def candles(tt, s):
    out, a = {}, A
    while a < B:
        with urllib.request.urlopen(f"https://futures.kraken.com/api/charts/v1/{tt}/{s}/1m?from={a}&to={B}", timeout=60) as r:
            d = json.loads(r.read())
        c = d.get("candles", [])
        if not c:
            break
        for x in c:
            out[x["time"] // 1000] = float(x["close"])
        na = c[-1]["time"] // 1000 + 60
        if na <= a or not d.get("more_candles"):
            break
        a = na
    return out
for s in sys.argv[2:]:
    mk, ix = candles("mark", s), candles("spot", s)
    fr = {}
    for x in json.load(open(f"{sys.argv[1]}/{s}.json"))["rates"]:
        if x["timestamp"] < "2026-08-01T00:00:00Z":
            fr[int(dt.datetime.strptime(x["timestamp"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp())] = x["relativeFundingRate"]
    hours = [h for h in range(A + 7200, B - 7200, 3600) if h in fr]
    def prem(h0):                      # mean premium over the minutes of the hour starting at h0
        v = [mk[t] / ix[t] - 1 for t in range(h0, h0 + 3600, 60) if t in mk and t in ix]
        return np.mean(v) if len(v) >= 30 else np.nan
    f = np.array([fr[h] for h in hours])
    res = []
    for lag in (-2, -1, 0, 1):          # funding stamped T against the premium of the hour starting at T + lag hours
        p = np.array([prem(h + lag * 3600) for h in hours])
        ok = np.isfinite(p) & (np.abs(f) < 0.0024)       # away from the cap
        slope = np.cov(p[ok], f[ok], bias=True)[0, 1] / p[ok].var()
        res.append((lag, np.corrcoef(p[ok], f[ok])[0, 1], slope, ok.sum()))
    print(s, " ".join("lag %+d h: corr %.3f slope %.4f (1/8 = 0.125) n=%d |" % r for r in res))
