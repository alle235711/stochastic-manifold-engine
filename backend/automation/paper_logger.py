"""
automation.paper_logger — persistent SQLite logger for the pre-registered
Dislocation Hunter paper-trading experiment.

Stable path: ~/dislocation_paper/paper_trading.db  (NOT /tmp — survives reboots)
Protocol:    ~/dislocation_paper/protocol.json      (frozen; never written here)

Logs every Stage-1 survivor (stage1_passed=True) enriched with Stage-2
data (holomorphic class + KM probability) and classifies each into the
STRICT/RELAXED paper-experiment branches according to the frozen thresholds.
Gemini outputs are attached to the tickers that were actually screened.

All writes use INSERT OR IGNORE on UNIQUE(log_date, ticker) so the cron job
is safe to retry — double-logging the same run is a no-op.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

logger = logging.getLogger("quant.paper_logger")

PAPER_DIR = Path.home() / "dislocation_paper"
DB_PATH = PAPER_DIR / "paper_trading.db"

# ── Frozen branch thresholds (MUST match protocol.json) ─────────────────────
STRICT_Z = 3.0
STRICT_KM = 0.80
RELAXED_Z = 2.0
RELAXED_KM = 0.65

_schema_lock = threading.Lock()
_schema_initialized = False


def _ensure_db_schema() -> None:
    global _schema_initialized
    if _schema_initialized:
        return
    with _schema_lock:
        if _schema_initialized:
            return
        PAPER_DIR.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(DB_PATH))
        try:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS survivors (
                    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                    log_date            TEXT    NOT NULL,
                    ticker              TEXT    NOT NULL,
                    entry_price         REAL,
                    drawdown_pct        REAL,
                    z_score             REAL,
                    km_prob             REAL,
                    holomorphic_class   TEXT,
                    structural_break    INTEGER,
                    stage1_passed       INTEGER,
                    stage2_passed       INTEGER,
                    branch_relaxed      INTEGER DEFAULT 0,
                    branch_strict       INTEGER DEFAULT 0,
                    manually_reviewed   INTEGER DEFAULT 0,
                    gemini_invoked      INTEGER DEFAULT 0,
                    gemini_output       TEXT,
                    forward_return_10d  REAL,
                    forward_return_21d  REAL,
                    forward_price_10d   REAL,
                    forward_price_21d   REAL,
                    outcome_fetch_date  TEXT,
                    outcome_status      TEXT    DEFAULT 'pending',
                    data_source_outcome TEXT,
                    UNIQUE(log_date, ticker)
                );

                CREATE TABLE IF NOT EXISTS benchmark (
                    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
                    survivor_date       TEXT    NOT NULL,
                    ticker              TEXT    NOT NULL,
                    entry_price         REAL,
                    drawdown_pct        REAL,
                    forward_return_10d  REAL,
                    forward_return_21d  REAL,
                    forward_price_10d   REAL,
                    forward_price_21d   REAL,
                    outcome_fetch_date  TEXT,
                    outcome_status      TEXT    DEFAULT 'pending',
                    data_source_outcome TEXT,
                    UNIQUE(survivor_date, ticker)
                );
            """)
            conn.commit()
        finally:
            conn.close()
        _schema_initialized = True


def _classify_branches(row: Dict[str, Any]) -> tuple:
    """Return (branch_relaxed, branch_strict) per frozen protocol thresholds."""
    holo = row.get("holomorphic") or {}
    if bool(holo.get("structural_break_alert", True)):
        return False, False
    z = float(row.get("outlier_zscore") or 0.0)
    support = row.get("support_test") or {}
    km = float(support.get("km_bounce_probability") or 0.0)
    return (z >= RELAXED_Z and km > RELAXED_KM), (z >= STRICT_Z and km > STRICT_KM)


def log_run(
    stage2_rows: List[Dict[str, Any]],
    responses: Dict[str, str],
    invoked_tickers: Set[str],
    log_date: Optional[str] = None,
) -> int:
    """
    Persist all Stage-1 survivors (enriched with Stage-2 data) for one nightly
    run. Idempotent: UNIQUE(log_date, ticker) silently ignores duplicates if
    the cron fires twice.

    Args:
        stage2_rows:      hunt()["stage2_rows"] — all stage1_candidates merged
                          with their stage2 results (holomorphic + KM).
        responses:        {ticker: gemini_text} for successful Gemini calls.
        invoked_tickers:  set of tickers for which Gemini was attempted
                          (whether or not it succeeded).
        log_date:         ISO date string (defaults to today UTC).

    Returns:
        Number of new rows inserted (0 when run is a duplicate).
    """
    if not stage2_rows:
        return 0

    _ensure_db_schema()

    if log_date is None:
        log_date = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    inserted = 0
    conn = sqlite3.connect(str(DB_PATH))
    try:
        for row in stage2_rows:
            ticker = str(row.get("ticker") or "")
            if not ticker:
                continue

            holo = row.get("holomorphic") or {}
            support = row.get("support_test") or {}
            branch_relaxed, branch_strict = _classify_branches(row)

            cur = conn.execute(
                """
                INSERT OR IGNORE INTO survivors (
                    log_date, ticker, entry_price, drawdown_pct, z_score,
                    km_prob, holomorphic_class, structural_break,
                    stage1_passed, stage2_passed,
                    branch_relaxed, branch_strict, manually_reviewed,
                    gemini_invoked, gemini_output,
                    outcome_status
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending')
                """,
                (
                    log_date,
                    ticker,
                    row.get("current_price"),
                    row.get("price_drop_pct"),
                    row.get("outlier_zscore"),
                    support.get("km_bounce_probability"),
                    holo.get("singularity_type"),
                    int(bool(holo.get("structural_break_alert", False))),
                    int(bool(row.get("stage1_passed", False))),
                    int(bool(row.get("stage2_passed", False))),
                    int(branch_relaxed),
                    int(branch_strict),
                    int(branch_strict),          # STRICT survivors are manually_reviewed
                    int(ticker in invoked_tickers),
                    responses.get(ticker),
                ),
            )
            inserted += cur.rowcount

        conn.commit()
    except Exception as exc:
        logger.error("[paper-logger] DB write failed: %s", exc)
    finally:
        conn.close()

    logger.info(
        "[paper-logger] %s: inserted %d/%d rows → %s",
        log_date, inserted, len(stage2_rows), DB_PATH,
    )
    return inserted
