"""annwatch - how many seconds after `releaseDate` does a program of yours SEE a Binance announcement? (NO prices.)

Why: C1 (docs/crypto/ANNOUNCEMENTS.md) holds for an entry 2-3 s after the publication; every second of delay costs
about 0.5 % and at 30 s the capture is zero. This recorder measures the one quantity that decides whether the trade is
within reach: latency = (local time at which a new announcement first appears in the public list) - releaseDate.

It polls the public announcement list (GET, no key), one request per catalogue and cycle, rotating pageSize from 1 to
50 (each value is a different cache entry of the CDN), and appends one JSON line per NEW announcement:
    seen_local_ms, release_ms, latency_ms, catalog, id, family, page_size, age, x_cache, server_date_ms, poll_gap_ms
The announcements present at the first successful poll are the baseline (not recorded). No title is stored, only the
family label (FL, SL, AD, DL, ALPHA_FUT, OTHER) from the title rules of docs/research/direction_3. It never requests a
price or any market data. It stops after three consecutive 403 / 418 / 429 answers.

Run it on your own computer, clock synchronised (NTP), from `backend/`:
    python -m crypto.annreact.annwatch run [--interval 2.0] [--out DIR] [--max-seconds N]
    python -m crypto.annreact.annwatch summary [--out DIR]
Output: backend/data/crypto/annwatch/annwatch.jsonl (git-ignored). Decision rule (FINAL_PROTOCOL.draft.json): go on
only if the 90th percentile of the latency is <= 5 s; above 30 s the direction is closed for a retail program.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

import httpx
import numpy as np

URL = "https://www.binance.com/bapi/composite/v1/public/cms/article/list/query"
CATALOGS = (48, 161)                    # 48 = new listings, 161 = delistings
PAGE_SIZES = tuple(range(1, 51))
STOP_STATUSES = (403, 418, 429)
MAX_STRIKES = 3
MAX_POLL_GAP_MS = 10_000                # a record seen after a longer silence of the watcher is not a latency measure
P90_GO_MS, P90_CLOSED_MS = 5_000, 30_000
DEFAULT_OUT = Path(__file__).resolve().parents[2] / "data" / "crypto" / "annwatch"


class Blocked(RuntimeError):
    """The endpoint answered 403 / 418 / 429 three times in a row: stop, do not insist."""


def family(title: str, catalog: int) -> str:
    t = str(title)
    if catalog == 161:
        if re.search(r"^Binance Will Delist ", t) and not re.search(r"Margin|Trading Pairs|Pairs|Earn|Loan|Convert", t, re.I):
            return "DL"
        return "OTHER"
    if "Futures Will Launch" in t:
        return "FL"
    if re.search(r"Alpha and Binance Futures", t):
        return "ALPHA_FUT"
    if re.search(r"HODLer Airdrop|Launchpool|Megadrop", t):
        return "AD"
    if re.search(r"Binance Will List", t):
        return "SL"
    return "OTHER"


def parse_articles(payload: dict) -> List[dict]:
    """Pure: the (id, release_ms, title) of the articles in one answer; malformed entries are skipped."""
    out = []
    for c in ((payload or {}).get("data") or {}).get("catalogs") or []:
        for a in c.get("articles") or []:
            try:
                out.append({"id": int(a["id"]), "release_ms": int(a["releaseDate"]), "title": str(a.get("title") or "")})
            except (KeyError, TypeError, ValueError):
                continue
    return out


def _server_date_ms(value: Optional[str]) -> Optional[int]:
    try:
        return int(parsedate_to_datetime(value).timestamp() * 1000) if value else None
    except (TypeError, ValueError):
        return None


class Watcher:
    def __init__(self, client: httpx.Client, clock: Callable[[], float] = time.time):
        self.client, self.clock = client, clock
        self.seen: Dict[int, set] = {c: set() for c in CATALOGS}
        self.baseline_done: Dict[int, bool] = {c: False for c in CATALOGS}
        self.last_ok_ms: Dict[int, Optional[int]] = {c: None for c in CATALOGS}
        self.cycle = 0
        self.strikes: Dict[int, int] = {c: 0 for c in CATALOGS}     # consecutive refusals, per catalogue
        self.counts = {"polls": 0, "ok": 0, "errors": 0, "new": 0}

    def poll_catalog(self, catalog: int) -> List[dict]:
        k = PAGE_SIZES[self.cycle % len(PAGE_SIZES)]
        self.counts["polls"] += 1
        try:
            r = self.client.get(URL, params={"type": 1, "catalogId": catalog, "pageNo": 1, "pageSize": k})
        except httpx.HTTPError:
            self.counts["errors"] += 1
            return []
        now_ms = int(self.clock() * 1000)
        if r.status_code in STOP_STATUSES:
            self.strikes[catalog] += 1
            if self.strikes[catalog] >= MAX_STRIKES:
                raise Blocked(f"HTTP {r.status_code} three times in a row")
            return []
        if r.status_code != 200:
            self.counts["errors"] += 1
            return []
        self.strikes[catalog] = 0
        try:
            arts = parse_articles(r.json())
        except ValueError:
            self.counts["errors"] += 1
            return []
        self.counts["ok"] += 1
        prev, self.last_ok_ms[catalog] = self.last_ok_ms[catalog], now_ms
        new = [a for a in arts if a["id"] not in self.seen[catalog]]
        self.seen[catalog].update(a["id"] for a in arts)
        if not self.baseline_done[catalog]:
            self.baseline_done[catalog] = bool(arts)
            return []
        out = []
        for a in new:
            out.append({"seen_local_ms": now_ms, "release_ms": a["release_ms"], "latency_ms": now_ms - a["release_ms"],
                        "catalog": catalog, "id": a["id"], "family": family(a["title"], catalog), "page_size": k,
                        "age": r.headers.get("age"), "x_cache": r.headers.get("x-cache"),
                        "server_date_ms": _server_date_ms(r.headers.get("date")),
                        "poll_gap_ms": None if prev is None else now_ms - prev})
        self.counts["new"] += len(out)
        return out

    def poll_once(self) -> List[dict]:
        out = []
        for c in CATALOGS:
            out += self.poll_catalog(c)
        self.cycle += 1
        return out


def run(out_dir: Path, interval: float, max_seconds: Optional[float]) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "annwatch.jsonl"
    client = httpx.Client(timeout=10, headers={"User-Agent": "Mozilla/5.0 (research; public data)"})
    w = Watcher(client)
    t_end = None if max_seconds is None else time.time() + max_seconds
    print(f"annwatch: polling every {interval} s; output {path}; Ctrl-C to stop", flush=True)
    try:
        while t_end is None or time.time() < t_end:
            t_cycle = time.time()
            for rec in w.poll_once():
                with open(path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(rec, sort_keys=True) + "\n")
                print(f"new {rec['family']:9s} id {rec['id']} latency {rec['latency_ms'] / 1000:.1f} s", flush=True)
            time.sleep(max(0.0, interval - (time.time() - t_cycle)))
    except Blocked as exc:
        print(f"annwatch: stopped ({exc}); wait before starting again, and raise --interval", file=sys.stderr)
        return 3
    except KeyboardInterrupt:
        pass
    finally:
        client.close()
        print("annwatch:", w.counts, flush=True)
    return 0


def summarise(records: List[dict]) -> dict:
    """Latency quantiles of the valid records (seen while the watcher was polling without a long silence)."""
    valid = [r for r in records if r.get("poll_gap_ms") is not None and r["poll_gap_ms"] <= MAX_POLL_GAP_MS]
    out = {"records": len(records), "valid": len(valid), "excluded_after_a_silence": len(records) - len(valid)}
    if not valid:
        return {**out, "verdict": "no valid record yet"}
    lat = np.array([r["latency_ms"] for r in valid], dtype=float)
    q = lambda p: float(np.quantile(lat, p))  # noqa: E731
    out.update(latency_ms={"min": float(lat.min()), "p50": q(0.5), "p90": q(0.9), "max": float(lat.max())},
               share_within_3s=float((lat <= 3000).mean()), share_within_10s=float((lat <= 10_000).mean()),
               by_family={f: {"n": int(sum(r["family"] == f for r in valid)),
                              "p50_ms": float(np.median([r["latency_ms"] for r in valid if r["family"] == f]))}
                          for f in sorted({r["family"] for r in valid})})
    off = [r["seen_local_ms"] - r["server_date_ms"] for r in valid if r.get("server_date_ms") is not None]
    out["median_local_minus_server_clock_ms"] = float(np.median(off)) if off else None
    p90 = out["latency_ms"]["p90"]
    out["verdict"] = ("p90 <= 5 s: the precondition of the forward protocol is met" if p90 <= P90_GO_MS else
                      "p90 > 30 s: closed for a retail program (the capture is zero at 30 s)" if p90 > P90_CLOSED_MS else
                      "5 s < p90 <= 30 s: not enough (each second costs about 0.5 %); try a faster channel")
    if len(valid) < 20:
        out["verdict"] += f" [only {len(valid)} announcements: keep recording, at least 20]"
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m crypto.annreact.annwatch")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--interval", type=float, default=2.0)
    r.add_argument("--out", type=Path, default=DEFAULT_OUT)
    r.add_argument("--max-seconds", type=float, default=None)
    s = sub.add_parser("summary")
    s.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args(argv)
    if args.cmd == "run":
        return run(args.out, max(0.5, args.interval), args.max_seconds)
    path = args.out / "annwatch.jsonl"
    recs = [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []
    print(json.dumps(summarise(recs), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
