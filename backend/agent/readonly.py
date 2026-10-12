"""
agent/readonly.py — read-only views of the agent ledger for the API.
================================================================================
Every read opens the ledger through an SQLite URI with mode=ro (the daemon is
the only writer). The only mutation exposed to the API, halt(), goes through
the Ledger class. Tickers in the decisions are already de-anonymised (the
ledger never stores the anonymous view outside llm_calls).
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from agent.config import load_config, resolve_storage_path
from agent.cycle import BOOKS


def ledger_path() -> Path:
    cfg = load_config()
    return resolve_storage_path(cfg.storage.ledger_db,
                                cfg.storage.ledger_db_env)


def _connect(path: Path) -> Optional[sqlite3.Connection]:
    if not path.exists():
        return None
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _rows(conn, sql: str, args=()) -> List[Dict[str, Any]]:
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def _json(v: Optional[str]) -> Any:
    return json.loads(v) if v else None


def status(path: Optional[Path] = None) -> Dict[str, Any]:
    cfg = load_config()
    conn = _connect(path or ledger_path())
    out: Dict[str, Any] = {"enabled": cfg.enabled, "initialized": False,
                           "heartbeat": None, "heartbeat_age_s": None,
                           "epoch": None, "books": {}}
    if conn is None:
        return out
    with conn:
        out["initialized"] = True
        hb = _rows(conn, "SELECT * FROM heartbeat WHERE id = 1")
        if hb:
            out["heartbeat"] = hb[0]
            ts = datetime.fromisoformat(hb[0]["ts"])
            out["heartbeat_age_s"] = (datetime.now(timezone.utc)
                                      - ts).total_seconds()
        ep = _rows(conn, "SELECT epoch_id, model_fingerprint, prompt_hash, "
                         "compiler_version, config_hash, opened_as_of "
                         "FROM epochs ORDER BY opened_as_of DESC LIMIT 1")
        out["epoch"] = ep[0] if ep else None
        for c in _rows(conn, "SELECT * FROM control ORDER BY book"):
            last = _rows(conn, "SELECT as_of, status, detail FROM cycles "
                               "WHERE book = ? ORDER BY as_of DESC LIMIT 1",
                         (c["book"],))
            out["books"][c["book"]] = {
                "halted": bool(c["halted"]), "halt_reason": c["reason"],
                "last_cycle": ({**last[0], "detail": _json(last[0]["detail"])}
                               if last else None)}
    return out


def books(path: Optional[Path] = None) -> List[Dict[str, Any]]:
    conn = _connect(path or ledger_path())
    if conn is None:
        return []
    with conn:
        out = []
        for b in _rows(conn, "SELECT b.*, c.halted, c.reason FROM books b "
                             "JOIN control c USING (book) ORDER BY book"):
            last = _rows(conn, "SELECT as_of, nav, drawdown FROM "
                               "nav_snapshots WHERE book = ? ORDER BY as_of "
                               "DESC LIMIT 1", (b["book"],))
            out.append({**b, "halted": bool(b["halted"]),
                        "last": last[0] if last else None})
        return out


def nav(book: str, path: Optional[Path] = None) -> List[Dict[str, Any]]:
    conn = _connect(path or ledger_path())
    if conn is None:
        return []
    with conn:
        return _rows(conn, "SELECT as_of, cash, positions_value, nav, "
                           "peak_nav, drawdown FROM nav_snapshots WHERE "
                           "book = ? ORDER BY as_of", (book,))


def decisions(limit: int = 50, path: Optional[Path] = None
              ) -> List[Dict[str, Any]]:
    conn = _connect(path or ledger_path())
    if conn is None:
        return []
    with conn:
        rows = _rows(conn, "SELECT * FROM decisions ORDER BY as_of DESC, "
                           "book, ticker LIMIT ?", (int(limit),))
        summaries = {}
        for r in _rows(conn, "SELECT as_of, parsed FROM llm_calls WHERE "
                             "valid = 1 ORDER BY attempt"):
            p = _json(r["parsed"]) or {}
            summaries[r["as_of"]] = {"summary": p.get("summary"),
                                     "global": p.get("global")}
        for r in rows:
            r["evidence"] = _json(r["evidence"])
            r["binding"] = _json(r["binding"])
            if r["book"] == "B":
                r["elfo"] = summaries.get(r["as_of"])
        return rows


def llm_calls(limit: int = 20, path: Optional[Path] = None
              ) -> List[Dict[str, Any]]:
    conn = _connect(path or ledger_path())
    if conn is None:
        return []
    with conn:
        rows = _rows(conn, "SELECT as_of, book, attempt, epoch_id, "
                           "prompt_hash, valid, violations, telemetry "
                           "FROM llm_calls ORDER BY as_of DESC, attempt "
                           "LIMIT ?", (int(limit),))
        for r in rows:
            r["valid"] = bool(r["valid"])
            r["violations"] = _json(r["violations"])
            r["telemetry"] = _json(r["telemetry"])
        return rows


def halt(book: str, path: Optional[Path] = None) -> Dict[str, Any]:
    """The only mutation available to the API."""
    from agent.ledger import Ledger
    if book not in BOOKS:
        raise ValueError(f"unknown book {book!r}")
    led = Ledger(path or ledger_path())
    try:
        if not any(b["book"] == book for b in led.books()):
            # halting before the first cycle: create the book so the flag
            # persists (create_book is idempotent)
            led.create_book(book, load_config().costs.initial_nav_usd, "api")
        led.halt(book, "manual_halt_api", None)
        return {"book": book, "halted": True}
    finally:
        led.close()
