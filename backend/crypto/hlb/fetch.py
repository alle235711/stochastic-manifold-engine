"""
crypto/hlb/fetch.py — blind downloader of Hyperliquid main-dex candles and funding (Track B HL 01).

Only crypto.thinbook.net.hyperliquid_info is used (read-only whitelist, the one POST of the tree). Every request
window is clipped with cutoff.request_end and checked with cutoff.check_request BEFORE the call; every parser loop
drops rows >= CUTOFF_MS and counts them. Nothing here prints a price, volume or funding value.

Raw cache (git-ignored): data/crypto/track_b_hl/raw/{candles_<iv>,funding}/<COIN>.json.gz
    candles: {"coin","interval","status": "ok"|"empty","rows": [...API rows...],"cut_dropped": n}
    funding: {"coin","status": "partial"|"ok"|"empty","rows": [...],"next_start": ms,"cut_dropped": n}
"""

from __future__ import annotations

import gzip
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

from crypto.thinbook.net import PublicGetError, hyperliquid_info

from . import cutoff

BACKEND = Path(__file__).resolve().parents[2]
ROOT = BACKEND / "data" / "crypto" / "track_b_hl"
RAW = ROOT / "raw"
META_FILE = "meta_2026-11-28.json"
INTERVALS = ("4h", "1d", "1h")
INTERVAL_MS = {"1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}
CANDLE_MAX = 5000
FUNDING_PAGE = 500
MIN_INTERVAL_S = 1.3
DEFAULT_FUNDING_START = "2024-08-01"

Info = Callable[[dict], Any]


def _default_info(body: dict) -> Any:
    return hyperliquid_info(body, min_interval=MIN_INTERVAL_S)


def _safe(coin: str) -> str:
    return coin.replace("/", "_").replace(":", "_")


def raw_path(kind: str, coin: str, root: Optional[Path] = None) -> Path:
    return Path(root or RAW) / kind / f"{_safe(coin)}.json.gz"


def _write_gz(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump(obj, fh, separators=(",", ":"))
    os.replace(tmp, path)


def _read_gz(path: Path) -> Any:
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return json.load(fh)


def date_ms(s: str) -> int:
    d = datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return int(d.timestamp() * 1000)


# ── request bodies (every window is clipped and checked here) ────────────────────────────────────────
def candle_body(coin: str, interval: str, start_ms: int, end_ms: Optional[int] = None) -> dict:
    end = cutoff.request_end(end_ms)
    cutoff.check_request(start_ms, end)
    return {"type": "candleSnapshot", "req": {"coin": coin, "interval": interval, "startTime": int(start_ms), "endTime": end}}


def funding_body(coin: str, start_ms: int, end_ms: Optional[int] = None) -> dict:
    end = cutoff.request_end(end_ms)
    cutoff.check_request(start_ms, end)
    return {"type": "fundingHistory", "coin": coin, "startTime": int(start_ms), "endTime": end}


# ── parsers (drop at parse, count) ───────────────────────────────────────────────────────────────────
def parse_candles(resp: Any) -> tuple[List[dict], int]:
    rows = [r for r in (resp or []) if isinstance(r, dict) and "t" in r and "T" in r]
    return cutoff.drop_at_parse(rows, "T")


def parse_funding(resp: Any) -> tuple[List[dict], int]:
    rows = [r for r in (resp or []) if isinstance(r, dict) and "time" in r]
    return cutoff.drop_at_parse(rows, "time")


# ── meta ─────────────────────────────────────────────────────────────────────────────────────────────
def fetch_meta(info: Optional[Info] = None, root: Optional[Path] = None) -> dict:
    meta = (info or _default_info)({"type": "meta"})
    if not isinstance(meta, dict) or "universe" not in meta:
        raise PublicGetError("meta: unexpected response shape")
    path = Path(root or RAW) / META_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(meta, separators=(",", ":")), encoding="utf-8")
    return meta


def load_meta(root: Optional[Path] = None) -> dict:
    return json.loads((Path(root or RAW) / META_FILE).read_text(encoding="utf-8"))


def coin_names(root: Optional[Path] = None) -> List[str]:
    return [u["name"] for u in load_meta(root)["universe"]]


# ── candles ──────────────────────────────────────────────────────────────────────────────────────────
def fetch_candles(coin: str, interval: str, info: Optional[Info] = None, root: Optional[Path] = None,
                  force: bool = False) -> dict:
    """Whole available history (the API keeps the most recent 5000 bars). Resumable: a finished coin is skipped."""
    if interval not in INTERVAL_MS:
        raise ValueError(f"interval {interval!r} not in {sorted(INTERVAL_MS)}")
    call = info or _default_info
    path = raw_path(f"candles_{interval}", coin, root)
    if path.exists() and not force:
        return _read_gz(path)
    rows: List[dict] = []
    cut = 0
    end: Optional[int] = None
    seen_first: Optional[int] = None
    while True:
        resp = call(candle_body(coin, interval, 0, end))
        n_raw = len(resp or [])
        kept, dropped = parse_candles(resp)
        cut += dropped
        rows = kept + rows
        if n_raw < CANDLE_MAX or not kept:
            break
        first = min(int(r["t"]) for r in kept)
        if seen_first is not None and first >= seen_first:
            break  # no progress
        seen_first = first
        end = first - 1
    rows.sort(key=lambda r: int(r["t"]))
    out = {"coin": coin, "interval": interval, "status": "ok" if rows else "empty", "rows": rows, "cut_dropped": cut}
    _write_gz(path, out)
    return out


# ── funding ──────────────────────────────────────────────────────────────────────────────────────────
def fetch_funding(coin: str, start_ms: int, end_ms: Optional[int] = None, info: Optional[Info] = None,
                  root: Optional[Path] = None, max_pages: Optional[int] = None, kind: str = "funding") -> dict:
    """Forward pagination, 500 rows per page; progress persisted after every page; a rerun continues."""
    call = info or _default_info
    end = cutoff.request_end(end_ms)
    path = raw_path(kind, coin, root)
    state = _read_gz(path) if path.exists() else {"coin": coin, "status": "partial", "rows": [],
                                                  "next_start": int(start_ms), "cut_dropped": 0}
    if state["status"] != "partial":
        return state
    pages = 0
    while state["next_start"] <= end:
        if max_pages is not None and pages >= max_pages:
            break
        resp = call(funding_body(coin, state["next_start"], end))
        n_raw = len(resp or [])
        kept, dropped = parse_funding(resp)
        state["cut_dropped"] += dropped
        state["rows"].extend(kept)
        pages += 1
        if n_raw < FUNDING_PAGE or not kept:
            state["status"] = "ok" if state["rows"] else "empty"
        else:
            last = max(int(r["time"]) for r in kept)
            if last + 1 <= state["next_start"]:
                state["status"] = "ok"  # no progress: stop rather than loop
            else:
                state["next_start"] = last + 1
        _write_gz(path, state)
        if state["status"] != "partial":
            return state
    if state["status"] == "partial" and state["next_start"] > end:
        state["status"] = "ok" if state["rows"] else "empty"
        _write_gz(path, state)
    return state


def _has_rows(kind: str, coin: str, root: Optional[Path]) -> bool:
    p = raw_path(kind, coin, root)
    return p.exists() and _read_gz(p).get("status") == "ok"


# ── drivers ──────────────────────────────────────────────────────────────────────────────────────────
def run(what: str, intervals: Iterable[str] = INTERVALS, coins: Optional[List[str]] = None,
        funding_start: str = DEFAULT_FUNDING_START, info: Optional[Info] = None, root: Optional[Path] = None,
        log: Callable[[str], None] = print) -> Dict[str, Any]:
    errors: Dict[str, str] = {}
    if what in ("meta", "all"):
        fetch_meta(info, root)
        log("meta saved")
    if what == "meta":
        return {"errors": errors}
    names = coins or sorted(coin_names(root))
    if what in ("candles", "all"):
        for iv in intervals:
            for i, c in enumerate(names, 1):
                try:
                    r = fetch_candles(c, iv, info, root)
                    log(f"candles {iv} {i}/{len(names)} {c} {r['status']} rows={len(r['rows'])}")
                except PublicGetError as exc:
                    errors[f"candles_{iv}:{c}"] = str(exc)
                    log(f"candles {iv} {c} ERROR {exc}")
    if what in ("funding", "all"):
        s = date_ms(funding_start)
        have4h = [c for c in names if _has_rows("candles_4h", c, root)]
        passes = [("funding_d", s, cutoff.SPLIT_MS - 1), ("funding_v", cutoff.SPLIT_MS, None)]
        for kind, ps, pe in passes:
            for i, c in enumerate(have4h, 1):
                try:
                    r = fetch_funding(c, ps, pe, info, root, kind=kind)
                    log(f"{kind} {i}/{len(have4h)} {c} {r['status']} rows={len(r['rows'])}")
                except PublicGetError as exc:
                    errors[f"{kind}:{c}"] = str(exc)
                    log(f"{kind} {c} ERROR {exc}")
    if errors:
        _write_gz(Path(root or RAW) / "fetch_errors.json.gz", errors)
    return {"errors": errors}
