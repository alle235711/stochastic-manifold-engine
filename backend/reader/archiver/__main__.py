"""CLI:  python -m reader.archiver run | backfill --from D --to D | status | check

run       start the archiver (stream + REST + EDGAR) until SIGTERM/SIGINT
backfill  fetch Alpaca news for [from, to] over REST (dates are UTC days) and store them
status    per-source state read from the database (read only)
check     integrity check of the raw archive (read only; exit 2 on errors)
Secrets come ONLY from the environment (ALPACA_API_KEY_ID, ALPACA_API_SECRET_KEY,
READER_EDGAR_USER_AGENT); they are never printed or logged.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import signal
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional

from ..config import install_redaction, load_config, load_secrets, resolve_db_path, source_status
from ..timeutil import iso_utc, parse_utc, to_new_york, utc_now
from .check import exit_code, run_check
from .service import Archiver
from .store import NewsStore

log = logging.getLogger("reader.archiver")


def _day(text: str, end: bool) -> datetime:
    """YYYY-MM-DD (UTC day; end -> end of that day) or a full ISO instant with offset."""
    if len(text) == 10:
        d = datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        return d + timedelta(days=1) - timedelta(seconds=1) if end else d
    return parse_utc(text)


def _setup_logging(level: str) -> None:
    logging.basicConfig(level=getattr(logging, level.upper(), logging.INFO), stream=sys.stderr,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("websockets").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # httpx logs full request URLs


def _fmt_age(ts: Optional[str], now: datetime) -> str:
    if not ts:
        return "never"
    secs = int((now - parse_utc(ts)).total_seconds())
    return f"{ts} ({to_new_york(ts):%Y-%m-%d %H:%M %Z}; {secs}s ago)"


def cmd_status(args, cfg, secrets, db: Path) -> int:
    status = source_status(cfg, secrets)
    if not db.exists():
        print(f"no database at {db} (the archiver has not run yet)")
        for name, (ok, why) in status.items():
            print(f"  {name}: {'enabled' if ok else 'DISABLED'} ({why}) [per this shell's environment]")
        return 0
    store = NewsStore(db, readonly=True)
    now = utc_now()
    out = {"db": str(db), "now": iso_utc(now), "sources": {}}
    for name, (ok, why) in status.items():
        out["sources"][name] = {"configured": ok, "reason": why, **store.source_summary(name),
                                "recent_events": store.recent_events(name, 5)}
    out["gaps_with_loss"] = [g for g in store.recent_gaps(50) if g["new_items"] > 0][:10]
    out["gaps_not_filled"] = [g for g in store.recent_gaps(50) if g["status"] in ("partial", "failed")][:10]
    if args.json:
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0
    print(f"database: {db}\nnow:      {out['now']}")
    for name, s in out["sources"].items():
        print(f"\n[{name}] {'enabled' if s['configured'] else 'DISABLED'} in this environment ({s['reason']})")
        print(f"  items: {s['items']}   revisions: {s['revisions']}   gap windows: {s['gaps']} "
              f"(not filled: {s['gaps_not_filled']})")
        print(f"  last source timestamp : {_fmt_age(s['last_source_timestamp'], now)}")
        print(f"  last receive timestamp: {_fmt_age(s['last_receive_timestamp'], now)}")
        for ev in s["recent_events"]:
            print(f"  event {ev['ts_utc']}  {ev['event']}  {json.dumps(ev['detail'], ensure_ascii=False)[:100]}")
    if out["gaps_with_loss"]:
        print("\ngaps where the stream missed items (recovered by REST):")
        for g in out["gaps_with_loss"]:
            print(f"  {g['source']} {g['gap_start_utc']} -> {g['gap_end_utc']} "
                  f"new={g['new_items']} reason={g['reason']}")
    return 0


def cmd_check(args, cfg, secrets, db: Path) -> int:
    if not db.exists():
        print(f"no database at {db}")
        return 2
    store = NewsStore(db, readonly=True)
    enabled = [n for n, (ok, _) in source_status(cfg, secrets).items() if ok] if args.expect_configured else None
    report = run_check(store, utc_now(), max_age_hours=args.max_age_hours, enabled_sources=enabled)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(f"integrity check {report['checked_at']}: {report['rows_checked']} rows, "
              f"{report['errors']} errors, {report['warnings']} warnings")
        for x in report["findings"]:
            print(f"  {x['level']:5} {x['code']}: {x['message']}")
        if report["items_per_ny_day"]:
            print("  items per New York day: " + ", ".join(f"{d}={n}" for d, n in report["items_per_ny_day"].items()))
    return exit_code(report, args.strict)


def cmd_run(args, cfg, secrets, db: Path) -> int:
    store = NewsStore(db)
    archiver = Archiver(cfg, secrets, store)
    for name, (ok, why) in archiver.status.items():
        log.info("source %s: %s (%s)", name, "enabled" if ok else "DISABLED", why)

    async def main() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
        await archiver.run(stop)

    asyncio.run(main())
    store.close()
    return 0


def cmd_backfill(args, cfg, secrets, db: Path) -> int:
    start, end = _day(args.from_, False), _day(args.to, True)
    if end <= start:
        print("--to must be after --from", file=sys.stderr)
        return 2
    store = NewsStore(db)
    archiver = Archiver(cfg, secrets, store)
    if archiver.alpaca is None:
        print(f"backfill needs Alpaca credentials: {archiver.status['alpaca_news'][1]}", file=sys.stderr)
        return 2
    res = asyncio.run(archiver.backfill(start, end))
    tail = f" error={res.error}" if res.error else ""
    print(f"backfill {iso_utc(start)} -> {iso_utc(end)}: fetched={res.fetched} new={res.new_items} "
          f"revisions={res.revisions} pages={res.pages} complete={res.complete}{tail}")
    store.close()
    return 0 if res.complete else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m reader.archiver", description=__doc__.split("\n")[0])
    p.add_argument("--config", help="path of reader_config.json (default: READER_CONFIG or the packaged file)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run", help="run until SIGTERM")
    b = sub.add_parser("backfill", help="REST backfill of Alpaca news")
    b.add_argument("--from", dest="from_", required=True, help="YYYY-MM-DD (UTC) or ISO instant")
    b.add_argument("--to", required=True, help="YYYY-MM-DD (UTC, inclusive) or ISO instant")
    s = sub.add_parser("status", help="state of each source (read only)")
    s.add_argument("--json", action="store_true")
    c = sub.add_parser("check", help="integrity check (read only)")
    c.add_argument("--json", action="store_true")
    c.add_argument("--strict", action="store_true", help="exit 1 on warnings")
    c.add_argument("--max-age-hours", type=float, default=12.0)
    c.add_argument("--expect-configured", action="store_true",
                   help="only check the sources enabled in the current environment")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = load_config(Path(args.config) if args.config else None)
    secrets = load_secrets(cfg)
    install_redaction(secrets)
    _setup_logging(cfg.log_level)
    db = resolve_db_path(cfg)
    handler = {"run": cmd_run, "backfill": cmd_backfill, "status": cmd_status, "check": cmd_check}[args.cmd]
    return handler(args, cfg, secrets, db)


if __name__ == "__main__":
    sys.exit(main())
