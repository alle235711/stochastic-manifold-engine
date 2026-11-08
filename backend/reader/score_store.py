"""Score store (``data/reader_scores.db``, SQLite WAL, append-only): every request, every
response, every score, the model-version events and the quota log.

Design D.5 / invariants I13: each request persists the prompt hash, the model REQUESTED and the
model_version RETURNED, token usage, latency and the raw response; no score is ever overwritten
(unique key ``(source_id, ticker, scorer_id, prompt_sha256, attempt)`` - the ticker is part of it
because the prompt names the ticker); a change of the returned model_version writes an event."""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .archiver.store import canonical_json

SCORE_STATUSES = ("ok", "null_invalid", "null_missing", "null_blocked", "null_parse_error")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts_utc TEXT NOT NULL, scorer_id TEXT NOT NULL,
    model_requested TEXT NOT NULL, model_version TEXT, prompt_sha256 TEXT NOT NULL,
    n_items INTEGER NOT NULL, attempts INTEGER NOT NULL, http_status INTEGER,
    status TEXT NOT NULL, latency_s REAL, finish_reason TEXT, usage_json TEXT NOT NULL,
    request_json TEXT NOT NULL, response_json TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT, source_id TEXT NOT NULL, ticker TEXT NOT NULL,
    scorer_id TEXT NOT NULL, prompt_sha256 TEXT NOT NULL, attempt INTEGER NOT NULL,
    score INTEGER CHECK (score IN (-1, 0, 1)), answer TEXT,
    status TEXT NOT NULL CHECK (status IN ('ok','null_invalid','null_missing','null_blocked','null_parse_error')),
    request_id INTEGER NOT NULL REFERENCES requests(id), ts_utc TEXT NOT NULL,
    UNIQUE (source_id, ticker, scorer_id, prompt_sha256, attempt));
CREATE INDEX IF NOT EXISTS ix_scores_scorer ON scores (scorer_id, prompt_sha256, attempt);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts_utc TEXT NOT NULL, scorer_id TEXT NOT NULL,
    kind TEXT NOT NULL, detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS quota_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts_utc TEXT NOT NULL, scorer_id TEXT NOT NULL, day_key TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_quota ON quota_log (scorer_id, day_key);
