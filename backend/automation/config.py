"""
automation.config — on-disk config for the opt-in auto-screening job and the
cost assumptions used by the honest-fill simulation in
journal/advisor_verification.py.

Same flat-JSON-file pattern as alerts/alert_engine.py's _load_config(), just
exposed as a public loader since two independent modules read it
(automation.auto_screener and journal.advisor_verification).
"""

from __future__ import annotations

import csv
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("quant.automation.config")

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "automation_config.json"
CSV_PATH = ROOT / "universe_global.csv"

# Broad liquid-equities universe for the Dislocation Hunter funnel
# (automation/auto_screener.py) to SCAN — distinct from
# services.screener.basket.DEFAULT_BASKET, which is the small fixed peer
# cohort used by the (unrelated) interactive Topological Quant Screener UI
# page. The funnel only ever spends API calls on the 1-2 tickers that
# survive it, so this can be a large cross-sector universe (a practical
# subset of S&P 500-class liquid names) without burning Gemini quota.
DEFAULT_SCREENING_UNIVERSE: List[str] = [
    # Mega-cap tech / communication
    "AAPL", "MSFT", "GOOGL", "AMZN", "META", "NVDA", "TSLA", "NFLX", "ADBE", "CRM",
    # Financials
    "JPM", "BAC", "WFC", "GS", "MS", "C", "AXP", "V", "MA", "SCHW",
    # Healthcare
    "UNH", "JNJ", "PFE", "MRK", "ABBV", "LLY", "TMO", "ABT", "BMY", "GILD",
    # Energy
    "XOM", "CVX", "COP", "SLB", "EOG", "OXY", "MPC", "PSX", "VLO", "HES",
    # Consumer
    "WMT", "PG", "KO", "PEP", "COST", "HD", "LOW", "MCD", "NKE", "SBUX",
    # Industrials
    "BA", "CAT", "GE", "HON", "UPS", "RTX", "LMT", "DE", "MMM", "UNP",
    # High-beta / retail-favorite (prior fixed basket, kept as anchors)
    "PLTR", "SOFI", "MARA", "RIOT", "SOXL", "TQQQ", "SPY", "QQQ", "IWM",
]

# Mirrors automation_config.json's shape — used as a fallback when the file
# is missing or unreadable, and to fill in any keys the file omits.
DEFAULT_CONFIG: Dict[str, Any] = {
    "enabled": False,
    "universe": list(DEFAULT_SCREENING_UNIVERSE),
    "lookback_days": 252,
    "schedule_day_of_week": "mon-fri",
    "schedule_hour": 22,
    "schedule_minute": 30,
    "max_calls_per_run": 16,
    "include_rd_models": False,
    "capital_eur": 1000.0,
    "commission_per_order_eur": 2.95,
    "spread_bps": 5.0,
}


def _load_universe_csv() -> Optional[List[str]]:
    """Read the 'ticker' column from universe_global.csv.

    Returns the list of tickers (uppercased, deduplicated) if the file exists
    and is readable; None otherwise. Errors are logged and swallowed so that
    a corrupt CSV never brings down the scheduler startup.
    """
    if not CSV_PATH.exists():
        return None
    try:
        tickers: List[str] = []
        seen: set = set()
        with CSV_PATH.open(newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                t = (row.get("ticker") or "").strip().upper()
                if t and t not in seen:
                    seen.add(t)
                    tickers.append(t)
        if tickers:
            logger.info("[automation] universe_global.csv: %d tickers loaded from %s", len(tickers), CSV_PATH)
            return tickers
        logger.warning("[automation] %s exists but has no valid rows in the 'ticker' column", CSV_PATH)
    except Exception:
        logger.warning("[automation] failed to read %s — using JSON universe", CSV_PATH, exc_info=True)
    return None


def load_automation_config() -> Dict[str, Any]:
    """Read automation_config.json and merge with DEFAULT_CONFIG.

    If universe_global.csv exists in the same directory its 'ticker' column
    overrides the 'universe' key from the JSON file (or the hardcoded default).
    Falls back to DEFAULT_CONFIG on any read/parse failure — never raises.
    """
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                merged = dict(DEFAULT_CONFIG)
                merged.update(data)
                csv_universe = _load_universe_csv()
                if csv_universe is not None:
                    merged["universe"] = csv_universe
                return merged
        except Exception:
            logger.warning("[automation] failed to read %s — using defaults", CONFIG_PATH, exc_info=True)
    merged = dict(DEFAULT_CONFIG)
    csv_universe = _load_universe_csv()
    if csv_universe is not None:
        merged["universe"] = csv_universe
    return merged


def save_automation_config(config: Dict[str, Any]) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(config, indent=2), encoding="utf-8")
