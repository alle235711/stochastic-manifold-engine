"""
crypto/hlb/loader.py — the ONLY reader of the Track B HL 01 panels.

load(kind, period="discovery"|"validation"|"all", validation_token=None, root=None)

Split column: candles use the CLOSE time T (a bar belongs to discovery iff T < SPLIT_MS, so no discovery bar
reaches into 2026); funding uses `time`. meta has no time axis and ignores `period`.
`validation` (SPLIT_MS <= ts < CUTOFF_MS) and `all` need validation_token = the entry_hash of a line of
docs/research/track_b_hl_01/registry.jsonl whose config has "frozen": true (chain verified first).
Every load verifies the file sha256 against MANIFEST.json and asserts nothing >= CUTOFF_MS, on the whole file and
on the returned frame. HoldoutViolation is never caught.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import pandas as pd

from research import registry as _registry
from research.datakit.loader import read_guarded_file

from . import cutoff
from .store import KINDS, V1, sha256_file

REGISTRY_PATH = Path(__file__).resolve().parents[3] / "docs" / "research" / "track_b_hl_01" / "registry.jsonl"
TIME_COL = {"candles_4h": "T", "candles_1d": "T", "candles_1h": "T", "funding": "time"}


class IntegrityError(RuntimeError):
    pass


class ValidationTokenError(RuntimeError):
    pass


def _check_token(token: Optional[str], registry_path: Optional[Path]) -> None:
    if not token:
        raise ValidationTokenError("validation/all access needs the entry_hash of a frozen registry line")
    path = Path(registry_path or REGISTRY_PATH)
    try:
        _registry.verify(path)
        entries = _registry.read_trials(path)
    except _registry.RegistryError as exc:
        raise ValidationTokenError(f"registry unreadable or chain broken: {exc}") from exc
    for e in entries:
        if e.get("entry_hash") == token:
            if (e.get("config") or {}).get("frozen") is True:
                return
            raise ValidationTokenError("the registry line is not frozen")
    raise ValidationTokenError("token matches no registry line")


def load(kind: str, period: str = "discovery", validation_token: Optional[str] = None,
         root: Optional[Path] = None, registry_path: Optional[Path] = None) -> pd.DataFrame:
    if kind not in KINDS:
        raise ValueError(f"kind {kind!r} not in {KINDS}")
    if period not in ("discovery", "validation", "all"):
        raise ValueError("period must be discovery, validation or all")
    if kind != "meta" and period != "discovery":
        _check_token(validation_token, registry_path)
    root = Path(root or V1)
    mpath = root / "MANIFEST.json"
    path = root / f"{kind}.parquet"
    if not mpath.exists() or not path.exists():
        raise IntegrityError(f"missing {path.name} or MANIFEST.json")
    entry = json.loads(mpath.read_text()).get("files", {}).get(kind)
    if not entry or sha256_file(path) != entry["sha256"]:
        raise IntegrityError(f"{path.name}: sha256 does not match MANIFEST.json")
    df = read_guarded_file(path)  # read through research.datakit.loader; this module's own cut checks follow
    if kind == "meta":
        return df
    col = TIME_COL[kind]
    cutoff.assert_before_cutoff(df[col].to_numpy(), f"{kind} (whole file)")
    if "t" in df.columns:
        cutoff.assert_before_cutoff(df["t"].to_numpy(), f"{kind} (open time)")
    if period == "discovery":
        df = df[df[col] < cutoff.SPLIT_MS]
    elif period == "validation":
        df = df[(df[col] >= cutoff.SPLIT_MS) & (df[col] < cutoff.CUTOFF_MS)]
    df = df.reset_index(drop=True)
    cutoff.assert_before_cutoff(df[col].to_numpy(), f"{kind} (returned)")
    if period == "discovery" and len(df) and int(df[col].max()) >= cutoff.SPLIT_MS:
        raise cutoff.HoldoutViolation("discovery frame reaches the split")
    return df
