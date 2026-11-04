"""
Shared helpers of the Elfo DSS v2 tests (not a test module).

* synthetic_cache: a market cache (tmp_path) filled with agent.sim frames and
  an EURUSD series, so the engine workers read OHLCV by ticker key exactly as
  in production;
* v2_config: the approved v2 configuration with a small synthetic universe
  (a CSV in tmp_path, its SHA-256 recorded in the config), optionally with
  other overrides. `hardening` is None (protocol v3 semantics) unless
  updates={"hardening": {...}} asks for the protocol v4 one;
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

from agent.config import (
    AgentConfigV2, HardeningV4, file_sha256, load_config_v2,
)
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
        "n_symbols": len(symbols), "leverage": {}}),
        # the protocol v3 semantics unless a test asks for v4 hardening
        "hardening": None}
    for g, upd in (updates or {}).items():
        if g == "hardening":
            base = cfg.hardening or HardeningV4(
                require_pinned_fingerprint=True, noop_stale_retry=True,
                pulse_reference_max_age_sessions=1,
                pulse_min_bar_coverage=0.95)
            groups[g] = None if upd is None else \
                base.model_copy(update=upd)
        else:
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


# ── a populated v2 environment (routes, advisor, review tests) ───────────
LETTERS = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "HHH", "III",
           "JJJ", "KKK", "LLL"]


def populated_v2(tmp_path, n_cycles: int = 6, symbols=LETTERS,
                 pulse: bool = True):
    """EOD cycles with the v2 mock Elfo, pulse runs on two sessions, the
    review queue filled; returns a dict with deps, sessions, paths."""
    from datetime import datetime, timezone
    import numpy as np
    import pandas as pd
    from agent.cycle_v2 import run_cycle_v2
    from agent.data.market_cache import h60_bar_end
    from agent.eval.mock_backend import RuleBasedBackendV2
    from agent.governor import elfo_v2
    from agent.nyse import NY
    from agent.pulse import IntradayStore, PulseDeps, run_pulse
    from agent.readonly_v2 import Paths
    from agent.review import open_review
    tmp_path = Path(tmp_path)
    deps, sessions, cache = make_deps_v2(tmp_path, symbols=symbols,
                                         n_days=1000)
    review = open_review(deps.cfg, path=tmp_path / "review.db")
    deps.review = review
    deps.elfo = elfo_v2(RuleBasedBackendV2(), deps.cfg)
    intra = IntradayStore(tmp_path / "intraday.db")
    intra.put_calibration({"version": "test-cal",
                           "calibration_date": "2000-01-01",
                           "profile_cum": list(np.cumsum(
                               [0.3, 0.11, 0.08, 0.07, 0.08, 0.12, 0.24])),
                           "z_star": 3.0, "b_star": 0.5,
                           "profile": [0.3, 0.11, 0.08, 0.07, 0.08, 0.12,
                                       0.24]},
                          datetime(2020, 1, 1, tzinfo=timezone.utc))
    pdeps = PulseDeps(deps.cfg, deps.ledger, deps.store, deps.provider,
                      intra, review)
    days = sessions[-(n_cycles + 1):-1]
    for i, d in enumerate(days):
        if pulse and i in (2, 4):
            for t in symbols:
                f = cache.daily(t)
                j = f.index.get_loc(pd.Timestamp(d))
                c0, c1 = float(f["Close"].iloc[j - 1]), \
                    float(f["Close"].iloc[j])
                path = c0 * (c1 / c0) ** (np.arange(1, 8) / 7.0)
                path[1:6] *= 0.7 if t in symbols[:3] else 1.0
                start = pd.Timestamp(f"{d} 09:30", tz=NY)
                idx = pd.DatetimeIndex([(start + pd.Timedelta(hours=k))
                                        .tz_convert("UTC")
                                        for k in range(7)])
                df = pd.DataFrame({"Open": path, "High": path, "Low": path,
                                   "Close": path, "Volume": np.ones(7)},
                                  index=idx)
                df["bar_end"] = [h60_bar_end(x) for x in df.index]
                cache.put_h60(t, df)
            run_pulse(pdeps, datetime(*pd.Timestamp(d).timetuple()[:3], 15,
                                      33, tzinfo=NY))
        run_cycle_v2(deps, d)
    paths = Paths(deps.ledger.path, deps.store.path, intra.path,
                  review.path, cache.path)
    return {"deps": deps, "days": days, "sessions": sessions,
            "paths": paths, "review": review, "intraday": intra,
            "cfg": deps.cfg, "cache": cache}
