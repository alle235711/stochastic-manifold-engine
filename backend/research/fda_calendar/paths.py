"""On-disk layout (no I/O at import)."""

from __future__ import annotations

import os
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
DOCS = REPO / "docs" / "research" / "fda_calendar"
REGISTRY = DOCS / "registry.jsonl"
RESULTS = DOCS / "results"


def data_root() -> Path:
    """Cache of raw downloads and intermediate tables (git-ignored: backend/data/)."""
    return Path(os.environ.get("FDA_CAL_DATA") or BACKEND / "data" / "fda_calendar")
