"""
agent/diagnostics/v2/protocol_v2.py — Phase 4.4-4.5: the pre-registered v2
protocol (agent/protocol/elfo_protocol_v2.json).

    cd backend && ../venv/bin/python -m agent.diagnostics.v2.protocol_v2 \
        draft --eval ../docs/agent_v2/phase4_eval_mock.json
    cd backend && ../venv/bin/python -m agent.diagnostics.v2.protocol_v2 \
        freeze --eval ../docs/agent_v2/phase4_eval_mock.json

draft  writes the protocol with "frozen": false and the current hashes;
freeze (GATE 2) consolidates the groups still pending in
       agent_config_v2.json (exits, pulse, review), records the GATE 2
       decision, recomputes every hash and writes the protocol with
       "frozen": true. Afterwards any change to the config, the universe or
       the prompts no longer matches the protocol: it needs a new protocol
       version and opens a new epoch.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from agent.config import (
    BACKEND_DIR, CONFIG_V2_PATH, epoch_config_hash, file_sha256,
    load_config_v2,
)
from agent.prompt import PROMPT_V2_PATHS
from agent.protocol import PROTOCOL_PATH, protocol_v2_path

GATE2_NOTE = ("GATE 2 (automatic approval, no human gate in the execution "
              "protocol): exits, pulse and review parameters consolidated "
              "as final; protocol v2 frozen; epoch v2 opened")


def consolidate_config() -> None:
    raw = json.loads(CONFIG_V2_PATH.read_text())
    for g in ("exits", "pulse", "review"):
        raw[g]["pending_approval"] = False
    raw["v2_decisions"]["GATE2"] = GATE2_NOTE
    CONFIG_V2_PATH.write_text(json.dumps(raw, indent=2, ensure_ascii=False)
                              + "\n")


def build(eval_json: Optional[Path], frozen: bool) -> Dict[str, Any]:
    cfg = load_config_v2()
    ev = json.loads(Path(eval_json).read_text()) if eval_json else None
    return {
        "protocol": "elfo_protocol",
        "version": 2,
        "frozen": frozen,
        "frozen_utc": datetime.now(timezone.utc).isoformat(
            timespec="seconds") if frozen else None,
        "registered_before_any_replay_or_live_cycle": True,
        "epoch": "v2",
        "supersedes": {"version": 1,
                       "sha256": file_sha256(PROTOCOL_PATH),
                       "rule": "v1 and v2 statistics are never aggregated"},
        "books": {
            "C": "core: inverse-volatility weights, no signals, no exits "
                 "(neutral benchmark)",
            "A": "core + deterministic tilt and risk + exit rules",
            "B": "A modulated by the Elfo v2 (global call + chunks of 20) "
                 "+ exit rules",
            "A0": "shadow: A without exit rules",
            "X": "shadow: B + intraday protective exits at the close of the "
                 "hourly bar, penalty 10 bps beyond the half spread",
            "H": "B with the analyst's review choices (a rejected Elfo "
                 "divergence returns the weight of book A; deadline 09:00 "
                 "New York of the next session)"},
        "start": "every book starts from cash (1,000,000 USD); no position "
                 "is carried over from v1",
        "returns": "daily NAV return of each book, net of commissions and "
                   "slippage (ledger nav_snapshots)",
        "primary_endpoint": {
            "statistic": "mean of d_t = r_B_t - r_A_t",
            "hypothesis": "H1: E[d] > 0 (one-sided)",
            "alpha": 0.05,
            "standard_error": "Newey-West HAC (statsmodels), Bartlett "
                              "kernel",
            "hac_lag": "floor(4 * (T / 100) ** (2 / 9))",
            "window": "only sessions with as_of > llm_training_cutoff "
                      f"({cfg.protocol.llm_training_cutoff})"},
        "secondary_endpoints": [
            "the primary test on the sessions with as_of <= "
            "llm_training_cutoff, marked CONTAMINABLE",
            "mean of r_A - r_C (deterministic signals), same HAC test",
            "mean of r_A - r_A0 (exit rules), same HAC test",
            "mean of r_X - r_B (intraday execution, shadow), same HAC test",
            "mean of r_H - r_B (analyst contribution), same HAC test",
            "Sharpe ratio, maximum drawdown and turnover of each book"],
        "windows": {"llm_training_cutoff":
                    str(cfg.protocol.llm_training_cutoff),
                    "primary": "as_of > llm_training_cutoff",
                    "epoch": "from the first v2 cycle; statistics per "
                             "epoch only"},
        "hashes": {
            "universe": cfg.universe.sha256,
            "config": epoch_config_hash(cfg),
            "prompt_global": file_sha256(PROMPT_V2_PATHS["global"]),
            "prompt_assets": file_sha256(PROMPT_V2_PATHS["assets"]),
            "modelfile": file_sha256(BACKEND_DIR / cfg.llm.modelfile)},
        "model": {"model": cfg.llm.model, "base_model": cfg.llm.base_model,
                  "fingerprint": cfg.llm.pinned_fingerprint,
                  "note": "null until pinned on the GPU host "
                          "(agent.llm.setup --pin); pinning changes the "
                          "config and opens a new epoch"},
        "eval_v2": None if ev is None else {
            "backend": ev["backend"], "passes": ev["passes"],
            "metrics": {k: ev[k] for k in (
                "schema_validity", "rule_compliance", "permutation_change",
                "monotonicity", "determinism", "chunk_invariance_change",
                "latency_p95_s", "cycle_100_assets_s")},
            "real_model": "not evaluated on this machine (no GPU, no "
                          "Ollama); required before trusting book B: "
                          "agent.eval.runner_v2 --backend ollama"},
        "epochs": {"definition": "(epoch v2, model fingerprint, prompt "
                                 "hashes, compiler version, config hash, "
                                 "protocol hash, universe hash)",
                   "rule": "statistics are never aggregated across "
                           "different epochs"},
        "invariants": ["N1 sentinel neutrality", "N2 advisor neutrality",
                       "N3 analyst neutrality (only H changes)",
                       "N4 parallelism (P=1 vs P=4 identical features)",
                       "F1 waterfall sums within 1e-12",
                       "F2 advisor context equals the persisted records"],
        "amendments": "any change is a new protocol version (v3) and opens "
                      "a new epoch",
    }


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("draft", "freeze"))
    ap.add_argument("--eval", default=None)
    args = ap.parse_args(argv)
    if args.cmd == "freeze":
        consolidate_config()
    doc = build(Path(args.eval) if args.eval else None,
                args.cmd == "freeze")
    path = protocol_v2_path(load_config_v2())
    path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"protocol": str(path), "frozen": doc["frozen"],
                      "sha256": file_sha256(path),
                      "config_hash": doc["hashes"]["config"]}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
