"""Minimal append-only trial log (JSONL, hash chain) - the seed of the R4 registry.

One line per EVALUATION of a return-dependent statistic (design 2.3: a trial = a distinct canonical
configuration; repeating the same configuration adds a line flagged ``repeat > 0``, it does not
add a trial). The R4 registry (SQLite, triggers, DSR over N trials) can ingest these lines:
the fields below are the subset it needs (``study_id``, ``trial``, ``label``, ``window``,
``unit``, ``config_sha256``, ``code_commit``, ``stats``, ``prev_hash``/``row_hash``).

Append-only by construction and by check:
  * the only write path is ``append`` (file opened with ``'a'``, exclusive ``flock``);
  * every line carries ``prev_hash`` and ``row_hash = sha256(prev_hash || canonical(line))``;
  * ``append`` verifies the whole chain first and refuses to extend a broken one;
  * ``verify`` reports any edited, removed, reordered or foreign line.
This is mechanical protection against mistakes, not against deliberate tampering (declared).
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

GENESIS = "0" * 64
BACKEND = Path(__file__).resolve().parents[1]
DEFAULT_PATH = BACKEND / "data" / "research" / "trials.jsonl"


class TrialLogError(RuntimeError):
    pass


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def config_hash(config: Dict[str, Any]) -> str:
    return sha256_hex(canonical(config))


def git_state(repo: Optional[Path] = None) -> Dict[str, Any]:
    """``{"commit": sha|None, "dirty": bool|None}`` of the checkout (never raises)."""
    cwd = str(repo or BACKEND)
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=cwd, capture_output=True, text=True,
                                timeout=10, check=True).stdout.strip()
        dirty = bool(subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=cwd,
                                    capture_output=True, text=True, timeout=10, check=True).stdout.strip())
        return {"commit": commit, "dirty": dirty}
    except Exception:
        return {"commit": None, "dirty": None}


def _row_hash(prev: str, body: Dict[str, Any]) -> str:
    return sha256_hex(prev + canonical(body))


class TrialLog:
    def __init__(self, path: Optional[Path | str] = None):
        self.path = Path(path or DEFAULT_PATH)

    # ---- reading ------------------------------------------------------------------------
    def read(self) -> List[Dict[str, Any]]:
        if not self.path.exists():
            return []
        rows = []
        with open(self.path, "r", encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                try:
                    rows.append(json.loads(line))
                except ValueError as exc:
                    raise TrialLogError(f"{self.path}:{n}: unreadable line ({exc})") from exc
        return rows

    @staticmethod
    def check_rows(rows: List[Dict[str, Any]]) -> List[str]:
        problems, prev = [], GENESIS
        for i, r in enumerate(rows):
            body = {k: v for k, v in r.items() if k != "row_hash"}
            if r.get("seq") != i:
                problems.append(f"line {i}: seq {r.get('seq')!r} != {i} (line removed or reordered)")
            if r.get("prev_hash") != prev:
                problems.append(f"line {i}: prev_hash does not match the previous line")
            if r.get("row_hash") != _row_hash(r.get("prev_hash", ""), body):
                problems.append(f"line {i}: row_hash does not match the content (line edited)")
            prev = r.get("row_hash", "")
        return problems

    def verify(self) -> Tuple[bool, List[str]]:
        try:
            problems = self.check_rows(self.read())
        except TrialLogError as exc:
            problems = [str(exc)]
        return (not problems), problems

    # ---- writing ------------------------------------------------------------------------
    def append(self, record: Dict[str, Any]) -> Dict[str, Any]:
        """Append one evaluation. Adds ``seq``, ``ts_utc``, ``repeat``, ``prev_hash``, ``row_hash``."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a+", encoding="utf-8") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            try:
                fh.seek(0)
                rows = [json.loads(x) for x in fh.read().splitlines() if x.strip()]
                problems = self.check_rows(rows)
                if problems:
                    raise TrialLogError("refusing to extend a broken trial log: " + "; ".join(problems[:3]))
                prev = rows[-1]["row_hash"] if rows else GENESIS
                same = [r for r in rows if r.get("config_sha256") == record.get("config_sha256")
                        and r.get("scorer") == record.get("scorer") and r.get("horizon") == record.get("horizon")]
                body = {**record, "seq": len(rows), "ts_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "repeat": len(same), "prev_hash": prev}
                body["row_hash"] = _row_hash(prev, body)
                fh.seek(0, 2)
                fh.write(canonical(body) + "\n")
                fh.flush()
            finally:
                fcntl.flock(fh, fcntl.LOCK_UN)
        return body
