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


# ── v2: the Elfo interface of the v2 cycle ───────────────────────────────
@dataclass(frozen=True)
class ElfoRequest:
    inputs: GovernorInputs              # v1 view: features, w_cur, w_A ...
    excluded: Dict[str, str]            # ticker -> protective_exit|cooldown


@dataclass
class ElfoOutcome:
    ok: bool
    fallback: Optional[str]
    g: float
    stances: Dict[str, Dict[str, Any]]  # ticker -> stance, reason, evidence
    global_decision: Optional[Dict[str, Any]] = None
    summary: Optional[str] = None
    calls: List[Dict[str, Any]] = field(default_factory=list)
    risk_events: List[Dict[str, Any]] = field(default_factory=list)
    fingerprint: Optional[str] = None
    interrupted: bool = False           # stop set between two LLM calls


def accept_all(req: ElfoRequest) -> ElfoOutcome:
    """Placeholder Elfo (tests): ACCEPT every eligible asset, g = 1."""
    st = {}
    for t in req.inputs.tickers:
        if t in req.excluded:
            st[t] = {"stance": "OVERRIDE", "reason_code": req.excluded[t],
                     "evidence": [], "source": "override"}
        else:
            st[t] = {"stance": "ACCEPT", "reason_code": "WEAK_EVIDENCE",
                     "evidence": [], "source": "elfo"}
    glob = {"regime": "NEUTRAL", "gross_multiplier": 1.0}
    return ElfoOutcome(True, None, 1.0, st, glob, "placeholder",
                       fingerprint="accept-all")


# ── v2: global call + per-chunk calls (ADR-05, blueprint v2 §4.2) ─────────
class _Interrupted(Exception):
    """The stop event was set before an LLM call (run_governor_v2 only)."""


def _call_v2(backend, messages, schema, check, call_id: str, *, seed: int,
             max_tokens: int, timeout_s: float, calls: List[Dict[str, Any]],
             stop=None):
    """One call with at most one repair; (parsed | None, failure reason).
    `stop` is checked before every call (the repair included)."""
    from agent.schema import schema_errors
    from services.local_llm import prompt_hash as _ph
    convo = list(messages)
    for attempt in (1, 2):
        if stop is not None and stop.is_set():
            raise _Interrupted(call_id)
        try:
            res = backend.generate_structured(
                convo, schema, seed=seed, max_tokens=max_tokens,
                timeout_s=timeout_s)
        except LLMError as exc:
            calls.append({"call": call_id, "attempt": attempt,
                          "error": repr(exc), "valid": False,
                          "violations": [repr(exc)],
                          "prompt_hash": _ph(convo)})
            return None, type(exc).__name__
        if res.parsed is None:
            problems = ["output is not a JSON object"]
        else:
            problems = schema_errors(res.parsed, schema) or \
                [f"{v['scope']}: {v['rule']}: {v['message']}"
                 for v in check(res.parsed)]
        calls.append({"call": call_id, "attempt": attempt,
                      "raw_text": res.raw_text, "parsed": res.parsed,
                      "valid": not problems, "violations": problems,
                      "telemetry": res.telemetry,
                      "prompt_hash": _ph(convo)})
        if not problems:
            return res.parsed, None
        convo = list(messages) + [
            {"role": "assistant", "content": res.raw_text},
            {"role": "user", "content": repair_message(problems)}]
    return None, "invalid_output"


