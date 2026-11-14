"""
Orchestration of the public downloads (resumable, holdout cut at read, counts-only progress on stderr).

Every function skips outputs that already exist unless force=True and returns a small summary dict.
Only PublicGetError (an HTTP failure of one symbol) is handled per symbol; HoldoutViolation always propagates.
"""

from __future__ import annotations

import concurrent.futures as cf
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

import numpy as np

from crypto import holdout, paths

from . import parsers, store
from .net import PublicGet, PublicGetError, hyperliquid_info
from .window import START_MS, assert_clean, cutoff_ms

RES_MS = {"1m": 60_000, "1h": 3_600_000, "1d": 86_400_000}
HL_INTERVAL_MS = {"1h": 3_600_000, "4h": 14_400_000}
HL_FUNDING_PAGE = 500
HL_CANDLE_PAGE = 5000
SEED_COMPLETE_SLACK_MS = 2 * 3_600_000
CONFLICT_TOL = 1e-12


def log(msg: str) -> None:
    print(f"[thinbook] {msg}", file=sys.stderr, flush=True)


def default_seed_dir() -> Path:
    return paths.data_root() / "thinbook" / "seed"


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _client(client) -> PublicGet:
    return client if client is not None else PublicGet()


# ── seed ───────────────────────────────────────────────────────────────────────────────────────
class SeedError(RuntimeError):
    pass


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_seed(seed_dir=None) -> dict:
    """Check every file listed in MANIFEST.json against its sha256; raise SeedError on any mismatch."""
    d = Path(seed_dir) if seed_dir is not None else default_seed_dir()
    mpath = d / "MANIFEST.json"
    if not mpath.is_file():
        raise SeedError(f"seed manifest missing: {mpath}")
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    for name, meta in manifest["files"].items():
        p = d / name
        if not p.is_file() or _sha256(p) != meta["sha256"]:
            raise SeedError(f"seed file {name}: sha256 mismatch or missing")
    return manifest


def _group(cols: Dict[str, np.ndarray], key: str) -> Dict[str, Dict[str, np.ndarray]]:
    k = cols[key].astype(str)
    out = {}
    for name in np.unique(k):
        m = k == name
        sub = {c: v[m] for c, v in cols.items() if c != key}
        order = np.argsort(sub["ts_ms"], kind="stable")
        out[str(name)] = {c: v[order] for c, v in sub.items()}
    return out


def load_seed(seed_dir=None) -> dict:
    """Verified seed: {'kraken': {symbol: columns}, 'hyperliquid': {coin: columns}} (holdout re-checked)."""
    d = Path(seed_dir) if seed_dir is not None else default_seed_dir()
    verify_seed(d)
    kr = store.read_table(d / "kraken_funding.parquet")
    hl = store.read_table(d / "hyperliquid_funding.parquet")
    return {"kraken": _group(kr, "symbol"), "hyperliquid": _group(hl, "coin")}


def union_rows(seed: Optional[Dict[str, np.ndarray]], fresh: Dict[str, np.ndarray], value_cols: Sequence[str]):
    """Union on ts_ms, fresh wins; returns (columns, n_conflicts) with conflicts = overlaps differing by > 1e-12."""
    if seed is None or seed["ts_ms"].size == 0:
        return fresh, 0
    ts = np.concatenate([seed["ts_ms"], fresh["ts_ms"]])
    cols = {c: np.concatenate([seed[c], fresh[c]]) for c in value_cols}
    order = np.argsort(ts, kind="stable")
    ts = ts[order]
    cols = {c: v[order] for c, v in cols.items()}
    dup = ts[1:] == ts[:-1]
    conflicts = 0
    if dup.any():
        i = np.nonzero(dup)[0]
        diff = np.zeros(i.size, dtype=bool)
        for c in value_cols:
            a, b = cols[c][i], cols[c][i + 1]
            diff |= ~((np.isnan(a) & np.isnan(b)) | (np.abs(a - b) <= CONFLICT_TOL))
        conflicts = int(diff.sum())
    keep = np.concatenate([~dup, [True]])
    out = {"ts_ms": ts[keep]}
    out.update({c: v[keep] for c, v in cols.items()})
    return out, conflicts


# ── instruments / meta ─────────────────────────────────────────────────────────────────────────
def fetch_instruments(root=None, client=None, force: bool = False) -> dict:
    p = store.instruments_path(root)
    if p.is_file() and not force:
        return {"skipped": True, "instruments": len(store.load_instruments(root))}
    payload = _client(client).get_json("/derivatives/api/v3/instruments")
    inst = parsers.parse_instruments(payload)
    store.write_json(p, {"downloaded_at": _now_iso(), "instruments": inst})
    log(f"instruments: {len(inst)} perpetuals")
    return {"skipped": False, "instruments": len(inst)}


