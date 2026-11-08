"""
crypto/scan.py — Path B opportunity map: which spot pairs could a small passive
market maker plausibly earn from? (descriptive; no orders, public data only)

    python -m crypto.scan [--samples 30 --interval-s 60 --capital 1000 --target-pct-day 1.0
                           --participation-cap 0.05 --min-volume-usdt 50000 --min-trades-day 1000
                           --keep-stable-pairs --market spot --exchange binance --out DIR]

Identity used throughout:  net %/day = daily turnover x net capture per unit of turnover.

Per symbol (round trip = rest a bid, get filled, rest an ask, get filled):
    s            = median over N samples of (ask - bid) / mid            [fraction]
    capture_rt   = s - 2 * maker_fee                                      [fraction of notional]
    capture/turn = capture_rt / 2      (a round trip turns over 2 x notional)
    turnover needed for target%/day on capital C = C * target / (capture/turn)
    participation needed = turnover needed / 24h quote volume (USDT)
    feasible = participation needed <= cap (default 5 %)

  !! MISSING and not estimated here: ADVERSE SELECTION (the fills we get are the
  !! ones where price then moves against us), queueing/fill probability, inventory
  !! risk, tick-size limits on quoting inside the spread, latency. `capture_rt` is
  !! therefore an UPPER BOUND; the C1 fill simulation (fill only if a trade prints
  !! THROUGH our price) is what turns it into a number. `feasible` is only a
  !! necessary condition on volume.

Fees come from crypto/fees.json. Unknown (null) fee -> the symbol is listed with
fee "unknown" and has NO net figure (never assumed).

Weights (verified, spot): exchangeInfo 20, ticker/24hr (all, MINI) 80,
ticker/bookTicker (all) 4 per sample. Defaults (30 samples) cost ~220 weight in
total, i.e. well inside 6000/min; pacing is by `--interval-s` and the limiter's
per-minute budget.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from research import registry

from . import paths
from .adapters import BookTop, ExchangeAdapter, SymbolInfo, Ticker24h, get_adapter
from .fees import FeeBook

# Hard-coded and in need of maintenance: a pair is "stablecoin vs stablecoin" when BOTH legs are here.
STABLECOINS = frozenset(
    {
        "USDT",
        "USDC",
        "FDUSD",
        "BUSD",
        "TUSD",
        "USDP",
        "DAI",
        "USD1",
        "USDE",
        "PYUSD",
        "EURI",
        "AEUR",
        "XUSD",
        "USDS",
        "RLUSD",
        "BFUSD",
        "UST",
        "SUSD",
        "GUSD",
        "EURT",
        "USDD",
    }
)
STUDY = "crypto.scan.path_b"


# ── pure computations (unit-tested) ────────────────────────────────────────────────────
def usdt_rates(tickers: Sequence[Ticker24h]) -> Dict[str, float]:
    """asset -> USDT price from the pairs ASSETUSDT (direct) or USDTASSET (inverse). USDT -> 1."""
    rates: Dict[str, float] = {"USDT": 1.0}
    for t in tickers:
        if t.symbol.endswith("USDT") and t.last_price > 0:
            rates.setdefault(t.symbol[: -len("USDT")], t.last_price)
    for t in tickers:
        if t.symbol.startswith("USDT") and t.last_price > 0:
            rates.setdefault(t.symbol[len("USDT") :], 1.0 / t.last_price)
    return rates


def to_usdt(quote: str, amount: float, rates: Mapping[str, float]) -> Optional[float]:
    r = rates.get(quote)
    return None if r is None else amount * r


def is_stable_pair(info: SymbolInfo, stables: frozenset = STABLECOINS) -> bool:
    return info.base in stables and info.quote in stables


@dataclass
class SpreadSamples:
    rel_spread: List[float] = field(default_factory=list)
    spread_ticks: List[float] = field(default_factory=list)
    top_notional: List[float] = field(default_factory=list)  # min(bid_notional, ask_notional), quote units
    invalid: int = 0


def accumulate_sample(
    acc: Dict[str, SpreadSamples], book: Sequence[BookTop], ticks: Mapping[str, Optional[float]]
) -> None:
    for b in book:
        a = acc.setdefault(b.symbol, SpreadSamples())
        if not (b.bid > 0 and b.ask > 0 and b.ask > b.bid):
            a.invalid += 1
            continue
        mid = 0.5 * (b.bid + b.ask)
        a.rel_spread.append((b.ask - b.bid) / mid)
        tick = ticks.get(b.symbol)
        if tick:
            a.spread_ticks.append((b.ask - b.bid) / tick)
        a.top_notional.append(min(b.bid * b.bid_qty, b.ask * b.ask_qty))


def _q(values: Sequence[float], q: float) -> Optional[float]:
    return float(np.percentile(values, q)) if len(values) else None


def capture_metrics(
    median_spread: Optional[float],
    maker_fee: Optional[float],
    *,
    capital: float,
    target_pct_day: float,
    volume_usdt: Optional[float],
    participation_cap: float,
) -> Dict[str, Any]:
    """Fee-dependent figures; every net figure is None when the fee is unknown or the inputs are missing."""
    out: Dict[str, Any] = {
        "capture_rt": None,
        "capture_per_turnover": None,
        "turnover_mult": None,
        "turnover_usd": None,
        "participation": None,
        "feasible": None,
        "edge_flag": None,
    }
    if median_spread is None:
        out["edge_flag"] = "no_spread_data"
        return out
    if maker_fee is None:
        out["edge_flag"] = "fee_unknown"
        return out
    rt = median_spread - 2.0 * maker_fee
    out["capture_rt"] = rt
    out["capture_per_turnover"] = rt / 2.0
    if rt <= 0:
        out["edge_flag"] = "spread_below_2x_maker_fee"
        out["feasible"] = False
        return out
    mult = (target_pct_day / 100.0) / (rt / 2.0)  # turnover as multiples of capital per day
    out["turnover_mult"] = mult
    out["turnover_usd"] = mult * capital
    out["edge_flag"] = "ok"
    if volume_usdt and volume_usdt > 0:
        out["participation"] = out["turnover_usd"] / volume_usdt
        out["feasible"] = out["participation"] <= participation_cap
    else:
        out["edge_flag"] = "volume_unconverted"
    return out


def build_rows(
    infos: Sequence[SymbolInfo],
    tickers: Sequence[Ticker24h],
    samples: Mapping[str, SpreadSamples],
    *,
    fees: FeeBook,
    exchange: str,
    market: str,
    capital: float,
    target_pct_day: float,
    participation_cap: float,
) -> List[Dict[str, Any]]:
    by_t = {t.symbol: t for t in tickers}
    rates = usdt_rates(tickers)
    rows: List[Dict[str, Any]] = []
    for info in infos:
        t = by_t.get(info.symbol)
        s = samples.get(info.symbol)
        vol = to_usdt(info.quote, t.quote_volume, rates) if t else None
        med = _q(s.rel_spread, 50) if s else None
        maker = fees.rate(exchange, market, info.symbol, "maker")
        cm = capture_metrics(
            med,
            maker,
            capital=capital,
            target_pct_day=target_pct_day,
            volume_usdt=vol,
            participation_cap=participation_cap,
        )
        count = t.trade_count if t else None
        rows.append(
            {
                "symbol": info.symbol,
                "base": info.base,
                "quote": info.quote,
                "stable_pair": is_stable_pair(info),
                "volume_usdt_24h": vol,
                "trades_24h": count,
                "avg_trade_usdt": (vol / count) if (vol is not None and count) else None,
                "n_samples": len(s.rel_spread) if s else 0,
                "n_invalid": s.invalid if s else 0,
                "spread_bps_p25": _bps(_q(s.rel_spread, 25)) if s else None,
                "spread_bps_median": _bps(med),
                "spread_bps_p75": _bps(_q(s.rel_spread, 75)) if s else None,
                "spread_ticks_median": _q(s.spread_ticks, 50) if s else None,
                "top_notional_quote_median": _q(s.top_notional, 50) if s else None,
                "maker_fee": maker if maker is not None else "unknown",
                "capture_rt_bps_pre_adverse_selection": _bps(cm["capture_rt"]),
                "capture_per_turnover_bps_pre_adverse_selection": _bps(cm["capture_per_turnover"]),
                "turnover_mult_of_capital_for_target": cm["turnover_mult"],
                "turnover_usd_for_target": cm["turnover_usd"],
                "participation_needed_pct": None if cm["participation"] is None else 100.0 * cm["participation"],
                "feasible_at_cap": cm["feasible"],
                "edge_flag": cm["edge_flag"],
            }
        )
    return rows


def _bps(x: Optional[float]) -> Optional[float]:
    return None if x is None else x * 1e4


def apply_filters(
    rows: Sequence[Dict[str, Any]], *, min_volume_usdt: float, min_trades_day: int, keep_stable_pairs: bool
) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    kept, dropped = [], {
        "stable_pair": 0,
        "volume_below_min_or_unconverted": 0,
        "trades_below_min": 0,
        "no_spread_samples": 0,
    }
    for r in rows:
        if r["stable_pair"] and not keep_stable_pairs:
            dropped["stable_pair"] += 1
        elif r["volume_usdt_24h"] is None or r["volume_usdt_24h"] < min_volume_usdt:
            dropped["volume_below_min_or_unconverted"] += 1
        elif (r["trades_24h"] or 0) < min_trades_day:
            dropped["trades_below_min"] += 1
        elif r["n_samples"] == 0:
            dropped["no_spread_samples"] += 1
        else:
            kept.append(r)
    return kept, dropped


def rank(rows: Sequence[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """(ranked net-known with positive capture, fee-unknown by spread desc, no-edge)."""
    ranked = [r for r in rows if r["edge_flag"] == "ok"]
    ranked.sort(key=lambda r: (r["participation_needed_pct"], -r["capture_per_turnover_bps_pre_adverse_selection"]))
    unknown = [r for r in rows if r["edge_flag"] == "fee_unknown"]
    unknown.sort(key=lambda r: -(r["spread_bps_median"] or 0.0))
    noedge = [r for r in rows if r["edge_flag"] not in ("ok", "fee_unknown")]
    return ranked, unknown, noedge


# ── I/O ─────────────────────────────────────────────────────────────────────────────────────
def collect(
    adapter: ExchangeAdapter,
    market: str,
    *,
    samples: int,
    interval_s: float,
    sleep: Callable[[float], None] = time.sleep,
    log: Callable[[str], None] = lambda m: None,
):
    infos = [i for i in adapter.exchange_info(market) if i.status == "TRADING" and i.spot_trading_allowed]
    tickers = adapter.ticker_24h(market)
    ticks = {i.symbol: i.tick_size for i in infos}
    wanted = {i.symbol for i in infos}
    acc: Dict[str, SpreadSamples] = {}
    for n in range(samples):
        t0 = time.monotonic()
        book = [b for b in adapter.book_tickers(market) if b.symbol in wanted]
        accumulate_sample(acc, book, ticks)
        log(f"sample {n + 1}/{samples}: {len(book)} books")
        if n + 1 < samples:
            sleep(max(0.0, interval_s - (time.monotonic() - t0)))
    return infos, tickers, acc


CSV_COLUMNS = [
    "rank",
    "symbol",
    "base",
    "quote",
    "volume_usdt_24h",
    "trades_24h",
    "avg_trade_usdt",
    "n_samples",
    "n_invalid",
    "spread_bps_p25",
    "spread_bps_median",
    "spread_bps_p75",
    "spread_ticks_median",
    "top_notional_quote_median",
    "maker_fee",
    "capture_rt_bps_pre_adverse_selection",
    "capture_per_turnover_bps_pre_adverse_selection",
    "turnover_mult_of_capital_for_target",
    "turnover_usd_for_target",
    "participation_needed_pct",
    "feasible_at_cap",
    "edge_flag",
    "stable_pair",
]


def write_csv(path: Path, ranked, unknown, noedge) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        w.writeheader()
        for i, r in enumerate(ranked, 1):
            w.writerow({**r, "rank": i})
        for r in unknown + noedge:
            w.writerow({**r, "rank": ""})


def _fmt(x: Any, nd: int = 2) -> str:
    if x is None:
        return "–"
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, float):
        return f"{x:,.{nd}f}"
    return str(x)


def render_markdown(meta: Mapping[str, Any], ranked, unknown, noedge, dropped, top: int) -> str:
    L: List[str] = []
    L.append(f"# Path B opportunity map — {meta['exchange']} {meta['market']}  ({meta['started_utc']})\n")
    L.append(
        f"- Samples: {meta['samples']} x every {meta['interval_s']} s  |  capital {meta['capital']} USDT  |  "
        f"target {meta['target_pct_day']} %/day  |  participation cap {100 * meta['participation_cap']:.1f} %"
    )
    L.append(
        f"- Filters: min 24h volume {meta['min_volume_usdt']:,.0f} USDT, min {meta['min_trades_day']} trades/day, "
        f"stable-vs-stable {'kept' if meta['keep_stable_pairs'] else 'excluded'}"
    )
    L.append(f"- Fees: {meta['fee_status']}")
    L.append(f"- Dropped by filters: {json.dumps(dropped)}\n")
    L.append(
        "> **CAVEATS.** `capture` = median spread − 2×maker fee. **Adverse selection is NOT included** "
        "(and neither are fill probability, queue position, inventory risk, latency): "
        "every net figure is an UPPER BOUND. "
        "`feasible` only compares the turnover needed with a share of 24h volume. Not a signal, not advice.\n"
    )
    cols = [
        "#",
        "symbol",
        "vol 24h (USDT)",
        "trades/day",
        "spread bps (p25/med/p75)",
        "ticks",
        "capture/turn bps",
        "turnover x capital",
        "partic. %",
        "feasible",
    ]
    L.append(f"## Ranked (fee known, positive capture) — top {min(top, len(ranked))} of {len(ranked)}\n")
    if ranked:
        L.append("| " + " | ".join(cols) + " |")
        L.append("|" + "|".join(["---"] * len(cols)) + "|")
        for i, r in enumerate(ranked[:top], 1):
            L.append(
                f"| {i} | {r['symbol']} | {_fmt(r['volume_usdt_24h'], 0)} | {_fmt(r['trades_24h'], 0)} | "
                f"{_fmt(r['spread_bps_p25'], 1)}/{_fmt(r['spread_bps_median'], 1)}/{_fmt(r['spread_bps_p75'], 1)} | "
                f"{_fmt(r['spread_ticks_median'], 1)} | "
                f"{_fmt(r['capture_per_turnover_bps_pre_adverse_selection'], 2)} | "
                f"{_fmt(r['turnover_mult_of_capital_for_target'], 1)} | {_fmt(r['participation_needed_pct'], 3)} | "
                f"{_fmt(r['feasible_at_cap'])} |"
            )
    else:
        L.append(
            "_No symbol has a known maker fee and positive capture. Fill backend/crypto/fees.json from the official "
            "fee schedule, then re-run._"
        )
    L.append(
        f"\n## Fee unknown — listed, NO net figure (top {min(top, len(unknown))} of {len(unknown)} by median spread)\n"
    )
    if unknown:
        L.append("| symbol | vol 24h (USDT) | trades/day | spread bps (p25/med/p75) | ticks | top-of-book notional |")
        L.append("|---|---|---|---|---|---|")
        for r in unknown[:top]:
            L.append(
                f"| {r['symbol']} | {_fmt(r['volume_usdt_24h'], 0)} | {_fmt(r['trades_24h'], 0)} | "
                f"{_fmt(r['spread_bps_p25'], 1)}/{_fmt(r['spread_bps_median'], 1)}/{_fmt(r['spread_bps_p75'], 1)} | "
                f"{_fmt(r['spread_ticks_median'], 1)} | {_fmt(r['top_notional_quote_median'], 0)} |"
            )
    L.append(f"\n## No edge (spread ≤ 2×maker fee, or no data): {len(noedge)} symbols (see CSV)\n")
    return "\n".join(L) + "\n"


def main(
    argv: Optional[Sequence[str]] = None,
    *,
    adapter: Optional[ExchangeAdapter] = None,
    fees: Optional[FeeBook] = None,
    sleep: Callable[[float], None] = time.sleep,
    registry_path: Optional[Path] = None,
) -> int:
    ap = argparse.ArgumentParser(prog="python -m crypto.scan", description=__doc__.split("\n\n")[0])
    ap.add_argument("--exchange", default="binance")
    ap.add_argument("--market", default="spot", choices=["spot", "usdm"])
    ap.add_argument("--samples", type=int, default=30)
    ap.add_argument("--interval-s", type=float, default=60.0)
    ap.add_argument("--capital", type=float, default=1000.0, help="USDT")
    ap.add_argument("--target-pct-day", type=float, default=1.0)
    ap.add_argument("--participation-cap", type=float, default=0.05)
    ap.add_argument("--min-volume-usdt", type=float, default=50_000.0)
    ap.add_argument("--min-trades-day", type=int, default=1000)
    ap.add_argument("--keep-stable-pairs", action="store_true")
    ap.add_argument("--top", type=int, default=40)
    ap.add_argument(
        "--weight-budget", type=float, default=0.25, help="fraction of the per-minute REST weight limit to use"
    )
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args(argv)
    if args.samples < 1 or args.interval_s < 0 or not (0 < args.participation_cap <= 1):
        ap.error("samples >= 1, interval-s >= 0, 0 < participation-cap <= 1")

    adapter = adapter or get_adapter(args.exchange)
    if hasattr(adapter, "_fraction"):
        adapter._fraction = args.weight_budget
    fees = fees or FeeBook.load()
    started = datetime.now(timezone.utc)
    print(
        f"[scan] {args.exchange} {args.market}: {args.samples} samples every {args.interval_s:.0f} s", file=sys.stderr
    )
    infos, tickers, acc = collect(
        adapter,
        args.market,
        samples=args.samples,
        interval_s=args.interval_s,
        sleep=sleep,
        log=lambda m: print(f"[scan] {m}", file=sys.stderr),
    )
    rows = build_rows(
        infos,
        tickers,
        acc,
        fees=fees,
        exchange=args.exchange,
        market=args.market,
        capital=args.capital,
        target_pct_day=args.target_pct_day,
        participation_cap=args.participation_cap,
    )
    kept, dropped = apply_filters(
        rows,
        min_volume_usdt=args.min_volume_usdt,
        min_trades_day=args.min_trades_day,
        keep_stable_pairs=args.keep_stable_pairs,
    )
    ranked, unknown, noedge = rank(kept)
    n_unknown_fee = sum(1 for r in rows if r["maker_fee"] == "unknown")
    prov = fees.provenance(args.exchange, args.market)
    meta = {
        "exchange": args.exchange,
        "market": args.market,
        "started_utc": started.strftime("%Y-%m-%d %H:%M:%SZ"),
        "samples": args.samples,
        "interval_s": args.interval_s,
        "capital": args.capital,
        "target_pct_day": args.target_pct_day,
        "participation_cap": args.participation_cap,
        "min_volume_usdt": args.min_volume_usdt,
        "min_trades_day": args.min_trades_day,
        "keep_stable_pairs": args.keep_stable_pairs,
        "fee_status": (
            "all maker fees UNKNOWN (fees.json is empty) — net figures withheld"
            if n_unknown_fee == len(rows)
            else f"{len(rows) - n_unknown_fee}/{len(rows)} symbols with a known maker fee "
            f"(source={prov['source']}, as_of={prov['as_of']})"
        ),
        "n_symbols": len(rows),
        "n_after_filters": len(kept),
        "n_ranked": len(ranked),
        "n_fee_unknown": len(unknown),
        "n_feasible": sum(1 for r in ranked if r["feasible_at_cap"]),
        "dropped": dropped,
        "rest": adapter.weight_stats(args.market) if hasattr(adapter, "weight_stats") else None,
    }
    out = args.out or (paths.scan_dir() / started.strftime("%Y%m%dT%H%M%SZ"))
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "scan.csv", ranked, unknown, noedge)
    (out / "scan.md").write_text(render_markdown(meta, ranked, unknown, noedge, dropped, args.top), encoding="utf-8")
    (out / "meta.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
    registry.append_trial(
        STUDY,
        label="exploratory",
        path=registry_path,
        config={
            k: meta[k]
            for k in (
                "exchange",
                "market",
                "samples",
                "interval_s",
                "capital",
                "target_pct_day",
                "participation_cap",
                "min_volume_usdt",
                "min_trades_day",
                "keep_stable_pairs",
            )
        },
        dataset_window={"live_snapshot_utc": meta["started_utc"], "duration_s": args.samples * args.interval_s},
        metrics={k: meta[k] for k in ("n_symbols", "n_after_filters", "n_ranked", "n_fee_unknown", "n_feasible")},
        note="opportunity map; adverse selection not included",
    )
    print(f"[scan] {meta['n_ranked']} ranked, {meta['n_fee_unknown']} fee-unknown -> {out}", file=sys.stderr)
    print(out / "scan.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
