"""CLI: python -m crypto.record run|status|probe-ws"""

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

USDM_CHANNELS = ["trades", "book", "depth", "mark", "liq"]


def make_connect():
    """The one websocket client configuration used by the recorder and by `probe-ws`.

    websockets 16 defaults kept on purpose: ping_interval=20 s / ping_timeout=20 s (the client keepalive; Binance
    answers client pings and only needs a pong to ITS pings, which the library sends by itself) and close_timeout=10 s.
    `max_queue` is raised from 16 to 4096 messages so that a short stall of the consumer cannot pause the socket reads
    (a paused reader also stops answering the server's pings and lets the receive buffer fill).
    """
    import websockets.asyncio.client as wsc  # websockets==16.0 is already pinned in requirements.txt

    def connect(url: str):
        return wsc.connect(url, max_size=2**22, max_queue=4096, open_timeout=15)

    return connect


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
    r.add_argument("--usdm-channels", nargs="+", default=list(DEFAULT_CHANNELS["usdm"]), choices=USDM_CHANNELS)
    r.add_argument(
        "--usdm-subscribe",
        choices=["message", "url"],
        default="message",
        help="message (default, as the official SDK): connect to /<route>/stream and send SUBSCRIBE; "
        "url: streams in the URL",
    )
    r.add_argument(
        "--usdm-routing",
        choices=["split", "legacy"],
        default="split",
        help="split (default): /public + /market connections; legacy: the old single un-routed URL (known to deliver "
        "only bookTicker/depth)",
    )
    r.add_argument("--usdm-ws-base", default=None, help="override wss://fstream.binance.com")
    r.add_argument(
        "--silent-warn-min", type=float, default=5.0, help="warn when a requested channel delivers nothing this long"
    )
    r.add_argument("--depth-levels", type=int, default=10, choices=[5, 10, 20])
    r.add_argument("--depth-interval-s", type=float, default=1.0)
    r.add_argument("--min-free-gb", type=float, default=5.0, help="stop writing below this free space")
    r.add_argument("--out", type=Path, default=None)
    r.add_argument("--stale-s", type=float, default=300.0)
    pw = sub.add_parser(
        "probe-ws",
        help="look at the live websocket for N seconds with the recorder's URLs/streams and report per stream",
    )
    pw.add_argument("--exchange", default="binance")
    pw.add_argument("--usdm", nargs="*", default=[], help="USDⓈ-M perp symbols")
    pw.add_argument("--spot", nargs="*", default=[], help="spot symbols (optional)")
    pw.add_argument("--usdm-channels", nargs="+", default=list(DEFAULT_CHANNELS["usdm"]), choices=USDM_CHANNELS)
    pw.add_argument(
        "--spot-channels", nargs="+", default=list(DEFAULT_CHANNELS["spot"]), choices=["trades", "book", "depth"]
    )
    pw.add_argument("--seconds", type=float, default=30.0)
    pw.add_argument("--mode", choices=["message", "url", "both"], default="both")
    pw.add_argument(
        "--legacy", action="store_true", help="also try the old un-routed URL (control: reproduces the bug)"
    )
    pw.add_argument("--usdm-ws-base", default=None)
    pw.add_argument("--depth-levels", type=int, default=10, choices=[5, 10, 20])
    pw.add_argument("--raw-chars", type=int, default=200, help="truncate each first raw message to this many chars")
    pw.add_argument("--json", action="store_true")
    s = sub.add_parser("status")
    s.add_argument("--dir", type=Path, default=None)
    s.add_argument("--window-min", type=int, default=10)
    s.add_argument("--json", action="store_true")
    return ap


def _adapter(args):
    adapter = get_adapter(args.exchange)
    if getattr(args, "usdm_ws_base", None):
        adapter.futures_ws = args.usdm_ws_base.rstrip("/")
    return adapter


def _probe(args) -> int:
    from .probe import build_units, probe, render as render_probe, to_json

    adapter = _adapter(args)
    units = build_units(
        adapter,
        spot=[x.upper() for x in args.spot],
        usdm=[x.upper() for x in args.usdm],
        spot_channels=args.spot_channels,
        usdm_channels=args.usdm_channels,
        depth_levels=args.depth_levels,
        modes=("message", "url") if args.mode == "both" else (args.mode,),
        legacy=args.legacy,
    )
    if not units:
        print("nothing to probe: give --usdm and/or --spot symbols", file=sys.stderr)
        return 2
    print(f"[probe-ws] {len(units)} connection(s), {args.seconds:.0f} s ...", file=sys.stderr, flush=True)
    report = asyncio.run(probe(adapter, units, make_connect(), args.seconds, args.raw_chars))
    print(to_json(report) if args.json else render_probe(report))
    return 0 if report["ok"] else 3


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "status":
        st = collect(args.dir or paths.record_dir(), window_min=args.window_min)
        print(json.dumps(st, indent=2) if args.json else render(st))
        return 0
    if args.cmd == "probe-ws":
        return _probe(args)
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
        usdm_routing=args.usdm_routing,
        usdm_subscribe=args.usdm_subscribe,
        silent_warn_s=args.silent_warn_min * 60.0,
    )
    rec = Recorder(cfg, _adapter(args), connect=make_connect())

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
