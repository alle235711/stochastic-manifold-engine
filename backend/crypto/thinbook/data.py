# flake8: noqa: E501
"""
crypto/thinbook/data.py — I/O glue between the frozen store and the pure modules (reads only; no network).

`build_universe` applies rule U to what the store holds and writes `universe.json` next to the data;
`load_panel` assembles the aligned arrays of one symbol. Every loader of store.py re-checks the holdout.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from . import rules as R
from . import store, universe as U, window
from .panel import HOUR_MS, SymbolPanel, build_panel, n_hours, on_hour_grid

FOUR_H = 4 * HOUR_MS


def _try(fn, *a, **k):
    try:
        return fn(*a, **k)
    except FileNotFoundError:
        return None


def universe_path(root: Optional[Path] = None) -> Path:
    return (Path(root) if root else store.default_root()) / "universe.json"


def stage1(root: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Rule U without the Hyperliquid funding overlap and identity check (needs instruments, HL meta, daily candles,
    Kraken funding)."""
    ins, meta = store.load_instruments(root), store.load_hl_meta(root)
    daily: Dict[str, float] = {}
    fhours: Dict[str, int] = {}
    for i in ins:
        s = i["symbol"]
        c = _try(store.load_candles, "trade", "1d", s, root)
        if c is not None:
            daily[s] = U.median_daily_usd(c["ts_ms"], c["close"], c["volume"])
        f = _try(store.load_kraken_funding, s, root)
        if f is not None:
            fhours[s] = int(len(f["ts_ms"]))
    return U.candidates(ins, meta, daily, fhours)


def _kraken_4h_close(spot_1h: Dict[str, np.ndarray]):
    """4 h closes from 1 h index candles, labelled by the open of the 4 h period (to match Hyperliquid candles)."""
    t, c = np.asarray(spot_1h["ts_ms"], np.int64), np.asarray(spot_1h["close"], float)
    end = t + HOUR_MS
    keep = end % FOUR_H == 0
    return end[keep] - FOUR_H, c[keep]


def build_universe(root: Optional[Path] = None, write: bool = True) -> Dict[str, Any]:
    """Final universe: stage 1 + Hyperliquid funding overlap + identity of the hedge coin."""
    start, end = window.START_MS, window.cutoff_ms()
    nh = n_hours(start, end)
    rows = stage1(root)
    overlap: Dict[str, float] = {}
    ident: Dict[str, float] = {}
    for r in rows:
        if r["status"] != "ok":
            continue
        s, coin = r["symbol"], r["hl_coin"]
        kf, hf = _try(store.load_kraken_funding, s, root), _try(store.load_hl_funding, coin, root)
        if kf is not None and hf is not None:
            a = on_hour_grid(kf["ts_ms"], kf["relative_funding_rate"], start, nh)
            b = on_hour_grid(hf["ts_ms"], hf["funding_rate"], start, nh)
            have = np.isfinite(a)
            overlap[s] = float(np.mean(np.isfinite(b[have]))) if have.any() else float("nan")
        k1, h4 = _try(store.load_candles, "spot", "1h", s, root), _try(store.load_hl_candles, "4h", coin, root)
        if k1 is not None and h4 is not None and len(h4["ts_ms"]):
            kt, kc = _kraken_4h_close(k1)
            ident[s] = U.identity_corr(kt, kc, h4["ts_ms"], h4["close"], FOUR_H)
    final = U.finalise(rows, overlap, ident)
    out = {
        "window": {"start_ms": start, "cutoff_ms": end},
        "rows": final,
        "members": [r["symbol"] for r in final if r["status"] == "ok"],
        "prints_order_candidates": U.prints_order([r["symbol"] for r in rows if r["status"] == "ok"]),
    }
    if write:
        universe_path(root).write_text(json.dumps(out, indent=1, default=_json), encoding="utf-8")
    return out


def _json(o):
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    return str(o)


def load_universe(root: Optional[Path] = None) -> Dict[str, Any]:
    return json.loads(universe_path(root).read_text(encoding="utf-8"))


def members(uni: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [r for r in uni["rows"] if r["status"] == "ok"]


def prints_complete(symbol: str, root: Optional[Path] = None) -> bool:
    """All monthly slices of the window are on disk for this symbol."""
    from .fetch import window_months

    return all(store.has_executions_slice(symbol, m, root) for m, _, _ in window_months())


def replay_symbols(uni: Dict[str, Any], root: Optional[Path] = None) -> Dict[str, Any]:
    """The symbols the replay may use: the longest prefix of the pre-registered prints order whose prints are all
    downloaded, intersected with the final universe (rules.ReplayRule.prints_order)."""
    order: Sequence[str] = uni["prints_order_candidates"]
    ok = {r["symbol"] for r in members(uni)}
    prefix: List[str] = []
    for s in order:
        if not prints_complete(s, root):
            break
        prefix.append(s)
    use = [s for s in prefix if s in ok]
    extra = [s for s in order[len(prefix):] if prints_complete(s, root)]
    return {"order": list(order), "prefix": prefix, "use": use, "complete": len(prefix) == len(order),
            "downloaded_outside_prefix": extra}


def load_panel(row: Dict[str, Any], root: Optional[Path] = None, *, prices: bool = True, prints: bool = True) -> SymbolPanel:
    start, end = window.START_MS, window.cutoff_ms()
    sym, coin = row["symbol"], row["hl_coin"]
    sr = R.SignalRule()
    return build_panel(
        symbol=sym,
        hl_coin=coin,
        start_ms=start,
        end_ms=end,
        tick=float(row["tick_size"]),
        initial_margin=float(row["initial_margin"]),
        maintenance_margin=float(row["maintenance_margin"]),
        hl_max_leverage=float(row["hl_max_leverage"]),
        k_funding=store.load_kraken_funding(sym, root),
        h_funding=store.load_hl_funding(coin, root),
        spot_1m=_try(store.load_candles, "spot", "1m", sym, root) if prices else None,
        mark_1m=_try(store.load_candles, "mark", "1m", sym, root) if prices else None,
        prints=_try(store.load_executions, sym, root) if prints else None,
        lookback=sr.lookback_hours,
        min_valid=sr.min_valid_hours,
    )
