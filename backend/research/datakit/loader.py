"""
research/datakit/loader.py — the ONLY way to read the frozen exploratory dataset `explore_v1`.

    from research.datakit.loader import load
    df = load("klines_perp", symbols=["BTCUSDT"])                    # discovery: 2020-01-01 <= t < 2025-01-01
    df = load("funding", period="validation", trial_id="<entry_hash>")  # validation: needs a frozen registered trial

Rules (enforced here, tested in tests/test_datakit.py):
  * period="discovery"  -> only rows with 2020-01-01 <= t < 2025-01-01 (the 2025+ year files are not even opened).
  * period="validation" -> 2025-01-01 <= t < 2026-08-01, and ONLY with a `trial_id` that names an entry of the
    research registry (`research/registry.py`) that (a) exists in an intact hash chain and (b) is FROZEN, i.e. its
    `config` carries `"frozen": true`. Every validation access appends one entry to the registry
    (study `datakit_validation_access`: trial_id, instant, symbols) BEFORE any row is returned; if that append fails
    nothing is returned. Without a valid trial a typed error is raised (`ValidationTrialRequired` /
    `ValidationTrialInvalid`).
  * any timestamp on or after the holdout start (crypto/holdout.py, 2026-08-01) -> `crypto.holdout.HoldoutViolation`.
    It is raised, never caught, here or by the export.
  * every file read is checked against the sha256 of MANIFEST.json (`verify=True`, the default): a modified or
    unlisted file is an `IntegrityError`.

Row timestamps are int64 milliseconds (UTC); the archive's ms / µs / ns units were normalised at export time by
`crypto.bulk.normalize_epoch_ms`, the only normaliser of the repository. The time column per kind is
`layout.TIME_COLUMN`. `symbol` is always the first column of the result.
"""

from __future__ import annotations

import hashlib
import io
import json
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from crypto import holdout
from research import registry

from . import layout

ACCESS_STUDY = "datakit_validation_access"
_MANIFEST_CACHE: Dict[Tuple[str, int, int], Dict[str, Any]] = {}


class DatakitError(RuntimeError):
    """Base of the typed errors of the dataset kit."""


class ValidationTrialRequired(DatakitError):
    """period='validation' was requested without a trial_id."""


class ValidationTrialInvalid(DatakitError):
    """The trial_id does not name a frozen entry of an intact registry chain."""


class IntegrityError(DatakitError):
    """A file is missing from / different from MANIFEST.json."""


class DatasetNotFound(DatakitError):
    """No MANIFEST.json under the dataset root."""


class UnknownSymbolError(DatakitError):
    """A requested symbol is not in the dataset universe."""


def default_root() -> Path:
    import os

    return Path(os.environ.get("DATAKIT_ROOT") or layout.DEFAULT_OUT)


def _read_manifest(root: Path) -> Dict[str, Any]:
    p = root / "MANIFEST.json"
    try:
        st = p.stat()
    except OSError as exc:
        raise DatasetNotFound(f"{p}: no MANIFEST.json (dataset not exported / wrong root)") from exc
    key = (str(p), st.st_mtime_ns, st.st_size)
    if key not in _MANIFEST_CACHE:
        _MANIFEST_CACHE.clear()
        _MANIFEST_CACHE[key] = json.loads(p.read_text(encoding="utf-8"))
    return _MANIFEST_CACHE[key]


def _check_clean(times_ms: np.ndarray, what: str, today: Optional[date]) -> None:
    """Vectorised twin of holdout.assert_times_clean. HoldoutViolation is never caught."""
    if times_ms.size and int(times_ms.max()) >= holdout.holdout_start_ms(today):
        raise holdout.HoldoutViolation(
            f"{what}: row with timestamp {int(times_ms.max())} ms falls inside the holdout "
            f"(>= {holdout.holdout_start_ms(today)})"
        )


