"""
research/datakit/hyperliquid_archive/io_utils.py — atomic, deterministic file helpers (no parquet reading here).

Every file is written to `<name>.tmp` in the same directory, fsync-ed and moved with os.replace, so a crash never leaves
a
half-written file under its final name. Gzip members carry mtime = 0 and canonical JSON separators: the same payload
gives
the same bytes, hence the same sha256.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parents[3]
DEFAULT_ROOT = BACKEND / "data" / "crypto" / "hyperliquid_archive"


def archive_root() -> Path:
    """Root of the git-ignored local archive (raw files and local derivatives); `HL_ARCHIVE_ROOT` only
    moves the folder."""
    return Path(os.environ.get("HL_ARCHIVE_ROOT") or DEFAULT_ROOT)


def canonical_json(obj: Any) -> bytes:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def write_bytes_atomic(path: Path, data: bytes) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def gzip_bytes(data: bytes) -> bytes:
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0, compresslevel=6) as gz:
        gz.write(data)
    return buf.getvalue()


def write_json_gz_atomic(path: Path, obj: Any) -> None:
    write_bytes_atomic(path, gzip_bytes(canonical_json(obj)))


def sanitize(obj: Any) -> Any:
    """Plain-JSON copy: numpy scalars/arrays -> Python, NaN / ±inf -> None (the files never carry a non-standard JSON
    token)."""
    import math

    import numpy as np

    if isinstance(obj, dict):
        return {str(k): sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [sanitize(v) for v in (sorted(obj) if isinstance(obj, set) else obj)]
    if isinstance(obj, np.ndarray):
        return sanitize(obj.tolist())
    if isinstance(obj, np.generic):
        return sanitize(obj.item())
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    return obj


def write_json_atomic(path: Path, obj: Any, *, indent: int | None = 1) -> None:
    text = json.dumps(sanitize(obj), indent=indent, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"
    write_bytes_atomic(path, text.encode("utf-8"))


def read_json_gz(path: Path) -> Any:
    with gzip.open(path, "rb") as fh:
        return json.loads(fh.read().decode("utf-8"))


def read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            h.update(block)
    return h.hexdigest()
