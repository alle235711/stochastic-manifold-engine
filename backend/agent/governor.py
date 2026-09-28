"""
agent/governor.py — the Slow Loop: Elfo (local LLM) modulates book A into
book B (blueprint §3.4).
================================================================================
Flow: prompt -> fingerprint check -> preload -> call -> validation (schema +
semantic rules, ONE repair attempt listing the violations) -> translation
    w_B_i = g_LLM * m(stance_i) * w_A_i,   HOLD -> w_B_i = w_cur_i
    m: EXIT 0, REDUCE 0.5, ACCEPT 1, ADD 1.5
-> risk gate -> orders. Everything up to and including the gate runs on the
anonymous ids; de-anonymisation happens only after the gate
(gate_and_deanonymize).

Fallback — book B holds (w_B = w_cur) for the cycle and a risk_event is
emitted on: timeout, connection error, context too large, truncated prompt,
output still invalid after the repair, fingerprint different from the
pinned one. The epoch never changes here (a new fingerprint needs an
explicit re-pin from the CLI).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional

import numpy as np

from agent.anonymize import invert
from agent.prompt import (
    AssetView, BookView, GlobalView, build_messages, prompt_file_hash,
)
from agent.schema import build_schema, schema_errors, semantic_violations
from models.allocation.features import Feature
from models.allocation.risk_gate import GateLimits, run_gate
from services.local_llm import LLMError

STANCE_MULT: Dict[str, Optional[float]] = {
    "EXIT": 0.0, "REDUCE": 0.5, "HOLD": None, "ACCEPT": 1.0, "ADD": 1.5}


@dataclass(frozen=True)
class GovernorInputs:
    as_of: str
    tickers: List[str]
    id_map: Mapping[str, str]                          # ticker -> id
    features: Mapping[str, Mapping[str, Feature]]      # by ticker
    mode_stress: Feature
    gap_z: Feature
    clusters: Mapping[str, Optional[str]]              # by ticker
    w_cur: Mapping[str, float]                         # by ticker
    w_a: Mapping[str, float]                           # by ticker
    book: BookView
    cost_bps: float
    dd_warn: float

    def by_id(self, values: Mapping[str, Any]) -> Dict[str, Any]:
        return {self.id_map[t]: values[t] for t in self.tickers}

    def asset_views(self) -> List[AssetView]:
        return sorted((AssetView(self.id_map[t], self.clusters.get(t),
                                 float(self.w_cur[t]), float(self.w_a[t]),
                                 self.features[t])
                       for t in self.tickers), key=lambda a: a.id)

    def base_gross(self) -> float:
        return float(sum(self.w_a[t] for t in self.tickers))


@dataclass
class GovernorOutcome:
    ok: bool
    fallback: Optional[str]
    w_b_by_id: Dict[str, float]
    decision: Optional[Dict[str, Any]]
    attempts: List[Dict[str, Any]] = field(default_factory=list)
    risk_events: List[Dict[str, Any]] = field(default_factory=list)
    prompt_file_hash: str = ""
    fingerprint: Optional[str] = None


def repair_message(problems: List[str]) -> str:
    lines = "\n".join(f"- {p}" for p in problems)
    return ("Your previous JSON is invalid. Violations:\n" + lines +
            "\nReturn the corrected JSON only, matching the same schema.")


def _check(parsed, schema, inp: GovernorInputs) -> List[str]:
    if parsed is None:
        return ["output is not a JSON object"]
    errs = schema_errors(parsed, schema)
    if errs:
        return errs
    feats = inp.by_id(inp.features)
    viol = semantic_violations(parsed, feats, inp.mode_stress, inp.gap_z,
                               inp.book.dd_label)
    return [f"{v['scope']}: {v['rule']}: {v['message']}" for v in viol]


def translate(decision: Dict[str, Any], w_cur_by_id: Mapping[str, float],
              w_a_by_id: Mapping[str, float]) -> Dict[str, float]:
    g = float(decision["global"]["gross_multiplier"])
    out: Dict[str, float] = {}
    for a in decision["assets"]:
        m = STANCE_MULT[a["stance"]]
        i = a["id"]
        out[i] = float(w_cur_by_id[i]) if m is None \
            else g * m * float(w_a_by_id[i])
    return out


def run_governor(inp: GovernorInputs, backend: Any, *, seed: int,
                 pinned_fingerprint: Optional[str] = None,
                 max_tokens: int = 1500,
                 timeout_s: float = 180.0) -> GovernorOutcome:
    """Slow Loop up to w_B (anonymous ids); never raises on LLM failures."""
    views = inp.asset_views()
    ids = [a.id for a in views]
    w_cur = inp.by_id(inp.w_cur)
    hold = {i: float(w_cur[i]) for i in ids}
    messages = build_messages(
        views, inp.book, GlobalView(inp.mode_stress, inp.gap_z,
                                    inp.base_gross()),
        inp.cost_bps, inp.dd_warn)
    schema = build_schema(ids)
    out = GovernorOutcome(False, None, hold, None,
                          prompt_file_hash=prompt_file_hash())

    def fallback(reason: str, detail: Any = None) -> GovernorOutcome:
        out.fallback = reason
        out.w_b_by_id = dict(hold)
        out.risk_events.append({"kind": "llm_fallback", "subject": reason,
                                "detail": {"detail": str(detail)}})
        return out

    try:
        out.fingerprint = backend.fingerprint()
    except LLMError as exc:
        return fallback("unavailable", exc)
    if pinned_fingerprint and out.fingerprint != pinned_fingerprint:
        return fallback("fingerprint_mismatch",
                        f"{out.fingerprint} != {pinned_fingerprint}")
    convo = list(messages)
    for attempt in (1, 2):
        try:
            if attempt == 1:
                backend.preload()
            res = backend.generate_structured(
                convo, schema, seed=seed, max_tokens=max_tokens,
                timeout_s=timeout_s)
        except LLMError as exc:
            out.attempts.append({"attempt": attempt, "error": repr(exc)})
            return fallback(type(exc).__name__, exc)
        problems = _check(res.parsed, schema, inp)
        out.attempts.append({"attempt": attempt, "raw_text": res.raw_text,
                             "parsed": res.parsed, "valid": not problems,
                             "violations": problems,
                             "telemetry": res.telemetry})
        if not problems:
            out.ok = True
            out.decision = res.parsed
            out.w_b_by_id = translate(res.parsed, w_cur, inp.by_id(inp.w_a))
            return out
        convo = list(messages) + [
            {"role": "assistant", "content": res.raw_text},
            {"role": "user", "content": repair_message(problems)}]
    return fallback("invalid_output", out.attempts[-1]["violations"])


def gate_and_deanonymize(inp: GovernorInputs, w_b_by_id: Mapping[str, float],
                         held: Mapping[str, float],
                         prices: Mapping[str, float], nav: float,
                         sigma_by_ticker: np.ndarray,
                         spreads: Mapping[str, float],
                         adv_usd: Mapping[str, float],
                         commission_usd: float,
                         lim: GateLimits = GateLimits(),
                         drawdown: float = 0.0,
                         day_return: float = 0.0) -> Dict[str, Any]:
    """Risk gate on the anonymous ordering, then map back to tickers.

    sigma_by_ticker is the daily covariance in inp.tickers order.
    """
    ids = sorted(w_b_by_id)
    back = invert(dict(inp.id_map))
    order = [inp.tickers.index(back[i]) for i in ids]
    sig = np.asarray(sigma_by_ticker, dtype=float)[np.ix_(order, order)]
    col = [back[i] for i in ids]
    clusters = [inp.clusters.get(t) for t in col]
    if all(c is None for c in clusters):
        clusters = None
    res = run_gate(np.array([w_b_by_id[i] for i in ids]),
                   np.array([inp.w_cur[t] for t in col]),
                   np.array([held.get(t, 0.0) for t in col]),
                   np.array([prices[t] for t in col]), nav, sig, clusters,
                   np.array([spreads[t] for t in col]),
                   np.array([adv_usd[t] for t in col]), commission_usd, lim,
                   drawdown, day_return)
    per = {}
    for k, t in enumerate(col):
        per[t] = {"id": ids[k], "w_b": float(w_b_by_id[ids[k]]),
                  "w_final": float(res["w_final"][k]),
                  "shares": float(res["shares"][k]),
                  "order": float(res["orders"][k]),
                  "binding": res["binding"][k]}
    return {"per_ticker": per, "kill_switch": res["kill_switch"],
            "loss_day": res["loss_day"], "theta": res["theta"]}
