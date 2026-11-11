"""
The ONLY module of backend/crypto that reads a credential (tests/test_crypto_no_orders.py pins it).

Alpaca market-data key pair, the same variables as the Reader (reader/config.py): ALPACA_API_KEY_ID and
ALPACA_API_SECRET_KEY. Taken from the process environment first, else from backend/.env (python-dotenv, already a
dependency; only these two names are read from the file). The values are returned to the caller and never logged;
`redact` scrubs them from any text that is about to be logged.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping, Optional, Tuple

ENV_KEY_ID = "ALPACA_API_KEY_ID"
ENV_SECRET = "ALPACA_API_SECRET_KEY"
DOTENV = Path(__file__).resolve().parents[2] / ".env"


class MissingCredentials(RuntimeError):
    pass


def load(environ: Optional[Mapping[str, str]] = None, dotenv_path: Optional[Path] = DOTENV) -> Tuple[str, str]:
    env = os.environ if environ is None else environ
    key_id, sec = (env.get(ENV_KEY_ID) or "").strip(), (env.get(ENV_SECRET) or "").strip()
    if (not key_id or not sec) and dotenv_path is not None and Path(dotenv_path).exists():
        from dotenv import dotenv_values

        vals = dotenv_values(dotenv_path)
        key_id = key_id or (vals.get(ENV_KEY_ID) or "").strip()
        sec = sec or (vals.get(ENV_SECRET) or "").strip()
    if not key_id or not sec:
        raise MissingCredentials(
            f"{ENV_KEY_ID} / {ENV_SECRET} not set (environment or backend/.env): the equity recorder needs the "
            "Alpaca market-data key pair (the same one the Reader uses)"
        )
    return key_id, sec


def redact(text: str, *values: str) -> str:
    for v in values:
        if v:
            text = text.replace(v, "***")
    return text
