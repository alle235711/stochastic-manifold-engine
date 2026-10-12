"""
agent/review.py — the review queue of the decision-support system (ADR-07,
blueprint v2 §3.4).
================================================================================
SQLite (WAL, busy_timeout) at backend/data/agent_review.db (env
AGENT_V2_REVIEW_DB), separate from the ledger: the analyst's actions are
written here and nowhere else, so they cannot alter the protocol books
(invariant N3); only book H reads them, through rejected_divergences().

Items come from the EOD cycle (protective_exit, target_exit,
elfo_divergence, data_quality, model_failure) and from the pulse
(protective_breach_intraday, target_reached_intraday, shock_down,
breakout_up, systemic_pulse). Deterministic priority:
    priority = s_type * (1 + 2 * 1[held]) * min(3, m)
    s_type = 4 protective_exit / protective_breach_intraday; 3
    systemic_pulse / shock_down / breakout_up; 2 elfo_divergence /
    target_exit / target_reached_intraday; 1 data_quality / model_failure;
    m = |z| / z*, |dw| / beta, or 1.
Ties are ordered by ticker. The formula and its terms are stored with the
item (the interface shows them in the tooltip).

Lifecycle: new -> acknowledged -> accepted | rejected | noted. Intraday
items expire at the EOD of their session, EOD items at the next EOD; an
action on an expired item is refused. Actions are appended to
review_actions with their timestamp and note. For book H an action counts
only up to 09:00 New York of the session after the item's session; later
actions are recorded with in_h_window = 0 and never reach H.

Idempotency: an item's id is the hash of (session, bar end or EOD, ticker or
GLOBAL, type); emitting it again is a no-op (its status is kept). Audit
(ADR-10): every item and action carries the epoch, the config hash, an input
hash and the code version.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from datetime import datetime, time as dtime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, \
    Set

import pandas as pd

from agent.config import BACKEND_DIR
from agent.ledger import paper_broker_paths
from agent.nyse import NY, next_session

REVIEW_ENV = "AGENT_V2_REVIEW_DB"
DEFAULT_REVIEW = BACKEND_DIR / "data" / "agent_review.db"
CODE_VERSION = "elfo-dss-v2.0"

NEW, ACK, ACCEPTED, REJECTED, NOTED, EXPIRED = (
    "new", "acknowledged", "accepted", "rejected", "noted", "expired")
ACTIONS = {"acknowledge": ACK, "accept": ACCEPTED, "reject": REJECTED,
           "note": NOTED}
TRANSITIONS = {NEW: {"acknowledge", "accept", "reject", "note"},
               ACK: {"accept", "reject", "note"}}
INTRADAY_TYPES = ("protective_breach_intraday", "target_reached_intraday",
                  "shock_down", "breakout_up", "systemic_pulse")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS review_items (
    id TEXT PRIMARY KEY, key TEXT NOT NULL UNIQUE, source TEXT NOT NULL,
    session TEXT NOT NULL, bar_end TEXT, type TEXT NOT NULL, ticker TEXT,
    held INTEGER NOT NULL, magnitude REAL NOT NULL, priority REAL NOT NULL,
    terms TEXT NOT NULL, reason TEXT NOT NULL, detail TEXT,
    status TEXT NOT NULL, created_utc TEXT NOT NULL,
    expires_utc TEXT NOT NULL, h_deadline_utc TEXT, updated_utc TEXT,
    epoch TEXT, config_hash TEXT, input_hash TEXT, code_version TEXT);
CREATE INDEX IF NOT EXISTS review_items_session
    ON review_items (session, type);
CREATE TABLE IF NOT EXISTS review_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, item_id TEXT NOT NULL,
    action TEXT NOT NULL, note TEXT, ts_utc TEXT NOT NULL,
    status_before TEXT NOT NULL, status_after TEXT NOT NULL,
    in_h_window INTEGER NOT NULL, config_hash TEXT, code_version TEXT);
"""


