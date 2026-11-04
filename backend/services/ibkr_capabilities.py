"""
services/ibkr_capabilities.py — what the IBKR account can actually deliver.
================================================================================
The capability probe (python -m integrations.ibkr.probe) writes
backend/data/ibkr_capabilities.json (IBKR_CAPABILITIES_FILE); this module
reads it (re-read at most every `ttl` seconds) and answers two questions:

    quotes_mode()  "realtime" | "delayed"   streaming quotes (reqMktData)
    bars_mode()    "realtime" | "delayed"   freshness of recent historical
                                            bars (latency of the last 1-min
                                            bar at probe time)

Rules, from the most to the least authoritative:
  1. a 10089 / 354 seen at run time (mark_delayed) -> quotes "delayed" for
     the life of the process: the account just proved it has no real-time
     subscription;
  2. IBKR_REALTIME=true | false forces both answers (the user knows the
     subscription status); IBKR_REALTIME=auto (default) reads the file;
  3. file absent, unreadable or with mode "unknown" -> "delayed". Assuming
     delayed is the conservative side: the only cost is using Yahoo for the
     latest bar or quote, never treating a 15-minute-old price as live.

market_data_type(setting) maps IBKR_MARKET_DATA_TYPE ("auto" or 1..4) to
the reqMarketDataType value: auto = 1 when quotes are real-time, else 3
(delayed). Nothing here touches the network.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional

log = logging.getLogger("quant.ibkr_capabilities")

BACKEND_DIR = Path(__file__).resolve().parents[1]
DEFAULT_FILE = BACKEND_DIR / "data" / "ibkr_capabilities.json"
DEFAULT_TTL = 60.0
REALTIME, DELAYED, UNKNOWN = "realtime", "delayed", "unknown"
OVERRIDES = ("auto", "true", "false")
# reqMktData errors that mean "no real-time subscription for the API"
NO_REALTIME_CODES = frozenset({354, 10089, 10090, 10168})


def capabilities_path() -> Path:
    raw = os.environ.get("IBKR_CAPABILITIES_FILE", "").strip()
    return Path(raw) if raw else DEFAULT_FILE


class Capabilities:
    def __init__(self, path: Optional[Path] = None,
                 ttl: float = DEFAULT_TTL,
                 clock: Callable[[], float] = time.monotonic,
                 env: Optional[Mapping[str, str]] = None):
        self._path = Path(path) if path is not None else None
        self.ttl = float(ttl)
        self.clock = clock
        self.env = env
        self._lock = threading.Lock()
        self._cached: Optional[Dict[str, Any]] = None
        self._read_at: Optional[float] = None
        self._runtime_delayed: Optional[str] = None

    # ── inputs ────────────────────────────────────────────────────────────
    @property
    def path(self) -> Path:
        return self._path if self._path is not None else capabilities_path()

    def _getenv(self, key: str, default: str = "") -> str:
        src = self.env if self.env is not None else os.environ
        return str(src.get(key, default))

    def override(self) -> str:
        """IBKR_REALTIME: auto (default) | true | false; anything else is
        treated as auto with a warning."""
        raw = self._getenv("IBKR_REALTIME", "auto").strip().lower() or "auto"
        if raw in ("1", "yes", "on"):
            raw = "true"
        if raw in ("0", "no", "off"):
            raw = "false"
        if raw not in OVERRIDES:
            log.warning("IBKR_REALTIME=%r is not auto|true|false: using auto",
                        raw)
            return "auto"
        return raw

    def snapshot(self) -> Optional[Dict[str, Any]]:
        """The probe file (cached for `ttl` seconds) or None."""
        with self._lock:
            now = self.clock()
            if self._read_at is not None and now - self._read_at < self.ttl:
                return self._cached
            try:
                data = json.loads(self.path.read_text())
                self._cached = data if isinstance(data, dict) else None
            except (OSError, ValueError):
                self._cached = None
            self._read_at = now
            return self._cached

    # ── answers ───────────────────────────────────────────────────────────
    def _file_mode(self, section: str) -> str:
        snap = self.snapshot() or {}
        mode = (snap.get(section) or {}).get("mode")
        return REALTIME if mode == REALTIME else DELAYED

    def quotes_mode(self) -> str:
        if self._runtime_delayed is not None:
            return DELAYED
        ov = self.override()
        if ov != "auto":
            return REALTIME if ov == "true" else DELAYED
        return self._file_mode("quotes")

    def bars_mode(self) -> str:
        ov = self.override()
        if ov != "auto":
            return REALTIME if ov == "true" else DELAYED
        return self._file_mode("intraday")

    def is_realtime_quotes(self) -> bool:
        return self.quotes_mode() == REALTIME

    def mark_delayed(self, reason: str) -> None:
        """A no-real-time error at run time: quotes are delayed from now on
        (in memory only, the probe file is not rewritten)."""
        if self._runtime_delayed is None:
            log.info("[ibkr] real-time quotes unavailable (%s): delayed mode",
                     reason)
        self._runtime_delayed = str(reason)

    def market_data_type(self, setting: Optional[str] = None) -> int:
        raw = (setting if setting is not None else
               self._getenv("IBKR_MARKET_DATA_TYPE", "auto")).strip().lower()
        if raw in ("", "auto"):
            return 1 if self.is_realtime_quotes() else 3
        try:
            val = int(raw)
        except ValueError:
            raise ValueError(f"IBKR_MARKET_DATA_TYPE={raw!r}: auto or 1..4")
        if val not in (1, 2, 3, 4):
            raise ValueError(f"IBKR_MARKET_DATA_TYPE={val}: auto or 1..4")
        return val

    def status(self) -> Dict[str, Any]:
        snap = self.snapshot()
        return {"file": str(self.path), "file_present": snap is not None,
                "probed_utc": (snap or {}).get("probed_utc"),
                "override": self.override(),
                "runtime_delayed": self._runtime_delayed,
                "quotes": self.quotes_mode(), "bars": self.bars_mode()}

    def reset(self) -> None:
        """Tests: forget the cached file and the run-time mark."""
        with self._lock:
            self._cached, self._read_at = None, None
        self._runtime_delayed = None


capabilities = Capabilities()


def quotes_mode() -> str:
    return capabilities.quotes_mode()


def bars_mode() -> str:
    return capabilities.bars_mode()


def mark_delayed(reason: str) -> None:
    capabilities.mark_delayed(reason)


def market_data_type(setting: Optional[str] = None) -> int:
    return capabilities.market_data_type(setting)
