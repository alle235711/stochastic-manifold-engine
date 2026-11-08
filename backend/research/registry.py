"""
research/registry.py — shared, append-only trial registry.
================================================================================
Every evaluated configuration of every study is logged here BEFORE its result
can be quoted, so the number of trials behind any reported number is knowable
(multiple-testing honesty). The file is JSON Lines; each line is one trial.

Guarantees
  * append-only: the only write path is `append_trial`, which opens the file in
    "a" mode (O_APPEND) under an exclusive flock. There is no update / delete.
  * tamper evidence: every line carries `prev_hash` (the `entry_hash` of the
    previous line, "" for the first) and `entry_hash` = sha256 of the canonical
    JSON of the line without `entry_hash`. `verify` re-walks the chain; editing,
    deleting or reordering a past line breaks it. (Tamper *evidence*, not
    prevention: whoever controls the disk can rewrite the whole file.)
  * generic: nothing here knows about crypto; `study` is a free string and
    `metrics` / `dataset_window` / `config` are arbitrary JSON-able mappings.
    The Reader (paused) can reuse it unchanged.

Line schema (version 1)
    {"schema": 1, "ts": ISO-8601 UTC, "git_commit": str|None, "git_dirty": bool|None,
     "study": str, "label": "exploratory"|"confirmatory", "config_hash": sha256,
     "config": {...}, "dataset_window": {...}, "metrics": {...}, "note": str|None,
     "prev_hash": str, "entry_hash": str}

CLI:  python -m research.registry verify [PATH] | tail [PATH] [-n N]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

try:  # POSIX only; the project targets Linux. Without it we still append, unlocked.
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]

SCHEMA = 1
LABELS = ("exploratory", "confirmatory")
DEFAULT_PATH = Path(__file__).resolve().parent / "registry_data" / "trials.jsonl"
_BACKEND_DIR = Path(__file__).resolve().parents[1]


class RegistryError(RuntimeError):
    """Invalid entry or a broken hash chain."""


def default_path() -> Path:
    return Path(os.environ.get("RESEARCH_REGISTRY_PATH") or DEFAULT_PATH)


def _clean(obj: Any) -> Any:
    """JSON-safe copy: NaN/Inf -> None, numpy scalars -> python, tuples -> lists."""
    if isinstance(obj, Mapping):
        return {str(k): _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set, frozenset)):
        items = sorted(obj, key=str) if isinstance(obj, (set, frozenset)) else obj
        return [_clean(v) for v in items]
    if hasattr(obj, "item") and not isinstance(obj, (str, bytes)):  # numpy scalar
        try:
            return _clean(obj.item())
        except (ValueError, TypeError):
            pass
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, (str, int, bool)) or obj is None:
        return obj
    if isinstance(obj, (datetime,)):
        return obj.astimezone(timezone.utc).isoformat() if obj.tzinfo else obj.isoformat()
    if hasattr(obj, "isoformat"):
        return obj.isoformat()
    raise RegistryError(f"value of type {type(obj).__name__} is not JSON-serialisable: {obj!r}")


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def config_hash(config: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical(_clean(config)).encode("utf-8")).hexdigest()


def git_state(cwd: Optional[Path] = None) -> Dict[str, Any]:
    """(commit, dirty) of the repo containing `cwd`; (None, None) outside git."""
    cwd = cwd or _BACKEND_DIR
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=cwd, capture_output=True, text=True, timeout=10, check=True
        ).stdout.strip()
        dirty = bool(
            subprocess.run(
                ["git", "status", "--porcelain", "--untracked-files=no"],
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=10,
                check=True,
            ).stdout.strip()
        )
        return {"git_commit": commit, "git_dirty": dirty}
    except (OSError, subprocess.SubprocessError):
        return {"git_commit": None, "git_dirty": None}


def _entry_hash(entry_without_hash: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical(entry_without_hash).encode("utf-8")).hexdigest()


def _last_line(path: Path) -> Optional[str]:
    if not path.exists() or path.stat().st_size == 0:
        return None
    with open(path, "rb") as fh:
        fh.seek(0, os.SEEK_END)
        size = fh.tell()
        block = 4096
        data = b""
        pos = size
        while pos > 0:
            step = min(block, pos)
            pos -= step
            fh.seek(pos)
            data = fh.read(step) + data
            stripped = data.rstrip(b"\n")
            if b"\n" in stripped or pos == 0:
                return stripped.rsplit(b"\n", 1)[-1].decode("utf-8") or None
    return None  # pragma: no cover


def append_trial(
    study: str,
    *,
    label: str,
    metrics: Mapping[str, Any],
    config: Optional[Mapping[str, Any]] = None,
    dataset_window: Optional[Mapping[str, Any]] = None,
    note: Optional[str] = None,
    path: Optional[Path] = None,
    now: Optional[datetime] = None,
    git: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Append one trial; returns the stored line (with hashes). Never rewrites."""
    if label not in LABELS:
        raise RegistryError(f"label must be one of {LABELS}, got {label!r}")
    if not study or not isinstance(study, str):
        raise RegistryError("study must be a non-empty string")
    path = Path(path) if path else default_path()
    cfg = _clean(config or {})
    entry: Dict[str, Any] = {
        "schema": SCHEMA,
        "ts": (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds"),
        **(dict(git) if git is not None else git_state()),
        "study": study,
        "label": label,
        "config_hash": config_hash(cfg),
        "config": cfg,
        "dataset_window": _clean(dataset_window or {}),
        "metrics": _clean(metrics),
        "note": note,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "ab+") as fh:  # O_APPEND: every write lands at the current end
        if fcntl is not None:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            last = _last_line(path)
            prev = ""
            if last:
                try:
                    prev = json.loads(last)["entry_hash"]
                except (ValueError, KeyError) as exc:
                    raise RegistryError(f"{path}: last line is not a valid registry entry") from exc
            entry["prev_hash"] = prev
            entry["entry_hash"] = _entry_hash(entry)
            fh.write((canonical(entry) + "\n").encode("utf-8"))
            fh.flush()
            os.fsync(fh.fileno())
        finally:
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    return entry


def read_trials(path: Optional[Path] = None) -> List[Dict[str, Any]]:
    path = Path(path) if path else default_path()
    if not path.exists():
        return []
    out = []
    with open(path, "r", encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except ValueError as exc:
                    raise RegistryError(f"{path}:{n}: not valid JSON") from exc
    return out


def verify(path: Optional[Path] = None) -> int:
    """Walk the chain; return the number of entries or raise RegistryError."""
    prev = ""
    entries = read_trials(path)
    for n, e in enumerate(entries, 1):
        body = {k: v for k, v in e.items() if k != "entry_hash"}
        if e.get("prev_hash") != prev:
            raise RegistryError(f"line {n}: prev_hash does not match the previous line (reordered/deleted?)")
        if _entry_hash(body) != e.get("entry_hash"):
            raise RegistryError(f"line {n}: entry_hash mismatch (edited?)")
        prev = e["entry_hash"]
    return len(entries)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m research.registry")
    sub = ap.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("verify")
    v.add_argument("path", nargs="?")
    t = sub.add_parser("tail")
    t.add_argument("path", nargs="?")
    t.add_argument("-n", type=int, default=10)
    args = ap.parse_args(argv)
    path = Path(args.path) if args.path else default_path()
    if args.cmd == "verify":
        try:
            print(f"OK: {verify(path)} entries, chain intact ({path})")
        except RegistryError as exc:
            print(f"BROKEN: {exc}", file=sys.stderr)
            return 1
        return 0
    for e in read_trials(path)[-args.n :]:
        print(
            f"{e['ts']}  {e['label']:<12} {e['study']:<28} {e['git_commit'] and e['git_commit'][:8]}  "
            f"{canonical(e['metrics'])[:100]}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
