"""
iv_history.py — Test A's fetcher: daily historical implied volatility +
historical (realized) volatility per underlying, fetched at the UNDERLYING
level via reqHistoricalData(whatToShow="OPTION_IMPLIED_VOLATILITY" /
"HISTORICAL_VOLATILITY"). Confirmed via the Step-0 probe: SPY alone returns
~15 years of daily history this way (back to 2011-06-27, 3766 rows) — this
is IBKR's own blended/30-day-style IV metric per underlying, not per-strike/
per-expiry (term structure and skew need per-contract history, which the
probe found to be a separate, much more constrained question — see README).

Usage:
    python3 iv_history.py
"""
from __future__ import annotations

import logging
import sys
import time
from pathlib import Path

import pandas as pd
from ib_insync import IB, Stock

_BACKEND = Path(__file__).resolve().parents[2]
if str(_BACKEND) not in sys.path:      # run as a script from any directory
    sys.path.insert(0, str(_BACKEND))
from integrations.ibkr.client_ids import client_id  # noqa: E402
from integrations.ibkr.connection import connect_ibkr, with_retry  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("ibkr.iv_history")

DATA_DIR = Path(__file__).resolve().parent / "data"
OUT_CSV = DATA_DIR / "iv_history.csv"

CLIENT_ID_NAME = "iv_history"    # clientId from integrations/ibkr/client_ids.py (52)

UNIVERSE = [
    "PLTR", "SOFI", "MARA", "RIOT", "SOXL", "TQQQ", "NVDA", "TSLA", "AMD", "COIN",
    "AAPL", "MSFT", "SPY", "QQQ", "IWM",
]

DURATION = "15 Y"  # matches the Step-0 probe's validated depth (SPY: 2011-06-27 -> today)
BAR_SIZE = "1 day"
SLEEP_BETWEEN_REQUESTS = 5.0  # conservative pacing safety margin


def _fetch_one(ib: IB, symbol: str, what: str) -> pd.DataFrame:
    stock = Stock(symbol, "SMART", "USD")
    ib.qualifyContracts(stock)
    bars = ib.reqHistoricalData(
        stock, endDateTime="", durationStr=DURATION, barSizeSetting=BAR_SIZE,
        whatToShow=what, useRTH=True, formatDate=1,
    )
    if not bars:
        return pd.DataFrame(columns=["date", "value"])
    df = pd.DataFrame({"date": [b.date for b in bars], "value": [b.close for b in bars]})
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    return df


def run() -> pd.DataFrame:
    rows = []
    depth_report = []
    with connect_ibkr(client_id(CLIENT_ID_NAME)) as ib:
        for symbol in UNIVERSE:
            try:
                iv_df = with_retry(_fetch_one, ib, symbol, "OPTION_IMPLIED_VOLATILITY")
                time.sleep(SLEEP_BETWEEN_REQUESTS)
                rv_df = with_retry(_fetch_one, ib, symbol, "HISTORICAL_VOLATILITY")
                time.sleep(SLEEP_BETWEEN_REQUESTS)
            except Exception as exc:
                logger.error("[%s] FAILED: %s", symbol, exc)
                depth_report.append({"ticker": symbol, "iv_rows": 0, "iv_earliest": None,
                                     "rv_rows": 0, "error": str(exc)})
                continue

            merged = iv_df.rename(columns={"value": "iv"}).merge(
                rv_df.rename(columns={"value": "realized_vol"}), on="date", how="outer"
            )
            merged["ticker"] = symbol
            rows.append(merged)

            depth_report.append({
                "ticker": symbol,
                "iv_rows": len(iv_df), "iv_earliest": iv_df["date"].min() if len(iv_df) else None,
                "iv_latest": iv_df["date"].max() if len(iv_df) else None,
                "rv_rows": len(rv_df), "rv_earliest": rv_df["date"].min() if len(rv_df) else None,
                "error": None,
            })
            logger.info("[%s] iv_rows=%d rv_rows=%d", symbol, len(iv_df), len(rv_df))

    out = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame(
        columns=["date", "iv", "realized_vol", "ticker"])
    out = out.sort_values(["ticker", "date"])

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT_CSV, index=False)

    depth_df = pd.DataFrame(depth_report)
    print("\n=== Depth report ===", file=sys.stderr)
    print(depth_df.to_string(), file=sys.stderr)
    print(f"\nWrote {OUT_CSV} shape={out.shape}", file=sys.stderr)
    return out


if __name__ == "__main__":
    run()
