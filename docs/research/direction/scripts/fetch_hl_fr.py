import json, sys, time, urllib.request, os
START, END = 1762819200000, 1785542399999     # 2025-11-11 00:00 .. 2026-07-31 23:59:59.999 UTC (before the holdout)
liq = json.load(open(sys.argv[1]))            # rows: symbol, tradfi, medUSD, mean, mean|.|, share, sd
ins = {i["symbol"]: i for i in json.load(open(sys.argv[2]))["instruments"]}
hl = {u["name"]: u for u in json.load(open(sys.argv[3]))["universe"]}
out = sys.argv[4]
N = int(sys.argv[5])
def hl_name(base):
    for cand in (base, "k" + base):
        if cand in hl:
            return cand
    return None
cands = []
for r in liq:
    s, tradfi, vol, mean, mabs = r[0], r[1], r[2], r[3], r[4]
    if tradfi or not (1e4 <= vol < 1e6):
        continue
    h = hl_name(ins[s]["base"])
    if h:
        cands.append((mabs, s, h, vol))
cands.sort(reverse=True)
print("mid-tier Kraken perps also on Hyperliquid:", len(cands), flush=True)
sel = cands[:N]
json.dump([{"kraken": s, "hl": h, "kraken_med_usd_vol": v, "kraken_mean_abs_per_day": m} for m, s, h, v in sel], open(os.path.join(out, "_selection.json"), "w"), indent=0)
def post(body):
    req = urllib.request.Request("https://api.hyperliquid.xyz/info", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())
for k, (m, s, h, v) in enumerate(sel):
    p = os.path.join(out, h + ".json")
    if os.path.exists(p):
        continue
    rows, t = [], START
    while t <= END:
        for attempt in range(6):
            try:
                d = post({"type": "fundingHistory", "coin": h, "startTime": t, "endTime": END})
                break
            except Exception as e:
                print("retry", h, repr(e)[:80], flush=True)
                time.sleep(5 * (attempt + 1))
        else:
            d = []
        time.sleep(2.3)
        if not d:
            break
        rows.extend(d)
        nt = d[-1]["time"] + 1
        if nt <= t or len(d) < 500:
            break
        t = nt
    rows = [x for x in rows if x["time"] <= END]
    json.dump(rows, open(p, "w"))
    print(k, s, h, len(rows), flush=True)
print("done", flush=True)
