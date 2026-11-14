import json, sys, time, urllib.request, os
import numpy as np
# window 2026-07-01 00:00 .. 2026-07-15 00:00 UTC (before the holdout); public executions of Kraken Futures
A, B = 1782864000000, 1784073600000
def fetch(sym, out):
    p = os.path.join(out, sym + ".json")
    if os.path.exists(p):
        return json.load(open(p))
    els, since, tok = [], A, None
    for _ in range(60):
        url = f"https://futures.kraken.com/api/history/v3/market/{sym}/executions?since={since}&before={B}&sort=asc"
        if tok:
            url += f"&continuation_token={tok}"
        with urllib.request.urlopen(url, timeout=60) as r:
            d = json.loads(r.read())
        e = d.get("elements", [])
        els.extend(e)
        tok = d.get("continuationToken")
        time.sleep(0.3)
        if not e or not tok:
            break
    els = [x for x in els if x["timestamp"] < B]
    json.dump(els, open(p, "w"))
    return els
print("%-16s %6s %10s %9s %9s %9s %9s %9s %9s %9s" % ("symbol", "prints", "USD/print", "USD tot", "hs_med", "hs_mean", "hs_q75", "hs_q90", "buy-mark", "sell-mark"))
for sym in sys.argv[2:]:
    els = fetch(sym, sys.argv[1])
    rows = []
    for x in els:
        ex = x["event"]["Execution"]["execution"]
        side = 1.0 if ex["takerOrder"]["direction"] == "Buy" else -1.0
        px, mk = float(ex["price"]), float(ex["markPrice"])
        rows.append((side, px, mk, float(ex.get("usdValue") or 0.0)))
    if not rows:
        print(sym, "no prints"); continue
    a = np.array(rows)
    hs = a[:, 0] * (a[:, 1] / a[:, 2] - 1.0)              # signed distance of the taker's price from the mark (cost of crossing)
    b, s = a[a[:, 0] > 0], a[a[:, 0] < 0]
    print("%-16s %6d %10.0f %9.0f %8.3f%% %8.3f%% %8.3f%% %8.3f%% %8.3f%% %8.3f%%" % (sym, len(a), np.median(a[:, 3]), a[:, 3].sum(), 100 * np.median(hs), 100 * hs.mean(), 100 * np.quantile(hs, .75), 100 * np.quantile(hs, .9),
          100 * np.mean(b[:, 1] / b[:, 2] - 1) if len(b) else float("nan"), 100 * np.mean(s[:, 1] / s[:, 2] - 1) if len(s) else float("nan")))
