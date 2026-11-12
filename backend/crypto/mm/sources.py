"""
Streaming sources for the replay (constant memory: one record at a time from gzip / zip members).

1. Recorder files (exact schema of crypto/record/serialize.py + writer.py):
     <root>/<exchange>/<market>/<kind>/<YYYY-MM-DD>/<kind>_<YYYYMMDD_HH>.ndjson.gz, hour taken from rx;
     trades {rx, ex, ev, s, id, p, q, side: "b"|"s" (TAKER side), k}; book {rx, ex, ev, s, u, b, bq, a, aq};
     gaps from <root>/_meta/events.jsonl ({"type": "gap", "market", "start_ns", "end_ns", ...}).
   Clock: rx (receive time, ns) for every event. Reading recorded data REQUIRES a frozen split (rec_split.py).

2. Binance USDⓈ-M bulk history, daily files (spot has no book history — C0 probe):
     data/futures/um/daily/bookTicker/<SYM>/<SYM>-bookTicker-<YYYY-MM-DD>.zip
     data/futures/um/daily/trades/<SYM>/<SYM>-trades-<YYYY-MM-DD>.zip      (or aggTrades)
   NOT VERIFIED on the official docs (the C0 probe saw the datasets, not the columns). Columns assumed, used
   only when the file has no header (with a header, columns are matched by name, aliases below):
     bookTicker: update_id, best_bid_price, best_bid_qty, best_ask_price, best_ask_qty, transaction_time, event_time
     trades:     id, price, qty, quote_qty, time, is_buyer_maker
     aggTrades:  agg_trade_id, price, quantity, first_trade_id, last_trade_id, transact_time, is_buyer_maker
   A file whose header lacks a needed column, or whose rows have too few fields, raises SourceError (never guesses).
   Clock: exchange time (book transaction_time, trade time), ms -> ns; microseconds are normalised by magnitude.
   Holdout (crypto/holdout.py): the day is checked BEFORE any download, and every parsed timestamp again.
"""

from __future__ import annotations

import csv
import io
import json
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Sequence

from .. import holdout
from ..bulk import BulkTimestampError, EpochNs
from ..record.writer import hour_path, iter_records
from .events import Book, Gap, Mark, Monotone, Trade, UQuote, UTrade, merge
from .rec_split import RecSplit

NS_PER_MS = 1_000_000
NS_PER_HOUR = 3_600 * 1_000_000_000
NS_PER_DAY = 24 * NS_PER_HOUR


class SourceError(RuntimeError):
    pass


def day_start_ns(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp()) * 1_000_000_000


def days(first: date, last: date) -> List[date]:
    out, d = [], first
    while d <= last:
        out.append(d)
        d += timedelta(days=1)
    return out


# ── recorder files ──────────────────────────────────────────────────────────────────────────────────
def rec_files(root: Path, exchange: str, market: str, kind: str, start_ns: int, end_ns: int) -> List[Path]:
    out = []
    h = start_ns - start_ns % NS_PER_HOUR
    while h < end_ns:
        p = hour_path(root, exchange, market, kind, h)
        if p.exists():
            out.append(p)
        h += NS_PER_HOUR
    return out


def _rec_trades(paths: Sequence[Path], symbol: str, start: int, end: int, split: RecSplit) -> Iterator[Trade]:
    for p in paths:
        for r in iter_records(p):
            if r.get("s") != symbol:
                continue
            rx = int(r["rx"])
            if start <= rx < end:
                split.assert_record(rx)
                yield Trade(rx, float(r["p"]), float(r["q"]), 1 if r["side"] == "b" else -1, r.get("ex"))


def _rec_books(paths: Sequence[Path], symbol: str, start: int, end: int, split: RecSplit) -> Iterator[Book]:
    for p in paths:
        for r in iter_records(p):
            if r.get("s") != symbol:
                continue
            rx = int(r["rx"])
            if start <= rx < end:
                split.assert_record(rx)
                yield Book(rx, float(r["b"]), float(r["a"]), float(r["bq"]), float(r["aq"]))


