"""CLI:  python -m reader.history  news | universe | prices | coverage | status

news      load Alpaca news (Benzinga) for [from, to] over REST into the news database, resumable
universe  build   monthly snapshot(s) from the four index lists (current constituents unless a PIT file)
          filter  apply the design B.3 filters to a snapshot (needs prices)
prices    load daily OHLCV (+ splits, dividends) of the universe: ONE source per database
coverage  per ticker x month Benzinga counts and the Z1-Z3 flags (CSV + summary)
status    what is loaded (read only)
Every network step runs where the keys and the network are (the user's laptop); the secrets come
ONLY from the environment (ALPACA_API_KEY_ID, ALPACA_API_SECRET_KEY) and are never printed."""
# flake8: noqa: E501  (report / message strings)

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, List, Optional

import pandas as pd

from ..archiver.alpaca_news import SOURCE
from ..archiver.store import NewsStore
from ..config import (DEFAULT_HISTORY_DIR, install_redaction, load_config, load_secrets, resolve_db_path,
                      resolve_prices_db_path)
from . import coverage as cov
from . import prices as px
from . import universe as uni
from .news import HistoryNewsLoader, utc_range

log = logging.getLogger("reader.history")


def say(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def _setup_logging(level: str) -> None:
    logging.basicConfig(level=getattr(logging, level.upper(), logging.INFO), stream=sys.stderr,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)   # httpx logs full request URLs


def _month_first_day(month: str) -> date:
    return date.fromisoformat(month + "-01")


def _next_month(month: str) -> str:
    y, m = int(month[:4]), int(month[5:7])
    return f"{y + (m == 12):04d}-{(m % 12) + 1:02d}"


def _hist_dir(args) -> Path:
    return Path(args.history_dir) if args.history_dir else DEFAULT_HISTORY_DIR


def _http_get(cfg) -> Callable[[str], str]:
    import httpx

    def get(url: str) -> str:
        r = httpx.get(url, headers={"User-Agent": cfg.history.http_user_agent}, timeout=cfg.history.http_timeout_s,
                      follow_redirects=True)
        r.raise_for_status()
        return r.text
    return get


# ---------------------------------------------------------------------------------- news
def cmd_news(args, cfg, secrets) -> int:
    start, end = utc_range(args.from_, args.to)
    if end <= start:
        say("--to must not be before --from")
        return 2
    if args.rpm:
        cfg = cfg.model_copy(update={"history": cfg.history.model_copy(update={"requests_per_minute": args.rpm})})
    if args.chunk_hours:
        cfg = cfg.model_copy(update={"history": cfg.history.model_copy(update={"chunk_hours": args.chunk_hours})})
    db = resolve_db_path(cfg)
    store = NewsStore(db)
    if args.dry_run:
        loader = HistoryNewsLoader(cfg, "x", "x", store)
        todo, total = loader.pending_chunks(start, end)
        say(f"database: {db}\n{total} chunk(s) of {cfg.history.chunk_hours:g} h in [{start:%Y-%m-%d}, {end:%Y-%m-%d}) UTC; "
            f"{total - len(todo)} already done, {len(todo)} to load; at {cfg.history.requests_per_minute:g} requests/min "
            f"this is at least {len(todo)} requests (about {len(todo) * 60 / cfg.history.requests_per_minute / 60:.1f} min "
            f"per page-per-chunk)")
        store.close()
        return 0
    if not (secrets.alpaca_key_id and secrets.alpaca_secret):
        say("ALPACA_API_KEY_ID / ALPACA_API_SECRET_KEY not set in this shell")
        store.close()
        return 2
    loader = HistoryNewsLoader(cfg, secrets.alpaca_key_id, secrets.alpaca_secret, store, progress=say)
    say(f"database: {db}\nloading news {start:%Y-%m-%d} .. {(end - timedelta(seconds=1)):%Y-%m-%d} UTC "
        f"(origin=historical_rest, {cfg.history.requests_per_minute:g} requests/min)")
    rep = asyncio.run(loader.load(start, end))
    say(f"chunks: planned={rep.chunks_planned} skipped(done)={rep.chunks_skipped_done} loaded={rep.chunks_loaded} "
        f"split={rep.chunks_split} truncated={rep.chunks_truncated} failed={rep.chunks_failed}\n"
        f"items: fetched={rep.fetched} new={rep.new_items} revisions={rep.revisions}  requests={rep.requests}")
    for e in rep.errors[:5]:
        say("  error: " + e)
    if rep.aborted:
        say("ABORTED: " + rep.aborted)
    print(json.dumps({"complete": rep.complete, "fetched": rep.fetched, "new": rep.new_items,
                      "requests": rep.requests, "aborted": rep.aborted}))
    store.close()
    return 0 if rep.complete else 1


# ---------------------------------------------------------------------------------- universe
def cmd_universe(args, cfg, secrets) -> int:
    hist = _hist_dir(args)
    udir = hist / "universe"
    months = _months_arg(args)
    if args.action == "build":
        if args.pit_csv:
            source = uni.PitIntervalsSource(Path(args.pit_csv))
        else:
            if args.lists_dir:
                lists = uni.read_lists_dir(Path(args.lists_dir))
                name = f"current_lists_csv:{Path(args.lists_dir).name}"
            else:
                lists = uni.fetch_current_lists(_http_get(cfg), allow_small=args.allow_small)
                name = "current_lists_wikipedia"
            source = uni.CurrentListsSource(lists, name)
            say("WARNING: current constituents applied to past months -> survivorship bias "
                "(flagged in every snapshot)")
        for m in months:
            snap = uni.build_snapshot(source, m, _month_first_day(m))
            p = uni.save_snapshot(udir, snap, force=args.force)
            say(f"{m}: {snap['n']} tickers {snap['counts']} sha256={snap['sha256'][:12]} -> {p}")
        return 0
    # filter
    store = px.PriceStore(resolve_prices_db_path(), readonly=True)
    from research import nyse_calendar as nyse
    for m in months:
        snap = uni.load_snapshot(udir, m)
        first = nyse.next_session(_month_first_day(m) - timedelta(days=1))
        syms = [x["ticker"] for x in snap["members"]]
        panel = store.panel(syms, (first - timedelta(days=400)).isoformat(), (first - timedelta(days=1)).isoformat())
        out = uni.apply_filters(snap, panel, pd.Timestamp(first), cfg.history.universe)
        p = uni.save_snapshot(udir, out, filtered=True, force=args.force)
        say(f"{m}: first session {first}: {out['n_before_filters']} -> {out['n']} {out['counts']}; "
            f"excluded {out['excluded_by_reason']} -> {p}")
    return 0


def _months_arg(args) -> List[str]:
    if getattr(args, "months", None):
        a, _, b = args.months.partition("..")
        return cov.months_between(a, b or a)
    return [args.month]


# ---------------------------------------------------------------------------------- prices
def cmd_prices(args, cfg, secrets) -> int:
    path = resolve_prices_db_path()
    source = args.source
    if source == "alpaca" and not (secrets.alpaca_key_id and secrets.alpaca_secret):
        say("alpaca source needs ALPACA_API_KEY_ID / ALPACA_API_SECRET_KEY")
        return 2
    if source == "alpaca":
        import httpx
        client = httpx.Client(timeout=cfg.history.http_timeout_s)
        wait = px.sync_min_interval(60.0 / 150.0)       # 150 requests/min, under the quoted 200
        fetch = px.AlpacaBarsSource(cfg, secrets.alpaca_key_id, secrets.alpaca_secret, client, limiter=wait).fetch
    else:
        fetch = px.fetch_yfinance
    if args.probe:
        return _probe(args, cfg, fetch, source)
    start = (date.fromisoformat(args.from_) - timedelta(days=args.lookback_days)).isoformat()
    end = (date.fromisoformat(args.to) + timedelta(days=args.forward_days)).isoformat()
    if args.symbols:
        symbols = [uni.canonical_symbol(s) for s in args.symbols.split(",") if s.strip()]
    else:
        udir = _hist_dir(args) / "universe"
        files = sorted(p for p in udir.glob("*.json") if not p.name.endswith(".filtered.json"))
        if not files:
            say(f"no universe snapshot in {udir}: run `python -m reader.history universe build --month YYYY-MM` first")
            return 2
        symbols = sorted({m["ticker"] for p in files for m in json.loads(p.read_text())["members"]})
    store = px.PriceStore(path)
    say(f"database: {path}\nsource: {source}\nsymbols: {len(symbols)}\nrange: {start} .. {end} "
        f"(--from/--to extended by {args.lookback_days} days back for the filters and {args.forward_days} forward for the exits)")
    try:
        rep = px.load_prices(store, source, fetch, symbols, start, end, chunk_symbols=cfg.history.price_chunk_symbols,
                             progress=say)
    except px.SourceMismatch as exc:
        say(str(exc))
        return 2
    say(f"loaded={rep.loaded} skipped(already)={rep.skipped_done} without data={len(rep.no_data)} "
        f"errors={len(rep.errors)} bars written={rep.bars_written}")
    if rep.no_data:
        say("no data for: " + ", ".join(rep.no_data[:40]) + (" ..." if len(rep.no_data) > 40 else ""))
    store.close()
    return 0 if not rep.errors else 1


def _probe(args, cfg, fetch, source: str) -> int:
    """Few-symbol check that decides the ONE price source (design B.2): are bars returned, since
    when, and are the symbols you name (e.g. a name delisted in the window) present?"""
    syms = [uni.canonical_symbol(s) for s in (args.symbols or "AAPL,MSFT").split(",") if s.strip()]
    start, end = args.from_, args.to
    say(f"probe source={source} symbols={syms} {start}..{end}")
    try:
        got = fetch(syms, start, end)
    except Exception as exc:
        say(f"FAILED: {type(exc).__name__}: {str(exc)[:200]}")
        return 1
    for s in syms:
        d = got.get(s)
        n = 0 if d is None else len(d.bars)
        first = "" if not n else f" first={d.bars.index.min():%Y-%m-%d} last={d.bars.index.max():%Y-%m-%d}"
        say(f"  {s}: {n} bars{first}" + (f" splits={d.splits} dividends={len(d.dividends)}" if n else "  <-- ABSENT"))
    return 0


# ---------------------------------------------------------------------------------- coverage
def cmd_coverage(args, cfg, secrets) -> int:
    db = resolve_db_path(cfg)
    if not db.exists():
        say(f"no news database at {db}")
        return 2
    store = NewsStore(db, readonly=True)
    tickers = None
    if args.universe_month:
        snap = uni.load_snapshot(_hist_dir(args) / "universe", args.universe_month)
        tickers = {m["ticker"]: m["bucket"] for m in snap["members"]}
    out = cov.coverage_table(store, cfg.history.coverage, args.from_month, args.through_month, tickers)
    outdir = Path(args.out) if args.out else _hist_dir(args)
    csv_path = outdir / f"coverage_{args.from_month}_{args.through_month}.csv"
    cov.write_csv(out["rows"], csv_path)
    (outdir / f"coverage_{args.from_month}_{args.through_month}.json").write_text(
        json.dumps(out["summary"], indent=1, sort_keys=True), encoding="utf-8")
    md = cov.render_summary(out["summary"])
    (outdir / f"coverage_{args.from_month}_{args.through_month}.md").write_text(md, encoding="utf-8")
    print(md)
    say(f"CSV: {csv_path}")
    return 0


# ---------------------------------------------------------------------------------- status
def cmd_status(args, cfg, secrets) -> int:
    db = resolve_db_path(cfg)
    if db.exists():
        s = NewsStore(db, readonly=True)
        row = s.raw_connection().execute(
            "SELECT origin, COUNT(*) n, MIN(source_timestamp) a, MAX(source_timestamp) b FROM news_raw "
            "WHERE source=? GROUP BY origin", (SOURCE,)).fetchall()
        say(f"news db {db}")
        for r in row:
            say(f"  origin={r['origin']:16} items={r['n']:8} {r['a']} .. {r['b']}")
        chunks = s.raw_connection().execute(
            "SELECT status, COUNT(*) n FROM history_progress GROUP BY status").fetchall() \
            if s.raw_connection().execute("SELECT 1 FROM sqlite_master WHERE name='history_progress'").fetchone() else []
        say("  history chunks: " + (", ".join(f"{r['status']}={r['n']}" for r in chunks) or "none"))
    else:
        say(f"no news database at {db}")
    pdb = resolve_prices_db_path()
    if pdb.exists():
        ps = px.PriceStore(pdb, readonly=True)
        say(f"prices db {pdb}: source={ps.meta('price_source')} basis={ps.meta('basis')} "
            f"symbols with bars={len(ps.symbols_with_bars())}")
    else:
        say(f"no prices database at {pdb}")
    udir = _hist_dir(args) / "universe"
    say(f"universe snapshots in {udir}: " + (", ".join(sorted(p.stem for p in udir.glob('*.json'))) or "none"))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m reader.history", description=__doc__.split("\n")[0])
    p.add_argument("--config", help="path of reader_config.json")
    p.add_argument("--history-dir", help="where snapshots/coverage files live (default backend/data/reader_history)")
    sub = p.add_subparsers(dest="cmd", required=True)

    n = sub.add_parser("news", help="load Alpaca news over REST (resumable)")
    n.add_argument("--from", dest="from_", required=True, help="YYYY-MM-DD (UTC day)")
    n.add_argument("--to", required=True, help="YYYY-MM-DD (UTC day, inclusive)")
    n.add_argument("--rpm", type=float, help="requests per minute (default from config: 100)")
    n.add_argument("--chunk-hours", type=float)
    n.add_argument("--dry-run", action="store_true", help="print the plan, no network")

    u = sub.add_parser("universe", help="monthly universe snapshots")
    u.add_argument("action", choices=["build", "filter"])
    g = u.add_mutually_exclusive_group(required=True)
    g.add_argument("--month", help="YYYY-MM")
    g.add_argument("--months", help="YYYY-MM..YYYY-MM")
    u.add_argument("--lists-dir", help="folder with sp500.csv, ndx.csv, sp400.csv, sp600.csv (ticker[,company]) "
                                       "instead of downloading the Wikipedia pages")
    u.add_argument("--pit-csv", help="point-in-time CSV: index,ticker,company,from_date,to_date")
    u.add_argument("--allow-small", action="store_true", help="accept a parsed list below its sanity floor")
    u.add_argument("--force", action="store_true", help="replace an existing snapshot with a different content")

    pr = sub.add_parser("prices", help="daily OHLCV + splits + dividends (ONE source per database)")
    pr.add_argument("--source", choices=px.SOURCES, default="yfinance")
    pr.add_argument("--from", dest="from_", required=True, help="first signal day YYYY-MM-DD")
    pr.add_argument("--to", required=True, help="last signal day YYYY-MM-DD")
    pr.add_argument("--lookback-days", type=int, default=150, help="calendar days loaded before --from (filters)")
    pr.add_argument("--forward-days", type=int, default=14, help="calendar days loaded after --to (exits)")
    pr.add_argument("--symbols", help="comma list instead of the universe snapshots")
    pr.add_argument("--probe", action="store_true", help="few-symbol check, writes nothing")

    c = sub.add_parser("coverage", help="news coverage per ticker x month, flags Z1-Z3")
    c.add_argument("--from-month", required=True, help="YYYY-MM (e.g. 2025-07)")
    c.add_argument("--through-month", required=True, help="YYYY-MM: last COMPLETE month in the archive")
    c.add_argument("--universe-month", help="restrict to the tickers of this universe snapshot")
    c.add_argument("--out", help="output folder (default <history-dir>)")

    sub.add_parser("status", help="what is loaded (read only)")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    cfg = load_config(Path(args.config) if args.config else None)
    secrets = load_secrets(cfg)
    install_redaction(secrets)
    _setup_logging(cfg.log_level)
    handler = {"news": cmd_news, "universe": cmd_universe, "prices": cmd_prices,
               "coverage": cmd_coverage, "status": cmd_status}[args.cmd]
    return handler(args, cfg, secrets)


if __name__ == "__main__":
    sys.exit(main())
