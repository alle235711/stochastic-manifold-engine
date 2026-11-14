import json, sys, time, httpx
sym, since_ms, before_ms, out = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
CUT = 1785542400000  # 2026-08-01T00:00Z
assert before_ms <= CUT
c = httpx.Client(timeout=60)
rows, tok, n = [], None, 0
while True:
    p = {"since": since_ms, "before": before_ms, "sort": "asc"}
    if tok: p["continuation_token"] = tok
    r = c.get(f"https://futures.kraken.com/api/history/v3/market/{sym}/executions", params=p); r.raise_for_status()
    d = r.json(); n += 1
    for e in d.get("elements", []):
        ex = e["event"]["Execution"]["execution"]
        ts = int(ex["timestamp"])
        if ts >= CUT: continue
        rows.append({"ts": ts, "price": float(ex["price"]), "qty": float(ex["quantity"]), "usd": float(ex.get("usdValue") or 0),
                     "mark": float(ex.get("markPrice") or 0), "taker_type": ex["takerOrder"].get("orderType"),
                     "taker_dir": ex["takerOrder"].get("direction"), "maker_type": ex["makerOrder"].get("orderType")})
    tok = d.get("continuationToken")
    if not tok: break
json.dump(rows, open(out, "w"))
print(sym, "pages", n, "rows", len(rows))
