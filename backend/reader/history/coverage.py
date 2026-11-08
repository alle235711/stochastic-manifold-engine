"""News coverage check (per ticker x month) with the flags Z1-Z3.

NOTE ON THE SPECIFICATION. The design text in this checkout (``docs/reader/READER_DESIGN.md``)
has no section B.5 and does not define Z1-Z3, although the task refers to them. The definitions
below are the choice of this slice; the thresholds live in ``reader_config.json``
(``history.coverage``) and can be changed without touching code:

    Z1  no Benzinga item mentioning the ticker in the month;
    Z2  sparse: 0 < n_all < ``sparse_below`` (fewer than about one item a week);
    Z3  break: n_all <= ``break_ratio`` x median of the ticker's OTHER months, only when that
        median >= ``break_min_median`` (a coverage discontinuity, e.g. a feed outage or a
        change of symbol mapping).

Counts use items whose own ``source`` field equals ``benzinga`` (Alpaca News may carry other
providers); ``n_relevant`` counts only the items with at most ``max_symbols_relevance`` symbols
(the relevance filter of design B.1). The month is the New York calendar month of ``created_at``.
Months must be COMPLETE in the news archive: a partially loaded month is flagged by Z3/Z2 for
the wrong reason, so the CLI refuses a month beyond the loaded range (``--through``)."""
# flake8: noqa: E501  (report / message strings)

from __future__ import annotations

import csv
import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from ..archiver.alpaca_news import SOURCE
from ..archiver.store import NewsStore
from ..config import CoverageConfig
from ..timeutil import to_new_york
from .universe import canonical_symbol


def months_between(first: str, last: str) -> List[str]:
    y, m = int(first[:4]), int(first[5:7])
    ly, lm = int(last[:4]), int(last[5:7])
    out = []
    while (y, m) <= (ly, lm):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def count_items(store: NewsStore, cfg: CoverageConfig, first_month: str, last_month: str
                ) -> Tuple[Dict[Tuple[str, str], List[int]], Dict[str, int], int]:
    """-> ({(ticker, month): [n_all, n_relevant]}, {month: n_items}, n_rows_scanned)."""
    start = f"{first_month}-01"
    counts: Dict[Tuple[str, str], List[int]] = defaultdict(lambda: [0, 0])
    per_month: Dict[str, int] = defaultdict(int)
    rows = 0
    sql = ("SELECT source_timestamp, symbols FROM news_raw WHERE source=? AND ts_status='ok' "
           "AND source_timestamp >= ? AND json_extract(raw_json,'$.source') = ?")
    for r in store.raw_connection().execute(sql, (SOURCE, start, cfg.source_field)):
        rows += 1
        month = to_new_york(r["source_timestamp"]).strftime("%Y-%m")
        if month < first_month or month > last_month:
            continue
        syms = sorted({canonical_symbol(s) for s in json.loads(r["symbols"]) if isinstance(s, str)})
        per_month[month] += 1
        rel = 1 <= len(syms) <= cfg.max_symbols_relevance
        for s in syms:
            c = counts[(s, month)]
            c[0] += 1
            c[1] += 1 if rel else 0
    return counts, dict(per_month), rows


def flag_ticker(series: Dict[str, int], cfg: CoverageConfig) -> Dict[str, Dict[str, bool]]:
    """series = month -> n_all for ONE ticker over the whole range (zeros included)."""
    out: Dict[str, Dict[str, bool]] = {}
    for m, n in series.items():
        others = [v for k, v in series.items() if k != m]
        med = statistics.median(others) if others else 0.0
        out[m] = {"Z1": n == 0,
                  "Z2": 0 < n < cfg.sparse_below,
                  "Z3": bool(others) and med >= cfg.break_min_median and n <= cfg.break_ratio * med}
    return out


