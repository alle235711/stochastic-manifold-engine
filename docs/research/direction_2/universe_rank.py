"""
Universe of V1 (DIRECTION_2 §4.3): Binance USDT perpetuals of explore_v1 listed before 2021-12-01 whose base has a
crypto perpetual PF_<BASE>USD on Kraken Futures (instrument list saved from GET /derivatives/api/v3/instruments),
ranked by median daily quote volume 2022-2024 (1h klines through research.datakit.loader, discovery period).

Run (from backend/): python ../docs/research/direction_2/universe_rank.py <kraken_instruments.json> <explore_v1_root> <out.csv>
"""
import json, os, sys
import numpy as np, pandas as pd
sys.path.insert(0, os.getcwd())
os.environ["DATAKIT_ROOT"] = sys.argv[2]
from research.datakit.loader import load
kr = json.load(open(sys.argv[1]))["instruments"]
kbases = set()
for i in kr:
    s = i["symbol"]
    if s.startswith("PF_") and s.endswith("USD") and i.get("category") not in ("xStocks", "Forex") and not i.get("tradfi"):
        kbases.add(s[3:-3])
uni = pd.read_csv(os.path.join(sys.argv[2], "universe.csv"))
uni = uni[(uni.tradfi == False)]
def base_of(sym):
    b = sym[:-4] if sym.endswith("USDT") else None
    if b is None: return None
    for p in ("1000000", "10000", "1000"):
        if b.startswith(p): b = b[len(p):]; break
    return "XBT" if b == "BTC" else b
uni["kbase"] = uni.symbol.map(base_of)
uni = uni[uni.kbase.isin(kbases) & (pd.to_datetime(uni.first_ts) <= "2021-12-01")]
print("candidates", len(uni))
k = load("klines_perp", symbols=list(uni.symbol), period="discovery")
print(k.columns.tolist()[:14], len(k))
tcol = [c for c in k.columns if "open_time" in c or c == "ts"][0]
k["t"] = pd.to_datetime(k[tcol], unit="ms", utc=True) if np.issubdtype(k[tcol].dtype, np.number) else pd.to_datetime(k[tcol], utc=True)
k = k[(k.t >= "2022-01-01") & (k.t < "2025-01-01")]
qv = [c for c in k.columns if "quote" in c and "taker" not in c][0]
d = k.groupby(["symbol", k.t.dt.floor("D")])[qv].sum().groupby("symbol").median().sort_values(ascending=False)
cov = k.groupby("symbol").size() / (3 * 365.25 * 24)
out = pd.DataFrame({"median_daily_quote_usd": d, "coverage_1h": cov}).sort_values("median_daily_quote_usd", ascending=False)
out["kraken"] = out.index.map(lambda s: "PF_" + base_of(s) + "USD")
out.to_csv(sys.argv[3])
print(out.head(45).to_string())
