"""
automation.benchmark_generator — matched-by-date random-crash benchmark
for the Dislocation Hunter paper-trading experiment.

For each unique survivor date in the DB that still needs benchmark entries,
download the universe with yfinance, find all tickers that also crashed
<= -15% on that date, sample K=50 at random (excluding survivors already
logged for that date), and insert them into the benchmark table.

Forward prices for the inserted rows are then tracked by outcome_tracker.py
via the same IBKR/yfinance path — this module only populates entry prices.

Cron usage:
    cd backend && ../venv/bin/python -m automation.benchmark_generator
"""

from __future__ import annotations

import logging
import random
import sqlite3
import sys
from pathlib import Path
from typing import Dict, List

import pandas as pd

logger = logging.getLogger("quant.benchmark_generator")

PAPER_DIR = Path.home() / "dislocation_paper"
DB_PATH = PAPER_DIR / "paper_trading.db"

# Universe CSV paths (same priority as automation/config.py)
_UNIVERSE_CSV_LOCAL = Path(__file__).resolve().parent / "universe_global.csv"
_UNIVERSE_CSV_HOME = Path.home() / "universe_global.csv"

DRAWDOWN_THRESHOLD_PCT = -15.0
BENCHMARK_K = 50
CHUNK_SIZE = 750


def _load_universe() -> List[str]:
    for path in (_UNIVERSE_CSV_LOCAL, _UNIVERSE_CSV_HOME):
        if path.exists():
            try:
                df = pd.read_csv(path)
                tickers = df["ticker"].dropna().str.strip().str.upper().unique().tolist()
                if tickers:
                    logger.info("[benchmark-gen] %d tickers from %s", len(tickers), path)
                    return tickers
            except Exception as exc:
                logger.warning("[benchmark-gen] could not read %s: %s", path, exc)
    logger.warning("[benchmark-gen] no universe CSV found — benchmark will be sparse")
    return []


def _fetch_closes_ending_on(tickers: List[str], as_of_date: str) -> pd.DataFrame:
    """Bulk-download ~60 calendar days of closes ending on as_of_date."""
    import yfinance as yf
    end = (pd.Timestamp(as_of_date) + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    start = (pd.Timestamp(as_of_date) - pd.Timedelta(days=60)).strftime("%Y-%m-%d")
    try:
        raw = yf.download(
            tickers,
            start=start,
            end=end,
            interval="1d",
            auto_adjust=True,
            progress=False,
            threads=True,
        )
    except Exception as exc:
        logger.debug("[benchmark-gen] yf.download failed for chunk: %s", exc)
        return pd.DataFrame()

    if raw is None or raw.empty:
        return pd.DataFrame()

    if isinstance(raw.columns, pd.MultiIndex):
        try:
            closes = raw["Close"].copy()
        except KeyError:
            return pd.DataFrame()
    else:
        if "Close" not in raw.columns:
            return pd.DataFrame()
        closes = raw[["Close"]].rename(columns={"Close": tickers[0]})

    closes.index = pd.to_datetime(closes.index).tz_localize(None)
    return closes[closes.index <= pd.Timestamp(as_of_date)]


def _drawdown_pct_series(series: pd.Series, lookback: int = 21) -> float:
    s = series.dropna()
    if len(s) < lookback + 1:
        return 0.0
    window = s.iloc[-(lookback + 1):]
    peak = float(window.max())
    last = float(window.iloc[-1])
    if peak <= 0:
        return 0.0
    return round(100.0 * (last - peak) / peak, 4)


def _find_crashers(
    date_str: str,
    universe: List[str],
    exclude: set,
) -> List[Dict]:
    """Return [{ticker, entry_price, drawdown_pct}] for same-day crashers."""
    crashers: List[Dict] = []
    chunks = [universe[i:i + CHUNK_SIZE] for i in range(0, len(universe), CHUNK_SIZE)]
    for chunk in chunks:
        closes = _fetch_closes_ending_on(chunk, date_str)
        if closes.empty:
            continue
        for sym in closes.columns:
            if sym in exclude:
                continue
            s = closes[sym].dropna()
            if len(s) < 2:
                continue
            ddpct = _drawdown_pct_series(s)
            if ddpct <= DRAWDOWN_THRESHOLD_PCT:
                crashers.append({
                    "ticker": sym,
                    "entry_price": float(s.iloc[-1]),
                    "drawdown_pct": ddpct,
                })
    return crashers


def run_benchmark_generator() -> dict:
    """
    For each survivor date that has fewer than K=50 benchmark entries, find
    same-day crashers and fill up to K. Never raises — errors are logged and
    skipped.
    """
    if not DB_PATH.exists():
        logger.info("[benchmark-gen] no DB — nothing to do")
        return {"status": "no_db"}

    universe = _load_universe()
    if not universe:
        return {"status": "no_universe"}

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    dates_processed = 0
    entries_inserted = 0

    try:
        # Survivor dates that still need more benchmark entries.
        pending = conn.execute("""
            SELECT s.log_date,
                   COUNT(DISTINCT b.id) AS bench_n
            FROM survivors s
            LEFT JOIN benchmark b ON b.survivor_date = s.log_date
            GROUP BY s.log_date
            HAVING bench_n < ?
        """, (BENCHMARK_K,)).fetchall()

        for row in pending:
            date_str: str = row["log_date"]
            current_n: int = int(row["bench_n"])
            needed = BENCHMARK_K - current_n

            # Tickers to exclude: survivors for this date + already-inserted benchmark.
            survivor_tickers = {r["ticker"] for r in conn.execute(
                "SELECT ticker FROM survivors WHERE log_date = ?", (date_str,)
            ).fetchall()}
            bench_existing = {r["ticker"] for r in conn.execute(
                "SELECT ticker FROM benchmark WHERE survivor_date = ?", (date_str,)
            ).fetchall()}
            exclude = survivor_tickers | bench_existing

            logger.info(
                "[benchmark-gen] %s: bench_n=%d, need %d more (universe=%d)",
                date_str, current_n, needed, len(universe),
            )

            try:
                crashers = _find_crashers(date_str, universe, exclude)
            except Exception as exc:
                logger.warning("[benchmark-gen] crasher search failed for %s: %s", date_str, exc)
                continue

            if not crashers:
                logger.info("[benchmark-gen] no crashers found for %s", date_str)
                continue

            random.shuffle(crashers)
            sample = crashers[:needed]
            for entry in sample:
                try:
                    conn.execute(
                        """INSERT OR IGNORE INTO benchmark
                           (survivor_date, ticker, entry_price, drawdown_pct, outcome_status)
                           VALUES (?, ?, ?, ?, 'pending')""",
                        (date_str, entry["ticker"], entry["entry_price"], entry["drawdown_pct"]),
                    )
                except Exception as exc:
                    logger.warning(
                        "[benchmark-gen] insert failed %s/%s: %s",
                        date_str, entry["ticker"], exc,
                    )

            conn.commit()
            entries_inserted += len(sample)
            dates_processed += 1
            logger.info(
                "[benchmark-gen] %s: inserted %d benchmark entries", date_str, len(sample),
            )

    except Exception as exc:
        logger.exception("[benchmark-gen] unexpected error: %s", exc)
    finally:
        conn.close()

    logger.info(
        "[benchmark-gen] done — dates_processed=%d entries_inserted=%d",
        dates_processed, entries_inserted,
    )
    return {
        "status": "ok",
        "dates_processed": dates_processed,
        "entries_inserted": entries_inserted,
    }


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    result = run_benchmark_generator()
    print(result)
    sys.exit(0 if result["status"] in ("ok", "no_db", "no_universe") else 1)
