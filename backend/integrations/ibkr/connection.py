"""
connection.py — shared IBKR (ib_insync) connect/retry helper for the options-
flow integration (chain_recorder.py, iv_history.py). Reuses the same
IBKR_HOST/IBKR_PORT env vars as backend/services/market_data.py, but each
caller supplies its OWN clientId so the recorder and the historical-IV
fetcher can run concurrently without colliding with each other or with the
main app's own IBKRConnectionManager (.env IBKR_CLIENT_ID=17).

Lesson learned the hard way while building this: if a script holding an
ib_insync connection is killed (e.g. by an external timeout) WITHOUT calling
ib.disconnect(), the TCP socket can be left half-closed (FIN-WAIT-2 /
CLOSE-WAIT) and TWS's connection table can get stuck, refusing ALL new API
connections (even from previously-unused clientIds) until TWS itself is
fully restarted. Every entry point here uses connect_ibkr() as a context
manager so disconnect() always runs, even on exceptions.
"""
from __future__ import annotations

import contextlib
import logging
import os
import time
from pathlib import Path
from typing import Iterator, Optional

from ib_insync import IB

logger = logging.getLogger("ibkr.connection")

_ENV_PATH = Path(__file__).resolve().parents[3] / "backend" / ".env"


def _load_env() -> dict:
    """Minimal .env reader (no new dependency) — same file market_data.py reads."""
    out = {}
    if _ENV_PATH.exists():
        for line in _ENV_PATH.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"')
    return out


_ENV = _load_env()
IBKR_HOST = os.environ.get("IBKR_HOST", _ENV.get("IBKR_HOST", "127.0.0.1"))
IBKR_PORT = int(os.environ.get("IBKR_PORT", _ENV.get("IBKR_PORT", "7497")))

# Pacing-violation / connection-related IBKR error codes worth retrying.
RETRYABLE_ERROR_CODES = {162, 420, 1100, 1101, 1102, 504}


@contextlib.contextmanager
def connect_ibkr(client_id: int, *, timeout: float = 10.0, readonly: bool = True) -> Iterator[IB]:
    """
    Connect with a caller-supplied clientId, guaranteeing disconnect() runs
    even on exceptions (see module docstring for why this matters here).

    readonly=True by default: this integration only ever READS market/
    historical data, never places orders, and matches the read-only API mode
    TWS is already configured with on this machine.
    """
    ib = IB()
    try:
        ib.connect(IBKR_HOST, IBKR_PORT, clientId=client_id, timeout=timeout, readonly=readonly)
        logger.info("[ibkr] connected host=%s port=%s clientId=%s", IBKR_HOST, IBKR_PORT, client_id)
        yield ib
    finally:
        if ib.isConnected():
            ib.disconnect()
            logger.info("[ibkr] disconnected clientId=%s", client_id)


def with_retry(fn, *args, max_attempts: int = 4, base_delay: float = 5.0, **kwargs):
    """
    Call fn(*args, **kwargs), retrying with exponential backoff on
    pacing-violation / transient connection errors (162, 420, 1100-1102, 504).
    Re-raises immediately on any other exception (don't mask real bugs).
    """
    last_exc = None
    for attempt in range(1, max_attempts + 1):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - intentionally broad, re-raised below if not retryable
            msg = str(exc)
            code_hit = any(str(c) in msg for c in RETRYABLE_ERROR_CODES)
            last_exc = exc
            if not code_hit or attempt == max_attempts:
                raise
            delay = base_delay * (2 ** (attempt - 1))
            logger.warning("[ibkr] retryable error (attempt %d/%d): %s — sleeping %.0fs",
                            attempt, max_attempts, msg, delay)
            time.sleep(delay)
    raise last_exc  # pragma: no cover - unreachable, loop always returns or raises