def coverage_table(store: NewsStore, cfg: CoverageConfig, first_month: str, last_month: str,
                   tickers: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """``tickers`` = canonical ticker -> bucket for the universe; None = every ticker seen.
    Returns ``{"rows": [...], "summary": {...}}``."""
    months = months_between(first_month, last_month)
    counts, per_month, scanned = count_items(store, cfg, first_month, last_month)
    seen = {t for t, _ in counts}
    universe = dict(tickers) if tickers is not None else {t: "" for t in sorted(seen)}
    rows: List[Dict[str, Any]] = []
    for t, bucket in sorted(universe.items()):
        series = {m: counts.get((t, m), [0, 0])[0] for m in months}
        flags = flag_ticker(series, cfg)
        for m in months:
            n_all, n_rel = counts.get((t, m), [0, 0])
            f = flags[m]
            rows.append({"ticker": t, "bucket": bucket, "month": m, "n_all": n_all, "n_relevant": n_rel,
                         "Z1": int(f["Z1"]), "Z2": int(f["Z2"]), "Z3": int(f["Z3"])})
    summary = summarize(rows, months, per_month, cfg, scanned, len(universe), tickers is not None,
                        len(seen - set(universe)) if tickers is not None else 0)
    return {"rows": rows, "summary": summary}


def summarize(rows: Sequence[Dict[str, Any]], months: Sequence[str], per_month: Dict[str, int],
              cfg: CoverageConfig, scanned: int, n_tickers: int, universe_given: bool, n_outside: int
              ) -> Dict[str, Any]:
    by_month: Dict[str, Dict[str, Any]] = {}
    for m in months:
        mr = [r for r in rows if r["month"] == m]
        by_month[m] = {"items_benzinga": per_month.get(m, 0), "tickers": len(mr),
                       "Z1": sum(r["Z1"] for r in mr), "Z2": sum(r["Z2"] for r in mr),
                       "Z3": sum(r["Z3"] for r in mr),
                       "median_n_all": statistics.median([r["n_all"] for r in mr]) if mr else None}
    by_bucket: Dict[str, Dict[str, Any]] = {}
    for b in sorted({r["bucket"] for r in rows}):
        br = [r for r in rows if r["bucket"] == b]
        by_bucket[b or "(no bucket)"] = {
            "ticker_months": len(br), "Z1_share": round(sum(r["Z1"] for r in br) / len(br), 4),
            "Z2_share": round(sum(r["Z2"] for r in br) / len(br), 4),
            "Z3_share": round(sum(r["Z3"] for r in br) / len(br), 4),
            "median_n_all": statistics.median([r["n_all"] for r in br])}
    totals = [v["items_benzinga"] for v in by_month.values()]
    med_total = statistics.median(totals) if totals else 0
    weak = [m for m, v in by_month.items() if med_total and v["items_benzinga"] <= cfg.break_ratio * med_total]
    return {"definition_note": "Z1-Z3 are defined by this slice (docstring of reader.history.coverage); "
                               "the design text has no section B.5",
            "thresholds": cfg.model_dump(), "rows_scanned": scanned, "tickers": n_tickers,
            "universe_given": universe_given, "tickers_with_news_outside_universe": n_outside,
            "by_month": by_month, "by_bucket": by_bucket, "months_with_market_wide_break": weak}


def write_csv(rows: Iterable[Dict[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cols = ["ticker", "bucket", "month", "n_all", "n_relevant", "Z1", "Z2", "Z3"]
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({c: r[c] for c in cols})


def render_summary(s: Dict[str, Any]) -> str:
    lines = ["# News coverage (Benzinga via Alpaca)", "", s["definition_note"], "",
             f"rows scanned: {s['rows_scanned']}; tickers: {s['tickers']}"
             + (f" (universe given; {s['tickers_with_news_outside_universe']} other tickers had news)"
                if s["universe_given"] else " (every ticker seen)"), "",
             "| month | benzinga items | tickers | Z1 none | Z2 sparse | Z3 break | median n |", "|---|---|---|---|---|---|---|"]
    for m, v in s["by_month"].items():
        lines.append(f"| {m} | {v['items_benzinga']} | {v['tickers']} | {v['Z1']} | {v['Z2']} | {v['Z3']} | {v['median_n_all']} |")
    lines += ["", "| bucket | ticker-months | Z1 share | Z2 share | Z3 share | median n |", "|---|---|---|---|---|---|"]
    for b, v in s["by_bucket"].items():
        lines.append(f"| {b} | {v['ticker_months']} | {v['Z1_share']} | {v['Z2_share']} | {v['Z3_share']} | {v['median_n_all']} |")
    if s["months_with_market_wide_break"]:
        lines += ["", "Months whose TOTAL is <= break_ratio x the median month (feed outage or partial load?): "
                  + ", ".join(s["months_with_market_wide_break"])]
    return "\n".join(lines) + "\n"