def check_validation_trial(trial_id: Optional[str], registry_path: Optional[Path] = None) -> Dict[str, Any]:
    """The registry entry named by `trial_id` if it is registered AND frozen; typed error otherwise."""
    if not trial_id or not isinstance(trial_id, str):
        raise ValidationTrialRequired(
            "period='validation' needs trial_id= the entry_hash of a frozen trial registered in research/registry.py"
        )
    path = Path(registry_path) if registry_path else registry.default_path()
    try:
        registry.verify(path)  # broken chain => nothing registered there can be trusted
        entries = registry.read_trials(path)
    except registry.RegistryError as exc:
        raise ValidationTrialInvalid(f"registry {path} is not readable / its hash chain is broken: {exc}") from exc
    hit = next((e for e in entries if e.get("entry_hash") == trial_id), None)
    if hit is None:
        raise ValidationTrialInvalid(f"trial_id {trial_id!r} is not an entry of the registry {path}")
    if hit.get("study") == ACCESS_STUDY:
        raise ValidationTrialInvalid(f"{trial_id!r} is an access annotation, not a trial")
    if (hit.get("config") or {}).get("frozen") is not True:
        raise ValidationTrialInvalid(
            f"trial {trial_id!r} (study {hit.get('study')!r}) is registered but not frozen: its config must carry "
            "'frozen': true (register the trial with config={'frozen': True, ...} BEFORE validation)"
        )
    return hit


def _annotate_access(trial: Dict[str, Any], kind: str, symbols: Sequence[str], registry_path: Optional[Path]) -> None:
    lo, hi = layout.PERIODS["validation"]
    registry.append_trial(
        ACCESS_STUDY,
        label=trial.get("label") or "exploratory",
        config={"trial_id": trial["entry_hash"], "dataset": layout.DATASET, "kind": kind, "symbols": sorted(symbols)},
        dataset_window={"from_ms": lo, "to_ms": hi, "period": "validation"},
        metrics={"event": "validation_access", "n_symbols": len(symbols)},
        note="research.datakit.loader.load(period='validation')",
        path=registry_path,
    )


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def read_guarded_file(path: Path, *, time_columns: Sequence[str] = (), today: Optional[date] = None) -> pd.DataFrame:
    """
    The one place that opens a parquet file of a frozen dataset OTHER than explore_v1 (Track B `crypto.hlb`, which keeps
    its own manifest, sha256 check, discovery/validation split and registry token in its own loader). Nothing is
    filtered: the frame is the file.

    `time_columns` are int64-millisecond columns checked on the WHOLE file, before the frame is returned, with the same
    holdout check as `load` (`_check_clean`): a row on/after the holdout start raises `crypto.holdout.HoldoutViolation`,
    never caught here. A name that is not a column of the file is a KeyError (fail closed), never a silent skip.
    """
    path = Path(path)
    df = pd.read_parquet(path)
    for col in time_columns:
        _check_clean(df[col].to_numpy(dtype=np.int64), f"{path.name}:{col}", today)
    return df


def load(
    kind: str,
    symbols: Optional[Sequence[str]] = None,
    period: str = "discovery",
    *,
    trial_id: Optional[str] = None,
    root: Optional[Path] = None,
    verify: bool = True,
    today: Optional[date] = None,
    registry_path: Optional[Path] = None,
) -> pd.DataFrame:
    """
    Rows of `kind` for `symbols` (None = every symbol that has the kind) inside the window of `period`, as one
    DataFrame sorted by (symbol, time) with `symbol` as first column. kind='universe' returns universe.csv
    (metadata, not time-gated; first/last timestamps and `delisted` are computed on the WHOLE 2020..2026-07 period).
    """
    root = Path(root) if root else default_root()
    if kind == layout.UNIVERSE:
        _read_manifest(root)
        return pd.read_csv(root / "universe.csv")
    if kind not in layout.KINDS:
        raise ValueError(f"unknown kind {kind!r}; one of {layout.KINDS + (layout.UNIVERSE,)}")
    if period not in layout.PERIODS:
        raise ValueError(f"unknown period {period!r}; one of {tuple(layout.PERIODS)}")
    start_ms, end_ms = layout.PERIODS[period]
    # HoldoutViolation is deliberately not caught
    holdout.assert_window(start_ms, end_ms, what=f"datakit {kind} {period}", today=today)
    trial = check_validation_trial(trial_id, registry_path) if period == "validation" else None

    manifest = _read_manifest(root)
    universe = set(manifest["symbols"])
    if symbols is not None:
        unknown = sorted(set(symbols) - universe)
        if unknown:
            raise UnknownSymbolError(f"not in the {layout.DATASET} universe: {unknown[:10]}")
    wanted = sorted(universe if symbols is None else set(symbols))
    years = set(layout.years_of_window(start_ms, end_ms))
    plan: List[Tuple[str, Dict[str, Any]]] = []
    by_sym: Dict[str, List[Dict[str, Any]]] = {}
    for f in manifest["files"]:
        if f["kind"] == kind:
            by_sym.setdefault(f["symbol"], []).append(f)
    for sym in wanted:
        plan += [(sym, f) for f in sorted(by_sym.get(sym, []), key=lambda x: x["year"]) if f["year"] in years]
    have = sorted({s for s, _ in plan})
    if trial is not None:  # annotate BEFORE any row is read; if this raises, nothing is returned
        _annotate_access(trial, kind, wanted if symbols is not None else have, registry_path)

    tcol = layout.TIME_COLUMN[kind]
    frames: List[pd.DataFrame] = []
    for sym, f in plan:
        path = root / f["path"]
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise IntegrityError(f"{f['path']}: listed in the manifest but unreadable ({exc})") from exc
        if verify and _sha256(raw) != f["sha256"]:
            raise IntegrityError(f"{f['path']}: sha256 differs from MANIFEST.json (file modified or corrupted)")
        df = pd.read_parquet(io.BytesIO(raw))
        t = df[tcol].to_numpy(dtype=np.int64)
        _check_clean(t, f["path"], today)  # the whole file, before any filtering
        df = df[(t >= start_ms) & (t < end_ms)]
        if len(df):
            frames.append(df.assign(symbol=sym))
    if not frames:
        return pd.DataFrame(columns=["symbol", tcol])
    out = pd.concat(frames, ignore_index=True)
    out = out[["symbol"] + [c for c in out.columns if c != "symbol"]]
    return out.sort_values(["symbol", tcol], kind="stable").reset_index(drop=True)