def rec_gaps(root: Path, market: str, start: int, end: int) -> List[Gap]:
    path = Path(root) / "_meta" / "events.jsonl"
    out: List[Gap] = []
    if not path.exists():
        return out
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("type") == "gap" and e.get("market") == market and e["end_ns"] > start and e["start_ns"] < end:
                out.append(Gap(int(min(max(e["end_ns"], start), end - 1)), int(e["start_ns"])))
    return sorted(out)


def iter_rec(
    root: Path,
    symbol: str,
    start_ns: int,
    end_ns: int,
    *,
    split: Optional[RecSplit],
    exchange: str = "binance",
    market: str = "usdm",
    stats: Optional[Dict[str, int]] = None,
) -> Iterator:
    """Merged Trade/Book/Gap stream of one symbol from the recorder files, inside the frozen dev split only."""
    if split is None:
        raise SourceError(
            "recorded data are all after the holdout start: a frozen split is required (--rec-split FILE, "
            "C1_THEORY §6.3); none is active by default"
        )
    split.assert_window(start_ns, end_ns)
    stats = stats if stats is not None else {}
    tp = rec_files(root, exchange, market, "trades", start_ns, end_ns)
    bp = rec_files(root, exchange, market, "book", start_ns, end_ns)
    if not tp or not bp:
        raise SourceError(f"no recorder files for {market} trades/book in the window under {root}")
    return merge(
        Monotone(rec_gaps(root, market, start_ns, end_ns), "gap_regressions", stats),
        Monotone(_rec_trades(tp, symbol, start_ns, end_ns, split), "trade_regressions", stats),
        Monotone(_rec_books(bp, symbol, start_ns, end_ns, split), "book_regressions", stats),
    )


# ── C2: external underlying (crypto/record_equity files) and the perpetual's mark/funding stream ──────────
def _rec_uquotes(paths: Sequence[Path], symbol: str, start: int, end: int, split: RecSplit) -> Iterator[UQuote]:
    for p in paths:
        for r in iter_records(p):
            if r.get("s") != symbol:
                continue
            rx = int(r["rx"])
            if start <= rx < end:
                split.assert_record(rx)
                yield UQuote(rx, float(r["b"]), float(r["a"]), float(r["bq"]), float(r["aq"]))


def _rec_utrades(paths: Sequence[Path], symbol: str, start: int, end: int, split: RecSplit) -> Iterator[UTrade]:
    for p in paths:
        for r in iter_records(p):
            if r.get("s") != symbol:
                continue
            rx = int(r["rx"])
            if start <= rx < end:
                split.assert_record(rx)
                yield UTrade(rx, float(r["p"]), float(r["q"]))


def _rec_marks(paths: Sequence[Path], symbol: str, start: int, end: int, split: RecSplit) -> Iterator[Mark]:
    for p in paths:
        for r in iter_records(p):
            if r.get("s") != symbol:
                continue
            rx = int(r["rx"])
            if start <= rx < end:
                split.assert_record(rx)
                ip, fr = r.get("ip"), r.get("fr")
                yield Mark(rx, float(r["mp"]), float(ip) if ip is not None else float("nan"),
                           float(fr) if fr is not None else float("nan"))


