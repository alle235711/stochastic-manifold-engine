"""
research/direction_next/hl_data.py — Hyperliquid data of DIRECTION_NEXT: fetch once, store with sha256, load.

* The ONLY network call is `crypto.thinbook.net.hyperliquid_info` (read-only, whitelisted query types: meta,
  fundingHistory, candleSnapshot). No key, no account, no order.
* Holdout: every request ends before 2026-08-01; the parsers drop rows on/after it INSIDE their loop (counted) and the
  loader re-checks every timestamp with `crypto.holdout.assert_times_clean`. `HoldoutViolation` is never caught.
* Part A (bars with open time < 2026-06-15) is the quick check's data. Part B (2026-06-15 .. 2026-07-31) is written
  sealed: `load_part("B")` refuses unless it is given the entry hash of a FROZEN, CONFIRMATORY line of the study
  registry (rules.STUDY). No statistic of part B is computed by this module.
"""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import pandas as pd

from crypto import holdout
from research import registry

from . import rules

CANDLE_COLS = ["coin", "open_time", "open", "high", "low", "close", "volume", "n", "notional"]
FUNDING_COLS = ["coin", "time", "f", "premium"]
FUNDING_PAGE = 500


class SealedPartError(RuntimeError):
    """Part B was requested without a frozen confirmatory registry entry."""


class IntegrityError(RuntimeError):
    """A data file differs from MANIFEST.json."""


# ----------------------------------------------------------------------------------------------- parsers (pure)
def parse_candles(coin: str, rows: List[Dict[str, Any]], cutoff_ms: int = rules.CUTOFF_MS) -> Tuple[List[list], int]:
    """Rows -> lists of CANDLE_COLS; bars whose open or close time is on/after the cutoff are dropped and counted."""
    out, cut = [], 0
    for r in rows or []:
        t = int(r["t"])
        t_end = int(r.get("T", t + rules.HOUR_MS - 1))
        if t >= cutoff_ms or t_end >= cutoff_ms:
            cut += 1
            continue
        c = float(r["c"])
        v = float(r["v"])
        out.append([coin, t, float(r["o"]), float(r["h"]), float(r["l"]), c, v, int(r.get("n", 0)), v * c])
    return out, cut


def parse_funding(coin: str, rows: List[Dict[str, Any]], cutoff_ms: int = rules.CUTOFF_MS) -> Tuple[List[list], int]:
    out, cut = [], 0
    for r in rows or []:
        t = int(r["time"])
        if t >= cutoff_ms:
            cut += 1
            continue
        out.append([coin, t, float(r["fundingRate"]), float(r.get("premium", "nan"))])
    return out, cut


def split_parts(df: pd.DataFrame, time_col: str, split_ms: int = rules.PART_SPLIT_MS) -> Tuple[pd.DataFrame, pd.DataFrame]:
    m = df[time_col].to_numpy() < split_ms
    return df[m].reset_index(drop=True), df[~m].reset_index(drop=True)