def fetch_hl_meta(root=None, force: bool = False, info: Optional[Callable] = None) -> dict:
    p = store.hl_meta_path(root)
    if p.is_file() and not force:
        return {"skipped": True, "coins": len(store.load_hl_meta(root)["universe"])}
    meta = parsers.parse_hl_meta((info or hyperliquid_info)({"type": "meta"}))
    store.write_json(p, {**meta, "downloaded_at": _now_iso()})
    log(f"hyperliquid meta: {len(meta['universe'])} coins")
    return {"skipped": False, "coins": len(meta["universe"])}


def all_perp_symbols(root=None) -> List[str]:
    return sorted(str(i["symbol"]) for i in store.load_instruments(root))


# ── thread helper ──────────────────────────────────────────────────────────────────────────────
def _run_pool(fn: Callable, items: Sequence, workers: int) -> dict:
    """Run fn(item) in a pool; PublicGetError of one item is recorded, everything else propagates."""
    out: dict = {}
    with cf.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = {ex.submit(fn, it): it for it in items}
        for fut in cf.as_completed(futs):
            it = futs[fut]
            try:
                out[it] = fut.result()
            except PublicGetError as e:
                out[it] = {"error": f"http_{e.status}"}
                log(f"{it}: error http_{e.status}")
    return {it: out[it] for it in items}


def _errors(res: dict) -> dict:
    by: Dict[str, int] = {}
    for v in res.values():
        if "error" in v:
            by[v["error"]] = by.get(v["error"], 0) + 1
    return by


# ── Kraken funding ─────────────────────────────────────────────────────────────────────────────
def fetch_kraken_funding(symbols, seed_dir=None, root=None, client=None, workers: int = 6, force: bool = False) -> dict:
    cl = _client(client)
    seed = load_seed(seed_dir)["kraken"]
    cut = cutoff_ms()
    todo = [s for s in symbols if force or not store.has_kraken_funding(s, root)]

    def one(sym: str) -> dict:
        holdout.assert_window(START_MS, cut, what=f"kraken funding {sym}")
        payload = cl.get_json("/derivatives/api/v4/historicalfundingrates", {"symbol": sym})
        fresh, dropped = parsers.parse_kraken_funding(payload, start_ms=START_MS, cutoff_ms=cut)
        assert_clean(fresh["ts_ms"], f"kraken funding {sym}")
        sd = seed[sym] if sym in seed else None
        if sd is not None:
            keep = sd["ts_ms"] >= START_MS
            sd = {c: v[keep] for c, v in sd.items()}
        cols, conflicts = union_rows(sd, fresh, ("funding_rate_abs", "relative_funding_rate"))
        store.write_table(store.kraken_funding_path(sym, root), cols)
        return {"rows": int(cols["ts_ms"].size), "fresh": int(fresh["ts_ms"].size), "dropped": dropped,
                "conflicts": conflicts, "from_seed": sd is not None}

    res = _run_pool(one, todo, workers)
    ok = [v for v in res.values() if "error" not in v]
    log(f"kraken funding: {len(ok)}/{len(todo)} symbols written, {len(symbols) - len(todo)} already present")
    return {"requested": len(symbols), "skipped": len(symbols) - len(todo), "written": len(ok),
            "rows": sum(v["rows"] for v in ok), "conflicts": sum(v["conflicts"] for v in ok),
            "dropped_after_cutoff": sum(v["dropped"] for v in ok), "errors": _errors(res), "symbols": res}


# ── Kraken candles ─────────────────────────────────────────────────────────────────────────────
def _empty_candles() -> Dict[str, np.ndarray]:
    return parsers.parse_kraken_candles({}, resolution_ms=1, start_ms=0, cutoff_ms=1)[0]


