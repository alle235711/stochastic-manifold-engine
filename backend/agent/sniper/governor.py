"""
agent/sniper/governor.py — book S: one structured call of the local Elfo
model per decision bar (design §7; agent/governor.py is not modified).
================================================================================
Flow (same validation chain as agent/governor.py): guard after the session
close -> fingerprint (recorded; binding only if pinned) -> preload on the
first call of the session -> generate_structured(temperature 0, fixed seed,
max_tokens, per-call timeout) -> JSON object -> strict schema -> semantic
rules. NO repair attempt (approval 4): an invalid output, a timeout, a
connection error, a context guard or a fingerprint mismatch is an immediate
fallback, and S keeps its current position.

Action semantics (approval 6): S is long/flat. BUY = target LONG; SELL and
FLAT = target FLAT; repeating the current position means no trade.

Anonymity: the prompt is the static file agent/prompts/sniper_prompt.md plus
the payload as `key: value` lines (normalised values only).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from agent.config import file_sha256
from agent.schema import schema_errors
from agent.sniper.clock import utc
from agent.sniper.config import backend_path
from agent.sniper.features import PAYLOAD_KEYS
from services.local_llm import LLMError, estimate_tokens, prompt_hash

ACTIONS = ("BUY", "SELL", "FLAT")
REASON_CODES = ("COHERENT_CYCLE", "STABLE_REGIME", "SHOCK_RISK",
                "REGIME_TRANSITION", "MEAN_REVERSION", "COST_NOT_COVERED",
                "SESSION_END", "WEAK_EVIDENCE")
TARGET = {"BUY": "LONG", "SELL": "FLAT", "FLAT": "FLAT"}
MAX_EVIDENCE = 3


def prompt_path(cfg) -> Path:
    return backend_path(cfg.llm.prompt_file)


def prompt_file_hash(cfg) -> str:
    return file_sha256(prompt_path(cfg))


def build_schema() -> Dict[str, Any]:
    return {"type": "object", "additionalProperties": False,
            "required": ["action", "reason_code", "evidence"],
            "properties": {
                "action": {"type": "string", "enum": list(ACTIONS)},
                "reason_code": {"type": "string",
                                "enum": list(REASON_CODES)},
                "evidence": {"type": "array", "maxItems": MAX_EVIDENCE,
                             "uniqueItems": True,
                             "items": {"type": "string",
                                       "enum": list(PAYLOAD_KEYS)}}}}


def _value(v: Any) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def build_messages(cfg, payload: Mapping[str, Any]) -> List[Dict[str, str]]:
    static = prompt_path(cfg).read_text().rstrip("\n")
    lines = "\n".join(f"{k}: {_value(payload[k])}" for k in PAYLOAD_KEYS)
    return [{"role": "system", "content": static},
            {"role": "user", "content": "PAYLOAD\n" + lines}]


def semantic_violations(parsed: Mapping[str, Any],
                        payload: Mapping[str, Any]) -> List[str]:
    out = []
    for k in parsed["evidence"]:
        if payload.get(k) is None:
            out.append(f"evidence: {k} is null")
    if parsed["action"] == "BUY" and payload.get("st_entry_allowed") is \
            False:
        out.append("action: BUY while st_entry_allowed is false")
    return out


@dataclass
class SniperOutcome:
    ok: bool
    fallback: Optional[str]
    action: Optional[str] = None
    target: Optional[str] = None           # None -> keep the position
    reason_code: Optional[str] = None
    evidence: List[str] = field(default_factory=list)
    call: Optional[Dict[str, Any]] = None  # row of llm_calls
    fingerprint: Optional[str] = None
    latency_s: float = 0.0


def run_sniper(cfg, payload: Mapping[str, Any], backend: Any, *, now,
               close_utc, preload: bool = False) -> SniperOutcome:
    """One decision of book S; never raises on LLM failures."""
    t0 = time.perf_counter()
    messages = build_messages(cfg, payload)
    ph = prompt_hash(messages)
    base = {"prompt_hash": ph, "prompt_file_hash": prompt_file_hash(cfg),
            "estimated_tokens": estimate_tokens(messages)}
    out = SniperOutcome(False, None)

    def fallback(reason: str, detail: Any = None,
                 telemetry: Optional[Dict[str, Any]] = None,
                 raw: Optional[str] = None, parsed: Any = None,
                 violations: Optional[List[str]] = None) -> SniperOutcome:
        out.fallback = reason
        out.latency_s = time.perf_counter() - t0
        out.call = {"prompt_hash": ph, "raw_text": raw, "parsed": parsed,
                    "valid": False,
                    "violations": violations or [f"{reason}: {detail}"],
                    "telemetry": {**base, **(telemetry or {}),
                                  "fallback": reason,
                                  "fingerprint": out.fingerprint,
                                  "wall_s": out.latency_s}}
        return out

    if utc(now) >= utc(close_utc):
        return fallback("after_close", "no LLM call after the close")
    try:
        out.fingerprint = backend.fingerprint()
    except LLMError as exc:
        return fallback("unavailable", exc)
    pinned = cfg.llm.pinned_fingerprint
    if pinned and out.fingerprint != pinned:
        return fallback("fingerprint_mismatch",
                        f"{out.fingerprint} != {pinned}")
    try:
        if preload:
            backend.preload()
        res = backend.generate_structured(
            messages, build_schema(), seed=cfg.llm.seed,
            max_tokens=cfg.llm.max_tokens, timeout_s=cfg.llm.read_timeout_s)
    except LLMError as exc:
        return fallback(type(exc).__name__, exc)
    tel = dict(res.telemetry or {})
    if res.parsed is None:
        return fallback("invalid_output", "output is not a JSON object",
                        tel, res.raw_text, None,
                        ["output is not a JSON object"])
    problems = schema_errors(res.parsed, build_schema()) or \
        semantic_violations(res.parsed, payload)
    if problems:
        return fallback("invalid_output", problems, tel, res.raw_text,
                        res.parsed, problems)
    out.ok = True
    out.action = res.parsed["action"]
    out.target = TARGET[out.action]
    out.reason_code = res.parsed["reason_code"]
    out.evidence = list(res.parsed["evidence"])
    out.latency_s = time.perf_counter() - t0
    out.call = {"prompt_hash": ph, "raw_text": res.raw_text,
                "parsed": res.parsed, "valid": True, "violations": [],
                "telemetry": {**base, **tel, "fingerprint": out.fingerprint,
                              "wall_s": out.latency_s}}
    return out
