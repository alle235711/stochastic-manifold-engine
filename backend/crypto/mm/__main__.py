"""
CLI (from backend/):
  python -m crypto.mm dates     --symbols S [S ...]           (which daily bulk files exist; index listing only)
  python -m crypto.mm calibrate --source bulk|rec --symbols S [S ...] --from YYYY-MM-DD --to YYYY-MM-DD [--out DIR]
  python -m crypto.mm replay    --source bulk|rec --symbols S [S ...] --from D --to D --calibration-dir DIR [--out DIR]
  python -m crypto.mm fv-calibrate / fv-replay  (C2: fair value from the external underlying; see crypto/mm/fv_cli.py)

bulk = Binance USDⓈ-M daily bookTicker + trades (dates before the holdout only; files cached under
data/crypto/bulk_cache and streamed); rec = files of `python -m crypto.record` (needs --rec-split FILE: recorded
data are all after the holdout start, C1_THEORY §6.3). Simulation only: nothing here can place an order.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from .. import holdout, paths
from ..tradfi_map import MapError
from ..fees import FeeBook
from . import calibrate as cal_mod
from . import fv_calibrate as fvc
from . import fv_cli
from . import rec_split as rs
from . import report as rep
from .policies import AdaptiveGLFTPolicy, FrozenGLFTPolicy, GLFTInputs, NullPolicy, TouchPolicy
from .simulator import FILL_MODES, Agent, SimConfig, Simulator
from .sources import NS_PER_DAY, SourceError, day_start_ns, iter_bulk, iter_rec

STUDY_CAL = "crypto_mm_calibrate"
STUDY_REPLAY = "crypto_mm_replay"
POLICIES = ("null", "P0", "P1", "P2")


def _date(s: str) -> date:
    return date.fromisoformat(s)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="python -m crypto.mm", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    dp = sub.add_parser("dates", help="list the USDⓈ-M daily bookTicker/trades files of the archive (no download)")
    dp.add_argument("--symbols", nargs="+", required=True)
    dp.add_argument("--trades-dataset", default="trades", choices=["trades", "aggTrades"])
    dp.add_argument("--json", action="store_true")
    for name in ("calibrate", "replay"):
        p = sub.add_parser(name)
        p.add_argument("--source", choices=["bulk", "rec"], required=True)
        p.add_argument("--symbols", nargs="+", required=True)
        p.add_argument("--from", dest="first", type=_date, required=True)
        p.add_argument("--to", dest="last", type=_date, required=True, help="inclusive")
        p.add_argument("--market", default="usdm", choices=["usdm", "spot"], help="rec only (bulk is usdm)")
        p.add_argument("--exchange", default="binance")
        p.add_argument("--rec-dir", type=Path, default=None)
        p.add_argument(
            "--rec-split",
            type=Path,
            default=None,
            help="frozen split file (C1_THEORY §6.3); " "required for --source rec; none exists by default",
        )
        p.add_argument("--bulk-cache", type=Path, default=None)
        p.add_argument("--trades-dataset", default="trades", choices=["trades", "aggTrades"])
        p.add_argument("--out", type=Path, default=None)
        p.add_argument("--horizons-s", type=float, nargs="+", default=[1.0, 10.0, 60.0])
        p.add_argument("--order-notional", type=float, default=20.0)
        p.add_argument("--capital", type=float, default=1000.0)
        p.add_argument("--participation", type=float, default=0.05)
        p.add_argument("--registry", type=Path, default=None)
        p.add_argument("--no-registry", action="store_true")
        if name == "calibrate":
            p.add_argument("--delta0-bps", type=float, default=None)
            p.add_argument("--h-grid", type=float, nargs="+", default=[30.0, 120.0, 600.0, 1800.0])
            p.add_argument("--no-hawkes", action="store_true")
        else:
            p.add_argument("--calibration-dir", type=Path, required=True)
            p.add_argument("--policies", nargs="+", default=list(POLICIES), choices=list(POLICIES))
            p.add_argument("--latency-ms", type=float, nargs="+", default=[50.0, 200.0, 1000.0])
            p.add_argument("--max-inventory", type=int, default=5, help="orders")
            p.add_argument("--gamma", type=float, default=0.01, help="CARA per (bp x order notional)")
            p.add_argument("--fill-mode", default="through", choices=list(FILL_MODES))
            p.add_argument("--decomp-horizon-s", type=float, default=None)
            p.add_argument("--requote-ms", type=float, default=250.0)
            p.add_argument("--xi-mode", default="dev", choices=["dev", "zero"])
            p.add_argument("--tick", type=float, default=None)
            p.add_argument("--p2-nmin", type=float, default=20.0)
            p.add_argument("--no-funding", action="store_true")
            p.add_argument(
                "--partial-silence-min",
                type=float,
                default=15.0,
                help="--source rec: a UTC day is partial only with a recorded gap or a silence longer than this many "
                "minutes at its start/end (default 15); --source bulk: a day is complete when its daily archive "
                "file was read in full",
            )
    fv_cli.add_parsers(sub)
    return ap


def _events(args, symbol: str, *, client, today: Optional[date], stats: Dict[str, int], registry_path):
    if args.last < args.first:
        raise SystemExit("--to must not precede --from")
    if args.source == "bulk":
        if args.market != "usdm":
            raise SystemExit("bulk history has a book only for USDⓈ-M (C0 probe): use --market usdm")
        cache = args.bulk_cache or paths.bulk_cache_dir()
        return (
            iter_bulk(
                client,
                cache,
                symbol,
                args.first,
                args.last,
                trades_dataset=args.trades_dataset,
                today=today,
                stats=stats,
            ),
            None,
        )
    split = rs.load(args.rec_split) if args.rec_split else None
    if split is not None:
        rs.check_not_peeked(split, registry_path)
    start = day_start_ns(args.first)
    end = day_start_ns(args.last) + NS_PER_DAY
    return (
        iter_rec(
            args.rec_dir or paths.record_dir(),
            symbol,
            start,
            end,
            split=split,
            exchange=args.exchange,
            market=args.market,
            stats=stats,
        ),
        split,
    )


def _window(args) -> Dict[str, Any]:
    return {
        "source": args.source,
        "first_day": args.first.isoformat(),
        "last_day": args.last.isoformat(),
        "start_ns": day_start_ns(args.first),
        "end_ns": day_start_ns(args.last) + NS_PER_DAY,
    }


def _client(args, client):
    if client is not None or args.source != "bulk":
        return client
    from ..bulk import BulkClient

    return BulkClient(cache_dir=None)


def _registry(args, registry_path, study, *, metrics, config, window):
    if args.no_registry:
        return
    from research import registry

    registry.append_trial(
        study, label="exploratory", metrics=metrics, config=config, dataset_window=window, path=registry_path
    )


def cmd_calibrate(args, *, client, fees: FeeBook, registry_path, today) -> int:
    out_root = args.out or paths.data_root() / "mm" / "calibration"
    horizons = [int(h * 1e9) for h in args.horizons_s]
    client = _client(args, client)
    for sym in [s.upper() for s in args.symbols]:
        stats: Dict[str, int] = {}
        events, split = _events(args, sym, client=client, today=today, stats=stats, registry_path=registry_path)
        col = cal_mod.Collector(horizons)
        for e in events:
            col.feed(e)
        fee = fees.rate(args.exchange, args.market, sym, "maker")
        cal = cal_mod.calibrate(
            col,
            delta0_bps=args.delta0_bps,
            h_grid_s=args.h_grid,
            maker_fee=fee,
            order_notional=args.order_notional,
            capital=args.capital,
            participation_cap=args.participation,
            hawkes=not args.no_hawkes,
            context=f"{sym} {args.source} {args.first}..{args.last}",
        )
        cal.update(
            {
                "symbol": sym,
                "market": args.market,
                "exchange": args.exchange,
                "window": _window(args),
                "holdout": holdout.describe(today),
                "rec_split": split.describe() if split else None,
                "maker_fee": fee,
                "horizons_s": args.horizons_s,
                "source_stats": stats,
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
        )
        cal["sha256"] = cal_mod.freeze(cal)
        d = Path(out_root) / sym
        d.mkdir(parents=True, exist_ok=True)
        (d / "calibration.json").write_text(json.dumps(cal, indent=2))
        (d / "calibration.md").write_text(_cal_md(cal))
        g = cal.get("glft") or {}
        print(
            f"[calibrate] {sym}: {cal.get('n_sweeps')} sweeps, delta0 {cal.get('delta0_bps')} bp, "
            f"k {g.get('k_per_bp')}, A_bid {g.get('A_bid')}, sigma {g.get('sigma_bps')} bp/sqrt(s), "
            f"h {cal.get('bandwidth', {}).get('best_h_s')} s -> {d / 'calibration.json'}"
        )
        _registry(
            args,
            registry_path,
            STUDY_CAL,
            metrics={
                "n_sweeps": cal.get("n_sweeps"),
                "glft": g,
                "xi_bps": cal.get("xi_bps"),
                "no_quote_gross": cal.get("no_quote_gross"),
            },
            config={
                "source": args.source,
                "symbol": sym,
                "delta0_bps": args.delta0_bps,
                "h_grid": args.h_grid,
                "horizons_s": args.horizons_s,
                "sha256": cal["sha256"],
            },
            window={
                **_window(args),
                "rec_split": split.describe() if split else None,
                "holdout_start": holdout.describe(today)["holdout_start"],
            },
        )
    return 0


def _cal_md(c: Dict[str, Any]) -> str:
    g = c.get("glft") or {}
    L = [
        f"# Calibration {c.get('symbol')} ({c.get('window', {}).get('source')}) — EXPLORATORY, dev only",
        "",
        f"window {c.get('window', {}).get('first_day')} .. {c.get('window', {}).get('last_day')} · sweeps "
        f"{c.get('n_sweeps')} · exposure {c.get('exposure_s')} s · gaps {c.get('gap_s')} s · sha256 {c.get('sha256')}",
        "",
        f"- half spread (bp) quantiles: {c.get('half_spread_bps')}",
        f"- delta0 = {c.get('delta0_bps')} bp ({c.get('delta0_rule')}); tick {c.get('tick')}; "
        f"mid_ref {c.get('mid_ref')}",
        f"- GLFT inputs (P1): {g}",
        f"- bandwidth: {c.get('bandwidth', {}).get('best_h_s')} s (scores {c.get('bandwidth', {}).get('scores')})",
        f"- xi (adverse selection, bp): {c.get('xi_bps')} — {c.get('xi_rule')}",
        f"- no-quote condition on the gross edge (Prop. 4.2/4.3 at zero inventory): {c.get('no_quote_gross')}",
        f"- maker fee: {c.get('maker_fee') if c.get('maker_fee') is not None else 'unknown => gross only'}",
        "",
        "## Edge by depth at the longest horizon (bp per unit of turnover)",
        "",
        "| delta (bp) | lambda_through bid+ask (1/s) | gross edge | net edge | E[R/day] gross | turnover x C |",
        "|---|---|---|---|---|---|",
    ]
    for r in c.get("feasibility", {}).get("rows", []):
        L.append(
            f"| {r['delta_bps']} | {r['fills_per_day'] / 86400:.4g} | {r['gross_edge_bps']} | "
            f"{r['net_edge_bps']} | {r['expected_daily_return_gross']} | {r['turnover_x_capital']:.3g} |"
        )
    L += ["", "Diagnostics (marks KS, time rescaling, Fano, Hawkes) in calibration.json.", ""]
    return "\n".join(L)


def _load_cal(cal_dir: Path, sym: str) -> Dict[str, Any]:
    p = Path(cal_dir) / sym / "calibration.json"
    if not p.exists():
        raise SystemExit(f"no calibration for {sym} at {p}: run `python -m crypto.mm calibrate` on dev first")
    c = json.loads(p.read_text())
    if cal_mod.freeze(c) != c.get("sha256"):
        raise SystemExit(f"{p}: sha256 mismatch — the frozen calibration was modified")
    return c


def _funding(args, client, sym: str, today) -> (List, str):
    if args.source != "bulk" or args.no_funding:
        return [], "not included" + (" (--no-funding)" if args.no_funding else " (recorded data: not implemented)")
    from ..bulk import load_funding_month

    from .sources import days

    months = sorted({f"{d.year:04d}-{d.month:02d}" for d in days(args.first, args.last)})
    out = []
    try:
        for m in months:
            df = load_funding_month(client, sym, m, today=today)
            if df is not None:
                out += [(int(t) * 1_000_000, float(r)) for t, r in zip(df["calc_time"], df["rate"])]
    except Exception as exc:  # noqa: BLE001 — funding is reported as missing, never invented
        return [], f"not included ({type(exc).__name__}: {exc})"
    return out, f"included: {len(out)} settlements, paid on the mid (mark price not used)"


def cmd_replay(args, *, client, fees: FeeBook, registry_path, today) -> int:
    out_root = args.out or paths.data_root() / "mm" / "replay" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    horizons = tuple(int(h * 1e9) for h in args.horizons_s)
    dec_h = int((args.decomp_horizon_s or max(args.horizons_s)) * 1e9)
    client = _client(args, client)
    win = _window(args)
    for sym in [s.upper() for s in args.symbols]:
        cal = _load_cal(args.calibration_dir, sym)
        cw = cal["window"]
        if win["start_ns"] < cw["end_ns"] and cw["start_ns"] < win["end_ns"]:
            raise SystemExit(
                f"{sym}: replay window overlaps the calibration (dev) window "
                f"{cw['first_day']}..{cw['last_day']}: P1 would be in-sample"
            )
        mid_ref, tick = cal.get("mid_ref"), args.tick or cal.get("tick")
        if not mid_ref or not tick:
            raise SystemExit(f"{sym}: calibration has no mid_ref/tick")
        fee = fees.rate(args.exchange, args.market, sym, "maker")
        cfg = SimConfig(
            tick=tick,
            order_qty=args.order_notional / mid_ref,
            max_units=args.max_inventory,
            capital=args.capital,
            maker_fee=fee,
            fill_mode=args.fill_mode,
            participation_cap=args.participation,
            min_requote_ns=int(args.requote_ms * 1e6),
            horizons_ns=horizons,
            decomp_horizon_ns=dec_h,
            day_completeness=args.source,
            partial_silence_ns=int(args.partial_silence_min * 60e9),
        )
        g = cal.get("glft")
        xi = float(cal.get("xi_bps") or 0.0) if args.xi_mode == "dev" else 0.0
        h_s = (cal.get("bandwidth") or {}).get("best_h_s") or 600.0
        agents = []
        for lat in args.latency_ms:
            for pol in args.policies:
                if pol == "null":
                    p = NullPolicy()
                elif pol == "P0":
                    p = TouchPolicy()
                elif pol == "P1":
                    if not g:
                        raise SystemExit(f"{sym}: calibration has no GLFT parameters (P1 impossible)")
                    p = FrozenGLFTPolicy(
                        GLFTInputs(
                            g["A_bid"], g["A_ask"], g["k_per_bp"], g["sigma_bps"], args.gamma, args.max_inventory, xi
                        )
                    )
                else:
                    p = AdaptiveGLFTPolicy(
                        gamma=args.gamma,
                        Q=args.max_inventory,
                        delta0_bps=cal["delta0_bps"],
                        h_s=h_s,
                        h_vol_s=h_s,
                        xi=xi,
                        n_min=args.p2_nmin,
                    )
                agents.append(Agent(f"{pol}@{lat:g}ms", p, int(lat * 1e6), cfg))
        stats: Dict[str, int] = {}
        events, split = _events(args, sym, client=client, today=today, stats=stats, registry_path=registry_path)
        funding, fnote = _funding(args, client, sym, today)
        sim = Simulator(agents, cfg, funding)
        sim.run(events)
        rx = sim.stats.rx_minus_ex_ms
        sim_stats = {
            "events": sim.stats.events,
            "trades": sim.stats.trades,
            "books": sim.stats.books,
            "gaps": sim.stats.gaps,
            "regressions": stats,
            "rx_minus_ex_median_ms": float(np.median(rx)) if rx else None,
            "p2_refits": {a.name: getattr(a.policy, "refits", None) for a in agents},
        }
        meta = {
            "symbol": sym,
            "source": args.source,
            "window": f"{args.first}..{args.last}",
            "first_day": args.first.isoformat(),
            "last_day": args.last.isoformat(),
            "holdout_start": holdout.describe(today)["holdout_start"],
            "maker_fee": fee,
            "funding_note": fnote,
            "calibration_sha256": cal["sha256"],
            "rec_split": split.describe() if split else None,
            "capital": args.capital,
            "order_notional": args.order_notional,
            "max_units": args.max_inventory,
            "participation_cap": args.participation,
            "gamma": args.gamma,
            "fill_mode": args.fill_mode,
            "latency_ms": args.latency_ms,
            "policies": args.policies,
            "horizons_ns": list(horizons),
            "decomp_horizon_s": dec_h / 1e9,
            "xi_bps": xi,
            "tick": tick,
            "order_qty": cfg.order_qty,
        }
        d = Path(out_root) / sym
        summary = rep.write(d, agents, meta, sim_stats)
        print(f"[replay] {sym}: {sim.stats.events} events, {summary['days']} day(s) -> {d / 'report.md'}")
        _registry(
            args,
            registry_path,
            STUDY_REPLAY,
            metrics={
                k: {
                    "days": v["days"],
                    "fills": v["fills"],
                    "mean_R": v["ret"]["mean"],  # gross (unchanged meaning)
                    "se_R": v["ret"]["se"],
                    "series": v["series"],  # which series the tests used: net if the maker fee is known
                    "mean_R_tested": v["headline"]["mean"],
                    **({"mean_R_net": v["ret_net"]["mean"]} if "ret_net" in v else {}),
                }
                for k, v in summary["per_agent"].items()
            },
            config={
                "source": args.source,
                "symbol": sym,
                "policies": args.policies,
                "latency_ms": args.latency_ms,
                "fill_mode": args.fill_mode,
                "gamma": args.gamma,
                "max_inventory": args.max_inventory,
                "order_notional": args.order_notional,
                "capital": args.capital,
                "calibration_sha256": cal["sha256"],
            },
            window={**win, "rec_split": split.describe() if split else None, "holdout_start": meta["holdout_start"]},
        )
    return 0


_DAY_RE = re.compile(r"-(\d{4}-\d{2}-\d{2})\.zip$")


def available_dates(client, symbol: str, dataset: str) -> List[str]:
    keys = client.list_keys(f"data/futures/um/daily/{dataset}/{symbol}/")
    return sorted({m.group(1) for k in keys if (m := _DAY_RE.search(k))})


def cmd_dates(args, *, client, today) -> int:
    if client is None:
        from ..bulk import BulkClient

        client = BulkClient(cache_dir=None)
    start = holdout.holdout_start(today).isoformat()
    out = {}
    for sym in [s.upper() for s in args.symbols]:
        book = set(available_dates(client, sym, "bookTicker"))
        both = sorted(book & set(available_dates(client, sym, args.trades_dataset)))
        ok = [d for d in both if d < start]
        out[sym] = {
            "days_with_book_and_trades": len(both),
            "allowed_before_holdout": len(ok),
            "first_allowed": ok[0] if ok else None,
            "last_allowed": ok[-1] if ok else None,
            "holdout_start": start,
            "in_holdout_not_readable": len(both) - len(ok),
        }
    if args.json:
        print(json.dumps(out, indent=2))
    else:
        for sym, r in out.items():
            print(
                f"{sym}: {r['allowed_before_holdout']} usable days ({r['first_allowed']} .. {r['last_allowed']}), "
                f"{r['in_holdout_not_readable']} more in the holdout (from {r['holdout_start']})"
            )
    return 0


def main(
    argv: Optional[Sequence[str]] = None,
    *,
    client=None,
    fees: Optional[FeeBook] = None,
    registry_path: Optional[Path] = None,
    today: Optional[date] = None,
) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "dates":
        return cmd_dates(args, client=client, today=today)
    fees = fees or FeeBook.load()
    registry_path = registry_path or args.registry
    try:
        if args.cmd == "fv-calibrate":
            return fv_cli.cmd_fv_calibrate(args, fees=fees, registry_path=registry_path, today=today)
        if args.cmd == "fv-replay":
            return fv_cli.cmd_fv_replay(args, fees=fees, registry_path=registry_path, today=today)
        if args.cmd == "calibrate":
            return cmd_calibrate(args, client=client, fees=fees, registry_path=registry_path, today=today)
        return cmd_replay(args, client=client, fees=fees, registry_path=registry_path, today=today)
    except (SourceError, rs.RecSplitError, cal_mod.CalibrationError, fvc.FVCalibrationError, MapError) as exc:
        print(f"[crypto.mm] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
