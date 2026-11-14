"""
Kraken Futures data layer of the forced-flow study (public market data, GET only, pinned host).

Cache (git-ignored) under backend/data/crypto/forcedflow/kraken/:
    instruments.json                       perpetual instrument metadata + fetch date
    funding/<S>.parquet                    ts_ms, relative_rate, abs_rate           [2025-01-01, 2026-08-01)
    daily/<S>.parquet                      1d trade candles                          [2024-12-31, 2026-08-01)
    candles/<trade|mark>/<S>.parquet       1m candles (event windows)
    executions/<S>.parquet                 public prints (event windows)
    analytics/<open-interest|liquidation-volume>/<S>.parquet   5-minute buckets (event windows)
    coverage/<kind>__<S>.json              [start_ms, end_ms) actually fetched (so "no prints" != "not fetched")
    fetch_meta.json                        ISO UTC fetch time per file
    labelcheck.json

Re-runs are free: only the part of each requested window not already covered is fetched.
Run from backend/:  python -m crypto.forcedflow.kraken meta | events --events-csv FILE | labelcheck | status
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import httpx
import numpy as np
import pandas as pd

from crypto import holdout

from . import parsers_kraken as pk
from . import rules

KRAKEN_BASE = "https://futures.kraken.com"
USER_AGENT = "sme-crypto-research/0.1 (public data)"
DEFAULT_ROOT = Path(__file__).resolve().parents[2] / "data" / "crypto" / "forcedflow" / "kraken"

MIN = 60_000
DAY = 86_400_000
CUTOFF_MS = int(datetime(2026, 8, 1, tzinfo=timezone.utc).timestamp() * 1000)
WINDOW_START_MS = int(datetime(2025, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
DAILY_START_MS = int(datetime(2024, 12, 31, tzinfo=timezone.utc).timestamp() * 1000)
MAX_CANDLES_PER_CALL = 2000
ANALYTICS_INTERVAL_S = 300
ANALYTICS_BUCKETS_PER_CALL = 2000
LIQ_TYPES = ("Liquidation", "PartialLiquidation")

# event-window geometry (offsets from T, ms)
# amendment 1 (audit, before C1): candles and the last execution window reach T+278 min and the middle one T+98 min,
# so the 30-minute exit fallback of rules.ExecutionRule is covered for h=48 and h=12 (d in {0, 1}, L <= 10 s)
CANDLE_WINDOW = (-10 * MIN, 278 * MIN)
EXEC_WINDOWS = ((-10 * MIN, 15 * MIN), (50 * MIN, 98 * MIN), (230 * MIN, 278 * MIN))
ANALYTICS_WINDOW = (-DAY, 255 * MIN)


def log(msg: str) -> None:
    print(f"[kraken] {msg}", file=sys.stderr, flush=True)


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso_to_ms(s: str) -> int:
    d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return int(round(d.timestamp() * 1000))


# ── HTTP (copy of the thinbook PublicGet: GET only, one pinned host) ──────────────────────────────────────────────
class PublicGetError(RuntimeError):
    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


def _retry_after(resp: httpx.Response, default: float) -> float:
    try:
        return min(60.0, max(0.0, float(resp.headers["retry-after"]))) if "retry-after" in resp.headers else default
    except ValueError:
        return default


class PublicGet:
    def __init__(self, *, max_rps: float = 5.0, retries: int = 6, timeout: float = 60.0, backoff_base: float = 0.5,
                 transport: Optional[httpx.BaseTransport] = None, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic):
        if max_rps <= 0:
            raise ValueError("max_rps must be > 0")
        self._interval = 1.0 / max_rps
        self._retries, self._backoff = retries, backoff_base
        self._sleep, self._clock = sleep, clock
        self._lock = threading.Lock()
        self._next = 0.0
        self.requests = 0
        self.retried = 0
        self.rate_limited = 0  # HTTP 429 answers seen
        self._client = httpx.Client(base_url=KRAKEN_BASE, timeout=timeout, headers={"User-Agent": USER_AGENT},
                                    transport=transport)

    def close(self) -> None:
        self._client.close()

    def _pace(self) -> None:
        with self._lock:
            now = self._clock()
            slot = max(now, self._next)
            self._next = slot + self._interval
            self.requests += 1
        if slot > now:
            self._sleep(slot - now)

    def get_json(self, path: str, params: Optional[dict] = None) -> Any:
        if not path.startswith("/") or path.startswith("//"):
            raise ValueError("path must be absolute on the pinned host")
        last_status: Optional[int] = None
        for attempt in range(self._retries + 1):
            self._pace()
            wait = self._backoff * (2 ** attempt)
            try:
                resp = self._client.get(path, params=params)
            except (httpx.TimeoutException, httpx.TransportError):
                resp = None
            if resp is not None:
                last_status = resp.status_code
                if resp.status_code == 200:
                    try:
                        return resp.json()
                    except ValueError:
                        pass
                elif resp.status_code == 429 or resp.status_code >= 500:
                    if resp.status_code == 429:
                        self.rate_limited += 1
                    wait = _retry_after(resp, wait)
                else:
                    raise PublicGetError(f"HTTP {resp.status_code} on {path}", resp.status_code)
            if attempt < self._retries:
                self.retried += 1
                self._sleep(min(wait, 60.0))
        raise PublicGetError(f"giving up on {path} after {self._retries + 1} attempts", last_status)


# ── intervals ─────────────────────────────────────────────────────────────────────────────────────────────────────
Interval = Tuple[int, int]


def merge_intervals(iv: Iterable[Interval]) -> List[Interval]:
    """Union of half-open intervals; overlapping or touching ones are merged."""
    out: List[List[int]] = []
    for a, b in sorted((int(a), int(b)) for a, b in iv if b > a):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def subtract_intervals(req: Iterable[Interval], covered: Iterable[Interval]) -> List[Interval]:
    cov = merge_intervals(covered)
    out: List[Interval] = []
    for a, b in merge_intervals(req):
        cur = a
        for ca, cb in cov:
            if cb <= cur or ca >= b:
                continue
            if ca > cur:
                out.append((cur, ca))
            cur = max(cur, cb)
            if cur >= b:
                break
        if cur < b:
            out.append((cur, b))
    return out


def _clip(a: int, b: int) -> Interval:
    """Never request anything beyond the holdout cut-off (the window is clipped, then asserted)."""
    a, b = min(a, CUTOFF_MS), min(b, CUTOFF_MS)
    return (a, max(a, b))


# ── store ─────────────────────────────────────────────────────────────────────────────────────────────────────────
CANDLE_COLS = list(pk.CANDLE_DT)
EXEC_COLS = list(pk.EXEC_DT)
FUND_COLS = list(pk.FUND_DT)
SEC_FILE = "fetch_meta.json"
_META_LOCK = threading.Lock()


def _empty(cols: Dict[str, Any]) -> pd.DataFrame:
    return pd.DataFrame({k: np.asarray([], dtype=v) for k, v in cols.items()})


def _to_frame(cols: Dict[str, np.ndarray]) -> pd.DataFrame:
    return pd.DataFrame({k: v for k, v in cols.items()})


class KrakenStore:
    """Reader (and, for the fetchers, writer) of the cache."""

    def __init__(self, root: Path = DEFAULT_ROOT):
        self.root = Path(root)

    # paths
    def _p_funding(self, s: str) -> Path:
        return self.root / "funding" / f"{s}.parquet"

    def _p_daily(self, s: str) -> Path:
        return self.root / "daily" / f"{s}.parquet"

    def _p_candles(self, s: str, kind: str) -> Path:
        _check_kind(kind, ("trade", "mark"))
        return self.root / "candles" / kind / f"{s}.parquet"

    def _p_exec(self, s: str) -> Path:
        return self.root / "executions" / f"{s}.parquet"

    def _p_analytics(self, s: str, kind: str) -> Path:
        _check_kind(kind, pk.ANALYTICS_KINDS)
        return self.root / "analytics" / kind / f"{s}.parquet"

    def _p_cov(self, kind: str, s: str) -> Path:
        return self.root / "coverage" / f"{kind}__{s}.json"

    # raw table io
    @staticmethod
    def _read(path: Path, dtypes: Dict[str, Any]) -> pd.DataFrame:
        if not path.exists():
            return _empty(dtypes)
        df = pd.read_parquet(path)
        if len(df):
            holdout.assert_times_clean(df["ts_ms"].tolist(), what=f"kraken cache {path.name}")
        return df

    def _write(self, path: Path, df: pd.DataFrame, kind: str, s: str) -> None:
        if len(df):
            holdout.assert_times_clean(df["ts_ms"].tolist(), what=f"kraken write {path.name}")
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        df.to_parquet(tmp, index=False, compression="zstd")
        tmp.replace(path)
        with _META_LOCK:
            mp = self.root / SEC_FILE
            meta = json.loads(mp.read_text()) if mp.exists() else {}
            meta[str(path.relative_to(self.root))] = _now_iso()
            mp.parent.mkdir(parents=True, exist_ok=True)
            mp.write_text(json.dumps(meta, indent=1, sort_keys=True))

    def merge_write(self, path: Path, new: pd.DataFrame, dtypes: Dict[str, Any], key: str, kind: str, s: str) -> int:
        old = self._read(path, dtypes)
        df = pd.concat([old, new], ignore_index=True) if len(old) else new
        df = df.drop_duplicates(subset=[key], keep="first").sort_values("ts_ms", kind="stable").reset_index(drop=True)
        self._write(path, df, kind, s)
        return len(df)

    # coverage
    def covered(self, kind: str, s: str) -> List[Interval]:
        p = self._p_cov(kind, s)
        if not p.exists():
            return []
        return [(int(a), int(b)) for a, b in json.loads(p.read_text())["intervals"]]

    def add_coverage(self, kind: str, s: str, intervals: Iterable[Interval]) -> None:
        iv = merge_intervals(list(self.covered(kind, s)) + list(intervals))
        p = self._p_cov(kind, s)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"kind": kind, "symbol": s, "intervals": [[a, b] for a, b in iv]}))

    # public loaders ---------------------------------------------------------------------------------------------
    def candles(self, ksym: str, kind: str, start_ms: int, end_ms: int) -> pd.DataFrame:
        df = self._read(self._p_candles(ksym, kind), pk.CANDLE_DT)
        return df[(df.ts_ms >= start_ms) & (df.ts_ms < end_ms)].reset_index(drop=True)

    def daily_trade(self, ksym: str) -> pd.DataFrame:
        return self._read(self._p_daily(ksym), pk.CANDLE_DT)

    def executions(self, ksym: str, start_ms: int, end_ms: int) -> pd.DataFrame:
        df = self._read(self._p_exec(ksym), pk.EXEC_DT)
        df = df[(df.ts_ms >= start_ms) & (df.ts_ms < end_ms)]
        return df.drop(columns=["uid"]).reset_index(drop=True)

    def covered_exec_windows(self, ksym: str) -> List[Tuple[int, int]]:
        return self.covered("executions", ksym)

    def funding(self, ksym: str) -> pd.DataFrame:
        return self._read(self._p_funding(ksym), pk.FUND_DT)

    def analytics(self, ksym: str, kind: str, start_ms: int, end_ms: int) -> pd.DataFrame:
        df = self._read(self._p_analytics(ksym, kind), pk.analytics_dtypes(kind))
        return df[(df.ts_ms >= start_ms) & (df.ts_ms < end_ms)].reset_index(drop=True)

    def instruments(self) -> dict:
        p = self.root / "instruments.json"
        if not p.exists():
            return {}
        return json.loads(p.read_text())["instruments"]

    def fetch_meta(self) -> dict:
        p = self.root / SEC_FILE
        return json.loads(p.read_text()) if p.exists() else {}


def _check_kind(kind: str, allowed: Sequence[str]) -> None:
    if kind not in allowed:
        raise ValueError(f"kind {kind!r} not in {tuple(allowed)}")


# ── fetchers ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _client(client: Optional[PublicGet]) -> PublicGet:
    return client if client is not None else PublicGet()


def primary_ksyms() -> List[str]:
    return [rules.kraken_symbol(s) for s in rules.PRIMARY_UNIVERSE]


def fetch_instruments(root: Path = DEFAULT_ROOT, client: Optional[PublicGet] = None, *, copy_from: Optional[Path] = None,
                      force: bool = False) -> dict:
    """Instrument metadata of the fetch day (a file already fetched today is kept unless force)."""
    root = Path(root)
    p = root / "instruments.json"
    today = datetime.now(timezone.utc).date().isoformat()
    if p.exists() and not force and json.loads(p.read_text()).get("fetch_date") == today:
        return {"instruments": len(json.loads(p.read_text())["instruments"]), "cached": True}
    if copy_from is not None and Path(copy_from).exists():
        payload = json.loads(Path(copy_from).read_text())
        fetch_date = Path(copy_from).stem.rsplit("_", 1)[-1]
    else:
        payload = _client(client).get_json("/derivatives/api/v3/instruments")
        fetch_date = today
    inst = pk.parse_instruments(payload)
    root.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"fetch_date": fetch_date, "endpoint": "/derivatives/api/v3/instruments",
                             "server_time": payload.get("serverTime") if isinstance(payload, dict) else None,
                             "instruments": inst}, indent=1, sort_keys=True))
    return {"instruments": len(inst), "cached": False}


def fetch_funding(ksym: str, root: Path = DEFAULT_ROOT, client: Optional[PublicGet] = None, force: bool = False) -> dict:
    st = KrakenStore(root)
    if st._p_funding(ksym).exists() and not force:
        return {"rows": len(st.funding(ksym)), "cached": True}
    payload = _client(client).get_json("/derivatives/api/v4/historicalfundingrates", {"symbol": ksym})
    cols, dropped = pk.parse_funding(payload, start_ms=WINDOW_START_MS, cutoff_ms=CUTOFF_MS)
    df = _to_frame(cols).drop_duplicates("ts_ms").sort_values("ts_ms").reset_index(drop=True)
    st._write(st._p_funding(ksym), df, "funding", ksym)
    return {"rows": len(df), "dropped": dropped, "cached": False}


def _download_candles(cl: PublicGet, kind: str, res: str, res_ms: int, ksym: str, a: int, b: int,
                      max_per_call: int = MAX_CANDLES_PER_CALL) -> Tuple[pd.DataFrame, int, int]:
    """Candles with open in [a, b) (ms); at most `max_per_call` per request. Returns (frame, dropped, calls)."""
    holdout.assert_window(a, b, what=f"kraken candles {ksym}")
    parts: List[pd.DataFrame] = []
    dropped = calls = 0
    chunk = max_per_call * res_ms
    cur = a
    while cur < b:
        end = min(cur + chunk, b)
        frm = -(-cur // 1000)
        to = (end - 1) // 1000
        sub_from = frm
        for _ in range(1000):  # follow more_candles inside the chunk (safety; normally one call)
            payload = cl.get_json(f"/api/charts/v1/{kind}/{ksym}/{res}", {"from": sub_from, "to": to})
            calls += 1
            cols, d = pk.parse_candles(payload, start_ms=cur, cutoff_ms=end)
            dropped += d
            if cols["ts_ms"].size:
                parts.append(_to_frame(cols))
            if not pk.candles_more(payload) or not cols["ts_ms"].size:
                break
            nxt = int(cols["ts_ms"].max()) // 1000 + res_ms // 1000
            if nxt <= sub_from or nxt > to:
                break
            sub_from = nxt
        cur = end
    df = pd.concat(parts, ignore_index=True) if parts else _empty(pk.CANDLE_DT)
    return df.drop_duplicates("ts_ms").sort_values("ts_ms").reset_index(drop=True), dropped, calls


def fetch_daily_trade(ksym: str, root: Path = DEFAULT_ROOT, client: Optional[PublicGet] = None, force: bool = False) -> dict:
    st = KrakenStore(root)
    if st._p_daily(ksym).exists() and not force:
        return {"rows": len(st.daily_trade(ksym)), "cached": True}
    df, dropped, calls = _download_candles(_client(client), "trade", "1d", DAY, ksym, DAILY_START_MS, CUTOFF_MS)
    st._write(st._p_daily(ksym), df, "daily", ksym)
    return {"rows": len(df), "dropped": dropped, "calls": calls, "cached": False}


def _fetch_candle_windows(cl: PublicGet, st: KrakenStore, ksym: str, kind: str, windows: Sequence[Interval]) -> dict:
    cov_kind = f"candles_{kind}"
    todo = subtract_intervals(windows, st.covered(cov_kind, ksym))
    rows = calls = 0
    for a, b in todo:
        df, _, c = _download_candles(cl, kind, "1m", MIN, ksym, a, b)
        calls += c
        rows += len(df)
        if len(df):
            st.merge_write(st._p_candles(ksym, kind), df, pk.CANDLE_DT, "ts_ms", cov_kind, ksym)
        st.add_coverage(cov_kind, ksym, [(a, b)])
    return {"windows": len(todo), "rows": rows, "calls": calls}


def fetch_executions_window(cl: PublicGet, ksym: str, a: int, b: int, max_pages: int = 20000) -> Tuple[pd.DataFrame, dict]:
    """All prints in [a, b) (ms), sort=asc, following continuationToken until exhausted; de-dup by uid."""
    holdout.assert_window(a, b, what=f"kraken executions {ksym}")
    seen: set = set()
    parts: List[pd.DataFrame] = []
    token: Optional[str] = None
    pages = dropped = malformed = 0
    while pages < max_pages:
        params: Dict[str, Any] = {"since": a, "before": b, "sort": "asc"}
        if token:
            params["continuation_token"] = token
        payload = cl.get_json(f"/api/history/v3/market/{ksym}/executions", params)
        pages += 1
        cols, d, m = pk.parse_executions(payload, start_ms=a, cutoff_ms=b, seen=seen)
        dropped += d
        malformed += m
        if cols["ts_ms"].size:
            parts.append(_to_frame(cols))
        nxt = pk.executions_token(payload)
        if not nxt or nxt == token:
            break
        token = nxt
    else:
        raise PublicGetError(f"executions {ksym}: more than {max_pages} pages in one window")
    df = pd.concat(parts, ignore_index=True) if parts else _empty(pk.EXEC_DT)
    return df, {"pages": pages, "dropped": dropped, "malformed": malformed}


def _fetch_exec_windows(cl: PublicGet, st: KrakenStore, ksym: str, windows: Sequence[Interval]) -> dict:
    todo = subtract_intervals(windows, st.covered("executions", ksym))
    rows = pages = 0
    for a, b in todo:
        df, info = fetch_executions_window(cl, ksym, a, b)
        pages += info["pages"]
        rows += len(df)
        if len(df):
            st.merge_write(st._p_exec(ksym), df, pk.EXEC_DT, "uid", "executions", ksym)
        st.add_coverage("executions", ksym, [(a, b)])
    return {"windows": len(todo), "rows": rows, "pages": pages}


def fetch_analytics_window(cl: PublicGet, ksym: str, kind: str, a: int, b: int) -> Tuple[pd.DataFrame, int]:
    """5-minute buckets with open in [a, b); follows `more`. Returns (frame, calls)."""
    holdout.assert_window(a, b, what=f"kraken analytics {ksym}")
    step = ANALYTICS_INTERVAL_S * 1000
    a5 = -(-a // step) * step  # first bucket open >= a
    parts: List[pd.DataFrame] = []
    calls = 0
    cur = a5
    chunk = ANALYTICS_BUCKETS_PER_CALL * step
    while cur < b:
        end = min(cur + chunk, b)
        sub = cur
        for _ in range(1000):
            payload = cl.get_json(f"/api/charts/v1/analytics/{ksym}/{kind}",
                                  {"since": sub // 1000, "to": (end - 1) // 1000, "interval": ANALYTICS_INTERVAL_S})
            calls += 1
            cols, _ = pk.parse_analytics(payload, kind, start_ms=cur, cutoff_ms=end)
            if cols["ts_ms"].size:
                parts.append(_to_frame(cols))
            if not pk.analytics_more(payload) or not cols["ts_ms"].size:
                break
            nxt = int(cols["ts_ms"].max()) + step
            if nxt <= sub or nxt >= end:
                break
            sub = nxt
        cur = end
    df = pd.concat(parts, ignore_index=True) if parts else _empty(pk.analytics_dtypes(kind))
    return df.drop_duplicates("ts_ms").sort_values("ts_ms").reset_index(drop=True), calls


def _fetch_analytics_windows(cl: PublicGet, st: KrakenStore, ksym: str, kind: str, windows: Sequence[Interval]) -> dict:
    cov_kind = f"analytics_{kind}"
    todo = subtract_intervals(windows, st.covered(cov_kind, ksym))
    rows = calls = 0
    for a, b in todo:
        df, c = fetch_analytics_window(cl, ksym, kind, a, b)
        calls += c
        rows += len(df)
        if len(df):
            st.merge_write(st._p_analytics(ksym, kind), df, pk.analytics_dtypes(kind), "ts_ms", cov_kind, ksym)
        st.add_coverage(cov_kind, ksym, [(a, b)])
    return {"windows": len(todo), "rows": rows, "calls": calls}


def event_windows(t_ms: int) -> Dict[str, List[Interval]]:
    """The windows of one event (T = close time of the event bar, ms), clipped to the cut-off."""
    return {
        "candles": [_clip(t_ms + CANDLE_WINDOW[0], t_ms + CANDLE_WINDOW[1])],
        "executions": [_clip(t_ms + x, t_ms + y) for x, y in EXEC_WINDOWS],
        "analytics": [_clip(t_ms + ANALYTICS_WINDOW[0], t_ms + ANALYTICS_WINDOW[1])],
    }


def plan_event_windows(events: pd.DataFrame) -> Dict[str, Dict[str, List[Interval]]]:
    """ksym -> {candles, executions, analytics} -> merged, non-overlapping windows (nothing fetched twice)."""
    for c in ("symbol", "ksym", "T"):
        if c not in events.columns:
            raise ValueError(f"events csv needs columns symbol, ksym, T (missing {c})")
    acc: Dict[str, Dict[str, List[Interval]]] = {}
    for ksym, t in zip(events["ksym"], events["T"]):
        if not isinstance(ksym, str) or not ksym:
            continue
        w = event_windows(iso_to_ms(t))
        d = acc.setdefault(ksym, {"candles": [], "executions": [], "analytics": []})
        for k in d:
            d[k] += [x for x in w[k] if x[1] > x[0]]
    return {k: {kk: merge_intervals(vv) for kk, vv in v.items()} for k, v in acc.items()}


def fetch_event_windows(events_csv: Any, root: Path = DEFAULT_ROOT, client: Optional[PublicGet] = None,
                        workers: int = 4) -> dict:
    ev = pd.read_csv(events_csv)
    plan = plan_event_windows(ev)
    cl = _client(client)
    st = KrakenStore(root)

    def one(ksym: str) -> dict:
        w = plan[ksym]
        out = {}
        out["candles_trade"] = _fetch_candle_windows(cl, st, ksym, "trade", w["candles"])
        out["candles_mark"] = _fetch_candle_windows(cl, st, ksym, "mark", w["candles"])
        out["executions"] = _fetch_exec_windows(cl, st, ksym, w["executions"])
        for k in pk.ANALYTICS_KINDS:
            out[f"analytics_{k}"] = _fetch_analytics_windows(cl, st, ksym, k, w["analytics"])
        return out

    res: Dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = {k: ex.submit(one, k) for k in plan}
        for k, f in futs.items():
            try:
                res[k] = f.result()
                log(f"events {k}: {json.dumps({a: b.get('rows') for a, b in res[k].items()})}")
            except PublicGetError as e:
                res[k] = {"error": str(e)}
                log(f"events {k}: error {e}")
    return {"symbols": len(plan), "errors": {k: v["error"] for k, v in res.items() if "error" in v}, "detail": res}


# ── label check (liquidation-volume bucket stamp) ─────────────────────────────────────────────────────────────────
LABEL_EXCLUDED = ("PF_XBTUSD", "PF_ETHUSD", "PF_SOLUSD")


def labelcheck_draw() -> Tuple[str, List[date]]:
    """5 days (without replacement, uniform over [2025-01-01, 2026-08-01)) then 1 symbol, same generator."""
    rng = np.random.default_rng(rules.SEED)
    d0 = date(2025, 1, 1)
    n_days = (date(2026, 8, 1) - d0).days
    idx = sorted(int(i) for i in rng.choice(n_days, size=5, replace=False))
    pool = [k for k in primary_ksyms() if k not in LABEL_EXCLUDED]
    sym = pool[int(rng.integers(len(pool)))]
    return sym, [d0 + timedelta(days=i) for i in idx]


def compare_label(prints: pd.DataFrame, analytics: pd.DataFrame) -> dict:
    """Pure comparison of one day: analytics buckets (OPEN stamps) vs the quantities of Liquidation/PartialLiquidation
    taker prints bucketed by OPEN and by CLOSE."""
    step = ANALYTICS_INTERVAL_S * 1000
    liq = prints[prints["taker_order_type"].isin(LIQ_TYPES)]
    stamps = analytics["ts_ms"].to_numpy(np.int64)
    val = analytics["quantity"].to_numpy(np.float64)
    t = liq["ts_ms"].to_numpy(np.int64)
    q = liq["quantity"].to_numpy(np.float64)

    def per_bucket(bucket: np.ndarray) -> np.ndarray:
        s = pd.Series(q).groupby(bucket).sum() if len(q) else pd.Series(dtype=float)
        return s.reindex(stamps, fill_value=0.0).to_numpy(np.float64)

    by_open = per_bucket((t // step) * step)
    by_close = per_bucket(-(-t // step) * step)
    nz = val > 0

    def n_match(x: np.ndarray) -> int:
        return int(np.isclose(x, val, rtol=1e-2, atol=1e-3).sum())

    return {
        "buckets_compared": int(len(stamps)),
        "matches_open": n_match(by_open),
        "matches_close": n_match(by_close),
        "nonzero_buckets": int(nz.sum()),
        "nonzero_matches_open": int((np.isclose(by_open, val, rtol=1e-2) & nz).sum()),
        "nonzero_matches_close": int((np.isclose(by_close, val, rtol=1e-2) & nz).sum()),
        "liquidation_prints": int(len(liq)),
    }


def run_labelcheck(root: Path = DEFAULT_ROOT, client: Optional[PublicGet] = None) -> dict:
    cl = _client(client)
    sym, days = labelcheck_draw()
    out = []
    for d in days:
        a = int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000)
        b = a + DAY
        prints, info = fetch_executions_window(cl, sym, a, b)
        an, _ = fetch_analytics_window(cl, sym, "liquidation-volume", a, b)
        r = compare_label(prints, an)
        r.update({"day": d.isoformat(), "prints": int(len(prints)), "pages": info["pages"]})
        out.append(r)
        log(f"labelcheck {sym} {d}: {r}")
    res = {"symbol": sym, "draw": "numpy default_rng(20261114): 5 days (choice without replacement, then sorted) from "
           "[2025-01-01, 2026-08-01), then 1 symbol (integers) from the primary Kraken symbols excluding "
           "PF_XBTUSD/PF_ETHUSD/PF_SOLUSD", "rule": "bucket = sum of quantities of prints whose TAKER order type is "
           "Liquidation or PartialLiquidation; open label = floor to 5 min, close label = ceil to 5 min",
           "fetched_at": _now_iso(), "days": out,
           "total": {k: sum(r[k] for r in out) for k in ("buckets_compared", "matches_open", "matches_close",
                                                           "nonzero_buckets", "nonzero_matches_open",
                                                           "nonzero_matches_close")}}
    p = Path(root) / "labelcheck.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(res, indent=1))
    return res


# ── status / CLI ──────────────────────────────────────────────────────────────────────────────────────────────────
def status(root: Path = DEFAULT_ROOT) -> dict:
    root = Path(root)
    out: Dict[str, Any] = {"root": str(root), "instruments": len(KrakenStore(root).instruments())}
    for tree in ("funding", "daily", "candles/trade", "candles/mark", "executions", "analytics/open-interest",
                 "analytics/liquidation-volume"):
        files = sorted((root / tree).glob("*.parquet")) if (root / tree).is_dir() else []
        rows = 0
        for f in files:
            try:
                import pyarrow.parquet as pq

                rows += pq.ParquetFile(f).metadata.num_rows
            except Exception:  # noqa: BLE001  (status only counts; a bad file shows as 0 rows)
                pass
        out[tree] = {"files": len(files), "rows": rows}
    out["labelcheck"] = (root / "labelcheck.json").exists()
    return out


def cmd_meta(root: Path, client: PublicGet, seed_instruments: Optional[Path], workers: int) -> dict:
    inst = fetch_instruments(root, client, copy_from=seed_instruments)
    syms = primary_ksyms()
    listed = KrakenStore(root).instruments()
    missing = [s for s in syms if s not in listed]
    todo = [s for s in syms if s in listed]

    def one(s: str) -> dict:
        try:
            return {"funding": fetch_funding(s, root, client), "daily": fetch_daily_trade(s, root, client)}
        except PublicGetError as e:
            return {"error": str(e)}

    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        res = dict(zip(todo, ex.map(one, todo)))
    ok = {k: v for k, v in res.items() if "error" not in v}
    return {"instruments": inst, "symbols": len(syms), "not_in_instrument_list": missing,
            "funding_rows": sum(v["funding"]["rows"] for v in ok.values()),
            "daily_rows": sum(v["daily"]["rows"] for v in ok.values()),
            "per_symbol": {k: {"funding": v["funding"]["rows"], "daily": v["daily"]["rows"]} for k, v in ok.items()},
            "errors": {k: v["error"] for k, v in res.items() if "error" in v}}


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="crypto.forcedflow.kraken")
    ap.add_argument("--root", default=str(DEFAULT_ROOT))
    ap.add_argument("--max-rps", type=float, default=5.0)
    ap.add_argument("--workers", type=int, default=4)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("meta")
    m.add_argument("--seed-instruments", default=None, help="an instrument list already fetched today")
    e = sub.add_parser("events")
    e.add_argument("--events-csv", required=True)
    sub.add_parser("labelcheck")
    sub.add_parser("status")
    a = ap.parse_args(argv)
    root = Path(a.root)
    if a.cmd == "status":
        print(json.dumps(status(root), indent=1))
        return 0
    cl = PublicGet(max_rps=a.max_rps)
    try:
        if a.cmd == "meta":
            res = cmd_meta(root, cl, Path(a.seed_instruments) if a.seed_instruments else None, a.workers)
            res["requests"], res["retried"], res["rate_limited_429"] = cl.requests, cl.retried, cl.rate_limited
            print(json.dumps({k: v for k, v in res.items() if k != "per_symbol"}, indent=1))
        elif a.cmd == "events":
            res = fetch_event_windows(a.events_csv, root, cl, a.workers)
            res["requests"], res["retried"], res["rate_limited_429"] = cl.requests, cl.retried, cl.rate_limited
            print(json.dumps({k: v for k, v in res.items() if k != "detail"}, indent=1))
            return 1 if res["errors"] else 0
        elif a.cmd == "labelcheck":
            res = run_labelcheck(root, cl)
            print(json.dumps(res, indent=1))
    finally:
        cl.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
