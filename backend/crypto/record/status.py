"""`python -m crypto.record status`: rates, gaps and disk use from the event log and the files on disk."""

from __future__ import annotations

import json
import shutil
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

from .writer import iter_records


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


def stream_gb_per_day(root: Path) -> Dict[str, Optional[float]]:
    """GB/day per `market/kind`, averaged over the period the files cover (first record -> last write); None when
    that period is shorter than 12 min. Downtime inside the period lowers the figure, so it is a floor."""
    out: Dict[str, Optional[float]] = {}
    for kdir in sorted(root.glob("*/*/*")):
        files = sorted(kdir.rglob("*.ndjson.gz"))
        if not files or not kdir.is_dir() or kdir.parent.parent.name.startswith("_"):
            continue
        first = next(iter_records(files[0]), None)
        if first is None:
            out[f"{kdir.parent.name}/{kdir.name}"] = None
            continue
        total = sum(f.stat().st_size for f in files)
        span_s = max(f.stat().st_mtime for f in files) - first["rx"] / 1e9
        out[f"{kdir.parent.name}/{kdir.name}"] = round(total / 1e9 / (span_s / 86400), 3) if span_s > 720 else None
    return out


def _read_state(root: Path) -> Optional[Dict[str, Any]]:
    try:
        return json.loads((root / "_meta" / "state.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def channel_table(root: Path, events: List[Dict[str, Any]], now_ns: int) -> Dict[str, Any]:
    """Every REQUESTED channel with its message count (0 is shown) + the warnings. Source: state.json (written by the
    running recorder at every heartbeat); without it only the requested list of the last `start` event."""
    state = _read_state(root)
    starts = [e for e in events if e["type"] == "start"]
    warnings: List[str] = []
    channels: Dict[str, Dict[str, Any]] = {}
    state_age = None
    if state and state.get("channels"):
        channels = state["channels"]
        state_age = round((now_ns - state["now_ns"]) / 1e9, 1)
        hb = max((e.get("window_s", 60) for e in events if e["type"] == "heartbeat"), default=60)
        if state_age > 3 * hb:
            warnings.append(f"channel counts are {state_age:.0f} s old: the recorder is not running (or is stuck)")
        for key, c in channels.items():
            if c.get("silent"):
                q = (c.get("quiet_s") or 0) / 60
                if c.get("expected_quiet"):
                    warnings.append(
                        f"{key}: {c['received']} messages, silent for {q:.0f} min (can be normal: no liquidation)"
                    )
                else:
                    warnings.append(
                        f"{key}: {c['received']} MESSAGES, silent for {q:.0f} min although subscribed "
                        f"({c['streams']} streams) — run `python -m crypto.record probe-ws`"
                    )
    elif starts and starts[-1].get("channels"):
        channels = {k: {"streams": n, "received": None} for k, n in starts[-1]["channels"].items()}
        warnings.append("no state.json yet: counts unknown (recorder not running or first heartbeat pending)")
    return {"channels": channels, "channel_state_age_s": state_age, "warnings": warnings}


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
    ch = channel_table(root, events, now_ns)
    by_conn: Dict[str, Dict[str, Any]] = {}
    for e in events:
        if e["type"] == "disconnect" and e["ts_ns"] >= day_ago:
            c = by_conn.setdefault(e.get("conn", "?"), {"n": 0, "planned": 0, "last_reason": None})
            c["n"] += 1
            c["planned"] += 1 if e.get("planned") else 0
            c["last_reason"] = e.get("reason")
    return {
        **ch,
        "gb_per_day_by_stream": stream_gb_per_day(root) if root.exists() else {},
        "disconnects_by_conn_24h": by_conn,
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
    if s.get("warnings"):
        L += [f"!! {w}" for w in s["warnings"]]
    L.append("channels requested (messages delivered by the server since the recorder started; 0 is shown)")
    for key, c in s.get("channels", {}).items():
        n = "n/d" if c.get("received") is None else f"{c['received']:,}"
        extra = ""
        if c.get("received") is not None:
            extra = f"  records {c.get('records', 0):,}" + (
                f", unrecognised {c['unrecognised']:,}" if c.get("unrecognised") else ""
            )
            if c.get("received") == 0:
                extra += "   <-- 0 messaggi"
        L.append(f"    {key:<14} {c['streams']:>3} streams  {n:>14} msgs{extra}")
    L += [
        f"gaps              : {s['gaps_total']} total ({s['gap_seconds_total']} s), {s['gaps_last_24h']} in last 24 h; "
        f"disconnects last 24 h: {s['disconnects_last_24h']}",
        f"parse errors      : {s['parse_errors_logged']} logged samples",
        f"disk guard trips  : {s['disk_guard_trips']}",
        f"on disk           : {s['bytes_on_disk'] / 1e9:.3f} GB  "
        f"({', '.join(f'{k} {v / 1e6:.0f} MB' for k, v in s['bytes_by_stream'].items())})",
        f"measured          : {s['measured_gb_per_day']} GB/day (needs >12 min of history)",
        "per channel GB/day: "
        + (
            ", ".join(f"{k} {v}" if v is not None else f"{k} n/d" for k, v in s["gb_per_day_by_stream"].items())
            or "n/d"
        )
        + "  (average over the period each channel's files cover; floor if the recorder was down)",
        f"volume free       : {s['volume_free_gb']} GB of {s['volume_total_gb']} GB",
    ]
    for cid, c in sorted(s.get("disconnects_by_conn_24h", {}).items()):
        L.append(f"  disconnects 24 h {cid}: {c['n']} ({c['planned']} planned); last: {c['last_reason']}")
    for g in s["last_gaps"]:
        L.append(f"  last gap: {g['conn']} {g['duration_s']} s  ({g['reason']})")
    return "\n".join(L)
