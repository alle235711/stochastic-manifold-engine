"""
agent/ledger.py — SQLite (WAL) ledger of the agent's SIMULATED books.
================================================================================
One database holds several books (C, A, B, replay runs...). Accounting uses
the pure execution.accounting.apply_fill and the pure cost model
models.allocation.costs; this module never imports execution.PaperBroker
(whose import opens paper_broker.db) and refuses to open that database.

Execution rules (long-only, USD):
  * orders are signed whole-share quantities keyed "book:as_of:ticker"
    (idempotent), valid for ONE session; at settlement they fill at that
    session's Open through the cost model, sells before buys;
  * a sell larger than the position is REJECTED (no shorting);
  * if cash does not cover the buys, every buy is scaled by the same factor
    and floored to whole shares (then trimmed one share at a time, largest
    notional first, until cash suffices); a buy scaled to 0 is REJECTED;
  * a PENDING order whose session has passed becomes EXPIRED and is never
    filled late; no EURUSD rate -> the session's orders are REJECTED.

Accounting tables contain no wall-clock timestamps, so two ledgers fed the
same sequence are bit-identical (state_hash) and re-applying a batch is a
no-op. Every mutation holds a threading lock and runs in one transaction
(BEGIN IMMEDIATE); journal_mode=WAL, synchronous=NORMAL.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from agent.config import BACKEND_DIR
from execution.accounting import apply_fill
from models.allocation import costs

LEDGER_ENV = "AGENT_LEDGER_DB"
DEFAULT_LEDGER = BACKEND_DIR / "data" / "agent_ledger.db"
PAPER_BROKER_DEFAULT = BACKEND_DIR / "data" / "paper_broker.db"
PAPER_BROKER_ENV = "PAPER_BROKER_DB"

PENDING, FILLED, EXPIRED, REJECTED = "PENDING", "FILLED", "EXPIRED", \
    "REJECTED"
ACCOUNTING_TABLES = ("books", "positions", "orders", "fills",
                     "nav_snapshots", "control")
ALL_STATE_TABLES = ACCOUNTING_TABLES + ("cycles", "epochs", "features",
                                        "llm_calls", "decisions",
                                        "risk_events")
_QTY_EPS = 1e-9
_CASH_TOL = 1e-10

_SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    book TEXT PRIMARY KEY,
    initial_nav REAL NOT NULL,
    currency TEXT NOT NULL,
    created_session TEXT NOT NULL,
    description TEXT NOT NULL,
    cash REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS positions (
    book TEXT NOT NULL,
    ticker TEXT NOT NULL,
    qty REAL NOT NULL,
    avg_cost REAL NOT NULL,
    last_mark REAL,
    PRIMARY KEY (book, ticker)
);
CREATE TABLE IF NOT EXISTS orders (
    order_key TEXT PRIMARY KEY,
    book TEXT NOT NULL,
    as_of TEXT NOT NULL,
    ticker TEXT NOT NULL,
    qty REAL NOT NULL,
    target_weight REAL,
    valid_for_session TEXT NOT NULL,
    status TEXT NOT NULL
        CHECK (status IN ('PENDING', 'FILLED', 'EXPIRED', 'REJECTED')),
    filled_qty REAL NOT NULL,
    reason TEXT,
    note TEXT
);
CREATE TABLE IF NOT EXISTS fills (
    order_key TEXT PRIMARY KEY,
    book TEXT NOT NULL,
    ticker TEXT NOT NULL,
    session TEXT NOT NULL,
    qty REAL NOT NULL,
    open_price REAL NOT NULL,
    fill_price REAL NOT NULL,
    commission_usd REAL NOT NULL,
    slippage_usd REAL NOT NULL,
    realized_usd REAL NOT NULL,
    eurusd REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS nav_snapshots (
    book TEXT NOT NULL,
    as_of TEXT NOT NULL,
    cash REAL NOT NULL,
    positions_value REAL NOT NULL,
    nav REAL NOT NULL,
    peak_nav REAL NOT NULL,
    drawdown REAL NOT NULL,
    PRIMARY KEY (book, as_of)
);
CREATE TABLE IF NOT EXISTS cycles (
    as_of TEXT NOT NULL,
    book TEXT NOT NULL,
    epoch_id TEXT,
    status TEXT NOT NULL,
    config_hash TEXT,
    prompt_hash TEXT,
    compiler_version TEXT,
    model_fingerprint TEXT,
    detail TEXT,
    PRIMARY KEY (as_of, book)
);
CREATE TABLE IF NOT EXISTS epochs (
    epoch_id TEXT PRIMARY KEY,
    model_fingerprint TEXT,
    prompt_hash TEXT,
    compiler_version TEXT,
    config_hash TEXT,
    seed INTEGER NOT NULL,
    anonymization TEXT NOT NULL,
    opened_as_of TEXT NOT NULL,
    params TEXT
);
CREATE TABLE IF NOT EXISTS features (
    as_of TEXT NOT NULL,
    epoch_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (as_of, epoch_id)
);
CREATE TABLE IF NOT EXISTS llm_calls (
    as_of TEXT NOT NULL,
    book TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    epoch_id TEXT,
    prompt_hash TEXT,
    raw_text TEXT,
    parsed TEXT,
    valid INTEGER NOT NULL,
    violations TEXT,
    telemetry TEXT,
    PRIMARY KEY (as_of, book, attempt)
);
CREATE TABLE IF NOT EXISTS decisions (
    as_of TEXT NOT NULL,
    book TEXT NOT NULL,
    ticker TEXT NOT NULL,
    w_cur REAL,
    w_a REAL,
    w_b REAL,
    w_final REAL,
    stance TEXT,
    reason_code TEXT,
    evidence TEXT,
    binding TEXT,
    action TEXT,
    PRIMARY KEY (as_of, book, ticker)
);
CREATE TABLE IF NOT EXISTS risk_events (
    as_of TEXT NOT NULL,
    book TEXT NOT NULL,
    kind TEXT NOT NULL,
    subject TEXT NOT NULL,
    detail TEXT,
    PRIMARY KEY (as_of, book, kind, subject)
);
CREATE TABLE IF NOT EXISTS control (
    book TEXT PRIMARY KEY,
    halted INTEGER NOT NULL,
    reason TEXT,
    as_of TEXT
);
CREATE TABLE IF NOT EXISTS heartbeat (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    ts TEXT NOT NULL,
    pid INTEGER NOT NULL,
    as_of TEXT,
    note TEXT
);
CREATE TABLE IF NOT EXISTS waterfall (
    as_of TEXT NOT NULL,
    book TEXT NOT NULL,
    ticker TEXT NOT NULL,
    epoch_id TEXT,
    w_core REAL NOT NULL,
    w_final REAL NOT NULL,
    action TEXT NOT NULL,
    steps TEXT NOT NULL,
    provenance TEXT,
    PRIMARY KEY (as_of, book, ticker)
);
CREATE TABLE IF NOT EXISTS exit_levels (
    as_of TEXT NOT NULL,
    book TEXT NOT NULL,
    ticker TEXT NOT NULL,
    kind TEXT,
    level_s REAL,
    level_t REAL,
    state TEXT NOT NULL,
    provenance TEXT NOT NULL,
    PRIMARY KEY (as_of, book, ticker)
);
CREATE TABLE IF NOT EXISTS exit_fills (
    order_key TEXT PRIMARY KEY,
    book TEXT NOT NULL,
    ticker TEXT NOT NULL,
    session TEXT NOT NULL,
    level_s REAL NOT NULL,
    fill_price REAL NOT NULL,
    slippage_rel REAL NOT NULL,
    intraday INTEGER NOT NULL
);
"""

