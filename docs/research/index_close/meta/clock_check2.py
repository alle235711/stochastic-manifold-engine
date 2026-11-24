"""Metadata-only clock check (row presence only, no price parsed). For each convention, fraction of
weekday sessions (Mon-Thu, full days) with >=1 row in New-York slots, by era and DST category."""
import sys, json, glob
from datetime import date, timedelta
import numpy as np
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[3] / "backend"))
from research.index_close import histdata as h, clock as ck, calendar as cal
raw = sorted(glob.glob(sys.argv[1] + "/raw/*.zip"))
t = np.unique(np.concatenate([h.parse_zip_times(open(f, "rb").read()) for f in raw]))
print("rows", t.size, flush=True)
E = date(1970, 1, 1).toordinal()
fd = t // 1440
ud, inv = np.unique(fd, return_inverse=True)
dates = [date.fromordinal(E + int(x)) for x in ud]
eu = np.array([ck.eu_summer(d) for d in dates]); us = np.array([ck.us_summer(d) for d in dates])
off_eu = np.where(eu, 240, 300)[inv]; off_us_file = np.where(us, 240, 300)[inv]
SLOTS = [(900, 960, "15:00-16:00"), (960, 975, "16:00-16:15"), (975, 990, "16:15-16:30"), (990, 1020, "16:30-17:00"),
         (1020, 1035, "17:00-17:15"), (1035, 1080, "17:15-18:00"), (1080, 1095, "18:00-18:15"), (570, 600, "09:30-10:00")]
out = {}
for conv in ("fixed", "eu", "ny"):
    if conv == "fixed": utc = t + 300
    elif conv == "eu": utc = t + off_eu
    else: utc = t + off_us_file
    # NY local from UTC (date of UTC minus 4h is safe for the US-DST date rule: market closed at the switch)
    ud2 = (utc - 300) // 1440
    u2, inv2 = np.unique(ud2, return_inverse=True)
    us2 = np.array([ck.us_summer(date.fromordinal(E + int(x))) for x in u2])
    ny = utc - np.where(us2, 240, 300)[inv2]
    nd, nm = ny // 1440, ny % 1440
    days_u, dinv = np.unique(nd, return_inverse=True)
    pres = np.zeros((days_u.size, len(SLOTS)), bool)
    for j, (a, b, _) in enumerate(SLOTS):
        m = (nm >= a) & (nm < b)
        pres[np.unique(dinv[m]), j] = True
    tab = {}
    for i, x in enumerate(days_u):
        d = date.fromordinal(E + int(x))
        if d < date(2011, 1, 1) or not cal.is_session(d) or cal.is_early_close(d) or d.weekday() == 4: continue
        if cal.is_session(d + timedelta(days=1)) is False and d.weekday() < 4: pass
        cat = "mismatch" if ck.us_summer(d) != ck.eu_summer(d) else ("summer" if ck.us_summer(d) else "winter")
        era = "A:<=2021-06" if d < date(2021, 6, 26) else "B:>=2021-07"
        k = f"{era}|{cat}"
        s = tab.setdefault(k, [0] + [0] * len(SLOTS))
        s[0] += 1
        for j in range(len(SLOTS)): s[j + 1] += int(pres[i, j])
    out[conv] = {k: {"days": v[0], **{SLOTS[j][2]: round(v[j + 1] / v[0], 3) for j in range(len(SLOTS))}} for k, v in sorted(tab.items())}
    print("==", conv)
    for k, v in out[conv].items(): print(" ", k, v)
json.dump(out, open(sys.argv[2], "w"), indent=1)
