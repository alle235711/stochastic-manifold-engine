"""argparse helpers for the data stages (the package __main__ calls `add_fetch_arguments` and `run_fetch`)."""

from __future__ import annotations

import json
import sys
from typing import List, Optional

from . import fetch, store
from .window import START_MS

STAGES = ("meta", "funding", "daily", "candles", "hl", "prints", "all")


def _csv(s: str) -> List[str]:
    return [x for x in s.split(",") if x]


def add_fetch_arguments(parser) -> None:
    parser.add_argument("--stage", choices=STAGES, default="all")
    parser.add_argument("--symbols", nargs="+", default=None, help="Kraken symbols (PF_...) instead of the universe")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--max-seconds", type=float, default=None, help="time budget of the prints stage")
    parser.add_argument("--root", default=None, help="dataset root (default: data/crypto/thinbook/v1)")
    parser.add_argument("--seed-dir", default=None)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--candle-kinds", default="spot,mark", help="comma list of spot|mark|trade (stage candles)")
    parser.add_argument("--candle-res", default="1h", help="comma list of 1m|1h|1d (stage candles)")
    parser.add_argument("--hl-intervals", default="1h", help="comma list of 1h|4h (stage hl)")


def _show(name: str, summary: dict) -> None:
    flat = {k: v for k, v in summary.items() if not isinstance(v, (dict, list)) or k in ("errors", "complete")}
    print(f"[thinbook] {name}: {json.dumps(flat, sort_keys=True, default=str)}", file=sys.stderr, flush=True)


def run_fetch(args, universe: Optional[list] = None) -> dict:
    """universe: list of {'symbol': PF_..., 'hl_coin': str|None} (ordered; the order of the prints stage)."""
    root, stage = args.root, args.stage
    out: dict = {}
    wanted = lambda *names: stage in names or stage == "all"  # noqa: E731
    if wanted("meta"):
        out["instruments"] = fetch.fetch_instruments(root, force=args.force)
        out["hl_meta"] = fetch.fetch_hl_meta(root, force=args.force)
        _show("meta", {**out["instruments"], **{"hl_" + k: v for k, v in out["hl_meta"].items()}})
    perp: List[str] = []
    if wanted("funding", "daily"):
        if args.symbols:
            perp = list(args.symbols)
        else:
            if not store.instruments_path(root).is_file():
                out["instruments"] = fetch.fetch_instruments(root)
            perp = fetch.all_perp_symbols(root)
    if wanted("funding"):
        out["funding"] = fetch.fetch_kraken_funding(perp, seed_dir=args.seed_dir, root=root, workers=args.workers,
                                                    force=args.force)
        _show("funding", out["funding"])
    if wanted("daily"):
        out["daily"] = fetch.fetch_candles("trade", "1d", perp, root=root, workers=args.workers, force=args.force)
        _show("daily", out["daily"])
    if universe is None and args.symbols and stage in ("candles", "hl", "prints"):
        universe = [{"symbol": s, "hl_coin": None} for s in args.symbols]
    if stage in ("candles", "hl", "prints") and not universe:
        raise SystemExit("stage needs a universe (list of {symbol, hl_coin}) or --symbols")
    if universe:
        syms = [u["symbol"] for u in universe]
        coins = [u["hl_coin"] for u in universe if u["hl_coin"]]
        if wanted("candles"):
            for kind in _csv(args.candle_kinds):
                for res in _csv(args.candle_res):
                    out[f"candles_{kind}_{res}"] = fetch.fetch_candles(kind, res, syms, root=root,
                                                                       workers=args.workers, force=args.force)
                    _show(f"candles {kind}_{res}", out[f"candles_{kind}_{res}"])
        if wanted("hl"):
            out["hl_funding"] = fetch.fetch_hl_funding(coins, seed_dir=args.seed_dir, root=root, force=args.force)
            _show("hl funding", {"api_calls": out["hl_funding"]["api_calls"], "coins": len(coins)})
            for iv in _csv(args.hl_intervals):
                out[f"hl_candles_{iv}"] = fetch.fetch_hl_candles(iv, coins, START_MS, root=root, force=args.force)
                _show(f"hl candles {iv}", {"api_calls": out[f"hl_candles_{iv}"]["api_calls"]})
        if wanted("prints"):
            out["prints"] = fetch.fetch_executions(syms, root=root, workers=args.workers,
                                                   max_seconds=args.max_seconds, force=args.force)
            _show("prints", out["prints"])
    return out