_PKS = {
    "books": "book", "positions": "book, ticker", "orders": "order_key",
    "fills": "order_key", "nav_snapshots": "book, as_of",
    "control": "book", "cycles": "as_of, book", "epochs": "epoch_id",
    "features": "as_of, epoch_id", "llm_calls": "as_of, book, attempt",
    "decisions": "as_of, book, ticker",
    "risk_events": "as_of, book, kind, subject",
    "waterfall": "as_of, book, ticker", "exit_levels": "as_of, book, ticker",
    "exit_fills": "order_key",
}
# v2 tables and the per-book digest of the neutrality tests (N1, N3)
V2_TABLES = ("waterfall", "exit_levels", "exit_fills")
BOOK_TABLES = ("positions", "orders", "fills", "nav_snapshots", "cycles",
               "decisions", "risk_events") + V2_TABLES


class LedgerError(Exception):
    """Invalid ledger operation."""


class LedgerConflict(LedgerError):
    """Same idempotency key with different content."""


@dataclass(frozen=True)
class OrderSpec:
    """Signed whole-share order (+buy, -sell)."""
    ticker: str
    qty: int
    target_weight: Optional[float] = None
    note: str = ""


@dataclass(frozen=True)
class CostInputs:
    """Per-ticker inputs of the cost model for one session."""
    open: float
    spread: float = 0.0
    sigma_d: float = 0.0
    adv_usd: float = 1.0
    impact_y: float = costs.IMPACT_Y


def paper_broker_paths() -> set:
    """Real paths of PaperBroker's database (default and env override)."""
    paths = {PAPER_BROKER_DEFAULT.resolve()}
    env = os.environ.get(PAPER_BROKER_ENV)
    if env:
        paths.add(Path(env).expanduser().resolve())
    return paths


def resolve_ledger_path(path: Optional[os.PathLike] = None) -> Path:
    raw = path or os.environ.get(LEDGER_ENV) or DEFAULT_LEDGER
    return Path(raw).expanduser().resolve()


