# flake8: noqa: E501
"""
python -m crypto.thinbook fetch     --stage meta|funding|daily|candles|hl|prints|all [--symbols S ...] [--workers N] [--max-seconds T]
python -m crypto.thinbook map       [--root DIR] [--out DIR]                 phase 2: universe + carry map, gate G1
python -m crypto.thinbook replay    [--sensitivities --delta D --size S]     phase 3: the 6 cells on the real prints, gate G2
python -m crypto.thinbook portfolio --delta D --size S [--sensitivities]     phase 4: two-venue NAV at leverage 2/3/5, gate G3
python -m crypto.thinbook all                                                 map → replay → portfolio (stops at a failed gate)

EXPLORATORY, on the window 2025-11-11 <= t < 2026-08-01 only (the frozen holdout is never read). Public data, no
keys, no orders. The rules are constants of rules.py (pre-registered); every stage appends its configuration and
headline numbers to the study registry (default docs/crypto/thinbook/registry_thinbook.jsonl, label exploratory).
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from research import registry

from .. import paths
from . import analysis as A
from . import carry as C
from . import data as D
from . import fetch_cli, rules as R, window
from .fills import build_events
from .replay import PortfolioConfig, ReplayConfig, SymbolSim, run

REGISTRY = Path(__file__).resolve().parents[3] / "docs" / "crypto" / "thinbook" / "registry_thinbook.jsonl"
_RR = R.ReplayRule()


def _log(m: str) -> None:
    print(f"[thinbook] {m}", file=sys.stderr, flush=True)


def _jsonable(o: Any) -> Any:
    if isinstance(o, dict):
        return {str(k): _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if isinstance(o, np.ndarray):
        return _jsonable(o.tolist())
    if isinstance(o, (np.floating, np.integer, np.bool_)):
        o = o.item()
    if isinstance(o, float) and not np.isfinite(o):
        return None
    return o


def _out_dir(args, stage: str) -> Path:
    out = Path(args.out) if args.out else paths.data_root() / "thinbook" / "out" / f"{stage}_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    out.mkdir(parents=True, exist_ok=True)
    return out


def _dump(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(_jsonable(obj), indent=1, allow_nan=False), encoding="utf-8")


def _csv(path: Path, rows: Sequence[Dict[str, Any]]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    cols = list(rows[0].keys())
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def _window() -> Dict[str, Any]:
    return {"start": R.WINDOW_START, "cutoff_exclusive": R.CUTOFF_EXCLUSIVE}


def _register(args, study: str, config: Dict[str, Any], metrics: Dict[str, Any], note: str) -> None:
    registry.append_trial(study, label="exploratory", config=_jsonable(config), dataset_window=_window(),
                          metrics=_jsonable(metrics), note=note, path=Path(args.registry))


# ── phase 2 ──────────────────────────────────────────────────────────────────────────────────────────────────
def cmd_map(args) -> Dict[str, Any]:
    root = Path(args.root) if args.root else None
    out = _out_dir(args, "map")
    uni = D.build_universe(root)
    mem = D.members(uni)
    _log(f"universe: {len(mem)} members of {len(uni['rows'])} perpetuals")
    start, end = window.START_MS, window.cutoff_ms()
    trades: List[Dict[str, Any]] = []
    sig: Dict[str, int] = {}
    per_symbol: List[Dict[str, Any]] = []
    hedge_check: List[Dict[str, Any]] = []
    for r in mem:
        pan = D.load_panel(r, root, prices=True, prints=False)
        tr = C.carry_trades(pan)
        trades += tr
        sig[r["symbol"]] = C.signal_days(pan)
        d = C.describe_symbol(pan)
        diff = sum(t["differential"] for t in tr)
        days = sum(t["hours"] for t in tr) / 24.0
        per_symbol.append({"symbol": r["symbol"], "hl_coin": r["hl_coin"], "median_daily_usd": r["median_daily_usd"],
                           **d, "signal_days": sig[r["symbol"]], "trades": len(tr), "days_held": days,
                           "differential_sum": diff,
                           "differential_per_day_held": diff / days if days > 0 else float("nan")})
        h1 = D._try(D.store.load_hl_candles, "1h", r["hl_coin"], root)
        if h1 is not None:
            scale = 1000.0 if r["hl_coin"].startswith(R.HL_KILO_PREFIX) and not r["base"].startswith("K") else 1.0
            hedge_check.append({"symbol": r["symbol"], **A.hedge_model_error(pan, h1["ts_ms"], h1["close"], scale)})
    g1 = C.g1(trades, sig, start_ms=start, end_ms=end)
    # the same statistic by liquidity band (descriptive)
    bands = {}
    for name, lo, hi in (("1e4-1e5", 1e4, 1e5), ("1e5-1e6", 1e5, 1e6)):
        syms = {r["symbol"] for r in mem if lo <= r["median_daily_usd"] < hi}
        bands[name] = C.g1([t for t in trades if t["symbol"] in syms], {s: v for s, v in sig.items() if s in syms},
                           start_ms=start, end_ms=end)
        bands[name]["symbols"] = len(syms)
    hc = [h for h in hedge_check if h.get("n", 0) >= 50]
    hedge = {"symbols": len(hc),
             **{k: float(np.median([h[k] for h in hc])) for k in ("bias_median", "mean_abs", "q90_abs", "q99_abs",
                                                               "mean_abs_without_premium", "bias_median_without_premium") if hc},
             "note": "median across symbols of the per-symbol statistics; Hyperliquid 1 h candle close vs Kraken index × (1 + hourly average premium), window 2026-04-19 .. 2026-07-31"}
    res = {"universe_members": len(mem), "status_counts": _counts(uni["rows"]), "g1": g1, "bands": bands,
           "hedge_model_check": hedge, "hedge_model_by_symbol": hedge_check, "per_symbol": per_symbol}
    _dump(out / "map.json", res)
    _csv(out / "map_symbols.csv", per_symbol)
    _csv(out / "map_trades.csv", trades)
    _register(args, "crypto.thinbook.map", {"signal": asdict(R.SignalRule()), "carry_map": asdict(R.CarryMapRule()),
                                             "universe": asdict(R.UniverseRule())},
              {"universe_members": len(mem), "g1": g1}, "phase 2: carry map and gate G1")
    _log(f"G1 {'PASS' if g1['passed'] else 'FAIL'}: net/day held {g1['net_per_day_held']['point']:.5f}, "
         f"{g1['symbols_with_min_signal_days']} symbols with >= 20 signal days, {g1['trades']} trades -> {out}")
    return res


def _counts(rows) -> Dict[str, int]:
    c: Dict[str, int] = {}
    for r in rows:
        c[r["status"]] = c.get(r["status"], 0) + 1
    return c


# ── phase 3 ──────────────────────────────────────────────────────────────────────────────────────────────────
def _event_key(cfg: ReplayConfig) -> Tuple[float, float, float]:
    return (cfg.delta, cfg.latency_s, cfg.phantom)


def _replay_symbol(job) -> Dict[str, Any]:
    row, root, cfgs = job
    pan = D.load_panel(row, root)
    cache: Dict[Tuple[float, float, float], Any] = {}
    out: Dict[str, Any] = {"symbol": row["symbol"], "prints": int(pan.p_ts.size), "q75": pan.taker_mark_q75(),
                           "index_minutes": int(np.isfinite(pan.ic).sum()), "cells": {}}
    for cfg in cfgs:
        key = _event_key(cfg)
        if key not in cache:
            cache[key] = build_events(pan, delta=cfg.delta, latency_s=cfg.latency_s, phantom=cfg.phantom)
        res = run([SymbolSim(pan, cfg, events=cache[key])])
        out["cells"][cfg.label()] = {"round_trips": res["round_trips"], "episodes": res["episodes"],
                                     "fallbacks": res["fallbacks"]}
    return out


def _sims_symbol(job) -> List[SymbolSim]:
    row, root, cfgs = job
    pan = D.load_panel(row, root)
    cache: Dict[Tuple[float, float, float], Any] = {}
    sims = []
    for cfg in cfgs:
        key = _event_key(cfg)
        if key not in cache:
            cache[key] = build_events(pan, delta=cfg.delta, latency_s=cfg.latency_s, phantom=cfg.phantom)
        sims.append(SymbolSim(pan, cfg, events=cache[key]))
    return sims


def grid_cells() -> List[ReplayConfig]:
    return [ReplayConfig(delta=d, size_usd=s) for d in _RR.deltas for s in _RR.sizes_usd]


def sensitivity_cells(base: ReplayConfig) -> List[ReplayConfig]:
    """The pre-registered sensitivities around one cell (phase 5)."""
    return [
        replace(base, latency_s=_RR.latency_sensitivity_s),
        replace(base, phantom=_RR.phantom_threshold_sensitivity),
        replace(base, hedge_half_spread=_RR.hedge_half_spread_sensitivity),
        replace(base, funding_timing="B"),
        replace(base, whole_order=True),
        replace(base, kraken_maker_fee=_RR.kraken_taker_fee),  # amendment 1: every Kraken fill pays the taker fee
        replace(base, hedge_half_spread=0.0015),  # amendment 2: +10 bp adverse on every hedge leg (price-model risk)
    ]


def _symbol_rows(args, root):
    uni = D.load_universe(root)
    use = D.replay_symbols(uni, root)
    by = {r["symbol"]: r for r in D.members(uni)}
    syms = use["use"] if not args.symbols else [s for s in args.symbols if s in by]
    return uni, use, [by[s] for s in syms]


def cmd_replay(args) -> Dict[str, Any]:
    root = Path(args.root) if args.root else None
    out = _out_dir(args, "replay_sens" if args.sensitivities else "replay")
    uni, use, rows = _symbol_rows(args, root)
    if args.sensitivities:
        cfgs = sensitivity_cells(ReplayConfig(delta=args.delta, size_usd=args.size))
        n_cells = 1
    else:
        cfgs = grid_cells()
        n_cells = len(cfgs)
        cfgs = cfgs + [replace(c, funding_timing="B") for c in cfgs]  # amendment 2: timing B reported next to A
    _log(f"replay: {len(rows)} symbols (prints prefix {len(use['prefix'])}/{len(use['order'])}, complete={use['complete']}), {len(cfgs)} configurations")
    jobs = [(r, root, cfgs) for r in rows]
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        per = list(ex.map(_replay_symbol, jobs))
    start, end = window.START_MS, window.cutoff_ms()
    cells = []
    for cfg in cfgs:
        lab = cfg.label()
        rts = [rt for p in per for rt in p["cells"][lab]["round_trips"]]
        eps = [e for p in per for e in p["cells"][lab]["episodes"]]
        cell = A.g2_cell(rts, eps, cfg, start_ms=start, end_ms=end, n_cells=n_cells)
        cell["by_symbol"] = A.by_symbol(rts)
        cell["fallbacks"] = {k: int(sum(p["cells"][lab]["fallbacks"][k] for p in per)) for k in ("fstar", "pi_missing", "missing_kraken_rate_hours", "missing_hl_rate_hours", "non_book_prints_excluded")}
        cells.append(cell)
        _csv(out / f"round_trips_{lab}.csv", rts)
        _register(args, "crypto.thinbook.replay" + (".sensitivity" if args.sensitivities else ""), asdict(cfg),
                  {k: v for k, v in cell.items() if k != "by_symbol"},
                  "phase 5: sensitivity of the replay" if args.sensitivities else "phase 3: one cell of the pre-registered grid")
        s = cell["net_per_round_trip"]
        _log(f"  {lab:<28} trips {cell['round_trips']:>5}  net/trip {s['point']:+.5f}  lower {s['lower']:+.5f}  "
             f"KM fill {cell['km_full_fill_12h']:.2f}  {'PASS' if cell['passed'] else 'fail'}")
    sel = A.select_cell([c for c in cells if "timingB" not in c["label"]]) if not args.sensitivities else None
    res = {"symbols": [r["symbol"] for r in rows], "prints_prefix": use, "cells": cells, "g2": sel,
           "per_symbol_data": [{k: v for k, v in p.items() if k != "cells"} for p in per]}
    _dump(out / "replay.json", res)
    if sel is not None:
        _register(args, "crypto.thinbook.g2", {"cells": [c["label"] for c in cells]}, {"g2": sel, "symbols": len(rows),
                  "prints_complete": use["complete"]}, "gate G2")
        _log(f"G2 {'PASS' if sel['passed'] else 'FAIL'}: selected {sel['selected']} -> {out}")
    return res


# ── phase 4 ──────────────────────────────────────────────────────────────────────────────────────────────────
def cmd_portfolio(args) -> Dict[str, Any]:
    root = Path(args.root) if args.root else None
    out = _out_dir(args, "portfolio_sens" if args.sensitivities else "portfolio")
    uni, use, rows = _symbol_rows(args, root)
    base = ReplayConfig(delta=args.delta, size_usd=args.size)
    cfgs = [base] + (sensitivity_cells(base) if args.sensitivities else [])
    levs = [5.0] if args.sensitivities else list(R.PortfolioRule().leverages)
    results = []
    bench = None
    for cfg in cfgs:
        if cfg is not base:
            levs = [5.0]
        for lev in levs:
            with ProcessPoolExecutor(max_workers=args.workers) as ex:  # fresh state machines for every run
                sims = [s[0] for s in ex.map(_sims_symbol, [(r, root, [cfg]) for r in rows])]
            if bench is None:
                bench = A.benchmark_returns(sims)
            res = run(sims, PortfolioConfig(leverage=lev))
            summ = A.portfolio_summary(res["portfolio"], res["totals"], bench=bench["returns"])
            summ["label"] = cfg.label()
            summ["round_trips"] = len(res["round_trips"])
            summ["nav"] = list(res["portfolio"].nav)
            results.append(summ)
            _register(args, "crypto.thinbook.portfolio" + (".sensitivity" if cfg is not base else ""),
                      {"replay": asdict(cfg), "portfolio": asdict(PortfolioConfig(leverage=lev))},
                      {k: v for k, v in summ.items() if k not in ("nav", "liquidation_events")},
                      "phase 4: two-venue portfolio" if cfg is base else "phase 5: sensitivity of the portfolio")
            d = summ["daily"]
            _log(f"  {cfg.label():<28} lev {lev:g}: net/day {d['mean']:+.5f} ± {d['se_nw']:.5f} (NW)  MDE {d['mde']:.5f}  "
                 f"maxDD {summ['max_drawdown']:.3f}  liquidations {summ['liquidations']}  invested {summ['share_days_invested']:.2f}")
    pr = R.PortfolioRule()
    main = {r["leverage"]: r for r in results if r["label"] == base.label()}
    g3 = None
    if not args.sensitivities:
        liq_low = sum(main[lv]["liquidations"] for lv in main if lv <= 3.0)
        net5 = main[5.0]["daily"]["mean"]
        g3 = {"net_per_day_lev5": net5, "liquidations_lev_le_3": liq_low,
              "passed": bool(net5 >= pr.g3_min_net_per_day and liq_low == 0)}
        _register(args, "crypto.thinbook.g3", {"cell": base.label()}, {"g3": g3, "symbols": len(rows)}, "gate G3")
        _log(f"G3 {'PASS' if g3['passed'] else 'FAIL'}: net/day at leverage 5 = {net5:+.5f}, liquidations at leverage <= 3: {liq_low}")
    res = {"cell": base.label(), "symbols": [r["symbol"] for r in rows], "runs": results, "g3": g3,
           "benchmark": {"coins": bench["coins"], "nav": bench["nav"]} if bench else None}
    _dump(out / "portfolio.json", res)
    _log(f"-> {out}")
    return res


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m crypto.thinbook")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    fetch_cli.add_fetch_arguments(f)
    for name in ("map", "replay", "portfolio", "all"):
        p = sub.add_parser(name)
        p.add_argument("--root")
        p.add_argument("--out")
        p.add_argument("--registry", default=str(REGISTRY))
        p.add_argument("--workers", type=int, default=4)
        p.add_argument("--symbols", nargs="*")
        p.add_argument("--delta", type=float, default=0.0010)
        p.add_argument("--size", type=float, default=100.0)
        p.add_argument("--sensitivities", action="store_true")
    args = ap.parse_args(argv)
    if args.cmd == "fetch":
        uni = None
        try:
            uni = [{"symbol": r["symbol"], "hl_coin": r["hl_coin"]} for r in D.stage1(getattr(args, "root", None)) if r["status"] == "ok"]
        except FileNotFoundError:
            pass
        fetch_cli.run_fetch(args, universe=uni)
        return 0
    if args.cmd == "map":
        cmd_map(args)
    elif args.cmd == "replay":
        cmd_replay(args)
    elif args.cmd == "portfolio":
        cmd_portfolio(args)
    else:
        m = cmd_map(args)
        if not m["g1"]["passed"]:
            _log("stopped at G1")
            return 0
        args.out = None
        r = cmd_replay(args)
        if not r["g2"]["passed"]:
            _log("stopped at G2")
            return 0
        best = next(c for c in r["cells"] if c["label"] == r["g2"]["selected"])
        args.delta, args.size, args.out = best["delta"], best["size_usd"], None
        cmd_portfolio(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
