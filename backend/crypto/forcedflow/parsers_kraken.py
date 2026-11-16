"""
Pure parsers of the public Kraken Futures payloads used by the forced-flow study (no I/O).

Every time-series parser takes `start_ms` and `cutoff_ms` and drops, INSIDE its loop and before the row enters an
array, every row outside [start_ms, cutoff_ms); the number of dropped rows is returned (the values are never stored,
returned or printed). After the loop the surviving timestamps are re-checked against the holdout:
`crypto.holdout.HoldoutViolation` is raised if one is >= 2026-08-01 (a caller that passes a cutoff beyond the
holdout). That exception is never caught anywhere.

Shapes (checked on the live endpoints, 2026-11-14):
* candles          {"candles": [{"time": <ms OPEN>, "open": "..", ..., "volume": ".."}], "more_candles": bool}
* executions       {"elements": [{"timestamp": ms, "event": {"Execution": {"execution": {...}}}}], "continuationToken": ..}
* analytics        {"result": {"timestamp": [s, ...], "data": [...], "more": bool}, "errors": []}; the bucket is
                   stamped by its OPEN (seconds); open-interest rows are [open, high, low, close] strings,
                   liquidation-volume rows are one string (coins).
* funding          {"rates": [{"timestamp": ISO, "fundingRate": abs, "relativeFundingRate": rel}]}
* instruments      {"instruments": [{"symbol": "PF_..", "openingDate": ISO, "retailMarginLevels": [...], ...}]}
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Set, Tuple

import numpy as np

from crypto import holdout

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


def _check(cols: Columns, what: str) -> None:
    """Re-check of the surviving timestamps (HoldoutViolation is never caught)."""
    if cols["ts_ms"].size:
        holdout.assert_times_clean(cols["ts_ms"].tolist(), what=what)


# ── candles ───────────────────────────────────────────────────────────────────────────────────────────────────────
CANDLE_DT: Dict[str, Any] = {k: np.float64 for k in ("open", "high", "low", "close", "volume")}
CANDLE_DT = {"ts_ms": np.int64, **CANDLE_DT}


def parse_candles(payload: Any, *, start_ms: int, cutoff_ms: int) -> Tuple[Columns, int]:
    """Candle `time` is the OPEN (ms). Rows with time outside [start_ms, cutoff_ms) are dropped."""
    rows: Dict[str, list] = {k: [] for k in CANDLE_DT}
    dropped = 0
    for c in _g(payload, "candles", []):
        t = _i(_g(c, "time"))
        if t < start_ms or t >= cutoff_ms:
            dropped += 1
            continue
        rows["ts_ms"].append(t)
        for k in ("open", "high", "low", "close", "volume"):
            rows[k].append(_f(_g(c, k)))
    cols = _arr(rows, CANDLE_DT)
    _check(cols, "kraken candles")
    return cols, dropped


def candles_more(payload: Any) -> bool:
    return bool(_g(payload, "more_candles", False))


# ── executions ────────────────────────────────────────────────────────────────────────────────────────────────────
EXEC_DT: Dict[str, Any] = {
    "ts_ms": np.int64,
    "price": np.float64,
    "quantity": np.float64,
    "mark_price": np.float64,
    "usd_value": np.float64,
    "taker_side": np.int8,  # +1 Buy, -1 Sell, 0 unknown (fills nothing)
    "taker_order_type": object,
    "maker_order_type": object,
    "uid": object,
}
EXEC_COLUMNS = tuple(EXEC_DT)


def empty_executions() -> Columns:
    return _arr({k: [] for k in EXEC_DT}, EXEC_DT)


def _s(x: Any) -> str:
    return x if isinstance(x, str) else ""


def parse_executions(
    payload: Any, *, start_ms: int, cutoff_ms: int, seen: Optional[Set[str]] = None
) -> Tuple[Columns, int, int]:
    """Returns (columns, dropped, malformed). `seen` (mutated) de-duplicates by uid across the pages of one slice."""
    rows: Dict[str, list] = {k: [] for k in EXEC_DT}
    dropped = malformed = 0
    for el in _g(payload, "elements", []):
        ex = _g(_g(_g(el, "event"), "Execution"), "execution")
        if not isinstance(ex, dict):
            malformed += 1
            continue
        ts = _i(_g(el, "timestamp"))
        if ts < 0:
            ts = _i(_g(ex, "timestamp"))
        if ts < 0:
            malformed += 1
            continue
        if ts < start_ms or ts >= cutoff_ms:
            dropped += 1
            continue
        uid = _g(ex, "uid")
        if uid is None:
            uid = _g(el, "uid")
        uid = "" if uid is None else str(uid)
        if seen is not None and uid:
            if uid in seen:
                continue
            seen.add(uid)
        tk, mk = _g(ex, "takerOrder"), _g(ex, "makerOrder")
        d = _g(tk, "direction")
        rows["ts_ms"].append(ts)
        rows["price"].append(_f(_g(ex, "price")))
        rows["quantity"].append(_f(_g(ex, "quantity")))
        rows["mark_price"].append(_f(_g(ex, "markPrice")))
        rows["usd_value"].append(_f(_g(ex, "usdValue")))
        rows["taker_side"].append(1 if d == "Buy" else (-1 if d == "Sell" else 0))
        rows["taker_order_type"].append(_s(_g(tk, "orderType")))
        rows["maker_order_type"].append(_s(_g(mk, "orderType")))
        rows["uid"].append(uid)
    cols = _arr(rows, EXEC_DT)
    if cols["ts_ms"].size > 1:
        order = np.argsort(cols["ts_ms"], kind="stable")
        cols = {k: v[order] for k, v in cols.items()}
    _check(cols, "kraken executions")
    return cols, dropped, malformed


def executions_token(payload: Any) -> Optional[str]:
    t = _g(payload, "continuationToken")
    return t if isinstance(t, str) and t else None


# ── analytics (open interest, liquidation volume) ─────────────────────────────────────────────────────────────────
ANALYTICS_KINDS = ("open-interest", "liquidation-volume")
OI_DT: Dict[str, Any] = {"ts_ms": np.int64, "open": np.float64, "high": np.float64, "low": np.float64,
                         "close": np.float64}
LV_DT: Dict[str, Any] = {"ts_ms": np.int64, "quantity": np.float64}


def analytics_dtypes(kind: str) -> Dict[str, Any]:
    if kind == "open-interest":
        return OI_DT
    if kind == "liquidation-volume":
        return LV_DT
    raise ValueError(f"unknown analytics kind {kind!r}")


def parse_analytics(payload: Any, kind: str, *, start_ms: int, cutoff_ms: int) -> Tuple[Columns, int]:
    """Bucket stamps are seconds (OPEN of the bucket); rows outside [start_ms, cutoff_ms) are dropped."""
    dt = analytics_dtypes(kind)
    rows: Dict[str, list] = {k: [] for k in dt}
    dropped = 0
    res = _g(payload, "result")
    stamps, data = _g(res, "timestamp", []), _g(res, "data", [])
    if not isinstance(stamps, list) or not isinstance(data, list):
        stamps, data = [], []
    for s, v in zip(stamps, data):
        t = _i(s)
        t = t * 1000 if t >= 0 else -1
        if t < start_ms or t >= cutoff_ms:
            dropped += 1
            continue
        if kind == "open-interest":
            if not (isinstance(v, (list, tuple)) and len(v) >= 4):
                dropped += 1
                continue
            rows["ts_ms"].append(t)
            for k, x in zip(("open", "high", "low", "close"), v[:4]):
                rows[k].append(_f(x))
        else:
            rows["ts_ms"].append(t)
            rows["quantity"].append(_f(v))
    cols = _arr(rows, dt)
    _check(cols, f"kraken analytics {kind}")
    return cols, dropped


def analytics_more(payload: Any) -> bool:
    return bool(_g(_g(payload, "result"), "more", False))


# ── funding ───────────────────────────────────────────────────────────────────────────────────────────────────────
FUND_DT: Dict[str, Any] = {"ts_ms": np.int64, "relative_rate": np.float64, "abs_rate": np.float64}


def parse_funding(payload: Any, *, start_ms: int, cutoff_ms: int) -> Tuple[Columns, int]:
    rows: Dict[str, list] = {k: [] for k in FUND_DT}
    dropped = 0
    for r in _g(payload, "rates", []):
        ts = iso_to_ms(_g(r, "timestamp"))
        if ts < 0 or ts < start_ms or ts >= cutoff_ms:
            dropped += 1
            continue
        rows["ts_ms"].append(ts)
        rows["relative_rate"].append(_f(_g(r, "relativeFundingRate")))
        rows["abs_rate"].append(_f(_g(r, "fundingRate")))
    cols = _arr(rows, FUND_DT)
    _check(cols, "kraken funding")
    return cols, dropped


# ── instruments (metadata of the fetch day: not a time series) ────────────────────────────────────────────────────
def parse_instruments(payload: Any) -> Dict[str, dict]:
    """symbol -> instrument dict (full) for the perpetuals (PF_...); carries openingDate and retailMarginLevels."""
    out: Dict[str, dict] = {}
    for x in _g(payload, "instruments", []):
        sym = str(_g(x, "symbol", ""))
        if isinstance(x, dict) and sym.startswith("PF_"):
            out[sym] = dict(x)
    return out
