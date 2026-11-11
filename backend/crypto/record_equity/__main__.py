"""
CLI (from backend/):
  python -m crypto.record_equity run    [--map FILE | --symbols S ...] [--feed iex] [--out DIR] [--min-free-gb 5]
  python -m crypto.record_equity status [--dir DIR] [--window-min 10] [--json]

Records trades + quotes of the underlyings of the TradFi map (crypto/tradfi_map.json; every entry, confirmed or
not — recording is harmless, the analysis refuses unconfirmed ones) from the Alpaca market-data stream.
Keys: ALPACA_API_KEY_ID / ALPACA_API_SECRET_KEY from the environment or backend/.env (same as the Reader).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import signal
import sys
from pathlib import Path
from typing import Optional, Sequence

from .. import paths, tradfi_map
from ..record.status import collect, render
from . import alpaca, credentials
from .runner import EquityRecorder, EquityRecorderConfig


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m crypto.record_equity", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="record until SIGINT/SIGTERM (or a fatal stream error)")
    r.add_argument("--map", type=Path, default=None, help="TradFi map (default crypto/tradfi_map.json)")
    r.add_argument("--symbols", nargs="*", default=None, help="underlying tickers (override the map)")
    r.add_argument("--feed", default="iex", choices=sorted(alpaca.FEEDS))
    r.add_argument("--out", type=Path, default=None)
    r.add_argument("--min-free-gb", type=float, default=5.0)
    r.add_argument("--stale-s", type=float, default=300.0, help="reconnect after this silence inside a session")
    r.add_argument("--max-symbols", type=int, default=30, help="plan limit (free plan: 30, NOT VERIFIED)")
    s = sub.add_parser("status")
    s.add_argument("--dir", type=Path, default=None)
    s.add_argument("--window-min", type=int, default=10)
    s.add_argument("--json", action="store_true")
    return ap


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    root = (args.dir if args.cmd == "status" else args.out) or paths.record_equity_dir()
    if args.cmd == "status":
        st = collect(Path(root), window_min=args.window_min)
        state = Path(root) / "_meta" / "state.json"
        if state.exists():
            snap = json.loads(state.read_text())
            st["fatal"] = snap.get("fatal")
            st["symbols"] = snap.get("symbols")
        print(json.dumps(st, indent=2) if args.json else render(st) + (
            f"\nfatal             : {st.get('fatal')}" if st.get("fatal") else ""))
        return 0
    if args.symbols:
        syms = [x.upper() for x in args.symbols]
    else:
        m = tradfi_map.load(args.map)
        syms = sorted({u.symbol for u in m.values()})
        unconf = sorted(p for p, u in m.items() if not u.confirmed)
        if unconf:
            print(f"[record_equity] WARNING unconfirmed map entries (recorded anyway): {', '.join(unconf)}",
                  file=sys.stderr)
    try:
        creds = credentials.load()
    except credentials.MissingCredentials as exc:
        print(f"[record_equity] {exc}", file=sys.stderr)
        return 2
    cfg = EquityRecorderConfig(out_dir=Path(root), symbols=syms, feed=args.feed, min_free_gb=args.min_free_gb,
                               stale_s=args.stale_s, max_symbols=args.max_symbols)
    import websockets.asyncio.client as wsc  # websockets==16.0 is already pinned

    def connect(url: str):
        return wsc.connect(url, max_size=2**22, open_timeout=15, ping_interval=20, ping_timeout=20)

    try:
        rec = EquityRecorder(cfg, creds, connect=connect)
    except ValueError as exc:
        print(f"[record_equity] {exc}", file=sys.stderr)
        return 2

    async def runner() -> int:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
        print(f"[record_equity] {len(syms)} symbols ({', '.join(syms)}), feed {args.feed}, writing to {root}; "
              "Ctrl-C to stop; status: python -m crypto.record_equity status", file=sys.stderr)
        return await rec.run(stop)

    code = asyncio.run(runner())
    if rec.fatal:
        print(f"[record_equity] FATAL: {rec.fatal}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
