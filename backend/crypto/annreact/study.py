"""Gates of the announcement-reaction study: pre-registration, E0 equivalence, one-shot C1. I/O lives here and in data.py."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from crypto.annreact import rules
from research import registry

REPO = Path(__file__).resolve().parents[3]
REGISTRY = REPO / "docs" / "crypto" / "annreact" / "registry_annreact.jsonl"
RESULTS = REPO / "docs" / "crypto" / "annreact" / "results"
S_PREREG, S_E0, S_C1_START, S_C1 = "annreact.prereg", "annreact.E0", "annreact.C1.start", "annreact.C1"


def events_sha256() -> str:
    return hashlib.sha256((REPO / rules.EVENTS_FILE).read_bytes()).hexdigest()


def studies() -> list:
    return [t["study"] for t in registry.read_trials(REGISTRY)] if REGISTRY.exists() else []


def cmd_prereg() -> int:
    if S_PREREG in studies():
        raise SystemExit("pre-registration already written")
    if events_sha256() != rules.EVENTS_SHA256:
        raise SystemExit("events file hash mismatch")
    e = registry.append_trial(S_PREREG, label="exploratory", config=rules.PREREG,
                              dataset_window={"start": "2024-01-01", "end_exclusive": "2026-07-31T23:30Z"},
                              metrics={"status": "pre-registration; no price of the confirmation window downloaded yet"},
                              note="written and pushed before any fetch of the confirmation window", path=REGISTRY)
    print(e["entry_hash"])
    return 0
