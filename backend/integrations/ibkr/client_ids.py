"""
integrations/ibkr/client_ids.py — the single registry of IBKR API clientIds.
================================================================================
TWS accepts one connection per clientId: two consumers with the same id
knock each other off (error 326) and fail silently. Every consumer takes its
id from here; each id can be overridden from the environment.

    consumer          default  env override
    app                    17  IBKR_CLIENT_ID          (MarketDataRouter)
    chain_recorder         51  IBKR_CHAIN_RECORDER_CLIENT_ID
    iv_history             52  IBKR_IV_HISTORY_CLIENT_ID
    sniper                 53  IBKR_SNIPER_CLIENT_ID   (intraday bars)
    outcome_tracker        54  IBKR_OUTCOME_CLIENT_ID  (was 53: collided)
    archive                55  IBKR_ARCHIVE_CLIENT_ID  (historical archive)
    probe                  59  IBKR_PROBE_CLIENT_ID    (capability probe)

The overrides of chain_recorder, iv_history, archive and probe are not
documented in the user-facing table (they never need to change); they exist
so that every id is overridable. A configuration whose ids collide is
refused (ValueError) instead of connecting.
"""

from __future__ import annotations

import os
from typing import Dict

DEFAULTS: Dict[str, int] = {
    "app": 17,
    "chain_recorder": 51,
    "iv_history": 52,
    "sniper": 53,
    "outcome_tracker": 54,
    "archive": 55,
    "probe": 59,
}

ENV_VARS: Dict[str, str] = {
    "app": "IBKR_CLIENT_ID",
    "chain_recorder": "IBKR_CHAIN_RECORDER_CLIENT_ID",
    "iv_history": "IBKR_IV_HISTORY_CLIENT_ID",
    "sniper": "IBKR_SNIPER_CLIENT_ID",
    "outcome_tracker": "IBKR_OUTCOME_CLIENT_ID",
    "archive": "IBKR_ARCHIVE_CLIENT_ID",
    "probe": "IBKR_PROBE_CLIENT_ID",
}


def registry() -> Dict[str, int]:
    """{consumer: clientId} with the environment overrides applied; raises
    ValueError on a malformed override or on two consumers sharing an id."""
    out: Dict[str, int] = {}
    for name, default in DEFAULTS.items():
        raw = os.environ.get(ENV_VARS[name], "").strip()
        try:
            out[name] = int(raw) if raw else default
        except ValueError:
            raise ValueError(f"{ENV_VARS[name]}={raw!r} is not an integer")
    seen: Dict[int, str] = {}
    for name, cid in out.items():
        if cid in seen:
            raise ValueError(f"IBKR clientId {cid} is used by both "
                             f"{seen[cid]!r} and {name!r}")
        seen[cid] = name
    return out


def client_id(name: str) -> int:
    """The clientId of one consumer (see the module table)."""
    if name not in DEFAULTS:
        raise KeyError(f"unknown IBKR consumer {name!r}; "
                       f"known: {sorted(DEFAULTS)}")
    return registry()[name]
