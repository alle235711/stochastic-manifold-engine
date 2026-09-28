"""
agent/feature_store.py — SQLite (WAL) store of COMPILED features only.
================================================================================
Default backend/data/agent_features.db (env AGENT_FEATURES_DB). Key
(as_of, ticker, compiler_version, models_hash); the pseudo-ticker __GLOBAL__
holds the global features and the daily spectral gap (the GAP_Z reference is
rebuilt retroactively at the first run and persisted here). Payloads are
JSON of scalars; no model payload or array is ever stored.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from agent.config import BACKEND_DIR
from agent.ledger import paper_broker_paths

FEATURES_ENV = "AGENT_FEATURES_DB"
DEFAULT_FEATURES = BACKEND_DIR / "data" / "agent_features.db"
GLOBAL = "__GLOBAL__"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS features (
    as_of TEXT NOT NULL,
    ticker TEXT NOT NULL,
    compiler_version TEXT NOT NULL,
    models_hash TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (as_of, ticker, compiler_version, models_hash)
);
"""


class FeatureStore:
    def __init__(self, path: Optional[os.PathLike] = None):
        raw = path or os.environ.get(FEATURES_ENV) or DEFAULT_FEATURES
        self.path = Path(raw).expanduser().resolve()
        if self.path in paper_broker_paths():
            raise ValueError("refusing to open PaperBroker's database")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def put(self, as_of: str, ticker: str, compiler_version: str,
            models_hash: str, payload: Dict[str, Any]) -> None:
        blob = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                          allow_nan=False)
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT OR REPLACE INTO features (as_of, ticker, "
                "compiler_version, models_hash, payload) VALUES (?,?,?,?,?)",
                (as_of, ticker, compiler_version, models_hash, blob))

    def get(self, as_of: str, ticker: str, compiler_version: str,
            models_hash: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            "SELECT payload FROM features WHERE as_of = ? AND ticker = ? AND "
            "compiler_version = ? AND models_hash = ?",
            (as_of, ticker, compiler_version, models_hash)).fetchone()
        return json.loads(row[0]) if row else None

    def put_cycle(self, doc: Dict[str, Any], models_hash: str) -> None:
        """features_as_dict(compiled) -> one row per ticker + __GLOBAL__."""
        as_of, cv = doc["as_of"], doc["compiler_version"]
        for t, feats in doc["features"].items():
            self.put(as_of, t, cv, models_hash, feats)
        glob = dict(self.get(as_of, GLOBAL, cv, models_hash) or {})
        glob.update({"global": doc["global"], "clusters": doc["clusters"],
                     "cluster_k": doc["cluster_k"],
                     "cluster_reason": doc["cluster_reason"]})
        self.put(as_of, GLOBAL, cv, models_hash, glob)

    def put_scalar(self, as_of: str, key: str, value: Optional[float],
                   compiler_version: str, models_hash: str) -> None:
        glob = dict(self.get(as_of, GLOBAL, compiler_version, models_hash)
                    or {})
        glob[key] = value
        self.put(as_of, GLOBAL, compiler_version, models_hash, glob)

    def scalar(self, as_of: str, key: str, compiler_version: str,
               models_hash: str) -> Tuple[bool, Optional[float]]:
        """(present, value) of a global scalar."""
        glob = self.get(as_of, GLOBAL, compiler_version, models_hash)
        if glob is None or key not in glob:
            return False, None
        return True, glob[key]

    def dates(self, compiler_version: str, models_hash: str) -> List[str]:
        rows = self._conn.execute(
            "SELECT DISTINCT as_of FROM features WHERE compiler_version = ? "
            "AND models_hash = ? ORDER BY as_of",
            (compiler_version, models_hash)).fetchall()
        return [r[0] for r in rows]