def run_governor_v2(req: ElfoRequest, backend: Any, *, seed: int,
                    chunk_size: int = 20,
                    pinned_fingerprint: Optional[str] = None,
                    max_tokens: int = 1500,
                    timeout_s: float = 180.0,
                    stop=None) -> ElfoOutcome:
    """Elfo v2 on anonymous ids: one global call (regime, gross
    multiplier), then ceil(N_eligible / chunk_size) chunk calls with the
    global decision as a fixed fact, chunks formed in anonymous-id order.
    Assets in protective exit or cooldown are excluded and recorded as
    deterministic overrides. Fallbacks: global failure -> NEUTRAL, gross 1,
    every eligible asset HOLD; chunk failure -> HOLD for that chunk. Never
    raises on LLM failures. With `stop` set before any LLM call the outcome
    is `interrupted` (no decision: the cycle redoes the whole step)."""
    from agent.prompt import (
        asset_messages_v2, cross_section, global_messages_v2,
    )
    from agent.schema import (
        asset_violations, build_assets_schema, build_global_schema,
        global_violations,
    )
    inp = req.inputs
    back = invert(dict(inp.id_map))
    views = inp.asset_views()
    excl_ids = {inp.id_map[t] for t in req.excluded}
    eligible = [v for v in views if v.id not in excl_ids]
    stances: Dict[str, Dict[str, Any]] = {
        t: {"stance": "OVERRIDE", "reason_code": k, "evidence": [],
            "source": "override"} for t, k in req.excluded.items()}
    calls: List[Dict[str, Any]] = []
    events: List[Dict[str, Any]] = []

    def hold(rows, why: str) -> None:
        for a in rows:
            stances[back[a.id]] = {"stance": "HOLD", "reason_code": None,
                                   "evidence": [], "source": "fallback",
                                   "fallback": why}

    def global_fallback(reason: str, detail: Any = None,
                        fp: Optional[str] = None) -> ElfoOutcome:
        hold(eligible, reason)
        events.append({"kind": "llm_fallback", "subject": f"global:{reason}",
                       "detail": {"detail": str(detail)}})
        return ElfoOutcome(False, f"global:{reason}", 1.0, stances,
                           {"regime": "NEUTRAL", "gross_multiplier": 1.0,
                            "fallback": True}, None, calls, events, fp)

    try:
        fp = backend.fingerprint()
    except LLMError as exc:
        return global_fallback("unavailable", exc)
    if pinned_fingerprint and fp != pinned_fingerprint:
        return global_fallback("fingerprint_mismatch",
                               f"{fp} != {pinned_fingerprint}", fp)
    try:
        backend.preload()
    except LLMError as exc:
        return global_fallback(type(exc).__name__, exc, fp)
    try:
        cs = cross_section(eligible, len(excl_ids))
        msgs = global_messages_v2(inp.book, GlobalView(inp.mode_stress,
                                                       inp.gap_z,
                                                       inp.base_gross()),
                                  cs, inp.dd_warn)
        parsed, why = _call_v2(
            backend, msgs, build_global_schema(),
            lambda p: global_violations(p, inp.mode_stress, inp.gap_z,
                                        inp.book.dd_label),
            "global", seed=seed, max_tokens=max_tokens, timeout_s=timeout_s,
            calls=calls, stop=stop)
        if parsed is None:
            return global_fallback(why, calls[-1].get("violations"), fp)
        glob = parsed["global"]
        g = float(glob["gross_multiplier"])
        feats = inp.by_id(inp.features)
        failed = []
        for ci in range(0, len(eligible), chunk_size):
            chunk = eligible[ci:ci + chunk_size]
            cid = f"c{ci // chunk_size + 1:02d}"
            ids = [a.id for a in chunk]
            sub = {i: feats[i] for i in ids}

            def check(p, s=sub):
                return asset_violations(p, s)
            parsed_c, why_c = _call_v2(
                backend, asset_messages_v2(chunk, glob["regime"], g,
                                           inp.cost_bps),
                build_assets_schema(ids), check, cid, seed=seed,
                max_tokens=max_tokens, timeout_s=timeout_s, calls=calls,
                stop=stop)
            if parsed_c is None:
                hold(chunk, why_c)
                failed.append(cid)
                events.append({"kind": "llm_fallback",
                               "subject": f"{cid}:{why_c}",
                               "detail": {"ids": ids}})
                continue
            for a in parsed_c["assets"]:
                stances[back[a["id"]]] = {
                    "stance": a["stance"], "reason_code": a["reason_code"],
                    "evidence": a["evidence"], "source": "elfo"}
        return ElfoOutcome(not failed, ("chunks:" + ",".join(failed)) if failed
                           else None, g, stances,
                           {**glob, "cross_section": cs.__dict__},
                           parsed.get("summary"), calls, events, fp)
    except _Interrupted:                # no decision: the step is redone
        return ElfoOutcome(False, "interrupted", 1.0, stances, None, None,
                           calls, events, fp, interrupted=True)


def elfo_v2(backend: Any, cfg: Any, stop=None):
    """The Elfo callable of CycleDepsV2 for a backend and a v2 config;
    `stop` (threading.Event) is checked before every LLM call."""
    def run(req: ElfoRequest) -> ElfoOutcome:
        return run_governor_v2(
            req, backend, seed=cfg.llm.seed, chunk_size=cfg.llm.chunk_size,
            pinned_fingerprint=cfg.llm.pinned_fingerprint,
            max_tokens=cfg.llm.max_tokens,
            timeout_s=cfg.llm.read_timeout_s, stop=stop)
    return run
