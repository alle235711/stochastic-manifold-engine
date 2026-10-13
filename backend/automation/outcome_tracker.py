"""
automation.outcome_tracker — fetches 10d and 21d forward prices for logged
paper-trading survivors and benchmark tickers.

Primary source: IBKR via ib_insync, read-only connection with the
"outcome_tracker" clientId of integrations/ibkr/client_ids.py (54 by
default, IBKR_OUTCOME_CLIENT_ID; it used to be a hard-coded 53, which
collided with the Intraday Sniper) and the host/port of
integrations.ibkr.connection.ibkr_settings().
Fallback: yfinance for international tickers (.HK, .DE, .PA, etc.) that
IBKR may not resolve via SMART/USD, and as a safety net when TWS is offline.

Marks each row 'ok' when both horizons are fetched, 'partial' when only
one is available, 'pending' when the horizon hasn't elapsed or all fetches
failed (safe to retry on the next cron run — never raises).

Cron usage:
    cd backend && ../venv/bin/python -m automation.outcome_tracker
"""

from __future__ import annotations

import contextlib
import logging
import re
import sqlite3
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional

import pandas as pd

logger = logging.getLogger("quant.outcome_tracker")

PAPER_DIR = Path.home() / "dislocation_paper"
DB_PATH = PAPER_DIR / "paper_trading.db"

IBKR_PACING_SECS = 0.6    # IBKR pacing: ~100 req/min max; 0.6s gives headroom

# Tickers with exchange-suffix extensions are non-US; route to yfinance directly.
_NON_US_PATTERN = re.compile(r"\.[A-Z]{1,3}$")


def _is_us_ticker(ticker: str) -> bool:
    return not _NON_US_PATTERN.search(ticker)


def _trading_days_after(start_date_str: str, n: int) -> date:
    """Return the date that is n US business days after start_date_str."""
    start = pd.Timestamp(start_date_str)
    dates = pd.bdate_range(start=start + pd.Timedelta(days=1), periods=n)
    return dates[-1].date()


def _fetch_ibkr(ib: Any, ticker: str, target: date) -> Optional[float]:
    """Fetch adjusted close on or before target date via IBKR.

    Requests 5 days of daily history ending on target so that if target falls
    on a weekend or holiday the previous session's close is returned.
    """
    from ib_insync import Stock
    end_str = f"{target.strftime('%Y%m%d')} 23:59:59"
    contract = Stock(ticker, "SMART", "USD")
    try:
        ib.qualifyContracts(contract)
        for what_to_show in ("ADJUSTED_LAST", "TRADES"):
            bars = ib.reqHistoricalData(
                contract,
                endDateTime=end_str,
                durationStr="5 D",
                barSizeSetting="1 day",
                whatToShow=what_to_show,
                useRTH=True,
                formatDate=1,
            )
            if bars:
                break
        if not bars:
            return None
        # Return the most recent bar at or before target.
        target_int = int(target.strftime("%Y%m%d"))
        for bar in reversed(bars):
            bar_int = int(str(bar.date)[:10].replace("-", ""))
            if bar_int <= target_int:
                return float(bar.close)
        return None
    except Exception as exc:
        logger.debug("[outcome-tracker] IBKR failed %s@%s: %s", ticker, target, exc)
        return None


def _fetch_yfinance(ticker: str, target: date) -> Optional[float]:
    """Fetch the first available close on or after target via yfinance."""
    try:
        import yfinance as yf
        end = target + timedelta(days=5)
        df = yf.download(
            ticker,
            start=str(target),
            end=str(end),
            interval="1d",
            auto_adjust=True,
            progress=False,
        )
        if df is None or df.empty:
            return None
        if isinstance(df.columns, pd.MultiIndex):
            col = df["Close"]
            series = col.iloc[:, 0] if col.shape[1] > 0 else None
        else:
            series = df.get("Close")
        if series is None or series.empty:
            return None
        return float(series.dropna().iloc[0])
    except Exception as exc:
        logger.debug("[outcome-tracker] yfinance failed %s@%s: %s", ticker, target, exc)
        return None


def _fetch_price(
    ticker: str,
    target: date,
    ib: Optional[Any],
    ibkr_ok: bool,
) -> tuple[Optional[float], Optional[str]]:
    """Return (price, source) using IBKR first, yfinance second."""
    if ibkr_ok and _is_us_ticker(ticker):
        price = _fetch_ibkr(ib, ticker, target)
        if price is not None:
            return price, "ibkr"
        time.sleep(IBKR_PACING_SECS)

    price = _fetch_yfinance(ticker, target)
    return (price, "yfinance") if price is not None else (None, None)


