"""`python -m crypto.record status`: rates, gaps and disk use from the event log and the files on disk."""

from __future__ import annotations

import json
import shutil
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List


def _read_events(path: Path) -> List[Dict[str, Any]]:
    out = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    return out


def dir_sizes(root: Path) -> Dict[str, int]:
    sizes: Counter = Counter()
    for f in root.rglob("*.ndjson.gz"):
        parts = f.relative_to(root).parts  # exchange/market/kind/day/file
        sizes[f"{parts[1]}/{parts[2]}"] += f.stat().st_size
    return dict(sizes)


def collect(root: Path, *, window_min: int = 10, now_ns: int | None = None) -> Dict[str, Any]:
    now_ns = now_ns or time.time_ns()
    events = _read_events(root / "_meta" / "events.jsonl")
    hbs = [e for e in events if e["type"] == "heartbeat"]
    recent = [e for e in hbs if e["ts_ns"] >= now_ns - window_min * 60 * 1e9]
    secs = sum(e["window_s"] for e in recent) or None
    rates = {}
    if secs:
        agg: Counter = Counter()
        for e in recent:
            agg.update(e["counts"])
        rates = {k: round(v / secs, 2) for k, v in sorted(agg.items())}
    gaps = [e for e in events if e["type"] == "gap"]
    day_ago = now_ns - 24 * 3600 * 1e9
    sizes = dir_sizes(root)
    total = sum(sizes.values())
    first_ns = min((e["ts_ns"] for e in events if e["type"] == "start"), default=None)
    span_h = (now_ns - first_ns) / 3.6e12 if first_ns else None
    du = shutil.disk_usage(root if root.exists() else root.parent)
    return {
        "dir": str(root),
        "events_logged": len(events),
        "last_heartbeat_age_s": (round((now_ns - hbs[-1]["ts_ns"]) / 1e9, 1) if hbs else None),
        "rates_per_s_last_window": rates,
        "window_min": window_min,
        "gaps_total": len(gaps),
        "gap_seconds_total": round(sum(g["duration_s"] for g in gaps), 1),
        "gaps_last_24h": sum(1 for g in gaps if g["end_ns"] >= day_ago),
        "last_gaps": [{k: g[k] for k in ("conn", "duration_s", "reason")} | {"end_ns": g["end_ns"]} for g in gaps[-3:]],
        "disconnects_last_24h": sum(1 for e in events if e["type"] == "disconnect" and e["ts_ns"] >= day_ago),
        "parse_errors_logged": sum(1 for e in events if e["type"] == "parse_error"),
        "disk_guard_trips": sum(1 for e in events if e["type"] == "disk_guard" and e.get("tripped")),
        "bytes_on_disk": total,
        "bytes_by_stream": sizes,
        "measured_gb_per_day": (round(total / 1e9 / (span_h / 24), 3) if span_h and span_h > 0.2 else None),
        "volume_free_gb": round(du.free / 1e9, 2),
        "volume_total_gb": round(du.total / 1e9, 2),
    }


def render(s: Dict[str, Any]) -> str:
    L = [
        f"recorder dir      : {s['dir']}",
        (
            f"last heartbeat    : {s['last_heartbeat_age_s']} s ago"
            if s["last_heartbeat_age_s"] is not None
            else "last heartbeat    : none (not running?)"
        ),
        f"rates (last {s['window_min']} min, records/s)",
    ]
    for k, v in s["rates_per_s_last_window"].items():
        L.append(f"    {k:<14} {v:>9}")
    L += [
        f"gaps              : {s['gaps_total']} total ({s['gap_seconds_total']} s), {s['gaps_last_24h']} in last 24 h; "
        f"disconnects last 24 h: {s['disconnects_last_24h']}",
        f"parse errors      : {s['parse_errors_logged']} logged samples",
        f"disk guard trips  : {s['disk_guard_trips']}",
        f"on disk           : {s['bytes_on_disk'] / 1e9:.3f} GB  "
        f"({', '.join(f'{k} {v / 1e6:.0f} MB' for k, v in s['bytes_by_stream'].items())})",
        f"measured          : {s['measured_gb_per_day']} GB/day (needs >12 min of history)",
        f"volume free       : {s['volume_free_gb']} GB of {s['volume_total_gb']} GB",
    ]
    for g in s["last_gaps"]:
        L.append(f"  last gap: {g['conn']} {g['duration_s']} s  ({g['reason']})")
    return "\n".join(L)