def order_key(book: str, as_of: str, ticker: str) -> str:
    return f"{book}:{as_of}:{ticker}"


class Ledger:
    """Multi-book simulated ledger (SQLite WAL, thread-safe)."""

    def __init__(self, path: Optional[os.PathLike] = None):
        self.path = resolve_ledger_path(path)
        if self.path in paper_broker_paths():
            raise LedgerError(
                f"refusing to open PaperBroker's database {self.path}")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False,
                                     isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        mode = self._conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        if str(mode).lower() != "wal":
            raise LedgerError(f"WAL mode unavailable (got {mode})")
        # WAL + NORMAL: no commit is lost on an application crash; a power
        # loss may drop the last transaction, which the idempotent cycle
        # keys make safe to re-run.
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.executescript(_SCHEMA)

    # ── plumbing ──────────────────────────────────────────────────────────
    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _tx(self):
        return _Transaction(self._conn)

    def _one(self, sql: str,
             args: Sequence[Any] = ()) -> Optional[sqlite3.Row]:
        return self._conn.execute(sql, args).fetchone()

    def _all(self, sql: str, args: Sequence[Any] = ()) -> List[sqlite3.Row]:
        return self._conn.execute(sql, args).fetchall()

    # ── books ─────────────────────────────────────────────────────────────
    def create_book(self, book: str, initial_nav: float,
                    created_session: str, description: str = "",
                    currency: str = "USD") -> None:
        """Idempotent; a different initial NAV for the same book raises."""
        if not initial_nav > 0:
            raise LedgerError("initial_nav must be > 0")
        with self._lock, self._tx():
            row = self._one("SELECT initial_nav FROM books WHERE book = ?",
                            (book,))
            if row is not None:
                if row["initial_nav"] != float(initial_nav):
                    raise LedgerConflict(f"book {book} exists with another "
                                         "initial NAV")
                return
            self._conn.execute(
                "INSERT INTO books (book, initial_nav, currency, "
                "created_session, description, cash) VALUES (?,?,?,?,?,?)",
                (book, float(initial_nav), currency, created_session,
                 description, float(initial_nav)))
            self._conn.execute(
                "INSERT INTO control (book, halted, reason, as_of) "
                "VALUES (?, 0, NULL, NULL)", (book,))

    def books(self) -> List[Dict[str, Any]]:
        return [dict(r) for r in self._all("SELECT * FROM books "
                                           "ORDER BY book")]

    def _require_book(self, book: str) -> sqlite3.Row:
        row = self._one("SELECT * FROM books WHERE book = ?", (book,))
        if row is None:
            raise LedgerError(f"unknown book {book!r}")
        return row

    def cash(self, book: str) -> float:
        return float(self._require_book(book)["cash"])

    def positions(self, book: str) -> Dict[str, Dict[str, float]]:
        rows = self._all("SELECT ticker, qty, avg_cost, last_mark FROM "
                         "positions WHERE book = ? ORDER BY ticker", (book,))
        return {r["ticker"]: {"qty": r["qty"], "avg_cost": r["avg_cost"],
                              "last_mark": r["last_mark"]} for r in rows}

    # ── orders ────────────────────────────────────────────────────────────
    def place_orders(self, book: str, as_of: str, valid_for_session: str,
                     orders: Iterable[OrderSpec]) -> int:
        """Insert PENDING orders; same key + same content is a no-op."""
        n_new = 0
        with self._lock, self._tx():
            self._require_book(book)
            for o in orders:
                if o.qty == 0 or o.qty != int(o.qty):
                    raise LedgerError(f"order qty must be a non-zero whole "
                                      f"number, got {o.qty!r}")
                key = order_key(book, as_of, o.ticker)
                row = self._one("SELECT qty, valid_for_session, "
                                "target_weight FROM orders "
                                "WHERE order_key = ?", (key,))
                content = (float(o.qty), valid_for_session,
                           None if o.target_weight is None
                           else float(o.target_weight))
                if row is not None:
                    if (row["qty"], row["valid_for_session"],
                            row["target_weight"]) != content:
                        raise LedgerConflict(f"order {key} already exists "
                                             "with different content")
                    continue
                self._conn.execute(
                    "INSERT INTO orders (order_key, book, as_of, ticker, "
                    "qty, target_weight, valid_for_session, status, "
                    "filled_qty, reason, note) "
                    "VALUES (?,?,?,?,?,?,?,?,0,NULL,?)",
                    (key, book, as_of, o.ticker, float(o.qty),
                     content[2], valid_for_session, PENDING, o.note))
                n_new += 1
        return n_new

    def orders(self, book: str,
               status: Optional[str] = None) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM orders WHERE book = ?"
        args: List[Any] = [book]
        if status is not None:
            sql += " AND status = ?"
            args.append(status)
        return [dict(r) for r in self._all(sql + " ORDER BY order_key",
                                           args)]

    def fills(self, book: str) -> List[Dict[str, Any]]:
        return [dict(r) for r in self._all(
            "SELECT * FROM fills WHERE book = ? ORDER BY session, "
            "order_key", (book,))]

    def _close_order(self, key: str, status: str, filled: float,
                     reason: Optional[str]) -> None:
        self._conn.execute("UPDATE orders SET status = ?, filled_qty = ?, "
                           "reason = ? WHERE order_key = ?",
                           (status, filled, reason, key))

    def cancel_pending(self, book: str, reason: str) -> int:
        """Every PENDING order of the book -> EXPIRED (e.g. halted book)."""
        with self._lock, self._tx():
            cur = self._conn.execute(
                "UPDATE orders SET status = ?, reason = ? "
                "WHERE book = ? AND status = ?",
                (EXPIRED, reason, book, PENDING))
            return cur.rowcount

    def expire_orders(self, book: str, session: str) -> int:
        """PENDING orders whose session is before `session` -> EXPIRED."""
        with self._lock, self._tx():
            cur = self._conn.execute(
                "UPDATE orders SET status = ?, reason = 'session passed' "
                "WHERE book = ? AND status = ? AND valid_for_session < ?",
                (EXPIRED, book, PENDING, session))
            return cur.rowcount

    # ── settlement ────────────────────────────────────────────────────────
    def settle_session(self, book: str, session: str,
                       inputs: Dict[str, CostInputs],
                       eurusd: Optional[float],
                       commission_eur: float = costs.COMMISSION_EUR
                       ) -> List[Dict[str, Any]]:
        """Fill the orders valid for `session` at its Open (sells first)."""
        with self._lock, self._tx():
            self._require_book(book)
            self._conn.execute(
                "UPDATE orders SET status = ?, reason = 'session passed' "
                "WHERE book = ? AND status = ? AND valid_for_session < ?",
                (EXPIRED, book, PENDING, session))
            todo = self._all(
                "SELECT * FROM orders WHERE book = ? AND status = ? AND "
                "valid_for_session = ? ORDER BY ticker", (book, PENDING,
                                                          session))
            if not todo:
                return []
            commission = costs.commission_usd(eurusd, commission_eur)
            live = []
            for o in todo:
                if commission is None:
                    self._close_order(o["order_key"], REJECTED, 0.0,
                                      "no_fx_rate")
                elif o["ticker"] not in inputs:
                    self._close_order(o["order_key"], EXPIRED, 0.0, "no_bar")
                else:
                    live.append(o)
            fills: List[Dict[str, Any]] = []
            for o in [x for x in live if x["qty"] < 0]:
                fills += self._fill_sell(book, session, o,
                                         inputs[o["ticker"]], commission,
                                         eurusd)
            buys = [x for x in live if x["qty"] > 0]
            if buys:
                fills += self._fill_buys(book, session, buys, inputs,
                                         commission, eurusd)
            return fills

    def _position(self, book: str, ticker: str):
        row = self._one("SELECT qty, avg_cost, last_mark FROM positions "
                        "WHERE book = ? AND ticker = ?", (book, ticker))
        if row is None:
            return 0.0, 0.0, None
        return float(row["qty"]), float(row["avg_cost"]), row["last_mark"]

    def _apply(self, book: str, session: str, o: sqlite3.Row, qty: float,
               price: float, ci: CostInputs, commission: float,
               eurusd: float) -> Dict[str, Any]:
        """Book one fill of signed qty at price (inside the transaction)."""
        cur_q, cur_avg, mark = self._position(book, o["ticker"])
        new_q, new_avg, realized = apply_fill(cur_q, cur_avg, qty, price)
        cash = self.cash(book) - qty * price - commission
        slippage = abs(qty) * abs(price - ci.open)
        self._conn.execute("UPDATE books SET cash = ? WHERE book = ?",
                           (cash, book))
        if abs(new_q) < _QTY_EPS:
            self._conn.execute("DELETE FROM positions WHERE book = ? AND "
                               "ticker = ?", (book, o["ticker"]))
        else:
            self._conn.execute(
                "INSERT INTO positions (book, ticker, qty, avg_cost, "
                "last_mark) VALUES (?,?,?,?,?) ON CONFLICT(book, ticker) "
                "DO UPDATE SET qty = excluded.qty, "
                "avg_cost = excluded.avg_cost",
                (book, o["ticker"], new_q, new_avg,
                 mark if mark is not None else ci.open))
        fill = {"order_key": o["order_key"], "book": book,
                "ticker": o["ticker"], "session": session, "qty": qty,
                "open_price": ci.open, "fill_price": price,
                "commission_usd": commission, "slippage_usd": slippage,
                "realized_usd": realized, "eurusd": float(eurusd)}
        self._conn.execute(
            "INSERT INTO fills (order_key, book, ticker, session, qty, "
            "open_price, fill_price, commission_usd, slippage_usd, "
            "realized_usd, eurusd) VALUES (:order_key, :book, :ticker, "
            ":session, :qty, :open_price, :fill_price, :commission_usd, "
            ":slippage_usd, :realized_usd, :eurusd)", fill)
        reason = None if abs(qty) == abs(o["qty"]) else "scaled_to_cash"
        self._close_order(o["order_key"], FILLED, qty, reason)
        return fill

    def _fill_sell(self, book, session, o, ci, commission, eurusd):
        held, _avg, _mark = self._position(book, o["ticker"])
        qty = -float(o["qty"])
        if qty > held + _QTY_EPS:
            self._close_order(o["order_key"], REJECTED, 0.0,
                              "exceeds_position")
            return []
        price = costs.fill_price(ci.open, -1, ci.spread, ci.sigma_d,
                                 qty * ci.open, ci.adv_usd, ci.impact_y)
        return [self._apply(book, session, o, -qty, price, ci, commission,
                            eurusd)]

    @staticmethod
    def _buy_price(ci: CostInputs, qty: float) -> float:
        return costs.fill_price(ci.open, 1, ci.spread, ci.sigma_d,
                                qty * ci.open, ci.adv_usd, ci.impact_y)

    def _fill_buys(self, book, session, buys, inputs, commission, eurusd):
        cash = self.cash(book)
        req = {o["order_key"]: float(o["qty"]) for o in buys}
        ci = {o["order_key"]: inputs[o["ticker"]] for o in buys}

        def total(qmap):
            return sum(q * self._buy_price(ci[k], q) + commission
                       for k, q in qmap.items() if q > 0)

        qty = dict(req)
        if total(qty) > cash + _CASH_TOL:
            gross = sum(q * self._buy_price(ci[k], q)
                        for k, q in req.items())
            factor = max(0.0, (cash - len(req) * commission) / gross)
            qty = {k: float(math.floor(factor * q)) for k, q in req.items()}
            guard = int(sum(qty.values())) + 1
            while total(qty) > cash + _CASH_TOL:
                live = [k for k in sorted(qty) if qty[k] > 0]
                k = max(live, key=lambda x: (qty[x] * ci[x].open, x))
                qty[k] -= 1.0
                guard -= 1
                assert guard >= 0, "buy scaling did not terminate"
        fills = []
        for o in buys:
            q = qty[o["order_key"]]
            if q <= 0:
                self._close_order(o["order_key"], REJECTED, 0.0,
                                  "insufficient_cash")
                continue
            price = self._buy_price(ci[o["order_key"]], q)
            fills.append(self._apply(book, session, o, q, price,
                                     ci[o["order_key"]], commission,
                                     eurusd))
        return fills

    # ── valuation ─────────────────────────────────────────────────────────
    def mark_to_market(self, book: str, as_of: str,
                       closes: Dict[str, float]) -> Dict[str, Any]:
        """NAV snapshot at the given closes (missing close -> last mark)."""
        with self._lock, self._tx():
            row = self._require_book(book)
            cash = float(row["cash"])
            value = 0.0
            for t, p in self.positions(book).items():
                mark = closes.get(t, p["last_mark"])
                if mark is None:
                    raise LedgerError(f"no mark for {t} in book {book}")
                self._conn.execute("UPDATE positions SET last_mark = ? "
                                   "WHERE book = ? AND ticker = ?",
                                   (float(mark), book, t))
                value += p["qty"] * float(mark)
            nav = cash + value
            prev = self._one("SELECT MAX(peak_nav) AS pk FROM nav_snapshots "
                             "WHERE book = ? AND as_of < ?", (book, as_of))
            peak = max(float(row["initial_nav"]),
                       float(prev["pk"]) if prev["pk"] is not None else 0.0,
                       nav)
            snap = {"book": book, "as_of": as_of, "cash": cash,
                    "positions_value": value, "nav": nav, "peak_nav": peak,
                    "drawdown": 1.0 - nav / peak}
            self._conn.execute(
                "INSERT OR REPLACE INTO nav_snapshots (book, as_of, cash, "
                "positions_value, nav, peak_nav, drawdown) VALUES (:book, "
                ":as_of, :cash, :positions_value, :nav, :peak_nav, "
                ":drawdown)", snap)
            return snap

    def last_snapshot(self, book: str, before: Optional[str] = None
                      ) -> Optional[Dict[str, Any]]:
        """Latest NAV snapshot (strictly before `before` if given)."""
        if before is None:
            row = self._one("SELECT * FROM nav_snapshots WHERE book = ? "
                            "ORDER BY as_of DESC LIMIT 1", (book,))
        else:
            row = self._one("SELECT * FROM nav_snapshots WHERE book = ? AND "
                            "as_of < ? ORDER BY as_of DESC LIMIT 1",
                            (book, before))
        return dict(row) if row is not None else None

    def nav_history(self, book: str) -> List[Dict[str, Any]]:
        return [dict(r) for r in self._all(
            "SELECT * FROM nav_snapshots WHERE book = ? ORDER BY as_of",
            (book,))]

    # ── control ───────────────────────────────────────────────────────────
    def halt(self, book: str, reason: str, as_of: Optional[str]) -> None:
        with self._lock, self._tx():
            self._require_book(book)
            self._conn.execute("UPDATE control SET halted = 1, reason = ?, "
                               "as_of = ? WHERE book = ?",
                               (reason, as_of, book))

    def rearm(self, book: str) -> None:
        with self._lock, self._tx():
            self._require_book(book)
            self._conn.execute("UPDATE control SET halted = 0, reason = NULL,"
                               " as_of = NULL WHERE book = ?", (book,))

    def halt_reason(self, book: str) -> Optional[str]:
        row = self._one("SELECT halted, reason FROM control WHERE book = ?",
                        (book,))
        if row is None:
            raise LedgerError(f"unknown book {book!r}")
        return row["reason"] if row["halted"] else None

    def is_halted(self, book: str) -> bool:
        row = self._one("SELECT halted FROM control WHERE book = ?", (book,))
        if row is None:
            raise LedgerError(f"unknown book {book!r}")
        return bool(row["halted"])

    # ── cycle records (idempotent on their keys) ──────────────────────────
    def _upsert(self, table: str, row: Dict[str, Any]) -> None:
        cols = ", ".join(row)
        marks = ", ".join(f":{c}" for c in row)
        with self._lock, self._tx():
            self._conn.execute(f"INSERT OR REPLACE INTO {table} ({cols}) "
                               f"VALUES ({marks})", row)

    def record_cycle(self, as_of: str, book: str, status: str,
                     epoch_id: Optional[str] = None,
                     config_hash: Optional[str] = None,
                     prompt_hash: Optional[str] = None,
                     compiler_version: Optional[str] = None,
                     model_fingerprint: Optional[str] = None,
                     detail: Optional[Dict[str, Any]] = None) -> None:
        self._upsert("cycles", {
            "as_of": as_of, "book": book, "epoch_id": epoch_id,
            "status": status, "config_hash": config_hash,
            "prompt_hash": prompt_hash, "compiler_version": compiler_version,
            "model_fingerprint": model_fingerprint,
            "detail": _dumps(detail)})

    def cycle(self, as_of: str, book: str) -> Optional[Dict[str, Any]]:
        row = self._one("SELECT * FROM cycles WHERE as_of = ? AND book = ?",
                        (as_of, book))
        return dict(row) if row is not None else None

    def cycles_on(self, as_of: str) -> List[Dict[str, Any]]:
        rows = self._all("SELECT * FROM cycles WHERE as_of = ? ORDER BY book",
                         (as_of,))
        return [dict(r) for r in rows]

    def cycles(self, book: Optional[str] = None) -> List[Dict[str, Any]]:
        if book is None:
            rows = self._all("SELECT * FROM cycles ORDER BY as_of, book")
        else:
            rows = self._all("SELECT * FROM cycles WHERE book = ? "
                             "ORDER BY as_of", (book,))
        return [dict(r) for r in rows]

    def open_epoch(self, epoch_id: str, *, seed: int,
                   anonymization: Dict[str, str], opened_as_of: str,
                   model_fingerprint: Optional[str],
                   prompt_hash: Optional[str],
                   compiler_version: Optional[str],
                   config_hash: Optional[str],
                   params: Optional[Dict[str, Any]] = None) -> None:
        with self._lock, self._tx():
            if self._one("SELECT 1 FROM epochs WHERE epoch_id = ?",
                         (epoch_id,)) is not None:
                return
            self._conn.execute(
                "INSERT INTO epochs (epoch_id, model_fingerprint, "
                "prompt_hash, compiler_version, config_hash, seed, "
                "anonymization, opened_as_of, params) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (epoch_id, model_fingerprint, prompt_hash, compiler_version,
                 config_hash, int(seed), _dumps(anonymization),
                 opened_as_of, _dumps(params)))

    def epoch(self, epoch_id: str) -> Optional[Dict[str, Any]]:
        row = self._one("SELECT * FROM epochs WHERE epoch_id = ?",
                        (epoch_id,))
        if row is None:
            return None
        out = dict(row)
        out["anonymization"] = json.loads(out["anonymization"])
        out["params"] = json.loads(out["params"]) if out["params"] else {}
        return out

    def epochs(self) -> List[Dict[str, Any]]:
        return [dict(r) for r in self._all("SELECT * FROM epochs "
                                           "ORDER BY opened_as_of")]

    def record_features(self, as_of: str, epoch_id: str,
                        payload: Dict[str, Any]) -> None:
        self._upsert("features", {"as_of": as_of, "epoch_id": epoch_id,
                                  "payload": _dumps(payload)})

    def record_llm_call(self, as_of: str, book: str, attempt: int, *,
                        epoch_id: Optional[str], prompt_hash: Optional[str],
                        raw_text: Optional[str],
                        parsed: Optional[Dict[str, Any]], valid: bool,
                        violations: Optional[List[str]] = None,
                        telemetry: Optional[Dict[str, Any]] = None) -> None:
        self._upsert("llm_calls", {
            "as_of": as_of, "book": book, "attempt": int(attempt),
            "epoch_id": epoch_id, "prompt_hash": prompt_hash,
            "raw_text": raw_text, "parsed": _dumps(parsed),
            "valid": int(bool(valid)), "violations": _dumps(violations),
            "telemetry": _dumps(telemetry)})

    def record_decisions(self, as_of: str, book: str,
                         rows: Iterable[Dict[str, Any]]) -> None:
        for r in rows:
            self._upsert("decisions", {
                "as_of": as_of, "book": book, "ticker": r["ticker"],
                "w_cur": r.get("w_cur"), "w_a": r.get("w_a"),
                "w_b": r.get("w_b"), "w_final": r.get("w_final"),
                "stance": r.get("stance"),
                "reason_code": r.get("reason_code"),
                "evidence": _dumps(r.get("evidence")),
                "binding": _dumps(r.get("binding")),
                "action": r.get("action")})

    def record_risk_event(self, as_of: str, book: str, kind: str,
                          subject: str = "",
                          detail: Optional[Dict[str, Any]] = None) -> None:
        self._upsert("risk_events", {"as_of": as_of, "book": book,
                                     "kind": kind, "subject": subject,
                                     "detail": _dumps(detail)})

    def risk_events(self, book: Optional[str] = None
                    ) -> List[Dict[str, Any]]:
        if book is None:
            rows = self._all("SELECT * FROM risk_events ORDER BY as_of")
        else:
            rows = self._all("SELECT * FROM risk_events WHERE book = ? "
                             "ORDER BY as_of", (book,))
        return [dict(r) for r in rows]

    def heartbeat(self, pid: int, as_of: Optional[str] = None,
                  note: Optional[str] = None) -> None:
        ts = datetime.now(timezone.utc).isoformat()
        with self._lock, self._tx():
            self._conn.execute(
                "INSERT OR REPLACE INTO heartbeat (id, ts, pid, as_of, note) "
                "VALUES (1, ?, ?, ?, ?)", (ts, int(pid), as_of, note))

    def last_heartbeat(self) -> Optional[Dict[str, Any]]:
        row = self._one("SELECT * FROM heartbeat WHERE id = 1")
        return dict(row) if row is not None else None

    # ── v2: decision waterfall, exit levels, intraday exit fills ─────────
    def record_waterfall(self, as_of: str, book: str,
                         epoch_id: Optional[str],
                         records: Iterable[Dict[str, Any]]) -> None:
        with self._lock, self._tx():
            for r in records:
                self._conn.execute(
                    "INSERT OR REPLACE INTO waterfall (as_of, book, ticker, "
                    "epoch_id, w_core, w_final, action, steps, provenance) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (as_of, book, r["ticker"], epoch_id, float(r["w_core"]),
                     float(r["w_final"]), r["action"], _dumps(r["steps"]),
                     _dumps(r.get("provenance"))))

    def waterfall(self, as_of: str, book: str,
                  ticker: Optional[str] = None) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM waterfall WHERE as_of = ? AND book = ?"
        args: List[Any] = [as_of, book]
        if ticker is not None:
            sql += " AND ticker = ?"
            args.append(ticker)
        out = []
        for r in self._all(sql + " ORDER BY ticker", args):
            d = dict(r)
            d["steps"] = json.loads(d["steps"])
            d["provenance"] = json.loads(d["provenance"]) \
                if d["provenance"] else None
            out.append(d)
        return out

    def record_exit_level(self, as_of: str, book: str, ticker: str,
                          kind: Optional[str], level_s: Optional[float],
                          level_t: Optional[float], state: Dict[str, Any],
                          provenance: Dict[str, Any]) -> None:
        self._upsert("exit_levels", {
            "as_of": as_of, "book": book, "ticker": ticker, "kind": kind,
            "level_s": level_s, "level_t": level_t, "state": _dumps(state),
            "provenance": _dumps(provenance)})

    def exit_state_before(self, book: str, ticker: str, as_of: str
                          ) -> Optional[Dict[str, Any]]:
        """Exit state after the latest EOD strictly before as_of."""
        row = self._one("SELECT state FROM exit_levels WHERE book = ? AND "
                        "ticker = ? AND as_of < ? ORDER BY as_of DESC "
                        "LIMIT 1", (book, ticker, as_of))
        return json.loads(row["state"]) if row else None

    def exit_levels(self, as_of: str, book: str) -> List[Dict[str, Any]]:
        out = []
        for r in self._all("SELECT * FROM exit_levels WHERE as_of = ? AND "
                           "book = ? ORDER BY ticker", (as_of, book)):
            d = dict(r)
            d["state"] = json.loads(d["state"])
            d["provenance"] = json.loads(d["provenance"])
            out.append(d)
        return out

    def record_exit_fill(self, order_key: str, book: str, ticker: str,
                         session: str, level_s: float, fill_price: float,
                         slippage_rel: float, intraday: bool) -> None:
        self._upsert("exit_fills", {
            "order_key": order_key, "book": book, "ticker": ticker,
            "session": session, "level_s": float(level_s),
            "fill_price": float(fill_price),
            "slippage_rel": float(slippage_rel),
            "intraday": int(bool(intraday))})

    def fill_intraday(self, book: str, session: str, key: str, ticker: str,
                      price: float, eurusd: float,
                      commission_eur: float = costs.COMMISSION_EUR
                      ) -> Optional[Dict[str, Any]]:
        """Sell the whole position at `price` now (book X only: intraday
        protective exit at the close of an hourly bar). Idempotent on key;
        the order is recorded FILLED for `session`."""
        with self._lock, self._tx():
            self._require_book(book)
            if self._one("SELECT 1 FROM orders WHERE order_key = ?",
                         (key,)) is not None:
                return None
            qty, _avg, _mark = self._position(book, ticker)
            if qty <= _QTY_EPS:
                return None
            commission = costs.commission_usd(eurusd, commission_eur)
            if commission is None:
                return None
            self._conn.execute(
                "INSERT INTO orders (order_key, book, as_of, ticker, qty, "
                "target_weight, valid_for_session, status, filled_qty, "
                "reason, note) VALUES (?,?,?,?,?,0.0,?,?,0,NULL,"
                "'intraday_protective_exit')",
                (key, book, session, ticker, -qty, session, PENDING))
            o = self._one("SELECT * FROM orders WHERE order_key = ?", (key,))
            return self._apply(book, session, o, -qty, float(price),
                               CostInputs(open=float(price)), commission,
                               eurusd)

    def exit_fills(self, book: str, session: str) -> List[Dict[str, Any]]:
        return [dict(r) for r in self._all(
            "SELECT * FROM exit_fills WHERE book = ? AND session = ? "
            "ORDER BY order_key", (book, session))]

    def intraday_exit_tickers(self, book: str, session: str) -> set:
        rows = self._all("SELECT ticker FROM exit_fills WHERE book = ? AND "
                         "session = ? AND intraday = 1", (book, session))
        return {r["ticker"] for r in rows}

    def book_state_hash(self, books: Sequence[str],
                        tables: Sequence[str] = BOOK_TABLES) -> str:
        """SHA-256 of the rows of `books` in `tables` (neutrality tests):
        two runs that differ only in other books hash identically."""
        h = hashlib.sha256()
        marks = ",".join("?" for _ in books)
        with self._lock:
            for t in tables:
                rows = self._all(f"SELECT * FROM {t} WHERE book IN ({marks}) "
                                 f"ORDER BY {_PKS[t]}", list(books))
                h.update(json.dumps([t, [list(tuple(r)) for r in rows]],
                                    separators=(",", ":"),
                                    default=repr).encode())
            snap = self._all(f"SELECT book, cash FROM books WHERE book IN "
                             f"({marks}) ORDER BY book", list(books))
            h.update(json.dumps([list(tuple(r)) for r in snap]).encode())
        return h.hexdigest()

    # ── state digest ──────────────────────────────────────────────────────
    def state_hash(self, tables: Sequence[str] = ACCOUNTING_TABLES) -> str:
        """SHA-256 of the canonical dump of the given tables (by PK)."""
        h = hashlib.sha256()
        with self._lock:
            for t in tables:
                rows = self._all(f"SELECT * FROM {t} ORDER BY {_PKS[t]}")
                h.update(json.dumps([t, [list(tuple(r)) for r in rows]],
                                    separators=(",", ":"),
                                    default=repr).encode())
        return h.hexdigest()


def _dumps(obj: Any) -> Optional[str]:
    if obj is None:
        return None
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      default=str)


class _Transaction:
    """BEGIN IMMEDIATE ... COMMIT / ROLLBACK (re-entrant within a lock)."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.outer = False

    def __enter__(self):
        if not self.conn.in_transaction:
            self.conn.execute("BEGIN IMMEDIATE")
            self.outer = True
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.outer:
            self.conn.execute("ROLLBACK" if exc_type else "COMMIT")
        return False
