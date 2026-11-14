"""
Pure parsers of the public payloads. Each one drops, INSIDE its loop and before anything is appended, every row with
ts >= cutoff_ms (or ts < start_ms), and returns (columns, dropped) where `dropped` is a count: the dropped values are
never stored, returned or printed. Candles are kept only when open + resolution <= cutoff_ms.
Executions return (columns, dropped, malformed).
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Set, Tuple

import numpy as np

NAN = float("nan")
Columns = Dict[str, np.ndarray]


def _g(d: Any, k: str, default: Any = None) -> Any:
    return d[k] if isinstance(d, dict) and k in d else default


def _f(x: Any) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return NAN
    return v if math.isfinite(v) else NAN


def _i(x: Any) -> int:
    """Integer timestamp, -1 when missing or not numeric."""
    if x is None or isinstance(x, bool):
        return -1
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return -1


def iso_to_ms(s: Any) -> int:
    if not isinstance(s, str):
        return -1
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return -1
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return int(round(d.timestamp() * 1000))


def _arr(rows: Dict[str, list], dtypes: Dict[str, Any]) -> Columns:
    return {k: np.asarray(v, dtype=dtypes[k]) for k, v in rows.items()}


def parse_instruments(payload: Any) -> list:
    """Perpetual instruments (symbol starts with PF_), full dicts, metadata only."""
    items = _g(payload, "instruments", [])
    return [dict(x) for x in items if isinstance(x, dict) and str(_g(x, "symbol", "")).startswith("PF_")]


def parse_hl_meta(payload: Any) -> dict:
    uni = _g(payload, "universe")
    if not isinstance(uni, list):
        raise ValueError("hyperliquid meta: no universe")
    return payload


_FUND_DT = {"ts_ms": np.int64, "funding_rate_abs": np.float64, "relative_funding_rate": np.float64}


def parse_kraken_funding(payload: Any, *, start_ms: int, cutoff_ms: int) -> Tuple[Columns, int]:
    rows: Dict[str, list] = {k: [] for k in _FUND_DT}
    dropped = 0
    for r in _g(payload, "rates", []):
        ts = iso_to_ms(_g(r, "timestamp"))
        if ts < 0:
            dropped += 1
            continue
        if ts >= cutoff_ms or ts < start_ms:
            dropped += 1
            continue
        rows["ts_ms"].append(ts)
        rows["funding_rate_abs"].append(_f(_g(r, "fundingRate")))
        rows["relative_funding_rate"].append(_f(_g(r, "relativeFundingRate")))
    return _arr(rows, _FUND_DT), dropped


_CANDLE_DT = {k: np.float64 for k in ("open", "high", "low", "close", "volume")}
_CANDLE_DT["ts_ms"] = np.int64


def parse_kraken_candles(payload: Any, *, resolution_ms: int, start_ms: int, cutoff_ms: int) -> Tuple[Columns, int]:
    rows: Dict[str, list] = {k: [] for k in _CANDLE_DT}
    dropped = 0
    for c in _g(payload, "candles", []):
        t = _i(_g(c, "time"))
        if t < start_ms or t + resolution_ms > cutoff_ms:
            dropped += 1
            continue
        rows["ts_ms"].append(t)
        for k in ("open", "high", "low", "close", "volume"):
            rows[k].append(_f(_g(c, k)))
    return _arr(rows, _CANDLE_DT), dropped


_EXEC_DT: Dict[str, Any] = {
    "ts_ms": np.int64,
    "price": np.float64,
    "quantity": np.float64,
    "mark_price": np.float64,
    "usd_value": np.float64,
    "taker_side": np.int8,
    "taker_order_ts_ms": np.int64,
    "taker_limit_price": np.float64,
    "taker_order_qty": np.float64,
    "taker_order_type": object,
    "taker_reduce_only": np.bool_,
    "maker_order_ts_ms": np.int64,
    "maker_limit_price": np.float64,
    "maker_order_qty": np.float64,
    "maker_order_type": object,
    "maker_reduce_only": np.bool_,
    "limit_filled": np.bool_,
}
EXEC_COLUMNS = tuple(_EXEC_DT)


def empty_executions() -> Columns:
    return _arr({k: [] for k in _EXEC_DT}, _EXEC_DT)


def _s(x: Any) -> str:
    return x if isinstance(x, str) else ""


def parse_kraken_executions(
    payload: Any, *, start_ms: int, cutoff_ms: int, seen: Optional[Set[str]] = None
) -> Tuple[Columns, int, int]:
    """`seen` (mutated) de-duplicates by execution uid across the pages of one slice."""
    rows: Dict[str, list] = {k: [] for k in _EXEC_DT}
    dropped = malformed = 0
    for el in _g(payload, "elements", []):
        ts = _i(_g(el, "timestamp"))
        ex = _g(_g(_g(el, "event"), "Execution"), "execution")
        if not isinstance(ex, dict):
            malformed += 1
            continue
        if ts < 0:
            ts = _i(_g(ex, "timestamp"))
        if ts < 0:
            malformed += 1
            continue
        if ts >= cutoff_ms or ts < start_ms:
            dropped += 1
            continue
        uid = _g(ex, "uid")
        if uid is None:
            uid = _g(el, "uid")
        if seen is not None and uid is not None:
            if uid in seen:
                continue
            seen.add(uid)
        tk, mk = _g(ex, "takerOrder"), _g(ex, "makerOrder")
        rows["ts_ms"].append(ts)
        rows["price"].append(_f(_g(ex, "price")))
        rows["quantity"].append(_f(_g(ex, "quantity")))
        rows["mark_price"].append(_f(_g(ex, "markPrice")))
        rows["usd_value"].append(_f(_g(ex, "usdValue")))
        d = _g(tk, "direction")
        rows["taker_side"].append(1 if d == "Buy" else (-1 if d == "Sell" else 0))  # 0 = unknown: fills nothing
        rows["taker_order_ts_ms"].append(_i(_g(tk, "timestamp")))
        rows["taker_limit_price"].append(_f(_g(tk, "limitPrice")))
        rows["taker_order_qty"].append(_f(_g(tk, "quantity")))
        rows["taker_order_type"].append(_s(_g(tk, "orderType")))
        rows["taker_reduce_only"].append(bool(_g(tk, "reduceOnly")))
        rows["maker_order_ts_ms"].append(_i(_g(mk, "timestamp")))
        rows["maker_limit_price"].append(_f(_g(mk, "limitPrice")))
        rows["maker_order_qty"].append(_f(_g(mk, "quantity")))
        rows["maker_order_type"].append(_s(_g(mk, "orderType")))
        rows["maker_reduce_only"].append(bool(_g(mk, "reduceOnly")))
        rows["limit_filled"].append(bool(_g(ex, "limitFilled")))
    cols = _arr(rows, _EXEC_DT)
    if cols["ts_ms"].size > 1:
        order = np.argsort(cols["ts_ms"], kind="stable")
        cols = {k: v[order] for k, v in cols.items()}
    return cols, dropped, malformed


_HLF_DT = {"ts_ms": np.int64, "funding_rate": np.float64, "premium": np.float64}


def parse_hl_funding(payload: Any, *, start_ms: int, cutoff_ms: int) -> Tuple[Columns, int]:
    rows: Dict[str, list] = {k: [] for k in _HLF_DT}
    dropped = 0
    for r in payload if isinstance(payload, list) else []:
        ts = _i(_g(r, "time"))
        if ts < start_ms or ts >= cutoff_ms:
            dropped += 1
            continue
        rows["ts_ms"].append(ts)
        rows["funding_rate"].append(_f(_g(r, "fundingRate")))
        rows["premium"].append(_f(_g(r, "premium")))
    return _arr(rows, _HLF_DT), dropped


def parse_hl_candles(payload: Any, *, interval_ms: int, start_ms: int, cutoff_ms: int) -> Tuple[Columns, int]:
    rows: Dict[str, list] = {k: [] for k in _CANDLE_DT}
    dropped = 0
    for c in payload if isinstance(payload, list) else []:
        t = _i(_g(c, "t"))
        if t < start_ms or t + interval_ms > cutoff_ms:
            dropped += 1
            continue
        rows["ts_ms"].append(t)
        for k, src in (("open", "o"), ("high", "h"), ("low", "l"), ("close", "c"), ("volume", "v")):
            rows[k].append(_f(_g(c, src)))
    return _arr(rows, _CANDLE_DT), dropped
