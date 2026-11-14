import json, glob, os, sys
import numpy as np
CUT = "2026-08-01T00:00:00Z"
ins = {i["symbol"]: i for i in json.load(open(sys.argv[2]))["instruments"]}
rows = []
allr = []
for p in sorted(glob.glob(os.path.join(sys.argv[1], "PF_*.json"))):
    s = os.path.basename(p)[:-5]
    r = [x for x in json.load(open(p)).get("rates", []) if x["timestamp"] < CUT]   # holdout rows dropped before any use
    if len(r) < 24 * 30:
        continue
    v = np.array([x["relativeFundingRate"] for x in r], float)
    rows.append((s, ins[s].get("base"), ins[s].get("tradfi"), len(v), r[0]["timestamp"][:10], v.mean() * 24, np.abs(v).mean() * 24,
                 np.quantile(v, 0.01) * 24, np.quantile(v, 0.99) * 24, (np.abs(v) * 24 > 0.003).mean(), (np.abs(v) * 24 > 0.01).mean()))
    allr.append(v)
a = np.concatenate(allr)
print("symbols with >=30d before the cut:", len(rows), " symbol-hours:", a.size)
print("pooled per-DAY-equivalent funding (rate*24): mean %.4f%%  mean|.| %.4f%%  q1 %.3f%%  q50 %.4f%%  q99 %.3f%%  min %.2f%%  max %.2f%%" % (
    100 * a.mean() * 24, 100 * np.abs(a).mean() * 24, 100 * np.quantile(a, .01) * 24, 100 * np.quantile(a, .5) * 24, 100 * np.quantile(a, .99) * 24, 100 * a.min() * 24, 100 * a.max() * 24))
for th in (0.001, 0.003, 0.005, 0.01, 0.02):
    print("  share of symbol-hours with |rate|*24 > %.1f%%/day: %.3f%%" % (100 * th, 100 * (np.abs(a) * 24 > th).mean()))
rows.sort(key=lambda x: -x[6])
print("top 25 by mean |funding| per day:")
for r in rows[:25]:
    print("  %-16s base=%-8s tradfi=%-5s n=%5d from=%s mean/day=%+.3f%% mean|.|/day=%.3f%% q1=%+.2f%% q99=%+.2f%% share>0.3%%/d=%.2f share>1%%/d=%.3f" % (
        r[0], r[1], r[2], r[3], r[4], 100 * r[5], 100 * r[6], 100 * r[7], 100 * r[8], r[9], r[10]))
print("median symbol: mean|.|/day = %.4f%%" % (100 * np.median([r[6] for r in rows])))
json.dump([{"symbol": r[0], "base": r[1], "tradfi": r[2]} for r in rows], open(sys.argv[3], "w"))
