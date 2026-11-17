"""annwatch - how many seconds after `releaseDate` does a program of yours SEE a Binance announcement? (NO prices.)

Why: C1 (docs/crypto/ANNOUNCEMENTS.md) holds for an entry 2-3 s after the publication; every second of delay costs
about 0.5 % and at 30 s the capture is zero. This recorder measures the one quantity that decides whether the trade is
within reach: latency = (local time at which a new announcement first appears in the public list) - releaseDate.

It polls the public announcement list (GET, no key), one request per catalogue and cycle, rotating pageSize over the
values the endpoint accepts (each value is a different cache entry of the CDN), and appends one JSON line per NEW
announcement:
    seen_local_ms, release_ms, latency_ms, catalog, id, family, page_size, age, x_cache, server_date_ms, poll_gap_ms
Baseline: one request per catalogue with pageSize 50 (the largest page) before the rotation starts; those
announcements are never recorded. Each turn asks, per catalogue, for the pageSize whose cached copy expires first
(expiry = receive time + 120 s - `age`), not a fixed rotation: a fixed rotation over 8 keys polled every 5 s refreshes
them in a 40-second block and leaves 80 s of every 120 s without a fresh copy. Afterwards an announcement is NEW only if its id was never seen AND its releaseDate is
later than the baseline minus 10 minutes (an old article that scrolls into a page is not a new announcement). No title
is stored, only the family label (FL, SL, AD, DL, ALPHA_FUT, OTHER) from the title rules of docs/research/direction_3.
It never requests a price or any market data. After a 403 / 418 / 429 it waits 60 s, then 120 s; a third refusal in a
row on the same catalogue stops it. Five 400 answers in a row (a parameter the endpoint no longer accepts) stop it too.

Measured on the live endpoint on 2026-11-17 (one probe of about two minutes from the sandbox; docs/crypto/ANNOUNCEMENTS.md
section 11.2): only pageSize in {1, 2, 3, 5, 10, 15, 20, 50} is accepted (any other value -> HTTP 400; 3 returns 20
articles); answers are CloudFront copies with a time to live of about 120 s (header `age` up to 114 s); about 120
requests in two minutes were answered by 429. Hence the default interval of 5 s per cycle (2 requests).

Run it on your own computer, clock synchronised (NTP), from `backend/`:
    python -m crypto.annreact.annwatch run [--interval 5.0] [--out DIR] [--max-seconds N]
    python -m crypto.annreact.annwatch summary [--out DIR]
    python -m crypto.annreact.annwatch probe [--seconds 120] [--out DIR]    # endpoint check: format, cache, rotation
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
PAGE_SIZES = (1, 2, 3, 5, 10, 15, 20, 50)    # the only values accepted on 2026-11-17 (others: HTTP 400)
STOP_STATUSES = (403, 418, 429)
MAX_STRIKES = 3
BACKOFF_S = (60.0, 120.0)               # wait after the 1st and the 2nd refusal in a row
MAX_BAD_REQUESTS = 5                    # consecutive HTTP 400: the request format is no longer accepted
DEFAULT_INTERVAL_S = 5.0
CDN_TTL_S = 120.0                       # measured 2026-11-17: each cached answer is refreshed about every 120 s
MAX_POLL_GAP_MS = 10_000                # a record seen after a longer silence of the watcher is not a latency measure
BASELINE_PAGE_SIZE = 50
NEW_MARGIN_MS = 600_000                 # new = unseen id AND releaseDate > baseline - 10 min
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


def _age_s(value) -> Optional[float]:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class Watcher:
    def __init__(self, client: httpx.Client, clock: Callable[[], float] = time.time, keep_diag: bool = False,
                 sleep: Callable[[float], None] = time.sleep):
        self.client, self.clock, self.keep_diag, self.sleep = client, clock, keep_diag, sleep
        self.bad_requests = 0
        # expected local time (s) at which the CDN copy of each (catalogue, pageSize) expires; None = never seen
        self.fresh_until: Dict[int, Dict[int, Optional[float]]] = {c: {k: None for k in PAGE_SIZES} for c in CATALOGS}
        self.seen: Dict[int, set] = {c: set() for c in CATALOGS}
        self.baseline_ms: Dict[int, Optional[int]] = {c: None for c in CATALOGS}
        self.last_ok_ms: Dict[int, Optional[int]] = {c: None for c in CATALOGS}
        self.cycle: Dict[int, int] = {c: 0 for c in CATALOGS}       # rotation position, per catalogue
        self.strikes: Dict[int, int] = {c: 0 for c in CATALOGS}     # consecutive refusals, per catalogue
        self.counts = {"polls": 0, "ok": 0, "errors": 0, "new": 0, "ignored_old": 0}
        self.diag: List[dict] = []

    def _note(self, **kw) -> None:
        if self.keep_diag:
            self.diag.append(kw)

    def poll_catalog(self, catalog: int) -> List[dict]:
        baseline = self.baseline_ms[catalog] is None
        k = BASELINE_PAGE_SIZE if baseline else self.next_page_size(catalog)
        if not baseline:
            self.cycle[catalog] += 1
        self.counts["polls"] += 1
        t_req = self.clock()
        try:
            r = self.client.get(URL, params={"type": 1, "catalogId": catalog, "pageNo": 1, "pageSize": k})
        except httpx.HTTPError as exc:
            self.counts["errors"] += 1
            self._note(catalog=catalog, page_size=k, status=None, error=type(exc).__name__)
            return []
        now_ms = int(self.clock() * 1000)
        diag = {"catalog": catalog, "page_size": k, "status": r.status_code, "local_ms": now_ms,
                "elapsed_ms": int(now_ms - t_req * 1000), "age": r.headers.get("age"), "x_cache": r.headers.get("x-cache"),
                "cache_control": r.headers.get("cache-control"), "server_date_ms": _server_date_ms(r.headers.get("date")),
                "baseline": baseline}
        if r.status_code in STOP_STATUSES:
            self._note(**diag)
            self.strikes[catalog] += 1
            if self.strikes[catalog] >= MAX_STRIKES:
                raise Blocked(f"HTTP {r.status_code} three times in a row")
            self.sleep(BACKOFF_S[min(self.strikes[catalog], len(BACKOFF_S)) - 1])
            return []
        if r.status_code == 400:
            self.counts["errors"] += 1
            self._note(**diag)
            self.bad_requests += 1
            if self.bad_requests >= MAX_BAD_REQUESTS:
                raise Blocked("HTTP 400 five times in a row: the endpoint no longer accepts this request")
            return []
        if r.status_code != 200:
            self.counts["errors"] += 1
            self._note(**diag)
            return []
        self.strikes[catalog] = 0
        self.bad_requests = 0
        age = _age_s(r.headers.get("age"))
        if k in self.fresh_until[catalog]:
            self.fresh_until[catalog][k] = now_ms / 1000 + CDN_TTL_S - (age if age is not None else 0.0)
        try:
            payload = r.json()
            arts = parse_articles(payload)
        except ValueError:
            self.counts["errors"] += 1
            self._note(**diag, error="not json")
            return []
        self.counts["ok"] += 1
        rel = [a["release_ms"] for a in arts]
        raw = [a for c in ((payload or {}).get("data") or {}).get("catalogs") or [] for a in c.get("articles") or []] \
            if isinstance(payload, dict) else []
        self._note(**diag, n_articles=len(arts), n_raw=len(raw), top_id=arts[0]["id"] if arts else None,
                   top_release_ms=rel[0] if rel else None, max_release_ms=max(rel) if rel else None,
                   min_release_ms=min(rel) if rel else None, sorted_desc=bool(all(x >= y for x, y in zip(rel, rel[1:]))),
                   article_fields=sorted(raw[0].keys()) if raw and isinstance(raw[0], dict) else None,
                   unseen=sum(a["id"] not in self.seen[catalog] for a in arts))
        prev, self.last_ok_ms[catalog] = self.last_ok_ms[catalog], now_ms
        new = [a for a in arts if a["id"] not in self.seen[catalog]]
        self.seen[catalog].update(a["id"] for a in arts)
        if baseline:
            if arts:
                self.baseline_ms[catalog] = now_ms
            return []
        out = []
        for a in new:
            if a["release_ms"] <= self.baseline_ms[catalog] - NEW_MARGIN_MS:
                self.counts["ignored_old"] += 1         # an old article that scrolled into the page: not an announcement
                continue
            out.append({"seen_local_ms": now_ms, "release_ms": a["release_ms"], "latency_ms": now_ms - a["release_ms"],
                        "catalog": catalog, "id": a["id"], "family": family(a["title"], catalog), "page_size": k,
                        "age": r.headers.get("age"), "x_cache": r.headers.get("x-cache"),
                        "server_date_ms": _server_date_ms(r.headers.get("date")),
                        "poll_gap_ms": None if prev is None else now_ms - prev})
        self.counts["new"] += len(out)
        return out

    def next_page_size(self, catalog: int) -> int:
        """The key whose cached copy expires first (a never-seen key first, in PAGE_SIZES order). A copy that has
        expired is refreshed from the origin by our request, so the freshest view of the list is the one asked for
        just after an expiry; with K keys spread over the TTL a new article is visible within about TTL / K."""
        fu = self.fresh_until[catalog]
        return min(PAGE_SIZES, key=lambda k: (fu[k] is not None, fu[k] or 0.0, PAGE_SIZES.index(k)))

    def poll_once(self) -> List[dict]:
        out = []
        for c in CATALOGS:
            out += self.poll_catalog(c)
        return out


def probe_summary(diag: List[dict]) -> dict:
    """Pure: what the endpoint did during a probe (format, page sizes, cache). No title, no article content."""
    ok = [d for d in diag if d.get("status") == 200 and "n_articles" in d]
    rot = [d for d in ok if not d.get("baseline") and d.get("phase", "rotation") == "rotation"]
    out = {"requests": len(diag), "status_counts": {}, "ok": len(ok)}
    for d in diag:
        key = str(d.get("status") if d.get("status") is not None else d.get("error"))
        out["status_counts"][key] = out["status_counts"].get(key, 0) + 1
    if not ok:
        return out
    ages = [a for a in (_age_s(d.get("age")) for d in rot) if a is not None]
    out.update(
        article_fields=sorted({k for d in ok for k in d.get("article_fields") or []}),
        parsed_equals_raw=bool(all(d["n_articles"] == d["n_raw"] for d in ok)),
        page_size_respected_share=float(np.mean([d["n_articles"] == d["page_size"] for d in ok])),
        page_sizes_tried=sorted({d["page_size"] for d in ok}),
        page_sizes_not_respected=sorted({d["page_size"] for d in ok if d["n_articles"] != d["page_size"]}),
        sorted_by_release_desc_share=float(np.mean([bool(d["sorted_desc"]) for d in ok])),
        top_is_latest_share=float(np.mean([d["top_release_ms"] == d["max_release_ms"] for d in ok if d["n_articles"]])),
        x_cache_counts={}, cache_control=sorted({str(d.get("cache_control")) for d in ok}),
        age_header_present_share=float(np.mean([d.get("age") is not None for d in rot])) if rot else None,
        age_s=({"p50": float(np.quantile(ages, 0.5)), "p90": float(np.quantile(ages, 0.9)), "max": float(max(ages))} if ages else None),
        elapsed_ms={"p50": float(np.median([d["elapsed_ms"] for d in ok])), "p90": float(np.quantile([d["elapsed_ms"] for d in ok], 0.9))},
        distinct_top_ids_per_catalog={str(c): len({d["top_id"] for d in ok if d["catalog"] == c}) for c in CATALOGS},
        newest_release_age_s_per_catalog={str(c): float(min((d["local_ms"] - d["max_release_ms"]) / 1000 for d in ok if d["catalog"] == c))
                                          for c in CATALOGS if any(d["catalog"] == c for d in ok)})
    for d in rot:
        k = str(d.get("x_cache"))
        out["x_cache_counts"][k] = out["x_cache_counts"].get(k, 0) + 1
    off = [d["local_ms"] - d["server_date_ms"] - 1000 * (_age_s(d.get("age")) or 0.0) for d in ok if d.get("server_date_ms") is not None]
    out["median_local_minus_server_clock_ms_age_corrected"] = float(np.median(off)) if off else None
    burst = [d for d in ok if d.get("phase") == "burst"]
    if burst:
        b_age = [_age_s(d.get("age")) for d in burst]
        out["burst_same_key"] = {"requests": len(burst), "x_cache": [str(d.get("x_cache"))[:4] for d in burst],
                                 "age_s": b_age, "max_age_s": max([a for a in b_age if a is not None], default=None)}
    return out


def probe(out_dir: Path, seconds: float, interval: float, burst: int = 0) -> int:
    """Short live check of the endpoint: runs the real Watcher (baseline + rotation), then `burst` requests of ONE cache
    key one second apart (how long does the CDN keep an answer?), then one request with an unknown parameter."""
    out_dir.mkdir(parents=True, exist_ok=True)
    client = httpx.Client(timeout=10, headers={"User-Agent": "Mozilla/5.0 (research; public data)"})
    w = Watcher(client, keep_diag=True, sleep=lambda s: None)     # a probe never waits: it stops at the 3rd refusal
    news, code = [], 0
    try:
        t_end = time.time() + seconds
        while time.time() < t_end:
            t_cycle = time.time()
            n0 = len(w.diag)
            news += w.poll_once()
            for d in w.diag[n0:]:
                d["phase"] = "rotation"
            time.sleep(max(0.0, interval - (time.time() - t_cycle)))
        for _ in range(burst):                                  # burst: the same key (catalogue 48, pageSize 1) every second
            w.cycle[CATALOGS[0]] = 0
            n0 = len(w.diag)
            news += w.poll_catalog(CATALOGS[0])
            for d in w.diag[n0:]:
                d["phase"] = "burst"
            time.sleep(1.0)
        r = client.get(URL, params={"type": 1, "catalogId": CATALOGS[0], "pageNo": 1, "pageSize": 1, "nocache": int(time.time())})
        unknown_param_status = r.status_code
    except Blocked as exc:
        print(f"annwatch probe: stopped ({exc})", file=sys.stderr)
        unknown_param_status, code = None, 3
    finally:
        client.close()
    res = probe_summary(w.diag)
    res.update(unknown_parameter_status=unknown_param_status, watcher_counts=w.counts, new_records_during_probe=len(news),
               new_records=[{k: v for k, v in n.items()} for n in news])
    (out_dir / "annwatch_probe_diag.jsonl").write_text("".join(json.dumps(d, sort_keys=True) + "\n" for d in w.diag))
    (out_dir / "annwatch_probe_summary.json").write_text(json.dumps(res, indent=1, sort_keys=True))
    print(json.dumps(res, indent=1, sort_keys=True))
    return code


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
    ages = [a for a in (_age_s(r.get("age")) for r in valid) if a is not None]
    out["cdn_age_s"] = {"share_with_age": len(ages) / len(valid), "p50": float(np.median(ages)) if ages else None,
                        "p90": float(np.quantile(ages, 0.9)) if ages else None}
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
    r.add_argument("--interval", type=float, default=DEFAULT_INTERVAL_S)
    r.add_argument("--out", type=Path, default=DEFAULT_OUT)
    r.add_argument("--max-seconds", type=float, default=None)
    s = sub.add_parser("summary")
    s.add_argument("--out", type=Path, default=DEFAULT_OUT)
    pr = sub.add_parser("probe")
    pr.add_argument("--seconds", type=float, default=120.0)
    pr.add_argument("--interval", type=float, default=DEFAULT_INTERVAL_S)
    pr.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args(argv)
    if args.cmd == "run":
        return run(args.out, max(2.0, args.interval), args.max_seconds)
    if args.cmd == "probe":
        return probe(args.out, min(args.seconds, 600.0), max(2.0, args.interval))
    path = args.out / "annwatch.jsonl"
    recs = [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []
    print(json.dumps(summarise(recs), indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
