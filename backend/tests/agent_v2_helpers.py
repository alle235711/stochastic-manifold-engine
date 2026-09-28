"""
Shared helpers of the Elfo DSS v2 tests (not a test module).

* synthetic_cache: a market cache (tmp_path) filled with agent.sim frames and
  an EURUSD series, so the engine workers read OHLCV by ticker key exactly as
  in production;
* v2_config: the approved v2 configuration with a small synthetic universe
  (a CSV in tmp_path, its SHA-256 recorded in the config), optionally with
  other overrides;
* worker suites importable by spawned processes: SleepyModels (sleeps on
  the ticker "SLOW") and CrashModels (os._exit on the ticker "BOOM"); both
  are agent.sim.FakeModels otherwise.
"""

import csv
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

from agent.config import AgentConfigV2, file_sha256, load_config_v2
from agent.data.market_cache import MarketCache
from agent.sim import FakeModels, synthetic_frames

SYMBOLS = [f"T{i:02d}" for i in range(12)]


def synthetic_cache(path: Path, symbols: Sequence[str] = SYMBOLS,
                    n_days: int = 1000, start: str = "2021-01-04",
                    seed: int = 3, **kw):
    """(MarketCache, frames, fx) with the synthetic history stored."""
    frames, fx = synthetic_frames(list(symbols), n_days=n_days, start=start,
                                  seed=seed, **kw)
    cache = MarketCache(path)
    for s, f in frames.items():
        cache.put_daily(s, f)
    cache.put_daily("EURUSD=X", fx.to_frame("Close").assign(
        Open=fx, High=fx, Low=fx, Volume=0.0))
    return cache, frames, fx


def write_universe(path: Path, symbols: Sequence[str]) -> Path:
    with Path(path).open("w", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["ticker", "name", "sector", "source"])
        for s in sorted(symbols):
            w.writerow([s, "", "", "synthetic"])
    return Path(path)


def v2_config(tmp_path: Path, symbols: Sequence[str] = SYMBOLS,
              updates: Optional[Dict[str, Dict[str, Any]]] = None
              ) -> AgentConfigV2:
    """Approved v2 config on a synthetic universe (+ group overrides)."""
    cfg = load_config_v2()
    # content-addressed location: the same universe gives the same config
    # (and epoch) in every test environment
    tmp_uni = write_universe(Path(tmp_path) / "universe.csv", symbols)
    uni = Path(tempfile.gettempdir()) / \
        f"elfo_v2_universe_{file_sha256(tmp_uni)[:16]}.csv"
    if not uni.exists():
        uni.write_bytes(tmp_uni.read_bytes())
    groups = {"universe": cfg.universe.model_copy(update={
        "file": str(uni), "sha256": file_sha256(uni),
        "n_symbols": len(symbols), "leverage": {}})}
    for g, upd in (updates or {}).items():
        groups[g] = getattr(cfg, g).model_copy(update=upd)
    return cfg.model_copy(update=groups)


v2_config.__test__ = False


class SleepyModels(FakeModels):
    def rough(self, df, params, ticker=None):
        if ticker == "SLOW":
            time.sleep(60)
        return super().rough(df, params, ticker=ticker)


class CrashModels(FakeModels):
    def rough(self, df, params, ticker=None):
        if ticker == "BOOM":
            os._exit(13)
        return super().rough(df, params, ticker=ticker)


# ── v2 cycle deps on a synthetic market ──────────────────────────────────
class MemoryReview:
    """Review sink stand-in: keeps the EOD items and fixed rejections."""

    def __init__(self, rejections=None):
        self.items = {}
        self.rejections = rejections or {}     # as_of -> {tickers}

    def emit_eod(self, as_of, items):
        self.items[as_of] = list(items)

    def rejected_divergences(self, as_of, deadline):
        return set(self.rejections.get(as_of, ()))


def make_deps_v2(tmp_path, symbols=SYMBOLS, elfo=None, review=None,
                 cfg_updates=None, workers=0, **market):
    """(CycleDepsV2, sessions, cache) on a synthetic market cache."""
    from agent.compute.engine import ComputeEngine
    from agent.cycle_v2 import CycleDepsV2
    from agent.governor import accept_all
    from agent.data.market_cache import CacheProvider
    from agent.fast_loop import compiler_params, model_params
    from agent.feature_store import FeatureStore
    from agent.ledger import Ledger
    tmp_path = Path(tmp_path)
    cfg = v2_config(tmp_path, symbols, cfg_updates)
    cache, frames, _fx = synthetic_cache(tmp_path / "mc.db", symbols,
                                         **market)
    sessions = [str(d.date()) for d in frames[symbols[0]].index]
    pos = {d: i for i, d in enumerate(sessions)}
    eng = ComputeEngine(cache.path, model_params(cfg), compiler_params(cfg),
                        None, workers=workers,
                        suite="agent.sim:FakeModels")
    deps = CycleDepsV2(cfg, Ledger(tmp_path / "ledger.db"),
                       FeatureStore(tmp_path / "features.db"),
                       CacheProvider(cache, symbols), eng,
                       elfo or accept_all,
                       lambda d: sessions[pos[d] + 1], review=review)
    return deps, sessions, cache
