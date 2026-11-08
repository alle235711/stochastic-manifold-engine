"""Append-only SQLite store (WAL) for raw news.

Tables
* ``news_raw``       first received version of every item, unique on
                     ``(source, source_id)``; never updated, never deleted
                     (triggers abort ``UPDATE`` and ``DELETE``).
* ``news_revisions`` later versions of an already stored item (same
                     ``source_id``, different content hash), also append-only.
* ``connection_events`` narrative of each source (start, connect, disconnect,
                     backoff, backfill, disabled, ...), append-only.
* ``gaps``           one row per backfill/poll that covered a stream gap, with
                     how many items were fetched and how many were NEW (the
                     latter is the measured loss of the stream); append-only.

Timestamps: ``source_timestamp`` is the source's own publication/acceptance
time, ``receive_timestamp`` is when WE got the message (clock read at
reception, before parsing). Both are UTC, fixed-width ISO text. For items
fetched afterwards (REST backfill/poll) ``receive_timestamp`` is the fetch
time and ``origin`` says so: the first-received time is never rewritten.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

SCHEMA_VERSION = 2   # v2 (slice R2): origin ``historical_rest`` + ``history_progress``

ORIGINS = ("stream", "rest_backfill", "rest_poll", "edgar_poll", "historical_rest")
# Origins whose ``receive_timestamp`` is the instant WE received the message.
# ``rest_*`` / ``historical_rest`` rows carry the FETCH time instead: never use
# it as a latency (``historical_rest`` rows were fetched months after the fact).
RECEIVE_IS_LATENCY = ("stream", "edgar_poll")
TS_STATUSES = ("ok", "missing", "invalid", "naive")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS news_raw (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    source                   TEXT NOT NULL,
    source_id                TEXT NOT NULL,
    source_timestamp         TEXT,
    source_updated_timestamp TEXT,
    ts_status                TEXT NOT NULL CHECK (ts_status IN ('ok','missing','invalid','naive')),
    receive_timestamp        TEXT NOT NULL,
    origin                   TEXT NOT NULL CHECK (origin IN
                             ('stream','rest_backfill','rest_poll','edgar_poll','historical_rest')),
    symbols                  TEXT NOT NULL,
    headline                 TEXT,
    summary                  TEXT,
    url                      TEXT,
    raw_json                 TEXT NOT NULL,
    content_hash             TEXT NOT NULL,
    UNIQUE (source, source_id)
);
CREATE INDEX IF NOT EXISTS ix_news_raw_src_ts ON news_raw (source, source_timestamp);
CREATE INDEX IF NOT EXISTS ix_news_raw_src_rx ON news_raw (source, receive_timestamp);

CREATE TABLE IF NOT EXISTS news_revisions (
    id                       INTEGER PRIMARY KEY AUTOINCREMENT,
    source                   TEXT NOT NULL,
    source_id                TEXT NOT NULL,
    source_timestamp         TEXT,
    source_updated_timestamp TEXT,
    ts_status                TEXT NOT NULL,
    receive_timestamp        TEXT NOT NULL,
    origin                   TEXT NOT NULL,
    symbols                  TEXT NOT NULL,
    headline                 TEXT,
    summary                  TEXT,
    url                      TEXT,
    raw_json                 TEXT NOT NULL,
    content_hash             TEXT NOT NULL,
    UNIQUE (source, source_id, content_hash)
);

CREATE TABLE IF NOT EXISTS connection_events (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_utc TEXT NOT NULL,
    source TEXT NOT NULL,
    event  TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_events_src_ts ON connection_events (source, ts_utc);

CREATE TABLE IF NOT EXISTS gaps (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    source        TEXT NOT NULL,
    gap_start_utc TEXT NOT NULL,
    gap_end_utc   TEXT NOT NULL,
    detected_utc  TEXT NOT NULL,
    reason        TEXT NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('filled','partial','failed','truncated')),
    fetched       INTEGER NOT NULL,
    new_items     INTEGER NOT NULL,
    detail        TEXT NOT NULL
);

-- slice R2: one row per completed (or truncated/failed) chunk of a historical load;
-- a ``done`` row is what makes the loader resumable. Append-only like the rest.
CREATE TABLE IF NOT EXISTS history_progress (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    source      TEXT NOT NULL,
    range_start TEXT NOT NULL,
    range_end   TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('done','truncated','failed')),
    fetched     INTEGER NOT NULL,
    new_items   INTEGER NOT NULL,
    requests    INTEGER NOT NULL,
    started_utc TEXT NOT NULL,
    finished_utc TEXT NOT NULL,
    detail      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_hist_src ON history_progress (source, range_start);

CREATE TABLE IF NOT EXISTS schema_info (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

APPEND_ONLY_TABLES = ("news_raw", "news_revisions", "connection_events", "gaps", "history_progress")


def _triggers() -> str:
    out = []
    for t in APPEND_ONLY_TABLES:
        out.append(f"CREATE TRIGGER IF NOT EXISTS {t}_no_update BEFORE UPDATE ON {t} "
                   f"BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;")
        out.append(f"CREATE TRIGGER IF NOT EXISTS {t}_no_delete BEFORE DELETE ON {t} "
                   f"BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END;")
    return "\n".join(out)


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class NewsRecord:
    """One parsed item, ready to store (produced by the per-source parsers)."""
    source: str
    source_id: str
    source_timestamp: Optional[str]
    source_updated_timestamp: Optional[str]
    ts_status: str
    receive_timestamp: str
    origin: str
    symbols: Sequence[str]
    headline: Optional[str]
    summary: Optional[str]
    url: Optional[str]
    raw_json: str
    content_hash: str

    def __post_init__(self):
        if self.origin not in ORIGINS:
            raise ValueError(f"bad origin {self.origin!r}")
        if self.ts_status not in TS_STATUSES:
            raise ValueError(f"bad ts_status {self.ts_status!r}")
        if not self.source_id:
            raise ValueError("empty source_id")

    def as_row(self) -> tuple:
        return (self.source, self.source_id, self.source_timestamp, self.source_updated_timestamp,
                self.ts_status, self.receive_timestamp, self.origin,
                json.dumps(list(self.symbols), ensure_ascii=False), self.headline, self.summary,
                self.url, self.raw_json, self.content_hash)


_COLS = ("source, source_id, source_timestamp, source_updated_timestamp, ts_status, "
         "receive_timestamp, origin, symbols, headline, summary, url, raw_json, content_hash")
_PH = ",".join("?" * 13)


@dataclass
class Counts:
    inserted: int = 0
    duplicate: int = 0
    revision: int = 0
    revision_seen: int = 0
    errors: int = 0
    first_error: Optional[str] = field(default=None, repr=False)

    def add(self, outcome: str) -> None:
        setattr(self, outcome, getattr(self, outcome) + 1)


class NewsStore:
    def __init__(self, path: Path | str, *, readonly: bool = False):
        self.path = str(path)
        self.redact = lambda text: text  # set by the service: scrubs secrets from event/gap details
        self._lock = threading.RLock()
        if readonly:  # status / check: never creates or alters anything
            self._con = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, isolation_level=None,
                                        check_same_thread=False)
            self._con.row_factory = sqlite3.Row
            self._con.execute("PRAGMA busy_timeout=30000")
            return
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        self._con.row_factory = sqlite3.Row
        self._con.execute("PRAGMA journal_mode=WAL")
        self._con.execute("PRAGMA synchronous=FULL")
        self._con.execute("PRAGMA busy_timeout=30000")
        with self._lock:
            self._migrate_v1_if_needed()
            self._con.executescript(_SCHEMA + _triggers())
            self._con.execute("INSERT OR IGNORE INTO schema_info VALUES ('schema_version', ?)",
                              (str(SCHEMA_VERSION),))

    def _migrate_v1_if_needed(self) -> None:
        """v1 -> v2: the CHECK constraint of ``news_raw.origin`` must admit ``historical_rest``.
        SQLite cannot alter a CHECK, so the table is rebuilt (rows and ids preserved, the
        append-only triggers recreated). Runs once, in one transaction; a fresh database
        and a v2 database are untouched. NOTE: do not open a database that a RUNNING
        archiver uses with a v1 schema from another process at the same time: stop the
        archiver, open the store once (any ``python -m reader.archiver status`` writes
        nothing; ``python -m reader.history ...`` migrates), restart it."""
        has_raw = self._con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='news_raw'").fetchone()
        if not has_raw:
            return
        sql = self._con.execute("SELECT sql FROM sqlite_master WHERE name='news_raw'").fetchone()[0]
        if "historical_rest" in sql:
            return
        new_table = _SCHEMA.split("CREATE TABLE IF NOT EXISTS news_raw", 1)[1].split(");", 1)[0] + ");"
        script = ["BEGIN IMMEDIATE;",
                  "DROP TRIGGER IF EXISTS news_raw_no_update;", "DROP TRIGGER IF EXISTS news_raw_no_delete;",
                  "DROP INDEX IF EXISTS ix_news_raw_src_ts;", "DROP INDEX IF EXISTS ix_news_raw_src_rx;",
                  "ALTER TABLE news_raw RENAME TO news_raw_v1;",
                  "CREATE TABLE news_raw" + new_table,
                  f"INSERT INTO news_raw (id, {_COLS}) SELECT id, {_COLS} FROM news_raw_v1;",
                  "DROP TABLE news_raw_v1;",
                  "CREATE INDEX IF NOT EXISTS ix_news_raw_src_ts ON news_raw (source, source_timestamp);",
                  "CREATE INDEX IF NOT EXISTS ix_news_raw_src_rx ON news_raw (source, receive_timestamp);",
                  "INSERT OR REPLACE INTO schema_info VALUES ('schema_version', '2');",
                  "COMMIT;"]
        try:
            self._con.executescript("\n".join(script))
        except sqlite3.Error:
            if self._con.in_transaction:
                self._con.execute("ROLLBACK")
            raise

    def close(self) -> None:
        with self._lock:
            self._con.close()

    # ---- writes -------------------------------------------------------------------------------
    def insert_news(self, rec: NewsRecord) -> str:
        """Idempotent upsert on (source, source_id). Returns one of
        ``inserted`` | ``duplicate`` | ``revision`` | ``revision_seen``.

        * unseen item                         -> row in ``news_raw``    (``inserted``)
        * same item, same content hash       -> nothing                (``duplicate``)
        * same item, different content hash  -> row in ``news_revisions`` (``revision``;
          ``revision_seen`` if that exact version is already there)
        The first stored version is never touched."""
        with self._lock:
            cur = self._con.execute(f"INSERT OR IGNORE INTO news_raw ({_COLS}) VALUES ({_PH})", rec.as_row())
            if cur.rowcount == 1:
                return "inserted"
            row = self._con.execute("SELECT content_hash FROM news_raw WHERE source=? AND source_id=?",
                                    (rec.source, rec.source_id)).fetchone()
            if row is not None and row["content_hash"] == rec.content_hash:
                return "duplicate"
            cur = self._con.execute(f"INSERT OR IGNORE INTO news_revisions ({_COLS}) VALUES ({_PH})",
                                    rec.as_row())
            return "revision" if cur.rowcount == 1 else "revision_seen"

    def insert_many(self, records: Iterable[NewsRecord]) -> Counts:
        counts = Counts()
        for rec in records:
            try:
                counts.add(self.insert_news(rec))
            except sqlite3.Error as exc:  # never lose the rest of a batch
                counts.errors += 1
                counts.first_error = counts.first_error or str(exc)
        return counts

    def record_event(self, ts_utc: str, source: str, event: str, detail: Optional[Dict[str, Any]] = None) -> None:
        with self._lock:
            self._con.execute("INSERT INTO connection_events (ts_utc, source, event, detail) VALUES (?,?,?,?)",
                              (ts_utc, source, event, self.redact(canonical_json(detail or {}))))

    def record_gap(self, *, source: str, gap_start_utc: str, gap_end_utc: str, detected_utc: str,
                   reason: str, status: str, fetched: int, new_items: int,
                   detail: Optional[Dict[str, Any]] = None) -> None:
        with self._lock:
            self._con.execute(
                "INSERT INTO gaps (source, gap_start_utc, gap_end_utc, detected_utc, reason, status, "
                "fetched, new_items, detail) VALUES (?,?,?,?,?,?,?,?,?)",
                (source, gap_start_utc, gap_end_utc, detected_utc, reason, status, fetched, new_items,
                 self.redact(canonical_json(detail or {}))))

    def record_history_chunk(self, *, source: str, range_start: str, range_end: str, status: str,
                             fetched: int, new_items: int, requests: int, started_utc: str,
                             finished_utc: str, detail: Optional[Dict[str, Any]] = None) -> None:
        with self._lock:
            self._con.execute(
                "INSERT INTO history_progress (source, range_start, range_end, status, fetched, new_items, "
                "requests, started_utc, finished_utc, detail) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (source, range_start, range_end, status, fetched, new_items, requests, started_utc,
                 finished_utc, self.redact(canonical_json(detail or {}))))

    def history_done_ranges(self, source: str) -> List[tuple]:
        """``[(range_start, range_end)]`` of the chunks completed with status ``done``."""
        return [(r["range_start"], r["range_end"]) for r in self._all(
            "SELECT range_start, range_end FROM history_progress WHERE source=? AND status='done' "
            "ORDER BY range_start", (source,))]

    def latency_samples(self, source: str) -> List[tuple]:
        """``[(source_timestamp, receive_timestamp)]`` of the rows whose receive time IS a
        reception time (stream / EDGAR poll). ``historical_rest`` and ``rest_*`` rows are
        excluded on purpose: their receive time is the fetch time."""
        marks = ",".join("?" * len(RECEIVE_IS_LATENCY))
        return [(r["source_timestamp"], r["receive_timestamp"]) for r in self._all(
            f"SELECT source_timestamp, receive_timestamp FROM news_raw WHERE source=? AND ts_status='ok' "
            f"AND origin IN ({marks})", (source, *RECEIVE_IS_LATENCY))]

    # ---- reads --------------------------------------------------------------------------------
    def _one(self, sql: str, args: tuple = ()) -> Optional[sqlite3.Row]:
        with self._lock:
            return self._con.execute(sql, args).fetchone()

    def _all(self, sql: str, args: tuple = ()) -> List[sqlite3.Row]:
        with self._lock:
            return self._con.execute(sql, args).fetchall()

    def count(self, table: str = "news_raw", source: Optional[str] = None) -> int:
        if table not in APPEND_ONLY_TABLES:
            raise ValueError(table)
        if source is None:
            return self._one(f"SELECT COUNT(*) AS n FROM {table}")["n"]
        return self._one(f"SELECT COUNT(*) AS n FROM {table} WHERE source=?", (source,))["n"]

    def has_item(self, source: str, source_id: str) -> bool:
        return self._one("SELECT 1 FROM news_raw WHERE source=? AND source_id=?", (source, source_id)) is not None

    def get_item(self, source: str, source_id: str) -> Optional[sqlite3.Row]:
        return self._one("SELECT * FROM news_raw WHERE source=? AND source_id=?", (source, source_id))

    def last_activity(self, source: str) -> Optional[str]:
        """Latest instant at which the source was known to be alive: the last
        event of kind alive/subscribed/authenticated/disconnect-detected, or the
        last item received. Used to compute the start of a gap."""
        ev = self._one("SELECT MAX(ts_utc) AS t FROM connection_events WHERE source=? AND event IN "
                       "('alive','subscribed','authenticated','connected','poll_ok','stop')", (source,))["t"]
        rx = self._one("SELECT MAX(receive_timestamp) AS t FROM news_raw WHERE source=? AND origin IN "
                       "('stream','edgar_poll')", (source,))["t"]
        return max([t for t in (ev, rx) if t], default=None)

    def source_summary(self, source: str) -> Dict[str, Any]:
        row = self._one("SELECT COUNT(*) AS n, MAX(source_timestamp) AS last_src, MAX(receive_timestamp) AS last_rx, "
                        "MIN(receive_timestamp) AS first_rx FROM news_raw WHERE source=?", (source,))
        return {"items": row["n"], "last_source_timestamp": row["last_src"],
                "last_receive_timestamp": row["last_rx"], "first_receive_timestamp": row["first_rx"],
                "revisions": self.count("news_revisions", source),
                "gaps": self._one("SELECT COUNT(*) AS n FROM gaps WHERE source=?", (source,))["n"],
                "gaps_not_filled": self._one("SELECT COUNT(*) AS n FROM gaps WHERE source=? AND status NOT IN "
                                             "('filled')", (source,))["n"]}

    def recent_events(self, source: Optional[str] = None, limit: int = 10) -> List[Dict[str, Any]]:
        rows = (self._all("SELECT * FROM connection_events WHERE source=? ORDER BY id DESC LIMIT ?", (source, limit))
                if source else self._all("SELECT * FROM connection_events ORDER BY id DESC LIMIT ?", (limit,)))
        return [{"ts_utc": r["ts_utc"], "source": r["source"], "event": r["event"],
                 "detail": json.loads(r["detail"])} for r in rows]

    def recent_gaps(self, limit: int = 20, source: Optional[str] = None) -> List[Dict[str, Any]]:
        rows = (self._all("SELECT * FROM gaps WHERE source=? ORDER BY id DESC LIMIT ?", (source, limit))
                if source else self._all("SELECT * FROM gaps ORDER BY id DESC LIMIT ?", (limit,)))
        return [dict(r) for r in rows]

    def iter_raw(self, source: Optional[str] = None):
        sql = "SELECT * FROM news_raw" + (" WHERE source=?" if source else "") + " ORDER BY id"
        with self._lock:
            cur = self._con.execute(sql, (source,) if source else ())
        yield from cur

    def raw_connection(self) -> sqlite3.Connection:  # read-only helpers (integrity check, tests)
        return self._con

    def triggers_present(self) -> Dict[str, bool]:
        names = {r["name"] for r in self._all("SELECT name FROM sqlite_master WHERE type='trigger'")}
        return {f"{t}_{k}": f"{t}_{k}" in names for t in APPEND_ONLY_TABLES for k in ("no_update", "no_delete")}
