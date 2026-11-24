"""Metadata-only coverage: per year, NYSE full sessions and those with a row in each required NY window.
Stamps only (no price parsed)."""
import sys, json, glob
from datetime import date
import numpy as np
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[3] / "backend"))
from research.index_close import histdata as h, clock as ck, calendar as cal
raw = sorted(glob.glob(sys.argv[1] + "/raw/*.zip"))
t = np.unique(np.concatenate([h.parse_zip_times(open(f, "rb").read()) for f in raw]))
utc = ck.file_to_utc_registered(t)
cut = (np.datetime64("2026-08-01T00:00") - np.datetime64("1970-01-01T00:00")).astype("timedelta64[m]").astype(np.int64)
print("rows >= cutoff UTC:", int(np.sum(utc >= cut)), "first/last UTC:", np.datetime64(int(utc.min()), "m"), np.datetime64(int(utc.max()), "m"))
ny = ck.utc_to_ny_fast(utc)
nd, nm = ny // 1440, ny % 1440
E = date(1970, 1, 1).toordinal()
W = {"close_prev[15:55,16:00)": (955, 960), "p1000[09:55,10:00)": (595, 600), "p1530[15:25,15:30)": (925, 930),
     "entry1[15:31,15:36)": (931, 936), "entry5[15:35,15:40)": (935, 940), "exit[15:59,16:15)": (959, 975)}
du, dinv = np.unique(nd, return_inverse=True)
pres = {k: np.zeros(du.size, bool) for k in W}
for k, (a, b) in W.items():
    m = (nm >= a) & (nm < b); pres[k][np.unique(dinv[m])] = True
idx = {int(x): i for i, x in enumerate(du)}
out = {}
for d in cal.sessions(date(2010, 11, 15), date(2026, 7, 31)):
    y = str(d.year); o = out.setdefault(y, {"sessions": 0, "early_close": 0, "full": 0, **{k: 0 for k in W}, "all_required_entry1": 0})
    o["sessions"] += 1
    if cal.is_early_close(d): o["early_close"] += 1; continue
    o["full"] += 1
    i = idx.get(d.toordinal() - E)
    pv = idx.get(cal.previous_session(d).toordinal() - E)
    ok = {k: (i is not None and pres[k][i]) for k in W}
    ok["close_prev[15:55,16:00)"] = pv is not None and pres["close_prev[15:55,16:00)"][pv]
    for k in W: o[k] += int(ok[k])
    o["all_required_entry1"] += int(all(ok[k] for k in W if k != "entry5[15:35,15:40)"))
for y, o in out.items(): print(y, o)
json.dump(out, open(sys.argv[2], "w"), indent=1)
