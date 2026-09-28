"""
agent/eval/mock_backend.py — deterministic rule-based stand-in for the local
LLM, used in CI to verify the evaluation machinery end to end.
================================================================================
It reads the TEXT of the dynamic prompt block (like the model would), applies
P1-P4 literally and answers with JSON whose keys follow the schema order. It
implements the backend interface of services.local_llm (fingerprint,
preload, generate_structured). It is not a model of Elfo's behaviour; its
decisions only exercise the metrics.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any, Dict, List, Optional

from services.local_llm import LLMResult, estimate_tokens, prompt_hash

MOCK_FINGERPRINT = "mock-rules-v1|mock"
_NUM = r"([+-]?\d+(?:\.\d+)?)"


def _labelled(cell: str):
    """'+0.041(weak,persist)' -> (0.041, 'weak'); 'null' -> (None, None)."""
    if cell == "null":
        return None, None
    m = re.fullmatch(_NUM + r"\(([^,)]+)(?:,[^)]+)?\)", cell)
    if not m:
        return float(cell), None
    return float(m.group(1)), m.group(2)


def parse_dynamic(text: str) -> Dict[str, Any]:
    book = re.search(r"drawdown=([^ ]+)", text).group(1)
    _dd, dd_label = _labelled(book)
    glob = re.search(r"GLOBAL: MODE_STRESS=(\S+) GAP_Z=(\S+) "
                     r"BASE_GROSS=(\S+)", text)
    ms, ms_label = _labelled(glob.group(1))
    gz, gz_label = _labelled(glob.group(2))
    rows = []
    lines = text.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln.startswith("ASSETS"))
    for ln in lines[start + 1:]:
        if not ln.strip():
            continue
        c = ln.split("|")
        sh, _l1 = _labelled(c[4])
        sc, _l2 = _labelled(c[5])
        _lz, lz_label = _labelled(c[8])
        rows.append({"id": c[0], "S_H": sh, "S_C": sc,
                     "VOL_H": None if c[6] == "null" else float(c[6]),
                     "RV_ALARM": None if c[7] == "null" else c[7],
                     "LZ_EXP": lz_label, "ILLIQ": None if c[9] == "null"
                     else c[9]})
    return {"dd_label": dd_label, "ms": ms, "ms_label": ms_label,
            "gz": gz, "gz_label": gz_label, "rows": rows}


def _global(p: Dict[str, Any]) -> Dict[str, Any]:
    ms, gz, dd = p["ms_label"], p["gz_label"], p["dd_label"]
    warning = ms in ("elevated", "high") or dd == "warning"
    if ms == "high" or (gz == "high" and warning):
        ev = ["MODE_STRESS"] if ms == "high" else ["GAP_Z"]
        if dd == "warning":
            ev.append("DRAWDOWN")
        return {"evidence": ev,
                "reason_code": "MODE_REORG" if ms == "high"
                else "MARKET_INTEGRATION",
                "regime": "HALT_REQUEST" if dd == "warning" else "RISK_OFF",
                "gross_multiplier": 0.5}
    if warning:
        ev = ["DRAWDOWN"] if dd == "warning" else ["MODE_STRESS"]
        return {"evidence": ev, "reason_code": "RISK_ALARM",
                "regime": "NEUTRAL", "gross_multiplier": 0.75}
    if gz == "high":
        return {"evidence": ["GAP_Z"], "reason_code": "MARKET_INTEGRATION",
                "regime": "NEUTRAL", "gross_multiplier": 0.75}
    return {"evidence": ["BASE_GROSS"], "reason_code": "WEAK_EVIDENCE",
            "regime": "RISK_ON", "gross_multiplier": 1}


def _asset(r: Dict[str, Any]) -> Dict[str, Any]:
    sig = {k: r[k] for k in ("S_H", "S_C") if r[k] is not None}
    pos = [k for k, v in sig.items() if v >= 0.05]
    neg = [k for k, v in sig.items() if v <= -0.02]
    strong_neg = [k for k, v in sig.items() if v <= -0.10]
    mod_neg = [k for k, v in sig.items() if v <= -0.05]

    def dec(ev: List[str], reason: str, stance: str) -> Dict[str, Any]:
        return {"id": r["id"], "evidence": ev, "reason_code": reason,
                "stance": stance}

    if pos and neg:
        return dec(sorted(sig), "SIGNAL_CONFLICT", "HOLD")
    if r["RV_ALARM"] == "ON":
        return dec(["RV_ALARM"], "RISK_ALARM", "REDUCE")
    if r["LZ_EXP"] == "high":
        return dec(["LZ_EXP"], "MODE_REORG", "REDUCE")
    if strong_neg:
        return dec(strong_neg, "REVERSION", "EXIT")
    if mod_neg:
        return dec(mod_neg, "REVERSION", "REDUCE")
    if pos and r["RV_ALARM"] == "OFF" and r["LZ_EXP"] == "normal" \
            and r["ILLIQ"] != "high":
        reason = "CYCLE" if pos == ["S_C"] else "PERSISTENCE"
        return dec(pos, reason, "ADD")
    if r["ILLIQ"] == "high":
        return dec(["ILLIQ"], "ILLIQUIDITY", "REDUCE")
    return dec([], "WEAK_EVIDENCE", "ACCEPT")


class RuleBasedBackend:
    """Backend interface of services.local_llm, fully deterministic."""

    def __init__(self, latency_s: float = 0.0):
        self.latency_s = float(latency_s)
        self.calls = 0

    def fingerprint(self) -> str:
        return MOCK_FINGERPRINT

    def preload(self) -> None:
        return None

    def decide(self, user_text: str) -> Dict[str, Any]:
        p = parse_dynamic(user_text)
        g = _global(p)
        return {"global": g,
                "assets": [_asset(r) for r in sorted(p["rows"],
                                                     key=lambda r: r["id"])],
                "summary": (f"Decisione deterministica: regime {g['regime']}"
                            f", moltiplicatore {g['gross_multiplier']}.")}

    def generate_structured(self, messages, json_schema, *, seed: int,
                            max_tokens: int = 1500,
                            timeout_s: float = 180.0) -> LLMResult:
        self.calls += 1
        user = [m for m in messages if m["role"] == "user"][0]["content"]
        parsed = self.decide(user)
        raw = json.dumps(parsed, ensure_ascii=False)
        tele = {"latency_s": self.latency_s,
                "prompt_tokens": estimate_tokens(messages),
                "completion_tokens": math.ceil(len(raw) / 3),
                "prompt_hash": prompt_hash(messages),
                "options": {"seed": seed, "max_tokens": max_tokens},
                "finish_reason": "stop"}
        return LLMResult(raw, json.loads(raw), tele)


def parse_or_none(raw: str) -> Optional[Dict[str, Any]]:
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else None
    except json.JSONDecodeError:
        return None


# ── v2: the global and the chunk calls ───────────────────────────────────
MOCK_FINGERPRINT_V2 = "mock-rules-v2|mock"
GLOBAL_DECISION = "GLOBAL DECISION (fixed):"


def parse_assets_v2(text: str) -> Dict[str, Any]:
    """Rows of a v2 chunk prompt (same row format as v1)."""
    lines = text.splitlines()
    head = next(ln for ln in lines if ln.startswith(GLOBAL_DECISION))
    regime = re.search(r"REGIME=(\S+)", head).group(1)
    gm = float(re.search(r"GROSS_MULTIPLIER=(\S+)", head).group(1))
    start = next(i for i, ln in enumerate(lines) if ln.startswith("ASSETS"))
    rows = []
    for ln in lines[start + 1:]:
        if not ln.strip():
            continue
        c = ln.split("|")
        sh, _l1 = _labelled(c[4])
        sc, _l2 = _labelled(c[5])
        _lz, lz_label = _labelled(c[8])
        rows.append({"id": c[0], "S_H": sh, "S_C": sc,
                     "VOL_H": None if c[6] == "null" else float(c[6]),
                     "RV_ALARM": None if c[7] == "null" else c[7],
                     "LZ_EXP": lz_label, "ILLIQ": None if c[9] == "null"
                     else c[9]})
    return {"regime": regime, "gm": gm, "rows": rows}


class RuleBasedBackendV2(RuleBasedBackend):
    """Backend interface, deterministic, for the two v2 prompts."""

    def fingerprint(self) -> str:
        return MOCK_FINGERPRINT_V2

    def decide(self, user_text: str) -> Dict[str, Any]:
        if GLOBAL_DECISION in user_text:
            p = parse_assets_v2(user_text)
            return {"assets": [_asset(r) for r in sorted(
                p["rows"], key=lambda r: r["id"])]}
        p = parse_dynamic(user_text + "\nASSETS\n")
        g = _global(p)
        return {"global": g,
                "summary": (f"Decisione deterministica: regime "
                            f"{g['regime']}, moltiplicatore "
                            f"{g['gross_multiplier']}.")}
