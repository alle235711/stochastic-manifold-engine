"""
agent/compute/cache.py — content-addressed cache of the per-ticker model
results (ADR-01).
================================================================================
Key: (ticker, as_of, model version, SHA-256 of the input window). The input
hash covers the exact float64 bytes of every array the task reads plus its
parameters, so a recomputation with identical inputs is a no-op (replay and
restart are cheap) and a re-adjusted history is a miss. Values are the JSON
of the task result (finite floats only; non-finite -> null).

SQLite (WAL, busy_timeout) at backend/data/agent_compute_cache.db (env
AGENT_V2_COMPUTE_CACHE_DB). Only the parent process writes; workers never
touch it. Hit/miss counters are kept per instance for the reports.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

import numpy as np

from agent.config import BACKEND_DIR
from agent.ledger import paper_broker_paths

CACHE_ENV = "AGENT_V2_COMPUTE_CACHE_DB"
DEFAULT_PATH = BACKEND_DIR / "data" / "agent_compute_cache.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS t1 (
    ticker TEXT NOT NULL, as_of TEXT NOT NULL, model_version TEXT NOT NULL,
    input_sha TEXT NOT NULL, result TEXT NOT NULL,
    PRIMARY KEY (ticker, as_of, model_version, input_sha));
"""


def input_sha(arrays: Sequence[Any], params: Dict[str, Any]) -> str:
    """SHA-256 of the float64 bytes of the arrays and the canonical params."""
    h = hashlib.sha256()
    for a in arrays:
        x = np.ascontiguousarray(np.asarray(a, dtype=np.float64))
        h.update(str(x.shape).encode())
        h.update(x.tobytes())
    h.update(json.dumps(params, sort_keys=True, separators=(",", ":"),
                        default=str).encode())
    return h.hexdigest()


def json_safe(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {str(k): json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [json_safe(v) for v in obj]
    if isinstance(obj, np.ndarray):
        return json_safe(obj.tolist())
    if isinstance(obj, (bool, np.bool_)):
        return bool(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        f = float(obj)
        return f if np.isfinite(f) else None
    return obj


def dumps(obj: Any) -> str:
    return json.dumps(json_safe(obj), sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


class ComputeCache:
    def __init__(self, path: Optional[os.PathLike] = None,
                 busy_timeout_ms: int = 5000):
        raw = path or os.environ.get(CACHE_ENV) or DEFAULT_PATH
        self.path = Path(raw).expanduser().resolve()
        if self.path in paper_broker_paths():
            raise ValueError("refusing to open PaperBroker's database")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
        self._conn.executescript(_SCHEMA)
        self.hits = 0
        self.misses = 0

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def get(self, ticker: str, as_of: str, version: str,
            sha: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            "SELECT result FROM t1 WHERE ticker = ? AND as_of = ? AND "
            "model_version = ? AND input_sha = ?",
            (ticker, as_of, version, sha)).fetchone()
        if row is None:
            self.misses += 1
            return None
        self.hits += 1
        return json.loads(row[0])

    def put(self, ticker: str, as_of: str, version: str, sha: str,
            result: Dict[str, Any]) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO t1 (ticker, as_of, model_version, "
                "input_sha, result) VALUES (?,?,?,?,?)",
                (ticker, as_of, version, sha, dumps(result)))

    def stats(self) -> Dict[str, Any]:
        n = self._conn.execute("SELECT COUNT(*) FROM t1").fetchone()[0]
        tot = self.hits + self.misses
        return {"rows": int(n), "hits": self.hits, "misses": self.misses,
                "hit_rate": self.hits / tot if tot else None}
