"""
agent/sniper/calibrate.py — frozen S0 calibration (thresholds + spread).
================================================================================
Payloads of every decision bar of the calibration sessions (computed with
the same causal provider as the books, persisted in `payloads`), then
  theta_shock = q_shock quantile of wv_shock_pctile,
  theta_gap   = q_gap quantile of qd_gap_pctile,
  spread      = median Corwin-Schultz of the target's bars of those
                sessions, floored at spread_floor_bps,
stored once in s0_calibration (version = hash of rule, window, values). A
calibration is used only by sessions strictly after its window (no
evaluation session is ever used to calibrate).

Live: the first run calibrates on the `calibration_sessions` sessions before
the first live session, after the `warmup_sessions` needed by the feature
window (both inside Yahoo's 60-session history).

CLI (from backend/):
    ../venv/bin/python -m agent.sniper.calibrate --ticker AAPL [--before D]
        [--db PATH] [--offline]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence

import pandas as pd

from agent.sniper import rules
from agent.sniper.clock import SessionClock, fmt
from agent.sniper.features import StaleBar, compute_market_payload


def split_sessions(sessions: Sequence[str], warmup: int, calib: int
                   ) -> Dict[str, List[str]]:
    s = list(sessions)
    return {"warmup": s[:warmup], "calibration": s[warmup:warmup + calib],
            "evaluation": s[warmup + calib:]}


def calibrate(store, provider, cfg, ticker: str, peers: Sequence[str],
              sessions: Sequence[str],
              features: Callable[..., Any] = compute_market_payload,
              now: Optional[datetime] = None) -> Dict[str, Any]:
    """Compute, store and return the frozen calibration of `sessions`."""
    if not sessions:
        raise ValueError("no calibration sessions")
    grace = pd.Timedelta(minutes=cfg.schedule.grace_minutes)
    feats: List[Dict[str, Any]] = []
    stale = 0
    for s in sessions:
        clock = SessionClock.of(s, cfg)
        for e in clock.bar_ends():
            if not clock.is_decision_bar(e):
                continue
            try:
                mp = features(provider, cfg, ticker, peers, e, e + grace)
            except StaleBar:
                stale += 1
                continue
            store.put_payload(ticker, mp.bar_end, mp.session, mp.features,
                              mp.payload_hash, mp.diagnostics,
                              mp.compute_ms)
            feats.append(mp.features)
    th = rules.calibrate_thresholds(feats, cfg.s0.q_shock, cfg.s0.q_gap)
    th["confirm_bars"] = cfg.s0.confirm_bars
    iv = cfg.instrument.interval
    last = SessionClock.of(sessions[-1], cfg)
    first = SessionClock.of(sessions[0], cfg)
    bars = provider.bars(ticker, iv, last.close_utc + grace,
                         fmt(first.open_utc - pd.Timedelta(seconds=1)))
    bars = bars.loc[bars.index < last.close_utc]
    sp = rules.cs_spread_median(bars, cfg.costs.spread_floor_bps)
    th["spread_detail"] = sp
    th["stale_bars"] = stale
    version = rules.calibration_version(ticker, iv, sessions, th,
                                        sp["spread"])
    row = {"version": version, "ticker": ticker, "interval": iv,
           "window_from": sessions[0], "window_to": sessions[-1],
           "n_obs": len(feats), "rule": rules.RULE, "thresholds": th,
           "spread": sp["spread"],
           "created_utc": (now or datetime.now(timezone.utc)).isoformat(
               timespec="seconds")}
    store.put_calibration(row)
    return row


def main(argv: Optional[List[str]] = None) -> int:
    from agent.sniper.daemon import build_deps, ensure_calibration
    from agent.sniper.config import load_sniper_config
    ap = argparse.ArgumentParser(description="Intraday Sniper S0 "
                                 "calibration")
    ap.add_argument("--ticker", required=True)
    ap.add_argument("--before", default=None,
                    help="first session that will use it (default: today)")
    ap.add_argument("--db", default=None)
    ap.add_argument("--offline", action="store_true",
                    help="use the stored bars only (no download)")
    args = ap.parse_args(argv)
    cfg = load_sniper_config()
    deps, close = build_deps(cfg, args.ticker.upper(), args.db,
                             no_llm=True, offline=args.offline)
    try:
        row = ensure_calibration(deps, args.before, force=True)
        print(json.dumps(row, indent=2, default=str))
    finally:
        close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