def _download_candles(cl: PublicGet, kind: str, res: str, sym: str, start_ms: int, end_ms: int) -> tuple:
    res_ms = RES_MS[res]
    holdout.assert_window(start_ms, end_ms, what=f"kraken candles {sym}")
    frm = -(-start_ms // 1000)
    to = (end_ms - 1) // 1000
    parts: List[Dict[str, np.ndarray]] = []
    dropped = 0
    last = -1
    for _ in range(20000):
        if frm > to:
            break
        payload = cl.get_json(f"/api/charts/v1/{kind}/{sym}/{res}", {"from": frm, "to": to})
        cols, d = parsers.parse_kraken_candles(payload, resolution_ms=res_ms, start_ms=start_ms, cutoff_ms=end_ms)
        dropped += d
        if cols["ts_ms"].size:
            keep = cols["ts_ms"] > last
            cols = {k: v[keep] for k, v in cols.items()}
        if not cols["ts_ms"].size:
            break
        parts.append(cols)
        last = int(cols["ts_ms"][-1])
        more = payload["more_candles"] if isinstance(payload, dict) and "more_candles" in payload else False
        nxt = last // 1000 + res_ms // 1000
        if not more or d > 0 or nxt <= frm:
            break
        frm = nxt
    if not parts:
        return _empty_candles(), dropped
    return {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}, dropped


def fetch_candles(kind: str, res: str, symbols, start_ms: int = START_MS, end_ms: Optional[int] = None, root=None,
                  client=None, workers: int = 6, force: bool = False) -> dict:
    if kind not in store.KINDS or res not in RES_MS:
        raise ValueError("bad candle kind/res")
    cl = _client(client)
    end = holdout.clip_end_ms(end_ms)
    todo = [s for s in symbols if force or not store.has_candles(kind, res, s, root)]

    def one(sym: str) -> dict:
        cols, dropped = _download_candles(cl, kind, res, sym, start_ms, end)
        assert_clean(cols["ts_ms"], f"kraken candles {sym}")
        store.write_table(store.candles_path(kind, res, sym, root), cols)
        return {"rows": int(cols["ts_ms"].size), "dropped": dropped}

    r = _run_pool(one, todo, workers)
    ok = [v for v in r.values() if "error" not in v]
    log(f"kraken candles {kind}_{res}: {len(ok)}/{len(todo)} symbols, rows={sum(v['rows'] for v in ok)}")
    return {"requested": len(symbols), "skipped": len(symbols) - len(todo), "written": len(ok),
            "rows": sum(v["rows"] for v in ok), "errors": _errors(r), "symbols": r}


# ── Kraken executions ──────────────────────────────────────────────────────────────────────────
def window_months(start_ms: int = START_MS, end_ms: Optional[int] = None) -> List[tuple]:
    """[(YYYY-MM, a_ms, b_ms)] calendar months covering [start_ms, end_ms) (end None -> cutoff)."""
    end = cutoff_ms() if end_ms is None else end_ms
    d = datetime.fromtimestamp(start_ms / 1000, timezone.utc)
    y, m = d.year, d.month
    out = []
    while True:
        a = int(datetime(y, m, 1, tzinfo=timezone.utc).timestamp() * 1000)
        y2, m2 = (y + 1, 1) if m == 12 else (y, m + 1)
        b = int(datetime(y2, m2, 1, tzinfo=timezone.utc).timestamp() * 1000)
        a, b = max(a, start_ms), min(b, end)
        if a >= end:
            break
        out.append((f"{y:04d}-{m:02d}", a, b))
        y, m = y2, m2
    return out


def fetch_execution_slice(symbol: str, month: str, *, root=None, client=None, force: bool = False,
                          max_pages: int = 100000) -> dict:
    """One symbol-month: fully in memory, written atomically (also when empty). Resume = file exists."""
    path = store.executions_path(symbol, month, root)
    if path.is_file() and not force:
        return {"skipped": True, "rows": 0, "malformed": 0, "dropped_after_cutoff": 0, "pages": 0}
    spans = {m: (a, b) for m, a, b in window_months()}
    if month not in spans:
        raise ValueError(f"{month} is outside the study window")
    a, b = spans[month]
    holdout.assert_window(a, b, what=f"kraken executions {symbol}")
    cl = _client(client)
    seen: set = set()
    parts: List[Dict[str, np.ndarray]] = []
    dropped = malformed = pages = 0
    token = None
    for _ in range(max_pages):
        params = {"since": a, "before": b, "sort": "asc"}
        if token:
            params["continuation_token"] = token
        payload = cl.get_json(f"/api/history/v3/market/{symbol}/executions", params)
        pages += 1
        cols, d, mal = parsers.parse_kraken_executions(payload, start_ms=a, cutoff_ms=b, seen=seen)
        dropped += d
        malformed += mal
        if cols["ts_ms"].size:
            parts.append(cols)
        els = payload["elements"] if isinstance(payload, dict) and "elements" in payload else []
        prev_token = token
        token = payload["continuationToken"] if isinstance(payload, dict) and "continuationToken" in payload else None
        if not els or not token or token == prev_token:
            break
    cols = ({k: np.concatenate([p[k] for p in parts]) for k in parts[0]} if parts else parsers.empty_executions())
    order = np.argsort(cols["ts_ms"], kind="stable")
    cols = {k: v[order] for k, v in cols.items()}
    assert_clean(cols["ts_ms"], f"kraken executions {symbol} {month}")
    store.write_table(path, cols)
    log(f"executions {symbol} {month}: rows={cols['ts_ms'].size} pages={pages} malformed={malformed}")
    return {"skipped": False, "rows": int(cols["ts_ms"].size), "malformed": malformed,
            "dropped_after_cutoff": dropped, "pages": pages}


def fetch_executions(symbols, root=None, client=None, workers: int = 6, max_seconds: Optional[float] = None,
                     force: bool = False) -> dict:
    """Symbols IN THE GIVEN ORDER (pre-registered); monthly slices; stops submitting after max_seconds."""
    cl = _client(client)
    months = [m for m, _, _ in window_months()]
    tasks = [(s, m) for s in symbols for m in months if force or not store.has_executions_slice(s, m, root)]
    t0 = time.monotonic()
    per: Dict[str, dict] = {s: {"slices_done": 0, "rows": 0, "malformed": 0, "dropped_after_cutoff": 0, "errors": 0}
                            for s in symbols}
    stopped = False
    pending: set = set()
    futs: dict = {}

    def collect(done):
        for f in done:
            s, _m = futs.pop(f)
            try:
                r = f.result()
            except PublicGetError as e:
                per[s]["errors"] += 1
                log(f"executions {s}: error http_{e.status}")
                continue
            for k in ("rows", "malformed", "dropped_after_cutoff"):
                per[s][k] += r[k]

    with cf.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        for s, m in tasks:
            if max_seconds is not None and time.monotonic() - t0 >= max_seconds:
                stopped = True
                break
            while len(pending) >= max(1, workers):
                done, pending = cf.wait(pending, return_when=cf.FIRST_COMPLETED)
                collect(done)
            f = ex.submit(fetch_execution_slice, s, m, root=root, client=cl, force=force)
            futs[f] = (s, m)
            pending.add(f)
        done, _ = cf.wait(pending)
        collect(done)
    complete, incomplete = [], []
    for s in symbols:
        n = sum(store.has_executions_slice(s, m, root) for m in months)
        per[s]["slices_done"] = n
        (complete if n == len(months) else incomplete).append(s)
    return {"symbols": per, "complete": complete, "incomplete": incomplete, "stopped_by_time": stopped,
            "slices_total": len(months)}


# ── Hyperliquid ────────────────────────────────────────────────────────────────────────────────
def fetch_hl_funding(coins, seed_dir=None, root=None, force: bool = False, info: Optional[Callable] = None) -> dict:
    call = info or hyperliquid_info
    seed = load_seed(seed_dir)["hyperliquid"]
    cut = cutoff_ms()
    summary: Dict[str, dict] = {}
    api_calls = 0
    for coin in coins:
        if not force and store.has_hl_funding(coin, root):
            summary[coin] = {"skipped": True}
            continue
        sd = seed[coin] if coin in seed else None
        if sd is not None:
            keep = sd["ts_ms"] >= START_MS
            sd = {c: v[keep] for c, v in sd.items()}
            assert_clean(sd["ts_ms"], f"hl seed {coin}")
            if sd["ts_ms"].size and int(sd["ts_ms"][-1]) >= cut - SEED_COMPLETE_SLACK_MS:
                store.write_table(store.hl_funding_path(coin, root), sd)
                summary[coin] = {"rows": int(sd["ts_ms"].size), "source": "seed", "conflicts": 0}
                continue
        holdout.assert_window(START_MS, cut, what=f"hl funding {coin}")
        parts: List[Dict[str, np.ndarray]] = []
        start, prev, dropped = START_MS, -1, 0
        while True:
            payload = call({"type": "fundingHistory", "coin": coin, "startTime": start, "endTime": cut - 1})
            api_calls += 1
            cols, d = parsers.parse_hl_funding(payload, start_ms=START_MS, cutoff_ms=cut)
            dropped += d
            n = len(payload) if isinstance(payload, list) else 0
            if cols["ts_ms"].size:
                parts.append(cols)
            if n < HL_FUNDING_PAGE or d > 0 or not cols["ts_ms"].size:
                break
            last = int(cols["ts_ms"][-1])
            if last <= prev:
                break
            prev, start = last, last + 1
        fresh = ({k: np.concatenate([p[k] for p in parts]) for k in parts[0]} if parts
                 else parsers.parse_hl_funding([], start_ms=0, cutoff_ms=1)[0])
        cols, conflicts = union_rows(sd, fresh, ("funding_rate", "premium"))
        store.write_table(store.hl_funding_path(coin, root), cols)
        summary[coin] = {"rows": int(cols["ts_ms"].size), "source": "api", "conflicts": conflicts,
                         "dropped": dropped}
        log(f"hl funding {coin}: rows={cols['ts_ms'].size}")
    return {"coins": summary, "api_calls": api_calls}


def fetch_hl_candles(interval: str, coins, start_ms: int = START_MS, end_ms: Optional[int] = None, root=None,
                     force: bool = False, info: Optional[Callable] = None) -> dict:
    if interval not in HL_INTERVAL_MS:
        raise ValueError("interval must be 1h or 4h")
    call = info or hyperliquid_info
    step = HL_INTERVAL_MS[interval]
    end = holdout.clip_end_ms(end_ms)
    summary: Dict[str, dict] = {}
    api_calls = 0
    for coin in coins:
        if not force and store.has_hl_candles(interval, coin, root):
            summary[coin] = {"skipped": True}
            continue
        holdout.assert_window(start_ms, end, what=f"hl candles {coin}")
        parts: List[Dict[str, np.ndarray]] = []
        start, dropped = start_ms, 0
        while start < end:
            req = {"coin": coin, "interval": interval, "startTime": start, "endTime": end - 1}
            payload = call({"type": "candleSnapshot", "req": req})
            api_calls += 1
            cols, d = parsers.parse_hl_candles(payload, interval_ms=step, start_ms=start_ms, cutoff_ms=end)
            dropped += d
            n = len(payload) if isinstance(payload, list) else 0
            if not cols["ts_ms"].size:
                break
            parts.append(cols)
            nxt = int(cols["ts_ms"][-1]) + step
            if n < HL_CANDLE_PAGE or d > 0 or nxt <= start:
                break
            start = nxt
        cols = ({k: np.concatenate([p[k] for p in parts]) for k in parts[0]} if parts else _empty_candles())
        assert_clean(cols["ts_ms"], f"hl candles {coin}")
        store.write_table(store.hl_candles_path(interval, coin, root), cols)
        summary[coin] = {"rows": int(cols["ts_ms"].size), "dropped": dropped}
        log(f"hl candles {interval} {coin}: rows={cols['ts_ms'].size}")
    return {"coins": summary, "api_calls": api_calls}


# ── coverage ───────────────────────────────────────────────────────────────────────────────────
_KINDS = {
    "kraken_funding": "kraken/funding",
    "hl_funding": "hyperliquid/funding",
    **{f"candles_{k}_{r}": f"kraken/candles/{k}_{r}" for k in store.KINDS for r in store.RESOLUTIONS},
    **{f"hl_candles_{i}": f"hyperliquid/candles/{i}" for i in HL_INTERVAL_MS},
    "executions": "kraken/executions",
}


def _iso(ms: Optional[int]) -> Optional[str]:
    return None if ms is None else datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def coverage(root=None) -> dict:
    import pyarrow.parquet as pq

    base = Path(root) if root is not None else store.default_root()
    out: dict = {}
    for kind, rel in _KINDS.items():
        d = base / rel
        names = store.list_symbols(rel, root)
        if not names:
            continue
        per = {}
        for n in names:
            files = sorted((d / n).glob("*.parquet")) if (d / n).is_dir() else [d / f"{n}.parquet"]
            rows, lo, hi = 0, None, None
            for f in files:
                t = pq.read_table(f, columns=["ts_ms"]).column("ts_ms").to_numpy()
                rows += int(t.size)
                if t.size:
                    lo = int(t.min()) if lo is None else min(lo, int(t.min()))
                    hi = int(t.max()) if hi is None else max(hi, int(t.max()))
            per[n] = {"rows": rows, "first_ts": _iso(lo), "last_ts": _iso(hi)}
        firsts = [v["first_ts"] for v in per.values() if v["first_ts"]]
        lasts = [v["last_ts"] for v in per.values() if v["last_ts"]]
        out[kind] = {"symbols": names, "rows": sum(v["rows"] for v in per.values()),
                     "first_ts": min(firsts) if firsts else None, "last_ts": max(lasts) if lasts else None,
                     "per_symbol": per}
    return out