# ----------------------------------------------------------------------------------------------- fetch (I/O)
def fetch_coin(coin: str, info: Callable[[Any], Any]) -> Dict[str, Any]:
    end_bar = rules.CUTOFF_MS - rules.HOUR_MS  # open time of the last bar before the cutoff
    raw = info({"type": "candleSnapshot", "req": {"coin": coin, "interval": "1h",
                                                    "startTime": rules.HL_FETCH_FROM_MS, "endTime": end_bar}})
    candles, cut_c = parse_candles(coin, raw)
    funding: List[list] = []
    cut_f = 0
    start = rules.HL_FETCH_FROM_MS
    pages = 0
    while True:
        rows = info({"type": "fundingHistory", "coin": coin, "startTime": start, "endTime": rules.CUTOFF_MS - 1})
        pages += 1
        part, c = parse_funding(coin, rows)
        cut_f += c
        funding.extend(part)
        if not rows or len(rows) < FUNDING_PAGE:
            break
        last = max(int(r["time"]) for r in rows)
        if last + 1 >= rules.CUTOFF_MS or pages > 50:
            break
        start = last + 1
    return {"candles": candles, "funding": funding, "cut_candles": cut_c, "cut_funding": cut_f, "pages": pages}


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_all(out: Path, *, info: Optional[Callable[[Any], Any]] = None, min_interval: float = 2.0,
              log: Callable[[str], None] = print) -> Dict[str, Any]:
    """Fetch every perp of `meta` into `out` (part A + sealed part B) and write MANIFEST.json."""
    if info is None:
        from crypto.thinbook.net import hyperliquid_info

        def info(body: Any) -> Any:  # noqa: E306
            return hyperliquid_info(body, min_interval=min_interval)

    out = Path(out)
    if (out / "MANIFEST.json").exists():
        raise FileExistsError(f"{out} already holds a dataset; a new version is a new folder")
    out.mkdir(parents=True, exist_ok=True)
    meta = info({"type": "meta"})
    universe = [{"coin": a["name"], "delisted": bool(a.get("isDelisted", False)),
                 "maxLeverage": a.get("maxLeverage"), "szDecimals": a.get("szDecimals")} for a in meta["universe"]]
    (out / "universe.json").write_text(json.dumps(universe, indent=1, sort_keys=True), encoding="utf-8")
    cand: List[list] = []
    fund: List[list] = []
    errors: Dict[str, str] = {}
    cuts = {"candles": 0, "funding": 0}
    t0 = time.time()
    for i, u in enumerate(universe, 1):
        coin = u["coin"]
        try:
            r = fetch_coin(coin, info)
        except Exception as exc:  # network / parse errors of one coin never stop the others (HoldoutViolation is not
            if exc.__class__.__name__ == "HoldoutViolation":  # raised here, but never swallow it anyway)
                raise
            errors[coin] = f"{exc.__class__.__name__}: {str(exc)[:120]}"
            continue
        cand.extend(r["candles"])
        fund.extend(r["funding"])
        cuts["candles"] += r["cut_candles"]
        cuts["funding"] += r["cut_funding"]
        if i % 20 == 0:
            log(f"{i}/{len(universe)} coins, {len(cand)} bars, {len(fund)} settlements, {time.time() - t0:.0f} s")
    cdf = pd.DataFrame(cand, columns=CANDLE_COLS)
    fdf = pd.DataFrame(fund, columns=FUNDING_COLS)
    holdout.assert_times_clean(cdf["open_time"].tolist(), what="hl candles")
    holdout.assert_times_clean(fdf["time"].tolist(), what="hl funding")
    files: Dict[str, Dict[str, Any]] = {}
    for name, df, col in (("candles_1h", cdf, "open_time"), ("funding", fdf, "time")):
        a, b = split_parts(df.sort_values(["coin", col]), col)
        for part, d in (("A", a), ("B", b)):
            p = out / f"part{part}" / f"{name}.parquet"
            p.parent.mkdir(parents=True, exist_ok=True)
            d.to_parquet(p, index=False, compression="zstd")
            files[f"part{part}/{name}.parquet"] = {
                "sha256": _sha256(p), "rows": int(len(d)),
                "first_ts": int(d[col].min()) if len(d) else None, "last_ts": int(d[col].max()) if len(d) else None,
            }
    manifest = {
        "dataset": "direction_next_hl_v1",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "https://api.hyperliquid.xyz/info (meta, fundingHistory, candleSnapshot 1h), public, no key",
        "cutoff": rules.CUTOFF_ISO,
        "fetch_from": datetime.fromtimestamp(rules.HL_FETCH_FROM_MS / 1000, timezone.utc).isoformat(),
        "part_split": datetime.fromtimestamp(rules.PART_SPLIT_MS / 1000, timezone.utc).isoformat(),
        "part_B": "SEALED: written without computing any statistic; readable only with a frozen confirmatory entry",
        "rows_cut_at_parse": cuts,
        "coins": len(universe),
        "coin_errors": errors,
        "files": files,
        "universe_sha256": _sha256(out / "universe.json"),
    }
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=1, sort_keys=True), encoding="utf-8")
    return manifest


# ----------------------------------------------------------------------------------------------- load
def check_confirmatory_entry(entry_hash: Optional[str], registry_path: Path) -> Dict[str, Any]:
    if not entry_hash:
        raise SealedPartError("part B is sealed: pass the entry_hash of a frozen confirmatory registry line")
    registry.verify(registry_path)  # raises on a broken chain
    for e in registry.read_trials(registry_path):
        if e.get("entry_hash") == entry_hash:
            cfg = e.get("config") or {}
            if e.get("study") == rules.STUDY and e.get("label") == "confirmatory" and cfg.get("frozen") is True:
                return e
            raise SealedPartError("the registry line is not a frozen confirmatory entry of this study")
    raise SealedPartError("entry_hash not found in the registry")


def load_part(root: Path, part: str = "A", *, entry_hash: Optional[str] = None,
              registry_path: Optional[Path] = None) -> Tuple[pd.DataFrame, pd.DataFrame]:
    root = Path(root)
    if part not in ("A", "B"):
        raise ValueError("part must be 'A' or 'B'")
    if part == "B":
        check_confirmatory_entry(entry_hash, Path(registry_path) if registry_path else Path("/nonexistent"))
    manifest = json.loads((root / "MANIFEST.json").read_text(encoding="utf-8"))
    out = []
    for name, col in (("candles_1h", "open_time"), ("funding", "time")):
        rel = f"part{part}/{name}.parquet"
        p = root / rel
        if rel not in manifest["files"] or _sha256(p) != manifest["files"][rel]["sha256"]:
            raise IntegrityError(f"{rel} is missing from or differs from MANIFEST.json")
        df = pd.read_parquet(p)
        holdout.assert_times_clean(df[col].tolist(), what=f"hl {rel}")  # never caught
        if part == "A" and len(df) and int(df[col].max()) >= rules.PART_SPLIT_MS:
            raise SealedPartError(f"{rel} holds part-B rows")
        out.append(df)
    return out[0], out[1]
