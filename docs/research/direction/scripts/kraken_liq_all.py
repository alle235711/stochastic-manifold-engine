import json, sys, time, urllib.request, os, glob
import numpy as np
FROM, TO, CUTMS, CUT = 1762819200, 1785542399, 1785542400000, "2026-08-01T00:00:00Z"
ins = {i["symbol"]: i for i in json.load(open(sys.argv[1]))["instruments"]}
def get(tt, s, res, a, b):
    p = os.path.join(sys.argv[2], f"{tt}_{s}_{res}_{a}_{b}.json")
    if not os.path.exists(p):
        with urllib.request.urlopen(f"https://futures.kraken.com/api/charts/v1/{tt}/{s}/{res}?from={a}&to={b}", timeout=60) as r:
            open(p, "wb").write(r.read())
        time.sleep(0.15)
    return [x for x in json.load(open(p)).get("candles", []) if x["time"] < CUTMS]
rows = []
for p in sorted(glob.glob(os.path.join(sys.argv[3], "PF_*.json"))):
    s = os.path.basename(p)[:-5]
    r = [x for x in json.load(open(p)).get("rates", []) if x["timestamp"] < CUT]
    if len(r) < 24 * 30:
        continue
    v = np.array([x["relativeFundingRate"] for x in r], float) * 24
    d = get("trade", s, "1d", FROM, TO)
    if not d:
        continue
    usd = np.array([float(x["close"]) * float(x["volume"]) for x in d])
    rows.append((s, bool(ins[s].get("tradfi")), np.median(usd), v.mean(), np.abs(v).mean(), (np.abs(v) > 0.003).mean(), np.std(v)))
rows.sort(key=lambda x: -x[2])
json.dump(rows, open(sys.argv[4], "w"))
vol = np.array([r[2] for r in rows]); mabs = np.array([r[4] for r in rows]); mean = np.array([r[3] for r in rows])
print("n symbols:", len(rows))
for lo, hi in ((1e7, 1e12), (1e6, 1e7), (1e5, 1e6), (1e4, 1e5), (1e3, 1e4), (0, 1e3)):
    m = (vol >= lo) & (vol < hi)
    if m.any():
        print("median USD volume/day in [%8.0e, %8.0e): n=%3d  mean|funding|/day: median %.4f%%  mean %.4f%%   signed mean/day: median %+.4f%%  share(|f|>0.3%%/d): %.3f" % (
            lo, hi, m.sum(), 100 * np.median(mabs[m]), 100 * mabs[m].mean(), 100 * np.median(mean[m]), np.mean([rows[i][5] for i in np.flatnonzero(m)])))
print("most liquid 30:")
for r in rows[:30]:
    print("  %-16s tradfi=%-5s medUSD/d=%12.0f mean/day=%+.4f%% mean|.|/day=%.4f%% sd/day=%.4f%%" % (r[0], r[1], r[2], 100 * r[3], 100 * r[4], 100 * r[6]))
