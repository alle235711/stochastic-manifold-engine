# flake8: noqa: E501  (long prose lines in docstrings / generated markdown)
"""
python -m crypto.f1 build     [--quote USDT --symbols A B --max-symbols N --pcts 1 5 --min-history 270 --no-spot --workers 4 --out DIR]
python -m crypto.f1 report    --in DIR [--bootstrap 2000]
python -m crypto.f1 portfolio --in DIR [--pcts 1 5 --horizons 8 24 72 --K 10 --participation 0.01 --capital 1000 --spread-mult 1
                                        --borrow-rates 0 0.1 0.2 0.3 0.5 --no-dn]
python -m crypto.f1 all       (build + report + portfolio with the defaults)

EXPLORATORY on the development window (before the frozen holdout, which is never read). Reuses the zips already in
data/crypto/bulk_cache from `python -m crypto.events funding`; only the spot 1 h klines (delta-neutral) are new downloads.
Every stage appends its configuration and headline metrics to the research registry (label exploratory).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional, Sequence

import pandas as pd

from research import registry

from .. import holdout, paths
from ..bulk import BulkClient
from ..events import _counts, list_symbols
from ..fees import FeeBook
from . import data as fd
from . import portfolio_report as pr
from . import report as rp
from .build import HORIZONS_H

STUDY_BUILD = "crypto.f1.build"
STUDY_REPORT = "crypto.f1.report"
STUDY_PORTFOLIO = "crypto.f1.portfolio"


def _log(m: str) -> None:
    print(f"[f1] {m}", file=sys.stderr)


def _fees(fees: FeeBook):
    return fees.rate("binance", "usdm", "BTCUSDT", "taker"), fees.rate("binance", "spot", "BTCUSDT", "taker")


def cmd_build(args, *, client, fees: FeeBook, registry_path, today) -> Path:
    ho = holdout.describe(today)
    started = datetime.now(timezone.utc)
    out = args.out or (paths.data_root() / "f1" / f"{started:%Y%m%dT%H%M%SZ}")
    out.mkdir(parents=True, exist_ok=True)
    _log(f"holdout: data from {ho['holdout_start']} on is never read")
    syms = args.symbols or list_symbols(client, "data/futures/um/monthly/fundingRate/", args.quote)
    syms = syms[: args.max_symbols] if args.max_symbols else syms
    _log(f"{len(syms)} USDⓈ-M perps ending in {args.quote}")
    built = fd.build_all(
        client,
        syms,
        today=today,
        pcts=args.pcts,
        min_history=args.min_history,
        mode="expanding",
        entry_delay_bars=args.entry_delay_bars,
        with_spot=not args.no_spot,
        workers=args.workers,
        progress=_log,
    )
    ev, results = built["events"], built["results"]
    ev.to_csv(out / "f1_events.csv", index=False)
    fd.save_store(out / "f1_store.npz", results)
    # the BTCUSDT benchmark is always loaded; it is part of the sample only if it was asked for
    surv = fd.survivorship({s: r for s, r in results.items() if s in set(syms)}, built["holdout_start_ms"])
    surv_tab = surv.pop("table")
    surv_tab.to_csv(out / "f1_symbols.csv", index=False)
    status = {s: r.get("status") for s, r in results.items() if s in set(syms)}
    meta = {
        "quote": args.quote,
        "holdout_start": ho["holdout_start"],
        "holdout_start_ms": built["holdout_start_ms"],
        "threshold": "expanding",
        "min_history": args.min_history,
        "entry_delay_bars": args.entry_delay_bars,
        "pcts": list(args.pcts),
        "horizons": list(HORIZONS_H),
        "n_symbols": len(syms),
        "n_symbols_ok": sum(1 for v in status.values() if v == "ok"),
        "symbol_status_counts": dict(sorted(_counts(v.split(":")[0] for v in status.values()).items())),
        "with_spot": not args.no_spot,
        "built_utc": started.isoformat(timespec="seconds"),
    }
    (out / "meta.json").write_text(json.dumps({"meta": meta, "survivorship": surv}, indent=2, default=str))
    _log(
        f"data errors by reason — symbols lost: {json.dumps(surv.get('symbol_error_counts') or {})}; "
        f"spot leg lost (perp kept): {json.dumps(surv.get('spot_error_counts') or {})}"
    )
    registry.append_trial(
        STUDY_BUILD,
        label="exploratory",
        metrics={
            "n_symbols_ok": meta["n_symbols_ok"],
            "n_events": int(len(ev)),
            "n_ended_before_window_end": surv.get("n_ended_before_window_end"),
        },
        config={k: meta[k] for k in ("quote", "threshold", "min_history", "entry_delay_bars", "pcts", "with_spot")}
        | {"symbols": args.symbols, "max_symbols": args.max_symbols},
        dataset_window={
            "holdout_start": ho["holdout_start"],
            "dataset": "binance usdm fundingRate + 1h klines (+ spot 1h klines)",
        },
        path=registry_path,
        note="F1 event table; holdout untouched",
    )
    _log(f"events: {len(ev)} rows -> {out / 'f1_events.csv'}")
    return out


def _read_events(d: Path) -> pd.DataFrame:
    ev = pd.read_csv(d / "f1_events.csv")
    for c in ev.columns:
        if c.startswith(("status_", "spot_status_")) or c in ("symbol", "tail", "day"):
            ev[c] = ev[c].astype(str)
    return ev


def cmd_report(args, *, fees: FeeBook, registry_path, today, in_dir: Optional[Path] = None) -> Path:
    d = Path(in_dir or args.in_dir)
    ev = _read_events(d)
    info = json.loads((d / "meta.json").read_text())
    fee_perp, fee_spot = _fees(fees)
    rep = rp.compute_report(ev, fee_perp=fee_perp, fee_spot=fee_spot, pcts=info["meta"]["pcts"], B=args.bootstrap)
    (d / "summary_report.json").write_text(json.dumps(rep, indent=2, default=str))
    (d / "report.md").write_text(rp.render_md(rep, info["meta"], info.get("survivorship")), encoding="utf-8")
    cells = rep["cells"]
    registry.append_trial(
        STUDY_REPORT,
        label="exploratory",
        metrics={f"{k}_net_mean": c["legs"]["net"]["mean"] if c["legs"]["n"] else None for k, c in cells.items()},
        config={"in": d.name, "bootstrap": args.bootstrap, "fee_perp": fee_perp, "fee_spot": fee_spot},
        dataset_window={"holdout_start": info["meta"]["holdout_start"]},
        path=registry_path,
        note="F1 robustness / spread / delta-neutral report; slices are descriptive, not tests",
    )
    _log(f"report -> {d / 'report.md'}")
    return d / "report.md"


def cmd_portfolio(args, *, fees: FeeBook, registry_path, today, in_dir: Optional[Path] = None) -> Path:
    d = Path(in_dir or args.in_dir)
    ev = _read_events(d)
    info = json.loads((d / "meta.json").read_text())["meta"]
    store = fd.load_store(d / "f1_store.npz")
    fee_perp, fee_spot = _fees(fees)
    dev_end = holdout.holdout_start_ms(today)
    runs = pr.run_grid(
        ev,
        store,
        dev_end_ms=dev_end,
        fee_perp=fee_perp,
        fee_spot=fee_spot,
        pcts=args.pcts,
        horizons=args.horizons,
        K=args.K,
        participation=args.participation,
        capital=args.capital,
        spread_mult=args.spread_mult,
        borrow_rates=args.borrow_rates,
        with_dn=not args.no_dn,
        progress=_log,
    )
    navs = pd.DataFrame({r["tag"]: r["nav"] for r in runs})
    navs.index.name = "date"
    navs.to_csv(d / "portfolio_nav.csv")
    days = [s["summary"].get("start") for s in runs if s["summary"].get("start")]
    meta = {
        "start": min(days) if days else None,
        "end": max(s["summary"].get("end") for s in runs if s["summary"].get("end")) if days else None,
        "holdout_start": info["holdout_start"],
        "K": args.K,
        "participation": args.participation,
        "capital": args.capital,
        "fee_perp": fee_perp,
        "fee_spot": fee_spot,
        "spread_mult": args.spread_mult,
    }
    (d / "portfolio_report.md").write_text(pr.render_md(runs, meta), encoding="utf-8")
    (d / "portfolio_summary.json").write_text(
        json.dumps(
            {r["tag"]: {"params": r["params"].__dict__, "summary": r["summary"]} for r in runs}, indent=2, default=str
        )
    )
    for r in runs:
        s = r["summary"]
        h = s.get("mean_daily_net") or {}
        registry.append_trial(
            STUDY_PORTFOLIO,
            label="exploratory",
            metrics={
                "days": s.get("days"),
                "mean_daily_net": h.get("mean"),
                "se_hac": h.get("se"),
                "mde": h.get("mde"),
                "total_return": s.get("total_return"),
                "max_drawdown": s.get("max_drawdown"),
                "share_days_invested": s.get("share_days_invested"),
            },
            config={k: v for k, v in r["params"].__dict__.items()},
            dataset_window={"holdout_start": info["holdout_start"], "start": s.get("start"), "end": s.get("end")},
            path=registry_path,
            note="F1 portfolio simulation, development window only; exploratory",
        )
    _log(f"portfolio -> {d / 'portfolio_report.md'} ({len(runs)} runs, all logged in the registry)")
    return d / "portfolio_report.md"


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m crypto.f1", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    pb = sub.add_parser("build")
    pb.add_argument("--quote", default="USDT")
    pb.add_argument("--symbols", nargs="*", default=None)
    pb.add_argument("--max-symbols", type=int, default=None)
    pb.add_argument("--pcts", type=float, nargs="+", default=[1.0, 5.0])
    pb.add_argument("--min-history", type=int, default=270)
    pb.add_argument("--entry-delay-bars", type=int, default=1)
    pb.add_argument("--no-spot", action="store_true")
    pb.add_argument("--workers", type=int, default=4)
    pb.add_argument("--no-cache", action="store_true")
    pb.add_argument("--out", type=Path, default=None)
    for name in ("report", "portfolio"):
        p = sub.add_parser(name)
        p.add_argument("--in", dest="in_dir", type=Path, required=True)
        if name == "report":
            p.add_argument("--bootstrap", type=int, default=2000)
        else:
            p.add_argument("--pcts", type=float, nargs="+", default=[1.0, 5.0])
            p.add_argument("--horizons", type=int, nargs="+", default=[8, 24, 72])
            p.add_argument("--K", type=int, default=10)
            p.add_argument("--participation", type=float, default=0.01)
            p.add_argument("--capital", type=float, default=1000.0)
            p.add_argument("--spread-mult", type=float, default=1.0)
            p.add_argument("--borrow-rates", type=float, nargs="+", default=[0.0, 0.1, 0.2, 0.3, 0.5])
            p.add_argument("--no-dn", action="store_true")
    pa = sub.add_parser("all")
    pa.add_argument("--quote", default="USDT")
    pa.add_argument("--symbols", nargs="*", default=None)
    pa.add_argument("--max-symbols", type=int, default=None)
    pa.add_argument("--pcts", type=float, nargs="+", default=[1.0, 5.0])
    pa.add_argument("--min-history", type=int, default=270)
    pa.add_argument("--entry-delay-bars", type=int, default=1)
    pa.add_argument("--no-spot", action="store_true")
    pa.add_argument("--workers", type=int, default=4)
    pa.add_argument("--no-cache", action="store_true")
    pa.add_argument("--out", type=Path, default=None)
    pa.add_argument("--bootstrap", type=int, default=2000)
    pa.add_argument("--horizons", type=int, nargs="+", default=[8, 24, 72])
    pa.add_argument("--K", type=int, default=10)
    pa.add_argument("--participation", type=float, default=0.01)
    pa.add_argument("--capital", type=float, default=1000.0)
    pa.add_argument("--spread-mult", type=float, default=1.0)
    pa.add_argument("--borrow-rates", type=float, nargs="+", default=[0.0, 0.1, 0.2, 0.3, 0.5])
    pa.add_argument("--no-dn", action="store_true")
    return ap


def main(
    argv: Optional[Sequence[str]] = None,
    *,
    client=None,
    fees: Optional[FeeBook] = None,
    registry_path: Optional[Path] = None,
    today: Optional[date] = None,
) -> int:
    args = build_parser().parse_args(argv)
    fees = fees or FeeBook.load()
    if args.cmd in ("build", "all"):
        client = client or BulkClient(cache_dir=None if args.no_cache else paths.bulk_cache_dir())
        out = cmd_build(args, client=client, fees=fees, registry_path=registry_path, today=today)
        if args.cmd == "all":
            cmd_report(args, fees=fees, registry_path=registry_path, today=today, in_dir=out)
            cmd_portfolio(args, fees=fees, registry_path=registry_path, today=today, in_dir=out)
        print(out)
    elif args.cmd == "report":
        print(cmd_report(args, fees=fees, registry_path=registry_path, today=today))
    else:
        print(cmd_portfolio(args, fees=fees, registry_path=registry_path, today=today))
    return 0


if __name__ == "__main__":
    sys.exit(main())
