"""
Freeze the pre-holdout funding downloaded for docs/research/DIRECTION.md into a small seed dataset
(`thinbook_seed_v0/`), because Kraken's public endpoint keeps only about one year of hourly funding.
Rows dated on or after 2026-08-01 are dropped at read time and never written.

    python export_seed.py <kraken_fr_dir> <hl_fr_dir> <instruments_meta.json> <out_dir>
"""
import datetime as dt
import glob
import hashlib
import json
import os
import shutil
import sys

import pandas as pd

CUT_ISO, CUT_MS = "2026-08-01T00:00:00Z", 1785542400000
kdir, hdir, meta, out = sys.argv[1:5]
os.makedirs(out, exist_ok=False)          # never overwrite: a new version is a new folder


def iso_ms(s: str) -> int:
    return int(dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp() * 1000)


rows = []
for p in sorted(glob.glob(os.path.join(kdir, "PF_*.json"))):
    sym = os.path.basename(p)[:-5]
    for x in json.load(open(p)).get("rates", []):
        if x["timestamp"] >= CUT_ISO:
            continue
        rows.append((sym, iso_ms(x["timestamp"]), float(x["fundingRate"]), float(x["relativeFundingRate"])))
k = pd.DataFrame(rows, columns=["symbol", "ts_ms", "funding_rate_abs", "relative_funding_rate"]).sort_values(["symbol", "ts_ms"])
assert int(k["ts_ms"].max()) < CUT_MS
k.to_parquet(os.path.join(out, "kraken_funding.parquet"), compression="zstd", index=False)

rows = []
for p in sorted(glob.glob(os.path.join(hdir, "*.json"))):
    if os.path.basename(p).startswith("_"):
        continue
    for x in json.load(open(p)):
        if int(x["time"]) >= CUT_MS:
            continue
        rows.append((x["coin"], int(x["time"]), float(x["fundingRate"]), float(x["premium"])))
h = pd.DataFrame(rows, columns=["coin", "ts_ms", "funding_rate", "premium"]).sort_values(["coin", "ts_ms"])
assert int(h["ts_ms"].max()) < CUT_MS
h.to_parquet(os.path.join(out, "hyperliquid_funding.parquet"), compression="zstd", index=False)
shutil.copy(meta, os.path.join(out, "kraken_instruments_meta.json"))
shutil.copy(os.path.join(hdir, "_selection.json"), os.path.join(out, "hyperliquid_selection.json"))


def sha(p: str) -> str:
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


f = lambda ms: dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
manifest = {
    "dataset": "thinbook_seed_v0", "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    "cutoff_exclusive": "2026-08-01", "note": "funding only; rows on/after the cut-off were dropped at read time and are not in any file",
    "sources": {"kraken": "GET https://futures.kraken.com/derivatives/api/v4/historicalfundingrates?symbol=<PF_...> (downloaded 2026-11-13)",
                "hyperliquid": "POST https://api.hyperliquid.xyz/info {type: fundingHistory} (downloaded 2026-11-13)"},
    "files": {
        "kraken_funding.parquet": {"sha256": sha(os.path.join(out, "kraken_funding.parquet")), "rows": int(len(k)), "symbols": int(k["symbol"].nunique()),
                                   "first_ts": f(int(k["ts_ms"].min())), "last_ts": f(int(k["ts_ms"].max())),
                                   "columns": {"funding_rate_abs": "USD per contract per hour", "relative_funding_rate": "fraction of notional per hour"}},
        "hyperliquid_funding.parquet": {"sha256": sha(os.path.join(out, "hyperliquid_funding.parquet")), "rows": int(len(h)), "coins": int(h["coin"].nunique()),
                                        "first_ts": f(int(h["ts_ms"].min())), "last_ts": f(int(h["ts_ms"].max())),
                                        "columns": {"funding_rate": "fraction of notional per hour", "premium": "premium sample stored with the funding row"}},
        "kraken_instruments_meta.json": {"sha256": sha(os.path.join(out, "kraken_instruments_meta.json")), "note": "metadata of the instruments alive on 2026-11-13; no prices"},
        "hyperliquid_selection.json": {"sha256": sha(os.path.join(out, "hyperliquid_selection.json")), "note": "the 32 coins downloaded and why (see docs/research/DIRECTION.md §2.5)"},
    },
}
json.dump(manifest, open(os.path.join(out, "MANIFEST.json"), "w"), indent=1)
open(os.path.join(out, "README.md"), "w").write(
    "# thinbook_seed_v0 — hourly funding of Kraken Futures perpetuals and of 32 Hyperliquid perpetuals\n\n"
    "Window 2025-11-11 <= t < 2026-08-01 (UTC). Nothing dated 2026-08-01 or later is in these files.\n"
    "Frozen on 2026-11-13 because Kraken's public endpoint keeps only about one year of hourly funding.\n"
    "Seed of the dataset the next research session builds (see `docs/research/DIRECTION.md` in stochastic-manifold-engine);\n"
    "this folder is never overwritten: a new version is a new folder. `MANIFEST.json` has sha256, rows and time range per file.\n"
    "Times are int64 ms (UTC). Kraken: `relative_funding_rate` is the fraction of notional per hour (positive: longs pay).\n")
print(json.dumps(manifest["files"], indent=1)[:1500])
