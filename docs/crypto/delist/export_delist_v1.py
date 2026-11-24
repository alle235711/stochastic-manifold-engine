"""Copy the study's raw per-event data into a NEW folder `delist_v1/` of the quantdesk-data checkout, with MANIFEST.json.

Run from `backend/`:  python ../docs/crypto/delist/export_delist_v1.py /path/to/quantdesk-data
Refuses if the folder exists (a dataset is never overwritten; a new version is a new folder).
"""
import hashlib
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

SRC = Path(__file__).resolve().parents[3] / "backend" / "data" / "crypto" / "delistreact"
dest = Path(sys.argv[1]) / "delist_v1"
if dest.exists():
    raise SystemExit(f"{dest} exists: never overwritten")
files = []
for sub, kind in (("confirm", "binance_spot_1s_bars"), ("e0", "binance_spot_1s_bars"), ("kraken", "kraken_futures")):
    for p in sorted((SRC / sub).glob("*")):
        q = dest / sub / p.name
        q.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, q)
        rec = {"path": f"{sub}/{p.name}", "kind": kind, "bytes": q.stat().st_size,
               "sha256": hashlib.sha256(q.read_bytes()).hexdigest()}
        if p.suffix == ".parquet":
            df = pd.read_parquet(q)
            tcol = "open_time" if "open_time" in df else "ts_ms"
            rec.update(rows=int(len(df)), first_ts_ms=int(df[tcol].min()) if len(df) else None,
                       last_ts_ms=int(df[tcol].max()) if len(df) else None)
            assert not len(df) or int(df[tcol].max()) < 1785542400000, "holdout row"
        files.append(rec)
manifest = {"dataset": "delist_v1", "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "study": "docs/crypto/DELIST_SHORT.md (stochastic-manifold-engine, branch research/delist-short)",
            "content": {"confirm": "Binance spot 1-second bars (1s klines, volume > 0 kept by the reader) of the 40 "
                                   "C-DL events 2022-2023, window [t0-180 s, t0+3700 s); <key>.json = fetch metadata",
                        "e0": "same for the 94 DL events 2024-2026 (gate E0)",
                        "kraken": "Kraken Futures public executions [t0, t0+3600 s) and 1m trade candles "
                                  "[t0-60 s, t0+3660 s) of PF_<T>USD for the 24 G-DL1 events"},
            "sources": ["https://data.binance.vision (spot/daily/klines/<S>/1s, .CHECKSUM verified)",
                        "https://futures.kraken.com/api/history/v3/market/<S>/executions",
                        "https://futures.kraken.com/api/charts/v1/trade/<S>/1m"],
            "holdout": "no row on/after 2026-08-01 (checked)", "files": files}
(dest / "MANIFEST.json").write_text(json.dumps(manifest, indent=1))
print(len(files), "files ->", dest)