class ReviewError(Exception):
    """Unknown item, expired item or invalid transition."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def resolve_review_path(path: Optional[os.PathLike] = None) -> Path:
    raw = path or os.environ.get(REVIEW_ENV) or DEFAULT_REVIEW
    return Path(raw).expanduser().resolve()


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def priority(weights: Dict[str, float], typ: str, held: bool,
             magnitude: float, held_factor: float = 2.0,
             cap: float = 3.0) -> Dict[str, Any]:
    """The §3.4 formula with its terms."""
    s = float(weights[typ])
    h = 1.0 + held_factor * (1.0 if held else 0.0)
    m = min(cap, max(0.0, float(magnitude)))
    return {"priority": s * h * m, "s_type": s, "held_term": h,
            "magnitude_term": m, "magnitude": float(magnitude),
            "formula": "s_type * (1 + 2*held) * min(3, m)"}


def item_id(session: str, bar_end: Optional[str], ticker: Optional[str],
            typ: str) -> str:
    key = f"{session}|{bar_end or 'EOD'}|{ticker or 'GLOBAL'}|{typ}"
    return hashlib.sha256(key.encode()).hexdigest()[:16]


class ReviewStore:
    def __init__(self, path: Optional[os.PathLike] = None,
                 review_cfg=None, eod_time: dtime = dtime(17, 30),
                 busy_timeout_ms: int = 5000, readonly: bool = False,
                 audit: Optional[Dict[str, Any]] = None):
        self.path = resolve_review_path(path)
        if self.path in paper_broker_paths():
            raise ValueError("refusing to open PaperBroker's database")
        self.cfg = review_cfg
        self.eod_time = eod_time
        self.audit = audit or {}
        self._lock = threading.RLock()
        if readonly:
            self._conn = sqlite3.connect(f"file:{self.path}?mode=ro",
                                         uri=True, check_same_thread=False)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(self.path),
                                         check_same_thread=False)
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
        if not readonly:
            self._conn.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ── expiry and deadlines ─────────────────────────────────────────────
    def eod_of(self, session: str) -> datetime:
        d = pd.Timestamp(session).date()
        return datetime.combine(d, self.eod_time, tzinfo=NY)

    def h_deadline(self, session: str) -> datetime:
        hh, mm = (int(x) for x in self.cfg.h_deadline_local.split(":"))
        d = next_session(session)
        return datetime.combine(d, dtime(hh, mm), tzinfo=NY)

    # ── emission ─────────────────────────────────────────────────────────
    def _emit(self, source: str, session: str, bar_end: Optional[str],
              items: Iterable[Dict[str, Any]], expires: datetime,
              now: datetime) -> List[str]:
        w = self.cfg.weights
        ids = []
        with self._lock, self._conn:
            for it in items:
                typ = it["type"]
                pr = priority(w, typ, bool(it.get("held")),
                              float(it.get("magnitude", 1.0)),
                              self.cfg.held_factor, self.cfg.magnitude_cap)
                iid = item_id(session, bar_end, it.get("ticker"), typ)
                detail = it.get("detail")
                inp = hashlib.sha256(json.dumps(
                    [typ, it.get("ticker"), detail], sort_keys=True,
                    default=str).encode()).hexdigest()[:16]
                hd = _iso(self.h_deadline(session)) \
                    if typ == "elfo_divergence" else None
                self._conn.execute(
                    "INSERT OR IGNORE INTO review_items (id, key, source, "
                    "session, bar_end, type, ticker, held, magnitude, "
                    "priority, terms, reason, detail, status, created_utc, "
                    "expires_utc, h_deadline_utc, updated_utc, epoch, "
                    "config_hash, input_hash, code_version) VALUES "
                    "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (iid, f"{session}|{bar_end or 'EOD'}|"
                     f"{it.get('ticker') or 'GLOBAL'}|{typ}", source,
                     session, bar_end, typ, it.get("ticker"),
                     int(bool(it.get("held"))), pr["magnitude"],
                     pr["priority"], json.dumps(pr), it.get("reason", ""),
                     json.dumps(detail, sort_keys=True, default=str),
                     NEW, _iso(now), _iso(expires), hd, None,
                     self.audit.get("epoch"), self.audit.get("config_hash"),
                     inp, CODE_VERSION))
                ids.append(iid)
        return ids

    def emit_eod(self, as_of: str, items: Iterable[Dict[str, Any]],
                 now: Optional[datetime] = None) -> List[str]:
        """EOD items of session as_of; they expire at the next EOD."""
        now = now or datetime.now(timezone.utc)
        return self._emit("eod", as_of, None, items,
                          self.eod_of(str(next_session(as_of))), now)

    def emit_pulse(self, session: str, bar_end: str,
                   items: Iterable[Dict[str, Any]],
                   now: Optional[datetime] = None) -> List[str]:
        """Intraday items; they expire at the EOD of their session."""
        now = now or datetime.now(timezone.utc)
        return self._emit("pulse", session, bar_end, items,
                          self.eod_of(session), now)

    # ── reads ────────────────────────────────────────────────────────────
    def _row(self, r: sqlite3.Row, now: datetime) -> Dict[str, Any]:
        d = dict(r)
        d["held"] = bool(d["held"])
        d["terms"] = json.loads(d["terms"])
        d["detail"] = json.loads(d["detail"]) if d["detail"] else None
        if d["status"] in (NEW, ACK) and _iso(now) >= d["expires_utc"]:
            d["status"] = EXPIRED
        return d

    def item(self, iid: str, now: Optional[datetime] = None
             ) -> Optional[Dict[str, Any]]:
        r = self._conn.execute("SELECT * FROM review_items WHERE id = ?",
                               (iid,)).fetchone()
        return self._row(r, now or datetime.now(timezone.utc)) if r \
            else None

    def items(self, status: Optional[str] = None,
              since: Optional[str] = None, now: Optional[datetime] = None,
              limit: int = 500) -> List[Dict[str, Any]]:
        """Items ordered by priority (desc) then ticker; `status` filters
        on the effective status (expired included)."""
        now = now or datetime.now(timezone.utc)
        sql = "SELECT * FROM review_items"
        args: List[Any] = []
        if since:
            sql += " WHERE session >= ?"
            args.append(since)
        rows = [self._row(r, now) for r in self._conn.execute(sql, args)]
        if status:
            rows = [r for r in rows if r["status"] == status]
        rows.sort(key=lambda r: (-r["priority"], r["ticker"] or "",
                                 r["type"], r["session"]))
        return rows[:limit]

    def actions(self, iid: Optional[str] = None) -> List[Dict[str, Any]]:
        if iid is None:
            cur = self._conn.execute("SELECT * FROM review_actions ORDER BY "
                                     "id")
        else:
            cur = self._conn.execute("SELECT * FROM review_actions WHERE "
                                     "item_id = ? ORDER BY id", (iid,))
        return [dict(r) for r in cur.fetchall()]

    # ── the analyst's actions ────────────────────────────────────────────
    def act(self, iid: str, action: str, note: Optional[str] = None,
            now: Optional[datetime] = None) -> Dict[str, Any]:
        now = now or datetime.now(timezone.utc)
        if action not in ACTIONS:
            raise ReviewError("invalid_action", f"unknown action {action!r}")
        with self._lock, self._conn:
            r = self._conn.execute("SELECT * FROM review_items WHERE id = ?",
                                   (iid,)).fetchone()
            if r is None:
                raise ReviewError("not_found", f"no review item {iid}")
            cur = self._row(r, now)
            if cur["status"] == EXPIRED:
                raise ReviewError("expired", f"item {iid} expired at "
                                  f"{cur['expires_utc']}")
            if action not in TRANSITIONS.get(cur["status"], set()):
                raise ReviewError("invalid_transition",
                                  f"{cur['status']} -> {action} not allowed")
            new = ACTIONS[action]
            in_h = bool(cur["h_deadline_utc"]) and _iso(now) <= \
                cur["h_deadline_utc"]
            self._conn.execute(
                "INSERT INTO review_actions (item_id, action, note, ts_utc, "
                "status_before, status_after, in_h_window, config_hash, "
                "code_version) VALUES (?,?,?,?,?,?,?,?,?)",
                (iid, action, note, _iso(now), cur["status"], new, int(in_h),
                 self.audit.get("config_hash"), CODE_VERSION))
            self._conn.execute("UPDATE review_items SET status = ?, "
                               "updated_utc = ? WHERE id = ?",
                               (new, _iso(now), iid))
        out = self.item(iid, now)
        out["in_h_window"] = in_h
        return out

    def rejected_divergences(self, session: str, deadline: datetime
                             ) -> Set[str]:
        """Tickers whose elfo_divergence of `session` was rejected by the
        H deadline (the only analyst input of book H)."""
        rows = self._conn.execute(
            "SELECT i.ticker FROM review_actions a JOIN review_items i ON "
            "a.item_id = i.id WHERE i.session = ? AND i.type = "
            "'elfo_divergence' AND a.action = 'reject' AND a.ts_utc <= ? "
            "AND a.in_h_window = 1", (session, _iso(deadline))).fetchall()
        return {r["ticker"] for r in rows}

    def content_hash(self) -> str:
        h = hashlib.sha256()
        for t, order in (("review_items", "id"), ("review_actions", "id")):
            for row in self._conn.execute(f"SELECT * FROM {t} ORDER BY "
                                          f"{order}"):
                h.update(repr(tuple(row)).encode())
        return h.hexdigest()


def open_review(cfg, readonly: bool = False,
                path: Optional[os.PathLike] = None) -> ReviewStore:
    """The review store of a v2 configuration."""
    from agent.config import epoch_config_hash, resolve_storage_path
    p = path or resolve_storage_path(cfg.storage.review_db,
                                     cfg.storage.review_db_env)
    s = cfg.schedule
    return ReviewStore(p, cfg.review, dtime(s.eod_hour, s.eod_minute),
                       cfg.storage.busy_timeout_ms, readonly,
                       {"config_hash": epoch_config_hash(cfg), "epoch": "v2"})


Notifier = Callable[[Dict[str, Any]], bool]


def notify_items(items: Sequence[Dict[str, Any]], email_cfg, sent_today: int,
                 send: Optional[Notifier] = None) -> int:
    """Optional e-mail for items with priority >= min_priority, at most
    max_per_day a day (disabled by default). Returns the number sent."""
    if not email_cfg.enabled:
        return 0
    if send is None:
        from alerts.email_sender import send_alert_email

        def send(it):
            return send_alert_email(it.get("ticker") or "GLOBAL", "pulse",
                                    it["type"], float(it["priority"]),
                                    float(email_cfg.min_priority))
    n = 0
    for it in sorted(items, key=lambda x: -x["priority"]):
        if sent_today + n >= email_cfg.max_per_day:
            break
        if it["priority"] >= email_cfg.min_priority and send(it):
            n += 1
    return n
