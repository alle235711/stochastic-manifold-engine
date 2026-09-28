"""
agent/protocol — pre-registered evaluation protocol of the Elfo (frozen).
Its SHA-256 is recorded with every epoch; any amendment is a new version
(elfo_protocol_v2.json) and opens a new epoch.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict

PROTOCOL_PATH = Path(__file__).resolve().parent / "elfo_protocol_v1.json"


def protocol_hash(path: Path = PROTOCOL_PATH) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_protocol(path: Path = PROTOCOL_PATH) -> Dict[str, Any]:
    return json.loads(path.read_text())


def protocol_v2_path(cfg=None) -> Path:
    """The v2 protocol file (agent_config_v2.json protocol.file)."""
    from agent.config import BACKEND_DIR
    rel = cfg.protocol.file if cfg is not None else \
        "agent/protocol/elfo_protocol_v2.json"
    return (BACKEND_DIR / rel).resolve()


def load_protocol_v2(cfg=None) -> Dict[str, Any]:
    return json.loads(protocol_v2_path(cfg).read_text())
