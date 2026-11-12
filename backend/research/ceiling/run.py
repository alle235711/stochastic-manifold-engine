"""
Orchestration of the map: sources -> 1-second bars -> collectors -> cells -> outputs, plus the registry line.

One pass over the events per symbol (constant memory: the collectors keep at most a few multiples of `max_samples`
rows), the holdout checked before any read, peak RSS measured and reported against the 1.5 GB budget.
"""

from __future__ import annotations

import hashlib
import json
import resource
import sys
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from crypto import holdout, paths
from crypto.fees import FeeBook
from crypto.mm.sources import NS_PER_DAY, SourceError, day_start_ns, days
from models.ceiling import costs as C

from . import VERSION
from . import features as F
from . import report as R
from . import sources as S
from .bars import BarBuilder, attach_funding
from .cells import evaluate_cell
from .collect import Collector
from .config import SLOW_FROM_S, MapConfig

STUDY = "ceiling_map"
RSS_BUDGET_MB = 1500.0
TAIL_GAP_S = 60.0  # bars later than this after the last event of the data are not used (partial days)


@dataclass
class RunSpec:
    source: str  # "bulk" | "rec"
    symbols: List[str]
    first: date
    last: date
    slow_first: Optional[date] = None
    slow_last: Optional[date] = None
    trades_dataset: str = "trades"
    bulk_cache: Optional[Path] = None
    rec_dir: Optional[Path] = None
    eq_dir: Optional[Path] = None
    rec_split: Optional[Path] = None
    underlying: Optional[str] = None
    feed: str = "iex"
    exchange: str = "binance"
    market: str = "usdm"
    out_dir: Optional[Path] = None
    registry_path: Optional[Path] = None
    no_registry: bool = False
    today: Optional[date] = None
    passive_cost: Dict[str, float] = field(default_factory=dict)  # symbol -> measured net passive cost, fraction
    extra: Dict[str, Any] = field(default_factory=dict)

    def slow_window(self) -> Tuple[date, date]:
        return (self.slow_first or self.first, self.slow_last or self.last)


def peak_rss_mb() -> float:
    kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return kb / (1024.0 * 1024.0) if sys.platform == "darwin" else kb / 1024.0


def stream_horizons(spec: RunSpec, cfg: MapConfig) -> List[int]:
    return [h for h in cfg.horizons_s if spec.source == "rec" or h < SLOW_FROM_S]


def slow_horizons(spec: RunSpec, cfg: MapConfig) -> List[int]:
    return [h for h in cfg.horizons_s if spec.source == "bulk" and h >= SLOW_FROM_S]


def check_holdout(spec: RunSpec, cfg: MapConfig) -> Dict[str, Any]:
    """Refuse the whole run before any read; returns the description of the guards in force."""
    info: Dict[str, Any] = {"holdout": holdout.describe(spec.today), "rec_split": None}
    if spec.last < spec.first:
        raise S.MapSourceError("--to must not precede --from")
    if spec.source == "bulk":
        if stream_horizons(spec, cfg):
            S.check_window(spec.first, spec.last, what=f"{spec.symbols} streams", today=spec.today)
        if slow_horizons(spec, cfg):
            lo, hi = spec.slow_window()
            S.check_window(lo, hi, what=f"{spec.symbols} klines/funding", today=spec.today)
    else:
        split = S.load_split(spec.rec_split, spec.registry_path)
        split.assert_window(day_start_ns(spec.first), day_start_ns(spec.last) + NS_PER_DAY)
        info["rec_split"] = split.describe()
    return info


