"""
integrations/ibkr/connection.py — the single place that reads the IBKR
connection settings and opens IBKR (ib_insync) connections. READ ONLY.
================================================================================
Settings (ibkr_settings(), read at call time, never cached):
    IBKR_HOST              default 127.0.0.1
    IBKR_PORT              default 7497 (TWS paper; the live TWS is 7496)
    IBKR_CONNECT_TIMEOUT   default 4 seconds
The process environment wins; a standalone script (no load_dotenv) falls
back to the same keys in backend/.env. Only these three keys are read.

Connections:
    connect_ibkr(client_id)        sync context manager (scripts, CLIs)
    connect_ibkr_async(client_id)  coroutine returning a connected IB (the
                                   caller disconnects; FastAPI, private loops)
Both force readonly=True: the API session can read data and can never
place, modify or cancel an order. Passing readonly=False raises ValueError
(tests/test_ibkr_readonly.py checks every connect call of the backend).
clientIds come from integrations/ibkr/client_ids.py.

Lesson learned the hard way: if a script holding an ib_insync connection is
killed WITHOUT calling ib.disconnect(), the TCP socket can be left
half-closed and TWS's connection table can get stuck, refusing ALL new API
connections until TWS is restarted. connect_ibkr() is a context manager so
disconnect() always runs, even on exceptions.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, Optional

logger = logging.getLogger("ibkr.connection")

_ENV_PATH = Path(__file__).resolve().parents[2] / ".env"
SETTING_KEYS = ("IBKR_HOST", "IBKR_PORT", "IBKR_CONNECT_TIMEOUT")
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 7497                      # TWS paper; live TWS is 7496
DEFAULT_TIMEOUT = 4.0

# Pacing-violation / connection-related IBKR error codes worth retrying.
RETRYABLE_ERROR_CODES = {162, 420, 1100, 1101, 1102, 504}


@dataclass(frozen=True)
class IbkrSettings:
    host: str
    port: int
    timeout: float


def _dotenv_settings() -> Dict[str, str]:
    """IBKR_HOST / IBKR_PORT / IBKR_CONNECT_TIMEOUT from backend/.env (only
    those keys; no other line of the file is kept)."""
    out: Dict[str, str] = {}
    try:
        lines = _ENV_PATH.read_text().splitlines()
    except OSError:
        return out
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        if k in SETTING_KEYS:
            out[k] = v.strip().strip('"').strip("'")
    return out


def ibkr_settings() -> IbkrSettings:
    """Host, port and connect timeout: environment, then backend/.env, then
    the defaults (paper port 7497)."""
    file_vals: Optional[Dict[str, str]] = None

    def get(key: str, default: str) -> str:
        nonlocal file_vals
        val = os.environ.get(key, "").strip()
        if val:
            return val
        if file_vals is None:
            file_vals = _dotenv_settings()
        return file_vals.get(key, "").strip() or default

    host = get("IBKR_HOST", DEFAULT_HOST)
    try:
        port = int(get("IBKR_PORT", str(DEFAULT_PORT)))
    except ValueError:
        raise ValueError("IBKR_PORT must be an integer")
    try:
        timeout = float(get("IBKR_CONNECT_TIMEOUT", str(DEFAULT_TIMEOUT)))
    except ValueError:
        raise ValueError("IBKR_CONNECT_TIMEOUT must be a number")
    return IbkrSettings(host=host, port=port, timeout=timeout)


def _require_readonly(readonly: bool) -> None:
    if readonly is not True:
        raise ValueError("IBKR connections are read-only in this backend: "
                         "readonly=False is refused")


def _new_ib():
    from ib_insync import IB
    return IB()


@contextlib.contextmanager
def connect_ibkr(client_id: int, *, timeout: float = 10.0,
                 readonly: bool = True,
                 ib_factory: Optional[Callable[[], Any]] = None
                 ) -> Iterator[Any]:
    """Connected IB for a `with` block (read only), disconnected on exit
    even on exceptions. readonly=False raises ValueError."""
    _require_readonly(readonly)
    s = ibkr_settings()
    ib = ib_factory() if ib_factory is not None else _new_ib()
    try:
        ib.connect(s.host, s.port, clientId=int(client_id), timeout=timeout,
                   readonly=True)
        logger.info("[ibkr] connected host=%s port=%s clientId=%s readonly",
                    s.host, s.port, client_id)
        yield ib
    finally:
        try:
            if ib.isConnected():
                ib.disconnect()
                logger.info("[ibkr] disconnected clientId=%s", client_id)
        except Exception:                          # never mask the cause
            pass


async def connect_ibkr_async(client_id: int, *, ib: Any = None,
                             timeout: Optional[float] = None,
                             readonly: bool = True,
                             host: Optional[str] = None,
                             port: Optional[int] = None) -> Any:
    """Connect `ib` (a new IB by default) read only and return it; the
    caller owns the connection and must disconnect it. On failure the IB is
    disconnected and the exception propagates. readonly=False raises
    ValueError before any network activity. host/port default to
    ibkr_settings() (explicit values: tests and injected sources)."""
    _require_readonly(readonly)
    s = ibkr_settings()
    host = host or s.host
    port = int(port) if port is not None else s.port
    t = s.timeout if timeout is None else float(timeout)
    ib = ib if ib is not None else _new_ib()
    try:
        await asyncio.wait_for(
            ib.connectAsync(host, port, clientId=int(client_id),
                            timeout=t, readonly=True),
            timeout=t + 2.0)
    except BaseException:
        try:
            ib.disconnect()
        except Exception:
            pass
        raise
    logger.info("[ibkr] connected host=%s port=%s clientId=%s readonly",
                host, port, client_id)
    return ib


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
