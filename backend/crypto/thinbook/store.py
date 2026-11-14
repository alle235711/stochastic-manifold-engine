"""Parquet / JSON storage of the thinbook dataset (zstd 9, atomic writes) and typed loaders (holdout re-checked)."""

from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path
from typing import Dict, List

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from crypto import paths

from .window import assert_clean

Columns = Dict[str, np.ndarray]
_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.:-]*$")
KINDS = ("spot", "mark", "trade")
RESOLUTIONS = ("1m", "1h", "1d")


def default_root() -> Path:
    return paths.data_root() / "thinbook" / "v1"


def _root(root) -> Path:
    return Path(root) if root is not None else default_root()


def safe_name(name: str) -> str:
    if not isinstance(name, str) or not _NAME.match(name):
        raise ValueError(f"unsafe name {name!r}")
    return name


# ── paths ──────────────────────────────────────────────────────────────────────────────────────
def instruments_path(root=None) -> Path:
    return _root(root) / "kraken" / "instruments.json"


def hl_meta_path(root=None) -> Path:
    return _root(root) / "hyperliquid" / "meta.json"


def kraken_funding_path(symbol: str, root=None) -> Path:
    return _root(root) / "kraken" / "funding" / f"{safe_name(symbol)}.parquet"


def candles_path(kind: str, res: str, symbol: str, root=None) -> Path:
    if kind not in KINDS or res not in RESOLUTIONS:
        raise ValueError(f"bad candle kind/res: {kind}/{res}")
    return _root(root) / "kraken" / "candles" / f"{kind}_{res}" / f"{safe_name(symbol)}.parquet"


def executions_dir(symbol: str, root=None) -> Path:
    return _root(root) / "kraken" / "executions" / safe_name(symbol)


def executions_path(symbol: str, month: str, root=None) -> Path:
    if not re.match(r"^\d{4}-\d{2}$", month):
        raise ValueError("month must be YYYY-MM")
    return executions_dir(symbol, root) / f"{month}.parquet"


def hl_funding_path(coin: str, root=None) -> Path:
    return _root(root) / "hyperliquid" / "funding" / f"{safe_name(coin)}.parquet"


def hl_candles_path(interval: str, coin: str, root=None) -> Path:
    return _root(root) / "hyperliquid" / "candles" / safe_name(interval) / f"{safe_name(coin)}.parquet"


# ── parquet I/O ────────────────────────────────────────────────────────────────────────────────
_TMP_SEQ = [0]
_TMP_LOCK = threading.Lock()


def _tmp_for(path: Path) -> Path:
    with _TMP_LOCK:
        _TMP_SEQ[0] += 1
        n = _TMP_SEQ[0]
    return path.with_name(f"{path.name}.{os.getpid()}.{n}.tmp")


def _to_arrow(a: np.ndarray) -> pa.Array:
    if a.dtype.kind in "OUS":
        arr = pa.array([str(x) for x in a], type=pa.string())
        return arr.dictionary_encode()
    return pa.array(a)


def write_table(path, columns: Columns) -> None:
    path = Path(path)
    lens = {len(v) for v in columns.values()}
    if len(lens) > 1:
        raise ValueError("columns of different length")
    if "ts_ms" in columns:
        assert_clean(columns["ts_ms"], f"write {path.name}")
    table = pa.table({k: _to_arrow(np.asarray(v)) for k, v in columns.items()})
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _tmp_for(path)
    try:
        pq.write_table(table, tmp, compression="zstd", compression_level=9)
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def read_table(path) -> Columns:
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(str(path))
    table = pq.read_table(path)
    out: Columns = {}
    for name in table.column_names:
        col = table.column(name)
        if pa.types.is_dictionary(col.type):
            col = col.cast(pa.string())
        out[name] = col.to_numpy()
    if "ts_ms" in out:
        assert_clean(out["ts_ms"], f"read {path.name}")
    return out


def _sorted(cols: Columns) -> Columns:
    ts = cols["ts_ms"]
    if ts.size > 1 and np.any(ts[1:] < ts[:-1]):
        order = np.argsort(ts, kind="stable")
        return {k: v[order] for k, v in cols.items()}
    return cols


def _read_sorted(path: Path) -> Columns:
    return _sorted(read_table(path))


def write_json(path, obj) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = _tmp_for(path)
    try:
        tmp.write_text(json.dumps(obj, indent=1, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def read_json(path):
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(str(path))
    return json.loads(path.read_text(encoding="utf-8"))


# ── loaders ────────────────────────────────────────────────────────────────────────────────────
def load_instruments(root=None) -> list:
    return read_json(instruments_path(root))["instruments"]


def load_hl_meta(root=None) -> dict:
    return read_json(hl_meta_path(root))


def load_kraken_funding(symbol: str, root=None) -> Columns:
    return _read_sorted(kraken_funding_path(symbol, root))


def load_candles(kind: str, res: str, symbol: str, root=None) -> Columns:
    return _read_sorted(candles_path(kind, res, symbol, root))


def load_executions(symbol: str, root=None) -> Columns:
    d = executions_dir(symbol, root)
    files = sorted(d.glob("*.parquet")) if d.is_dir() else []
    if not files:
        raise FileNotFoundError(str(d))
    parts = [read_table(f) for f in files]
    return _sorted({k: np.concatenate([p[k] for p in parts]) for k in parts[0]})


def load_hl_funding(coin: str, root=None) -> Columns:
    return _read_sorted(hl_funding_path(coin, root))


def load_hl_candles(interval: str, coin: str, root=None) -> Columns:
    return _read_sorted(hl_candles_path(interval, coin, root))


# ── presence / listing ─────────────────────────────────────────────────────────────────────────
def has_kraken_funding(symbol: str, root=None) -> bool:
    return kraken_funding_path(symbol, root).is_file()


def has_candles(kind: str, res: str, symbol: str, root=None) -> bool:
    return candles_path(kind, res, symbol, root).is_file()


def has_executions_slice(symbol: str, month: str, root=None) -> bool:
    return executions_path(symbol, month, root).is_file()


def has_hl_funding(coin: str, root=None) -> bool:
    return hl_funding_path(coin, root).is_file()


def has_hl_candles(interval: str, coin: str, root=None) -> bool:
    return hl_candles_path(interval, coin, root).is_file()


def list_symbols(kind_dir: str, root=None) -> List[str]:
    """Names (file stems, or sub-directory names for executions) under `<root>/<kind_dir>`, e.g. 'kraken/funding'."""
    d = _root(root) / kind_dir
    if not d.is_dir():
        return []
    return sorted(p.stem if p.is_file() else p.name for p in d.iterdir() if p.is_dir() or p.suffix == ".parquet")