def _stream_symbol(sym: str, spec: RunSpec, cfg: MapConfig, client, fee: Optional[float], split, tally: Dict[str, Any]
                   ) -> Dict[int, Collector]:
    hs = stream_horizons(spec, cfg)
    if not hs:
        return {}
    n_days = (spec.last - spec.first).days + 1
    cols = {h: Collector(sym, h, cfg, n_days * (86_400 // h), fee) for h in hs}
    steps: Tuple[np.ndarray, np.ndarray] = (np.zeros(0, dtype=np.int64), np.zeros(0))
    if spec.source == "bulk" and "funding" in cfg.families or "all" in cfg.families and spec.source == "bulk":
        try:
            ts, rate, note = S.funding_steps(client, spec.bulk_cache or paths.bulk_cache_dir(), sym, spec.first,
                                             spec.last, today=spec.today)
            steps = (ts, rate)
            tally.setdefault("notes", []).append(f"{sym} funding: {note}")
        except holdout.HoldoutViolation:
            raise
        except Exception as exc:  # noqa: BLE001 — the funding family is reported missing, never invented
            tally.setdefault("notes", []).append(f"{sym} funding: non disponibile ({type(exc).__name__}: {exc})")

    def on_day(d0: int, arrays: Dict[str, np.ndarray]) -> None:
        if steps[0].size:
            attach_funding(arrays, d0, steps[0], steps[1])
        for h, col in cols.items():
            col.add_day(d0, F.aggregate(arrays, h))

    builder = BarBuilder(on_day, stale_s=cfg.underlying_stale_s)
    stats: Dict[str, int] = {}
    if spec.source == "bulk":
        cache = spec.bulk_cache or paths.bulk_cache_dir()
        for d in days(spec.first, spec.last):
            d0 = day_start_ns(d)
            try:
                for e in S.bulk_day_events(client, cache, sym, d, trades_dataset=spec.trades_dataset,
                                           today=spec.today, stats=stats):
                    builder.feed(e)
                tally["inputs"] = tally.get("inputs", 0) + 2
            except SourceError as exc:
                builder.add_gap(d0, d0 + NS_PER_DAY)
                tally.setdefault("notes", []).append(f"{sym} {d}: giorno assente ({exc})")
            builder.finish(d0 + NS_PER_DAY, tail_gap_s=TAIL_GAP_S)
    else:
        events = S.rec_events(sym, spec.first, spec.last, split=split, rec_dir=spec.rec_dir, eq_dir=spec.eq_dir,
                              underlying=spec.underlying, feed=spec.feed, exchange=spec.exchange, market=spec.market,
                              stats=stats)
        for e in events:
            builder.feed(e)
        builder.finish(day_start_ns(spec.last) + NS_PER_DAY, tail_gap_s=TAIL_GAP_S)
    tally["events"] = tally.get("events", 0) + builder.events
    tally.setdefault("stats", {})[sym] = stats
    for c in cols.values():
        c.finish()
    return cols


def _slow_symbol(sym: str, spec: RunSpec, cfg: MapConfig, client, fee: Optional[float], tally: Dict[str, Any]
                 ) -> Dict[int, Collector]:
    hs = slow_horizons(spec, cfg)
    if not hs:
        return {}
    lo, hi = spec.slow_window()
    cache = spec.bulk_cache or paths.bulk_cache_dir()
    df, note = S.hourly_klines(client, cache, sym, lo, hi, today=spec.today)
    tally.setdefault("notes", []).append(f"{sym} klines 1h: {note}")
    if df is None or df.empty:
        return {}
    ts, rate, fnote = S.funding_steps(client, cache, sym, lo, hi, today=spec.today)
    tally.setdefault("notes", []).append(f"{sym} funding (klines window): {fnote}")
    hourly = S.klines_to_bars(df, lo, hi, ts, rate)
    spread = C.ohlc_half_spread(hourly["mid_end"][hourly["gap"] == 0], hourly["high"][hourly["gap"] == 0],
                                hourly["low"][hourly["gap"] == 0])
    tally["inputs"] = tally.get("inputs", 0) + len(S.months_between(lo, hi)) * 2
    cols: Dict[int, Collector] = {}
    for h in hs:
        c = Collector(sym, h, cfg, hourly["mid_end"].size // (h // 3600), fee)
        c.add_series(S.aggregate_hourly(hourly, h // 3600))
        c.finish()
        hs_proxy = spread["half_spread"]
        c.hs_sum, c.hs_n = (hs_proxy, 1) if hs_proxy == hs_proxy else (0.0, 0)
        cols[h] = c
    return cols


def _unavailable(spec: RunSpec, h: int, fam: str) -> str:
    if fam == "underlying" and (spec.source == "bulk" or not spec.underlying):
        return "famiglia non disponibile: sottostante solo con --source rec e --underlying SYM"
    if spec.source == "bulk" and h >= SLOW_FROM_S and fam == "book":
        return "famiglia non disponibile: i klines non hanno il book"
    return ""


def run_map(spec: RunSpec, cfg: MapConfig, *, client=None, fees: Optional[FeeBook] = None,
            argv: Optional[List[str]] = None) -> Dict[str, Any]:
    cfg.validate()
    t0 = time.time()
    guards = check_holdout(spec, cfg)
    split = None
    if spec.source == "rec":
        split = S.load_split(spec.rec_split, spec.registry_path)
    fees = fees or FeeBook.load()
    tally: Dict[str, Any] = {}
    rows: List[Dict[str, Any]] = []
    for sym in spec.symbols:
        fee = fees.rate(spec.exchange, spec.market, sym, "taker")
        collectors: Dict[int, Collector] = {}
        collectors.update(_stream_symbol(sym, spec, cfg, client, fee, split, tally))
        collectors.update(_slow_symbol(sym, spec, cfg, client, fee, tally))
        for h in cfg.horizons_s:
            col = collectors.get(h)
            for fam in cfg.families:
                reason = _unavailable(spec, h, fam)
                if col is None:
                    from .cells import CellInput
                    ci = CellInput(sym, h, fam, fee_taker=fee, available=False,
                                   unavailable_reason=reason or "nessun dato per questo orizzonte")
                else:
                    ci = col.cell(fam, unavailable=reason)
                    if reason:
                        ci.available, ci.unavailable_reason = False, reason
                ci.passive_cost = spec.passive_cost.get(sym)
                rows.append(evaluate_cell(ci, cfg))
    out = Path(spec.out_dir) if spec.out_dir else paths.data_root() / "ceiling" / datetime.now(
        timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out.mkdir(parents=True, exist_ok=True)
    csv_path = out / "map.csv"
    R.write_csv(rows, csv_path)
    window = f"{spec.first}..{spec.last}"
    meta = {
        "version": VERSION, "source": spec.source, "symbols": list(spec.symbols), "window": window,
        "slow_window": (f"{spec.slow_window()[0]}..{spec.slow_window()[1]}" if slow_horizons(spec, cfg) else None),
        "horizons_s": list(cfg.horizons_s), "families": list(cfg.families), "target_per_day": cfg.target_per_day,
        "target_log": cfg.target_log, "arith_sd": cfg.arith_sd, "config": cfg.as_dict(),
        "config_digest": cfg.digest(), "holdout": guards["holdout"]["holdout_start"], "guards": guards,
        "passive_cost": dict(spec.passive_cost),
        "seconds": time.time() - t0, "peak_rss_mb": peak_rss_mb(), "events": tally.get("events", 0),
        "inputs": tally.get("inputs", 0), "notes": tally.get("notes", []), "argv": argv,
        "csv_sha256": hashlib.sha256(csv_path.read_bytes()).hexdigest(), "n_cells": len(rows),
    }
    (out / "report.md").write_text(R.render(meta, rows), encoding="utf-8")
    (out / "meta.json").write_text(json.dumps(meta, indent=2, default=str, sort_keys=True), encoding="utf-8")
    counts = {v: sum(1 for r in rows if r["verdict"] == v) for v in R.CODE}
    if not spec.no_registry:
        from research.registry import append_trial

        append_trial(
            STUDY, label="exploratory",
            metrics={"n_cells": len(rows), "excluded": counts.get("ESCLUSO", 0),
                     "not_excluded": counts.get("NON ESCLUSO", 0), "undetermined": counts.get("NON DETERMINABILE", 0),
                     "peak_rss_mb": meta["peak_rss_mb"], "seconds": meta["seconds"], "csv_sha256": meta["csv_sha256"]},
            config={"source": spec.source, "symbols": list(spec.symbols), "map": cfg.as_dict(),
                    "config_digest": cfg.digest(), "underlying": spec.underlying, "version": VERSION,
                    "passive_cost": dict(spec.passive_cost)},
            dataset_window={"first": str(spec.first), "last": str(spec.last), "slow": meta["slow_window"],
                            "holdout_start": guards["holdout"]["holdout_start"], "rec_split": guards["rec_split"]},
            path=spec.registry_path,
        )
    return {"rows": rows, "meta": meta, "out_dir": out}