"""
APPEND_ONLY = ("requests", "scores", "events", "quota_log")


def _triggers() -> str:
    out = []
    for t in APPEND_ONLY:
        out.append(f"CREATE TRIGGER IF NOT EXISTS {t}_no_update BEFORE UPDATE ON {t} "
                   f"BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;")
        out.append(f"CREATE TRIGGER IF NOT EXISTS {t}_no_delete BEFORE DELETE ON {t} "
                   f"BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;")
    return "\n".join(out)


class ScoreStore:
    def __init__(self, path: Path | str, *, readonly: bool = False):
        self.path = str(path)
        self._lock = threading.RLock()
        if readonly:
            self._con = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, isolation_level=None,
                                        check_same_thread=False)
        else:
            if self.path != ":memory:":
                Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            self._con = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
            self._con.execute("PRAGMA journal_mode=WAL")
            self._con.execute("PRAGMA synchronous=FULL")
            self._con.executescript(_SCHEMA + _triggers())
        self._con.row_factory = sqlite3.Row
        self._con.execute("PRAGMA busy_timeout=30000")

    def close(self) -> None:
        with self._lock:
            self._con.close()

    def triggers_present(self) -> Dict[str, bool]:
        names = {r["name"] for r in self._con.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        return {f"{t}_{k}": f"{t}_{k}" in names for t in APPEND_ONLY for k in ("no_update", "no_delete")}

    # ---- requests / scores ----------------------------------------------------------------
    def record_request(self, *, ts_utc: str, scorer_id: str, model_requested: str, model_version: Optional[str],
                       prompt_sha256: str, n_items: int, attempts: int, http_status: Optional[int], status: str,
                       latency_s: Optional[float], finish_reason: Optional[str], usage: Dict[str, Any],
                       request_body: Dict[str, Any], response_json: Optional[Dict[str, Any]],
                       error: Optional[str] = None) -> int:
        """Persist one request/response; a change of the returned model_version writes an event."""
        with self._lock:
            prev = None
            if model_version:
                row = self._con.execute(
                    "SELECT model_version FROM requests WHERE scorer_id=? AND model_version IS NOT NULL "
                    "ORDER BY id DESC LIMIT 1", (scorer_id,)).fetchone()
                prev = row["model_version"] if row else None
            cur = self._con.execute(
                "INSERT INTO requests (ts_utc, scorer_id, model_requested, model_version, prompt_sha256, n_items, "
                "attempts, http_status, status, latency_s, finish_reason, usage_json, request_json, response_json, "
                "error) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (ts_utc, scorer_id, model_requested, model_version, prompt_sha256, n_items, attempts, http_status,
                 status, latency_s, finish_reason, canonical_json(usage), canonical_json(request_body),
                 None if response_json is None else canonical_json(response_json), error))
            rid = int(cur.lastrowid)
            if model_version and prev is not None and prev != model_version:
                self._con.execute("INSERT INTO events (ts_utc, scorer_id, kind, detail) VALUES (?,?,?,?)",
                                  (ts_utc, scorer_id, "model_version_change",
                                   canonical_json({"from": prev, "to": model_version, "request_id": rid})))
            return rid

    def record_scores(self, rows: Sequence[Tuple[str, str, str, str, int, Optional[int], Optional[str], str, int, str]]
                      ) -> int:
        """Rows: ``(source_id, ticker, scorer_id, prompt_sha256, attempt, score, answer, status, request_id,
        ts_utc)``. ``INSERT OR IGNORE``: the first record of a key wins and is never replaced."""
        n = 0
        with self._lock:
            self._con.execute("BEGIN")
            try:
                for r in rows:
                    # ON CONFLICT DO NOTHING ignores ONLY the duplicate key (OR IGNORE would also
                    # swallow a CHECK violation, e.g. a score of 2, silently)
                    n += self._con.execute(
                        "INSERT INTO scores (source_id, ticker, scorer_id, prompt_sha256, attempt, score, "
                        "answer, status, request_id, ts_utc) VALUES (?,?,?,?,?,?,?,?,?,?) "
                        "ON CONFLICT (source_id, ticker, scorer_id, prompt_sha256, attempt) DO NOTHING", r).rowcount
                self._con.execute("COMMIT")
            except Exception:
                self._con.execute("ROLLBACK")
                raise
        return n

    def scored_keys(self, scorer_id: str, prompt_sha256: str, attempt: int = 1) -> set:
        rows = self._con.execute("SELECT source_id, ticker FROM scores WHERE scorer_id=? AND prompt_sha256=? "
                                 "AND attempt=?", (scorer_id, prompt_sha256, attempt)).fetchall()
        return {(r["source_id"], r["ticker"]) for r in rows}

    def get_scores(self, scorer_id: str, prompt_sha256: str, attempt: int = 1
                   ) -> Dict[Tuple[str, str], Tuple[Optional[int], str]]:
        rows = self._con.execute("SELECT source_id, ticker, score, status FROM scores WHERE scorer_id=? AND "
                                 "prompt_sha256=? AND attempt=?", (scorer_id, prompt_sha256, attempt)).fetchall()
        return {(r["source_id"], r["ticker"]): (r["score"], r["status"]) for r in rows}

    def events(self, scorer_id: Optional[str] = None) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM events" + (" WHERE scorer_id=?" if scorer_id else "") + " ORDER BY id"
        return [{"ts_utc": r["ts_utc"], "scorer_id": r["scorer_id"], "kind": r["kind"],
                 "detail": json.loads(r["detail"])}
                for r in self._con.execute(sql, (scorer_id,) if scorer_id else ())]

    def usage_totals(self, scorer_id: str, prompt_sha256: Optional[str] = None) -> Dict[str, Any]:
        sql = "SELECT usage_json, latency_s FROM requests WHERE scorer_id=? AND status='ok'"
        args: tuple = (scorer_id,)
        if prompt_sha256:
            sql += " AND prompt_sha256=?"
            args += (prompt_sha256,)
        tot: Dict[str, float] = {}
        n = 0
        lat = 0.0
        for r in self._con.execute(sql, args):
            n += 1
            lat += r["latency_s"] or 0.0
            for k, v in json.loads(r["usage_json"]).items():
                if isinstance(v, (int, float)):
                    tot[k] = tot.get(k, 0) + v
        return {"requests_ok": n, "latency_s_total": round(lat, 2), **tot}

    # ---- quota ------------------------------------------------------------------------------
    def quota_reserve(self, scorer_id: str, ts_utc: str, day_key: str) -> None:
        with self._lock:
            self._con.execute("INSERT INTO quota_log (ts_utc, scorer_id, day_key) VALUES (?,?,?)",
                              (ts_utc, scorer_id, day_key))

    def quota_count(self, scorer_id: str, day_key: str) -> int:
        return self._con.execute("SELECT COUNT(*) AS n FROM quota_log WHERE scorer_id=? AND day_key=?",
                                 (scorer_id, day_key)).fetchone()["n"]

    def quota_times(self, scorer_id: str, since_utc: str) -> List[str]:
        """Reservation instants (ascending) at or after ``since_utc``."""
        return [r["ts_utc"] for r in self._con.execute(
            "SELECT ts_utc FROM quota_log WHERE scorer_id=? AND ts_utc>=? ORDER BY ts_utc, id",
            (scorer_id, since_utc))]
