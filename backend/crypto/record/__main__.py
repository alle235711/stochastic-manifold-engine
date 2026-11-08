"""CLI: python -m crypto.record run|status"""

from __future__ import annotations

import argparse
import asyncio
import json
import signal
import sys
from pathlib import Path
from typing import Optional, Sequence

from .. import paths
from ..adapters import get_adapter
from .runner import DEFAULT_CHANNELS, DEFAULT_SPOT, DEFAULT_USDM, Recorder, RecorderConfig
from .status import collect, render


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m crypto.record", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="record until SIGINT/SIGTERM")
    r.add_argument("--exchange", default="binance")
    r.add_argument("--spot", nargs="*", default=list(DEFAULT_SPOT), help="spot symbols (empty = none)")
    r.add_argument("--usdm", nargs="*", default=list(DEFAULT_USDM), help="USDⓈ-M perp symbols (empty = none)")
    r.add_argument(
        "--spot-channels", nargs="+", default=list(DEFAULT_CHANNELS["spot"]), choices=["trades", "book", "depth"]
    )
    r.add_argument(
        "--usdm-channels",
        nargs="+",
        default=list(DEFAULT_CHANNELS["usdm"]),
        choices=["trades", "book", "depth", "mark", "liq"],
    )
    r.add_argument("--depth-levels", type=int, default=10, choices=[5, 10, 20])
    r.add_argument("--depth-interval-s", type=float, default=1.0)
    r.add_argument("--min-free-gb", type=float, default=5.0, help="stop writing below this free space")
    r.add_argument("--out", type=Path, default=None)
    r.add_argument("--stale-s", type=float, default=300.0)
    s = sub.add_parser("status")
    s.add_argument("--dir", type=Path, default=None)
    s.add_argument("--window-min", type=int, default=10)
    s.add_argument("--json", action="store_true")
    return ap


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "status":
        st = collect(args.dir or paths.record_dir(), window_min=args.window_min)
        print(json.dumps(st, indent=2) if args.json else render(st))
        return 0
    syms = {m: [s.upper() for s in v] for m, v in (("spot", args.spot), ("usdm", args.usdm)) if v}
    if not syms:
        print("no symbols given", file=sys.stderr)
        return 2
    cfg = RecorderConfig(
        out_dir=args.out or paths.record_dir(),
        exchange=args.exchange,
        symbols=syms,
        channels={"spot": args.spot_channels, "usdm": args.usdm_channels},
        depth_levels=args.depth_levels,
        depth_interval_s=args.depth_interval_s,
        min_free_gb=args.min_free_gb,
        stale_s=args.stale_s,
    )
    import websockets.asyncio.client as wsc  # websockets==16.0 is already pinned in requirements.txt

    def connect(url: str):
        return wsc.connect(url, max_size=2**22, open_timeout=15)

    rec = Recorder(cfg, get_adapter(args.exchange), connect=connect)

    async def runner() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
        print(
            f"[record] writing to {cfg.out_dir}; Ctrl-C to stop; status: python -m crypto.record status",
            file=sys.stderr,
        )
        await rec.run(stop)

    asyncio.run(runner())
    return 0


if __name__ == "__main__":
    sys.exit(main())
