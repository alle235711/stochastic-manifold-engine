"""research/bad_news/paths.py — where things live (no I/O at import)."""

from __future__ import annotations

import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
DOCS = REPO / "docs" / "research" / "bad_news"
REGISTRY = DOCS / "registry.jsonl"
RESULTS = DOCS / "results"


def data_root() -> Path:
    """Scratch / cache root (git-ignored data never enters the repository)."""
    return Path(os.environ.get("BAD_NEWS_DATA") or (REPO / "backend" / "data" / "bad_news"))
