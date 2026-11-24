"""Metadata-only: per year x DST category, presence profile (fraction of Mon-Thu full sessions with >=1 row)
in 15-min New-York slots 15:00-18:30, under conventions eu and ny. Stamps only."""
import sys, json, glob
from datetime import date, timedelta
import numpy as np
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[3] / "backend"))
from research.index_close import histdata as h, clock as ck, calendar as cal
raw = sorted(glob.glob(sys.argv[1] + "/raw/*.zip"))
t = np.unique(np.concatenate([h.parse_zip_times(open(f, "rb").read()) for f in raw]))
E = date(1970, 1, 1).toordinal()
fd = t // 1440; ud, inv = np.unique(fd, return_inverse=True)
dates = [date.fromordinal(E + int(x)) for x in ud]
eu = np.array([ck.eu_summer(d) for d in dates]); us = np.array([ck.us_summer(d) for d in dates])
slots = list(range(900, 1110, 15))
out = {}
for conv in ("eu", "ny"):
    utc = t + (np.where(eu, 240, 300)[inv] if conv == "eu" else np.where(us, 240, 300)[inv])
    ud2 = (utc - 300) // 1440; u2, inv2 = np.unique(ud2, return_inverse=True)
    us2 = np.array([ck.us_summer(date.fromordinal(E + int(x))) for x in u2])
    ny = utc - np.where(us2, 240, 300)[inv2]
    nd, nm = ny // 1440, ny % 1440
    du, dinv = np.unique(nd, return_inverse=True)
    pres = np.zeros((du.size, len(slots)), bool)
    for j, a in enumerate(slots):
        m = (nm >= a) & (nm < a + 15); pres[np.unique(dinv[m]), j] = True
    tab = {}
    for i, x in enumerate(du):
        d = date.fromordinal(E + int(x))
        if d < date(2011, 1, 1) or not cal.is_session(d) or cal.is_early_close(d) or d.weekday() == 4: continue
        cat = "M" if ck.us_summer(d) != ck.eu_summer(d) else ("S" if ck.us_summer(d) else "W")
        k = f"{d.year}|{cat}"
        s = tab.setdefault(k, np.zeros(len(slots) + 1)); s[0] += 1; s[1:] += pres[i]
    out[conv] = {k: [int(v[0])] + [round(float(z), 2) for z in v[1:] / v[0]] for k, v in sorted(tab.items())}
print("slots(NY):", " ".join(f"{a//60:02d}{a%60:02d}" for a in slots))
for k in out["eu"]:
    if k.endswith("M") or True:
        print(f"{k:8s} eu", out["eu"][k][0], " ".join(f"{z:.2f}" for z in out["eu"][k][1:]))
        if k.endswith("M"): print(f"{k:8s} ny", out["ny"][k][0], " ".join(f"{z:.2f}" for z in out["ny"][k][1:]))
json.dump(out, open(sys.argv[2], "w"), indent=0)
