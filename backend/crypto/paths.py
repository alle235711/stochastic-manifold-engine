"""Filesystem locations for crypto data (all git-ignored under backend/data/crypto)."""

from __future__ import annotations

import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]


def data_root() -> Path:
    return Path(os.environ.get("CRYPTO_DATA_DIR") or BACKEND_DIR / "data" / "crypto")


def scan_dir() -> Path:
    return data_root() / "scan"


def bulk_cache_dir() -> Path:
    return data_root() / "bulk_cache"


def events_dir() -> Path:
    return data_root() / "events"


def record_dir() -> Path:
    return data_root() / "rec"


def record_equity_dir() -> Path:
    return data_root() / "rec_equity"
