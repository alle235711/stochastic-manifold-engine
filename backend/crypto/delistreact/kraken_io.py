"""I/O of G-DL1: Kraken Futures public executions (and 1m trade candles as fallback) of PF_<T>USD around each event.

GET only on futures.kraken.com through crypto.forcedflow.kraken.PublicGet (imported, not modified). Windows are
[t0, t0 + 3600 s) for prints and [t0 - 60 s, t0 + 3660 s) for candles; `holdout.assert_window` on every window and the
parsers drop any row outside it. Nothing is requested before C-DL has passed (study.cmd_g1 checks the registry).
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from crypto import holdout
from crypto.forcedflow import kraken as fk

ROOT = Path(__file__).resolve().parents[2] / "data" / "crypto" / "delistreact" / "kraken"
PRINTS_WINDOW_S = (0, 3600)
CANDLE_WINDOW_S = (-60, 3660)


def fetch_event(key: str, ticker: str, t0: int, root: Path = ROOT, client: fk.PublicGet | None = None) -> dict:
    meta_p = root / f"{key}.json"
    if meta_p.exists():
        return json.loads(meta_p.read_text())
    root.mkdir(parents=True, exist_ok=True)
    own = client is None
    cl = client or fk.PublicGet(max_rps=2.0)
    ksym = f"PF_{ticker}USD"
    a, b = t0 + PRINTS_WINDOW_S[0] * 1000, t0 + PRINTS_WINDOW_S[1] * 1000
    ca, cb = t0 + CANDLE_WINDOW_S[0] * 1000, t0 + CANDLE_WINDOW_S[1] * 1000
    holdout.assert_window(a, b, what=f"kraken executions {ksym}")
    holdout.assert_window(ca, cb, what=f"kraken candles {ksym}")
    try:
        ex, info = fk.fetch_executions_window(cl, ksym, a, b)
        cd, dropped, calls = fk._download_candles(cl, "trade", "1m", 60_000, ksym, ca, cb)
    except fk.PublicGetError as exc:
        meta = {"key": key, "ksym": ksym, "status": f"error:{exc}"[:200]}
        return meta                     # not written: a failed download is retried, never recorded as a status
    finally:
        if own:
            cl.close()
    if len(ex):
        holdout.assert_times_clean(ex["ts_ms"].to_numpy(dtype=np.int64), what=f"{ksym} executions")
    ex.to_parquet(root / f"{key}_prints.parquet", index=False)
    cd.to_parquet(root / f"{key}_candles.parquet", index=False)
    meta = {"key": key, "ksym": ksym, "status": "ok", "prints": int(len(ex)), "candles": int(len(cd)),
            "candles_traded": int((cd["volume"] > 0).sum()) if len(cd) else 0, "exec_pages": info["pages"]}
    meta_p.write_text(json.dumps(meta))
    return meta


def load_event(key: str, root: Path = ROOT):
    p, c = root / f"{key}_prints.parquet", root / f"{key}_candles.parquet"
    if not p.exists():
        return None, None
    return pd.read_parquet(p), (pd.read_parquet(c) if c.exists() else None)