def iter_rec_fv(
    root: Path,
    eq_root: Path,
    perp: str,
    underlying: str,
    start_ns: int,
    end_ns: int,
    *,
    split: Optional[RecSplit],
    feed: str = "iex",
    with_trades: bool = False,
    with_marks: bool = True,
    exchange: str = "binance",
    market: str = "usdm",
    stats: Optional[Dict[str, int]] = None,
) -> Iterator:
    """
    Perpetual (Trade/Book/Gap of crypto.record) merged in timestamp order with the external underlying
    (UQuote [+ UTrade] of crypto.record_equity) and the perpetual's Mark stream. ONE clock: rx of the recording
    host (both recorders must run on the same machine). The frozen split is enforced on EVERY record of every
    stream. Equity recorder gaps are not events (they never cancel perpetual orders): they are counted in
    stats["equity_gap_s"]; the P3f staleness filter reacts to the missing observations.
    """
    stats = stats if stats is not None else {}
    perp_stream = iter_rec(root, perp, start_ns, end_ns, split=split, exchange=exchange, market=market, stats=stats)
    qp = rec_files(Path(eq_root), "alpaca", feed, "quotes", start_ns, end_ns)
    if not qp:
        raise SourceError(f"no equity quotes files for {underlying} ({feed}) in the window under {eq_root}")
    streams = [perp_stream, Monotone(_rec_uquotes(qp, underlying, start_ns, end_ns, split), "uquote_regressions",
                                     stats)]
    if with_trades:
        tp = rec_files(Path(eq_root), "alpaca", feed, "trades", start_ns, end_ns)
        streams.append(Monotone(_rec_utrades(tp, underlying, start_ns, end_ns, split), "utrade_regressions", stats))
    if with_marks:
        mp = rec_files(root, exchange, market, "mark", start_ns, end_ns)
        if mp:
            streams.append(Monotone(_rec_marks(mp, perp, start_ns, end_ns, split), "mark_regressions", stats))
        stats["mark_files"] = len(mp)
    eq_gaps = rec_gaps(Path(eq_root), feed, start_ns, end_ns)
    stats["equity_gaps"] = len(eq_gaps)
    stats["equity_gap_s"] = int(sum(g.ts - g.start for g in eq_gaps) // 1_000_000_000)
    return merge(*streams)


# ── bulk USDⓈ-M daily files ─────────────────────────────────────────────────────────────────────────
BOOK_COLS = [
    "update_id",
    "best_bid_price",
    "best_bid_qty",
    "best_ask_price",
    "best_ask_qty",
    "transaction_time",
    "event_time",
]
TRADES_COLS = ["id", "price", "qty", "quote_qty", "time", "is_buyer_maker"]
AGG_COLS = ["agg_trade_id", "price", "quantity", "first_trade_id", "last_trade_id", "transact_time", "is_buyer_maker"]
_ALIASES = {
    "bid": ("best_bid_price", "bid_price"),
    "bq": ("best_bid_qty", "bid_qty"),
    "ask": ("best_ask_price", "ask_price"),
    "aq": ("best_ask_qty", "ask_qty"),
    "bts": ("transaction_time", "event_time"),
    "price": ("price",),
    "qty": ("qty", "quantity"),
    "tts": ("time", "transact_time", "transaction_time"),
    "maker": ("is_buyer_maker",),
}


def bulk_day_key(dataset: str, symbol: str, d: date) -> str:
    return f"data/futures/um/daily/{dataset}/{symbol}/{symbol}-{dataset}-{d.isoformat()}.zip"


def _epoch_ns(clock: EpochNs, v: str) -> int:
    """Archive timestamp -> ns through the ONE normaliser of crypto.bulk (ms / µs / ns by magnitude, per file)."""
    try:
        return clock.to_ns(v)
    except BulkTimestampError as exc:
        raise SourceError(str(exc)) from exc


def _csv_rows(path: Path, positional: Sequence[str], need: Sequence[str]) -> Iterator[Dict[str, str]]:
    """Stream rows of the single CSV member as {logical name: str}; header-driven when a header exists."""
    with zipfile.ZipFile(path) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if len(names) != 1:
            raise SourceError(f"{path}: expected exactly one CSV, found {zf.namelist()}")
        with zf.open(names[0]) as raw:
            reader = csv.reader(io.TextIOWrapper(raw, encoding="utf-8", newline=""))
            first = next(reader, None)
            if first is None:
                return
            head = [c.strip().lower() for c in first]
            has_header = not head[0].lstrip("-").replace(".", "").isdigit()
            cols = head if has_header else list(positional)
            index: Dict[str, int] = {}
            for logical in need:
                for alias in _ALIASES[logical]:
                    if alias in cols:
                        index[logical] = cols.index(alias)
                        break
                else:
                    raise SourceError(f"{path}: no column for {logical!r} (aliases {_ALIASES[logical]}) in {cols}")
            width = max(index.values()) + 1

            def emit(row: List[str]) -> Dict[str, str]:
                if len(row) < width:
                    raise SourceError(f"{path}: row with {len(row)} fields, expected >= {width}: {row[:8]}")
                return {k: row[i] for k, i in index.items()}

            if not has_header:
                yield emit(first)
            for row in reader:
                if row:
                    yield emit(row)


def _bulk_books(path: Path, lo: int, hi: int, limit_ns: int, stats: Dict[str, int]) -> Iterator[Book]:
    clock = EpochNs(str(path), "transaction_time")
    for r in _csv_rows(path, BOOK_COLS, ("bid", "bq", "ask", "aq", "bts")):
        ts = _epoch_ns(clock, r["bts"])
        if ts >= limit_ns:
            raise holdout.HoldoutViolation(f"{path.name}: book row at {ts} ns is inside the holdout")
        if lo <= ts < hi:
            yield Book(ts, float(r["bid"]), float(r["ask"]), float(r["bq"]), float(r["aq"]))
        else:
            stats["rows_outside_day"] = stats.get("rows_outside_day", 0) + 1


def _bulk_trades(path: Path, positional, lo: int, hi: int, limit_ns: int, stats: Dict[str, int]) -> Iterator[Trade]:
    clock = EpochNs(str(path), "time")
    for r in _csv_rows(path, positional, ("price", "qty", "tts", "maker")):
        ts = _epoch_ns(clock, r["tts"])
        if ts >= limit_ns:
            raise holdout.HoldoutViolation(f"{path.name}: trade row at {ts} ns is inside the holdout")
        if lo <= ts < hi:
            maker = r["maker"].strip().lower() in ("true", "1")
            yield Trade(ts, float(r["price"]), float(r["qty"]), -1 if maker else 1, None)
        else:
            stats["rows_outside_day"] = stats.get("rows_outside_day", 0) + 1


def ensure_local(client, key: str, cache_dir: Path) -> Optional[Path]:
    """Cached file path for a bucket key; downloads in streaming (BulkClient.fetch_to_file) only if missing."""
    dest = Path(cache_dir) / key
    if dest.exists():
        return dest
    if client is None:
        return None
    return dest if client.fetch_to_file(key, dest) else None


def iter_bulk_day(
    client,
    cache_dir: Path,
    symbol: str,
    d: date,
    *,
    trades_dataset: str = "trades",
    today: Optional[date] = None,
    stats: Optional[Dict[str, int]] = None,
) -> Iterator:
    """Merged Trade/Book stream of one UTC day; the holdout is checked before anything is downloaded."""
    lo = day_start_ns(d)
    hi = lo + NS_PER_DAY
    holdout.assert_window(lo // NS_PER_MS, hi // NS_PER_MS, what=f"{symbol} {d}", today=today)
    limit_ns = holdout.holdout_start_ms(today) * NS_PER_MS
    stats = stats if stats is not None else {}
    bk = ensure_local(client, bulk_day_key("bookTicker", symbol, d), cache_dir)
    tk = ensure_local(client, bulk_day_key(trades_dataset, symbol, d), cache_dir)
    if bk is None or tk is None:
        raise SourceError(f"{symbol} {d}: bulk bookTicker/{trades_dataset} not available (missing in the archive?)")
    positional = TRADES_COLS if trades_dataset == "trades" else AGG_COLS
    return merge(
        Monotone(_bulk_trades(tk, positional, lo, hi, limit_ns, stats), "trade_regressions", stats),
        Monotone(_bulk_books(bk, lo, hi, limit_ns, stats), "book_regressions", stats),
    )


def iter_bulk(client, cache_dir: Path, symbol: str, first: date, last: date, **kw) -> Iterator:
    """All days of [first, last]; the WHOLE window is checked against the holdout before the first download."""
    holdout.assert_window(
        day_start_ns(first) // NS_PER_MS,
        (day_start_ns(last) + NS_PER_DAY) // NS_PER_MS,
        what=f"{symbol} {first}..{last}",
        today=kw.get("today"),
    )
    for d in days(first, last):
        yield from iter_bulk_day(client, cache_dir, symbol, d, **kw)


def infer_tick(prices: Sequence[float], max_decimals: int = 10) -> float:
    """Price grid from observed quotes: 10^-d * gcd of integer differences (d = max decimals seen)."""
    import math

    dec = 0
    for p in prices:
        s = repr(float(p))
        if "e" in s or "E" in s:
            s = f"{float(p):.{max_decimals}f}".rstrip("0")
        if "." in s:
            dec = max(dec, len(s.split(".")[1].rstrip("0")))
    dec = min(dec, max_decimals)
    ints = sorted({int(round(float(p) * 10**dec)) for p in prices})
    g = 0
    for a, b in zip(ints, ints[1:]):
        g = math.gcd(g, b - a)
    g = g or 1
    return g / 10**dec