def _process_table(
    conn: sqlite3.Connection,
    table: str,
    today: date,
    ib: Optional[Any],
    ibkr_ok: bool,
) -> tuple[int, int]:
    """Update pending rows in one table. Returns (updated, skipped)."""
    date_col = "log_date" if table == "survivors" else "survivor_date"
    rows = conn.execute(
        f"SELECT id, ticker, {date_col} AS entry_date, entry_price, "
        f"forward_price_10d, forward_price_21d, outcome_status "
        f"FROM {table} WHERE outcome_status IN ('pending', 'partial')"
    ).fetchall()

    updated, skipped = 0, 0
    for row in rows:
        ticker: str = row["ticker"]
        entry_date: str = row["entry_date"]
        entry_price: Optional[float] = row["entry_price"]
        if not entry_price:
            skipped += 1
            continue

        updates: dict = {}
        all_done = True

        for col_suffix, n_days in [("10d", 10), ("21d", 21)]:
            price_col = f"forward_price_{col_suffix}"
            ret_col = f"forward_return_{col_suffix}"
            if row[price_col] is not None:
                continue  # already fetched in a prior run

            target = _trading_days_after(entry_date, n_days)
            if today < target:
                all_done = False
                continue  # horizon not yet elapsed

            price, source = _fetch_price(ticker, target, ib, ibkr_ok)
            if price is not None:
                updates[price_col] = price
                updates[ret_col] = round((price - entry_price) / entry_price, 6)
                if "data_source_outcome" not in updates:
                    updates["data_source_outcome"] = source
            else:
                all_done = False

        if not updates:
            skipped += 1
            continue

        updates["outcome_fetch_date"] = today.isoformat()
        # 'ok' only when both horizons are resolved (either just fetched or
        # previously fetched — check the original row for prior values).
        both_done = all_done and (
            (row["forward_price_10d"] is not None or "forward_price_10d" in updates) and
            (row["forward_price_21d"] is not None or "forward_price_21d" in updates)
        )
        updates["outcome_status"] = "ok" if both_done else "partial"

        set_clause = ", ".join(f"{k} = ?" for k in updates)
        conn.execute(
            f"UPDATE {table} SET {set_clause} WHERE id = ?",
            (*updates.values(), row["id"]),
        )
        conn.commit()
        updated += 1
        logger.debug("[outcome-tracker] %s %s/%s → %s", table, ticker, entry_date, updates)

    return updated, skipped


def run_outcome_tracker() -> dict:
    """
    Fetch pending forward prices for all survivors and benchmark entries.
    Cron-callable. Never raises — failures are logged and skipped.
    """
    if not DB_PATH.exists():
        logger.info("[outcome-tracker] no DB at %s — nothing to do", DB_PATH)
        return {"status": "no_db"}

    ib = None
    ibkr_ok = False
    stack = contextlib.ExitStack()
    try:
        from integrations.ibkr.client_ids import client_id
        from integrations.ibkr.connection import connect_ibkr
        cid = client_id("outcome_tracker")
        ib = stack.enter_context(connect_ibkr(cid, timeout=10))
        ibkr_ok = True
        logger.info("[outcome-tracker] IBKR connected read-only (clientId=%d)", cid)
    except Exception as exc:
        ib = None
        logger.warning("[outcome-tracker] IBKR unavailable (%s) — using yfinance only", exc)

    today = date.today()
    total_updated = 0
    total_skipped = 0

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    try:
        for table in ("survivors", "benchmark"):
            u, s = _process_table(conn, table, today, ib, ibkr_ok)
            total_updated += u
            total_skipped += s
    except Exception as exc:
        logger.exception("[outcome-tracker] unexpected error: %s", exc)
    finally:
        conn.close()
        stack.close()                       # disconnects IBKR if connected

    logger.info(
        "[outcome-tracker] done — updated=%d skipped=%d ibkr_ok=%s",
        total_updated, total_skipped, ibkr_ok,
    )
    return {"status": "ok", "updated": total_updated, "skipped": total_skipped}


if __name__ == "__main__":
    import sys
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    result = run_outcome_tracker()
    print(result)
    sys.exit(0 if result["status"] in ("ok", "no_db") else 1)
