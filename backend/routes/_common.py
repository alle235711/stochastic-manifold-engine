"""
routes._common — tiny helpers shared by the thin routers.
================================================================================
No math and no I/O: a bounded TTL cache for route results and the symbol
validation used by every ticker-driven endpoint.
"""

from __future__ import annotations

import re
import time
from collections import OrderedDict
from typing import Any, Hashable, List, Optional

from fastapi import HTTPException

SYMBOL_RE = re.compile(r"^[A-Z0-9.\-^=]{1,15}$")
DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"


class TTLCache:
    """Insertion-ordered cache with a time-to-live and a size bound."""

    def __init__(self, ttl: float, max_entries: int = 64) -> None:
        self.ttl = float(ttl)
        self.max_entries = int(max_entries)
        self._data: "OrderedDict[Hashable, tuple[float, Any]]" = OrderedDict()

    def get(self, key: Hashable) -> Optional[Any]:
        hit = self._data.get(key)
        if hit is None:
            return None
        stamp, value = hit
        if time.time() - stamp >= self.ttl:
            self._data.pop(key, None)
            return None
        return value

    def set(self, key: Hashable, value: Any) -> None:
        self._data[key] = (time.time(), value)
        self._data.move_to_end(key)
        while len(self._data) > self.max_entries:
            self._data.popitem(last=False)

    def clear(self) -> None:
        self._data.clear()

    def __len__(self) -> int:
        return len(self._data)


def normalize_symbol(raw: Optional[str], default: str = "SPY") -> str:
    """Upper-case and validate one ticker; 422 on anything unexpected."""
    sym = (raw or default).strip().upper()
    if not SYMBOL_RE.match(sym):
        raise HTTPException(status_code=422, detail=f"invalid symbol: {sym!r}")
    return sym


def parse_symbols(raw: str, min_n: int = 5, max_n: int = 50) -> List[str]:
    """Comma-separated list → deduped, upper-cased, validated symbols."""
    out: List[str] = []
    seen = set()
    for tok in raw.split(","):
        s = tok.strip().upper()
        if not s:
            continue
        if not SYMBOL_RE.match(s):
            raise HTTPException(status_code=422, detail=f"invalid symbol: {s!r}")
        if s not in seen:
            seen.add(s)
            out.append(s)
    if not (min_n <= len(out) <= max_n):
        raise HTTPException(
            status_code=422,
            detail=f"symbols must number between {min_n} and {max_n} (got {len(out)})")
    return out
