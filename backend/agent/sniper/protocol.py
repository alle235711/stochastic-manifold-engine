"""
agent/sniper/protocol.py — pre-registered evaluation protocol of the sniper.
================================================================================
backend/agent/protocol/sniper_protocol_v<N>.json is written once from a
completed replay (it needs the reference standard deviation of the daily
differences for the minimum-detectable-effect table) and then frozen: it
records the SHA-256 of sniper_config.json (file and canonical model) and of
the prompt, the session split, the two primary endpoints (S0 - BH and
S - S0, one-sided HAC test at 5%) and the MDE as a function of the number of
sessions. Any later change is a NEW version (a new file); this module never
overwrites a frozen file.

The live process (agent.sniper.daemon) refuses to run when the current
configuration or prompt does not match the frozen protocol
(require_protocol); every session row records the protocol version and
hash. Replays are research runs and are not gated.

CLI (from backend/):
    ../venv/bin/python -m agent.sniper.protocol --write --replay-db PATH
    ../venv/bin/python -m agent.sniper.protocol --check
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from agent.config import BACKEND_DIR, file_sha256
from agent.sniper.config import (
    SNIPER_CONFIG_PATH, load_sniper_config, sniper_config_hash,
)

CURRENT_VERSION = 1
PROTOCOL_DIR = BACKEND_DIR / "agent" / "protocol"
DECISION_MODULES = ("agent/sniper/clock.py", "agent/sniper/features.py",
                    "agent/sniper/rules.py", "agent/sniper/governor.py",
                    "agent/sniper/books.py")
PLANNED_SESSIONS = 120


def protocol_path(version: int = CURRENT_VERSION) -> Path:
    return PROTOCOL_DIR / f"sniper_protocol_v{version}.json"


def load_sniper_protocol(version: int = CURRENT_VERSION
                         ) -> Optional[Dict[str, Any]]:
    p = protocol_path(version)
    return json.loads(p.read_text()) if p.exists() else None


def protocol_file_hash(version: int = CURRENT_VERSION) -> Optional[str]:
    p = protocol_path(version)
    return file_sha256(p) if p.exists() else None


def current_hashes(cfg) -> Dict[str, Any]:
    from agent.sniper.governor import prompt_file_hash
    return {"sniper_config_file": file_sha256(SNIPER_CONFIG_PATH),
            "sniper_config_canonical": sniper_config_hash(cfg),
            "prompt": prompt_file_hash(cfg),
            "code": {m: file_sha256(BACKEND_DIR / m)
                     for m in DECISION_MODULES}}


def check_protocol(cfg, proto: Optional[Dict[str, Any]] = None
                   ) -> List[str]:
    """Mismatches between the frozen protocol and the current artefacts
    (configuration and prompt are binding; code hashes are reported)."""
    proto = proto if proto is not None else load_sniper_protocol()
    if proto is None:
        return ["no frozen sniper protocol"]
    if not proto.get("frozen"):
        return ["sniper protocol is not frozen"]
    h, cur = proto["hashes"], current_hashes(cfg)
    return [f"{k}: protocol {h.get(k)} != current {cur[k]}"
            for k in ("sniper_config_file", "sniper_config_canonical",
                      "prompt") if h.get(k) != cur[k]]


def code_drift(cfg, proto: Optional[Dict[str, Any]] = None) -> List[str]:
    proto = proto if proto is not None else load_sniper_protocol()
    if proto is None:
        return []
    cur = current_hashes(cfg)["code"]
    return [m for m, h in proto["hashes"].get("code", {}).items()
            if cur.get(m) != h]


def require_protocol(cfg) -> Dict[str, Any]:
    """Version and hash of the frozen protocol; RuntimeError if the live
    configuration or prompt is not the frozen one."""
    bad = check_protocol(cfg)
    if bad:
        raise RuntimeError("sniper protocol check failed: " +
                           "; ".join(bad))
    return {"version": CURRENT_VERSION,
            "sha256": protocol_file_hash(CURRENT_VERSION)}


def build_protocol(cfg, replay_db: Path,
                   version: int = CURRENT_VERSION) -> Dict[str, Any]:
    from agent.report import hac_lag
    from agent.sniper.report import ALPHA, POWER, build_report, mde
    rep = build_report(Path(replay_db), cfg)
    rp = rep["meta"]["replay"]
    tk = rp["ticker"]
    e = rep["tickers"][tk]
    s0bh = e["contrasts"]["S0-BH"]
    sd = s0bh["sd"]
    ns = (20, 35, 60, 120, 250, 500)
    sp = rp["split"]
    cal = rep["calibrations"][0] if rep["calibrations"] else {}
    return {
        "name": "sniper_protocol", "version": version, "frozen": True,
        "frozen_utc": datetime.now(timezone.utc).isoformat(
            timespec="seconds"),
        "supersedes": None,
        "scope": ("Intraday Sniper, simulated shadow books on one ticker "
                  "(no real orders), separate from the Elfo v2 epoch"),
        "hashes": current_hashes(cfg),
        "books": {
            "BH": "long at the Open of 09:30 New York, flat at flat_at "
                  "(benchmark; no daily stop, no order budget)",
            "S0": "rule regime_filter_v1 on the payload (wavelet shock / "
                  "QD gap collapse -> FLAT, re-entry after 2 clear bars)",
            "S": "elfo-qwen2.5-14b on the same payload (long/flat), full "
                 "mode only; invalid output or no answer -> keep position",
            "S0_opt, S_opt": "same targets as S0 / S, optimistic fill "
                             "(sensitivity only)"},
        "execution": {
            "decision": "close of bar t + grace_minutes",
            "fill_primary": "Open of the first 5m bar starting at or after "
                            "the decision instant, +- half the frozen "
                            "spread",
            "fill_sensitivity": "Open of the 15m bar t+1 (optimistic)",
            "commission": "commission_eur x EURUSD (last close before the "
                          "session) per order",
            "spread": "median Corwin-Schultz of the calibration window, "
                      "floor spread_floor_bps, frozen",
            "limits": {"daily_stop_pct": cfg.book.daily_stop_pct,
                       "max_trades_per_session":
                           cfg.book.max_trades_per_session,
                       "budget_includes_final_flat": True,
                       "applies_to": ["S0", "S"]},
            "flat_at": cfg.schedule.flat_at, "no_overnight": True},
        "sessions": {
            "warmup": cfg.s0.warmup_sessions,
            "calibration": cfg.s0.calibration_sessions,
            "calibration_rule": "quantiles q_shock / q_gap of the feature "
                                "distributions, never P&L",
            "live": ("S0 calibrated once on the calibration sessions that "
                     "precede the first live session, then frozen; every "
                     "live session after it is an evaluation session"),
            "replay_reference": {
                "ticker": tk, "warmup": [sp["warmup"][0],
                                         sp["warmup"][-1],
                                         len(sp["warmup"])],
                "calibration": [sp["calibration"][0],
                                sp["calibration"][-1],
                                len(sp["calibration"])],
                "evaluation": [sp["evaluation"][0], sp["evaluation"][-1],
                               len(sp["evaluation"])],
                "calibration_version": cal.get("version"),
                "thresholds": {k: cal.get("thresholds", {}).get(k)
                               for k in ("shock", "gap")},
                "spread": cal.get("spread")}},
        "endpoints": {
            "unit": "net return of a session (NAV at the last mark of the "
                    "session / NAV at the end of the previous one - 1)",
            "test": "one-sided HAC (Newey-West) test of H1: E[d] > 0 "
                    "(agent.report.hac_mean_test)",
            "alpha": ALPHA, "hac_lag": "floor(4 (T/100)^(2/9))",
            "primary": [
                {"id": "S0-BH", "d": "r_S0 - r_BH",
                 "question": "value of the deterministic risk filter",
                 "sessions": "evaluation sessions"},
                {"id": "S-S0", "d": "r_S - r_S0",
                 "question": "contribution of the LLM",
                 "sessions": "evaluation sessions run in full mode "
                             "(fallback bars count as decisions of S)"}],
            "secondary": ["S0_opt-BH and S_opt-S0_opt (latency "
                          "sensitivity)", "turnover, costs, hit rate, "
                          "break-even move per round trip", "LLM valid "
                          "share, fallbacks, latency, fingerprints"],
            "planned_analysis_sessions": PLANNED_SESSIONS,
            "interim": "reports before the planned number of live "
                       "sessions are descriptive; no early stopping on "
                       "significance"},
        "mde": {
            "alpha": ALPHA, "power": POWER,
            "formula": "(z_(1-alpha) + z_power) x sd / sqrt(n) (iid "
                       "approximation of the HAC test)",
            "sd_reference_bps": None if sd is None else sd * 1e4,
            "sd_source": (f"standard deviation of the daily S0 - BH "
                          f"differences in the replay {rp['from']}.."
                          f"{rp['to']} ({s0bh['test']['T']} sessions); "
                          "used for S - S0 too until LLM data exist"),
            "table": [{"sessions": n, "hac_lag": hac_lag(n),
                       "mde_bps": None if sd is None else
                       round(mde(sd, n) * 1e4, 2)} for n in ns]},
        "replay_reference": {
            "data_hash": rp["data_hash"], "config_hash": rp["config_hash"],
            "S0-BH": {k: s0bh["test"].get(k) for k in
                      ("T", "mean", "se", "t", "p_one_sided", "reject")}},
    }


def write_protocol(cfg, replay_db: Path,
                   version: int = CURRENT_VERSION) -> Path:
    p = protocol_path(version)
    if p.exists():
        raise FileExistsError(f"{p} is frozen: write a new version")
    p.write_text(json.dumps(build_protocol(cfg, replay_db, version),
                            indent=2, ensure_ascii=False) + "\n")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Sniper protocol")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--replay-db", default=None)
    ap.add_argument("--version", type=int, default=CURRENT_VERSION)
    args = ap.parse_args(argv)
    cfg = load_sniper_config()
    if args.write:
        if not args.replay_db:
            ap.error("--write needs --replay-db")
        print(write_protocol(cfg, Path(args.replay_db), args.version))
    bad = check_protocol(cfg, load_sniper_protocol(args.version))
    drift = code_drift(cfg, load_sniper_protocol(args.version))
    print(json.dumps({"mismatches": bad, "code_drift": drift}, indent=2))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
