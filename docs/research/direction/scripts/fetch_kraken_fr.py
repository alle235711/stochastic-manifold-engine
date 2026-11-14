import json, sys, time, urllib.request, os
out = sys.argv[1]
ins = json.load(open(sys.argv[2]))["instruments"]
syms = sorted(i["symbol"] for i in ins if i["symbol"].startswith("PF_"))
for k, s in enumerate(syms):
    p = os.path.join(out, s + ".json")
    if os.path.exists(p) and os.path.getsize(p) > 100:
        continue
    for attempt in range(4):
        try:
            with urllib.request.urlopen(f"https://futures.kraken.com/derivatives/api/v4/historicalfundingrates?symbol={s}", timeout=60) as r:
                raw = r.read()
            json.loads(raw)
            open(p, "wb").write(raw)
            break
        except Exception as e:
            print("retry", s, repr(e)[:100], flush=True)
            time.sleep(2 * (attempt + 1))
    time.sleep(0.25)
    if k % 25 == 0:
        print(k, s, flush=True)
print("done", flush=True)
