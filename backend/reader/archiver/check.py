"""Integrity check of the raw archive (``python -m reader.archiver check``).

Read-only. Exit status: 0 = ok, 2 = at least one ERROR; with ``--strict`` 1 = only
warnings. Run it once a day (docs/reader/OPERATIONS.md)."""

from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from ..timeutil import iso_utc, ny_session_date, parse_utc
from . import alpaca_news, edgar
from .store import NewsStore

REHASH = {alpaca_news.SOURCE: alpaca_news.rehash_raw, edgar.SOURCE: edgar.rehash_raw}


@dataclass
class Finding:
    level: str  # ERROR | WARN | INFO
    code: str
    message: str


def run_check(store: NewsStore, now: datetime, *, max_age_hours: float = 12.0, skew_s: float = 120.0,
              days: int = 7, enabled_sources: Optional[List[str]] = None) -> Dict[str, Any]:
    f: List[Finding] = []
    con = store.raw_connection()
    res = con.execute("PRAGMA integrity_check").fetchall()
    if [r[0] for r in res] != ["ok"]:
        f.append(Finding("ERROR", "sqlite_integrity", "; ".join(str(r[0]) for r in res)[:500]))
    for name, present in store.triggers_present().items():
        if not present:
            f.append(Finding("ERROR", "trigger_missing", f"append-only trigger {name} is missing"))

    rows = bad_hash = bad_json = nonok_ts = future = 0
    per_day: Dict[str, int] = {}
    for r in store.iter_raw():
        rows += 1
        try:
            rehash = REHASH.get(r["source"])
            if rehash is not None and rehash(r["raw_json"]) != r["content_hash"]:
                bad_hash += 1
        except (ValueError, KeyError, TypeError):
            bad_json += 1
        if r["ts_status"] != "ok":
            nonok_ts += 1
        else:
            if r["source_timestamp"] > r["receive_timestamp"] and \
               (parse_utc(r["source_timestamp"]) - parse_utc(r["receive_timestamp"])).total_seconds() > skew_s:
                future += 1
            per_day[ny_session_date(r["source_timestamp"])] = per_day.get(ny_session_date(r["source_timestamp"]), 0) + 1
    if bad_json:
        f.append(Finding("ERROR", "raw_json_unreadable", f"{bad_json} rows with unreadable raw_json"))
    if bad_hash:
        f.append(Finding("ERROR", "hash_mismatch", f"{bad_hash} rows: content_hash != recomputed hash"))
    if nonok_ts:
        f.append(Finding("WARN", "timestamp_status", f"{nonok_ts} rows with ts_status != ok (missing/invalid/naive)"))
    if future:
        f.append(Finding("WARN", "source_ahead_of_receive",
                         f"{future} rows with source timestamp > {skew_s:.0f}s after receive time"))

    for src in enabled_sources or sorted({r["source"] for r in store._all("SELECT DISTINCT source FROM news_raw")}):
        s = store.source_summary(src)
        last_rx = s["last_receive_timestamp"]
        if last_rx is None:
            f.append(Finding("WARN", "no_items", f"{src}: no items stored yet"))
        elif parse_utc(last_rx) < now - timedelta(hours=max_age_hours):
            f.append(Finding("WARN", "stale", f"{src}: last item received {last_rx} (> {max_age_hours:g} h ago)"))
        alive = store.last_activity(src)
        if alive is None or parse_utc(alive) < now - timedelta(minutes=20):
            f.append(Finding("WARN", "process_silent",
                             f"{src}: no sign of life since {alive or 'never'} (> 20 min): is the service running?"))

    bad_gaps = store._all("SELECT * FROM gaps WHERE status IN ('partial','failed') ORDER BY id DESC LIMIT 20")
    for g in bad_gaps:
        f.append(Finding("WARN", "gap_not_filled", f"{g['source']} gap {g['gap_start_utc']} -> {g['gap_end_utc']} "
                                                   f"status={g['status']} reason={g['reason']}"))
    lost = store._one("SELECT COALESCE(SUM(new_items),0) AS n FROM gaps WHERE reason IN "
                      "('reconnect','safety_poll_found_missing','first_run')")["n"]
    if lost:
        f.append(Finding("INFO", "stream_loss_recovered", f"{lost} items missed by the stream, recovered by REST"))
    errors = sum(1 for x in f if x.level == "ERROR")
    warns = sum(1 for x in f if x.level == "WARN")
    recent_days = sorted(per_day)[-days:]
    return {"checked_at": iso_utc(now), "rows_checked": rows, "errors": errors, "warnings": warns,
            "items_per_ny_day": {d: per_day[d] for d in recent_days},
            "findings": [asdict(x) for x in f]}


def exit_code(report: Dict[str, Any], strict: bool = False) -> int:
    if report["errors"]:
        return 2
    if strict and report["warnings"]:
        return 1
    return 0
