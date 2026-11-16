"""Pure parser of an archive aggTrades zip (spot or USD-M): (timestamp ms, price). Header-aware, units via crypto.bulk."""
from __future__ import annotations

import io
import zipfile

import numpy as np
import pandas as pd

from crypto import bulk


def parse_aggtrades_zip(data: bytes, what: str = "aggTrades"):
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if len(names) != 1:
            raise bulk.BulkError(f"{what}: expected exactly one CSV, found {zf.namelist()}")
        raw = zf.read(names[0])
    first = raw.split(b"\n", 1)[0].decode("utf-8", "replace").strip()
    has_header = not first.split(",")[0].strip().isdigit()
    df = pd.read_csv(io.BytesIO(raw), header=0 if has_header else None, usecols=[1, 5])
    df.columns = ["price", "ts"]
    if df.empty:
        return np.zeros(0, dtype=np.int64), np.zeros(0)
    ts = bulk.normalize_epoch_ms(df["ts"].to_numpy(), what=what, column="transact_time")
    return ts, df["price"].to_numpy(dtype=float)


def parse_aggtrades_sides_zip(data: bytes, what: str = "aggTrades"):
    """(timestamp ms, price, quantity, taker_is_buyer). In the archive `is_buyer_maker` true means the TAKER SOLD."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if len(names) != 1:
            raise bulk.BulkError(f"{what}: expected exactly one CSV, found {zf.namelist()}")
        raw = zf.read(names[0])
    first = raw.split(b"\n", 1)[0].decode("utf-8", "replace").strip()
    has_header = not first.split(",")[0].strip().isdigit()
    df = pd.read_csv(io.BytesIO(raw), header=0 if has_header else None, usecols=[1, 2, 5, 6])
    df.columns = ["price", "qty", "ts", "buyer_maker"]
    if df.empty:
        z = np.zeros(0)
        return np.zeros(0, dtype=np.int64), z, z.copy(), np.zeros(0, dtype=bool)
    ts = bulk.normalize_epoch_ms(df["ts"].to_numpy(), what=what, column="transact_time")
    bm = df["buyer_maker"].astype(str).str.strip().str.lower().map({"true": True, "false": False})
    if bm.isna().any():
        raise bulk.BulkError(f"{what}: is_buyer_maker is not true/false")
    return ts, df["price"].to_numpy(dtype=float), df["qty"].to_numpy(dtype=float), ~bm.to_numpy(dtype=bool)