# ── Hyperliquid mark-bracket archive: derived dataset `hl_mark_bracket_v1` and registered H5 trade tables ─────────────
# The package research/datakit/hyperliquid_archive never reads a parquet itself: it goes through the two functions
# below, which apply the date guard (no timestamp on/after the validation start, 2026-01-01, line 1 of the Track B
# registry) to every time column of the WHOLE file before a row is returned. `PreValidationViolation` is never caught.

HL_ARCHIVE_DATASET = "hl_mark_bracket_v1"


def hl_archive_default_root() -> Path:
    import os

    default = layout.BACKEND.parent.parent / "quantdesk-data" / HL_ARCHIVE_DATASET
    return Path(os.environ.get("HL_MARK_BRACKET_ROOT") or default)


def load_registered_table(path: Path, *, time_columns: Sequence[str], sha256: Optional[str] = None) -> pd.DataFrame:
    """One parquet file (e.g. a registered H5 trade table of quantdesk-data/track_b_hl_01_v1) with the date guard
    applied to `time_columns` over the whole file; `sha256` (if given) must match the file bytes."""
    from .hyperliquid_archive import guard

    path = Path(path)
    raw = path.read_bytes()
    if sha256 is not None and _sha256(raw) != sha256:
        raise IntegrityError(f"{path.name}: sha256 differs from the registered value")
    df = pd.read_parquet(io.BytesIO(raw))
    for c in time_columns:
        guard.assert_pre_validation_timestamp(df[c].to_numpy(dtype=np.int64), what=f"{path.name}:{c}")
    return df


def load_hl_archive(
    kind: str, *, root: Optional[Path] = None, coins: Optional[Sequence[str]] = None, verify: bool = True
) -> pd.DataFrame:
    """Rows of `kind` of the derived dataset hl_mark_bracket_v1 (MANIFEST.json lists the files of each kind with
    their time column and sha256). Every file is verified, and the guard checks its whole time column before any
    row is returned."""
    from .hyperliquid_archive import guard

    root = Path(root) if root else hl_archive_default_root()
    manifest = _read_manifest(root)
    entries = [f for f in manifest["files"] if f.get("kind") == kind]
    if not entries:
        raise DatasetNotFound(f"{root}: no file of kind {kind!r} in MANIFEST.json")
    frames: List[pd.DataFrame] = []
    for f in sorted(entries, key=lambda e: e["path"]):
        raw = (root / f["path"]).read_bytes()
        if verify and _sha256(raw) != f["sha256"]:
            raise IntegrityError(f"{f['path']}: sha256 differs from MANIFEST.json")
        df = pd.read_parquet(io.BytesIO(raw))
        tcol = f["time_column"]
        guard.assert_pre_validation_timestamp(df[tcol].to_numpy(dtype=np.int64), what=f"{f['path']}:{tcol}")
        if coins is not None and "coin" in df.columns:
            df = df[df["coin"].isin(list(coins))]
        frames.append(df)
    out = pd.concat(frames, ignore_index=True) if len(frames) > 1 else frames[0].reset_index(drop=True)
    return out
