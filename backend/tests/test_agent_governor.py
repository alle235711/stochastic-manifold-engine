"""
Phase 3.4 — governor: translation of the stances, single repair attempt,
HOLD fallback on every failure (timeout, connection, context, truncation,
invalid output, fingerprint mismatch), gate then de-anonymisation.
"""

import json

import numpy as np
import pytest

from agent.anonymize import id_mapping, invert
from agent.eval.mock_backend import (
    MOCK_FINGERPRINT, RuleBasedBackend, parse_or_none,
)
from agent.governor import (
    GovernorInputs, gate_and_deanonymize, run_governor, translate,
)
from agent.prompt import BookView
from models.allocation.features import Feature, missing
from models.allocation.risk_gate import GateLimits, in_k
from services.local_llm import (
    ContextTooLarge, LLMResult, LLMTruncated, LLMUnavailable,
)

TICK = ["SPY", "QQQ", "AAPL", "MSFT"]


def _f(sh=0.0, rv=0.0, lz=1.0):
    return {"S_H": Feature("S_H", sh, "z", label="moderate" if sh >= 0.05
                           else "none", tag="persist"),
            "S_C": missing("S_C", "z", "not_significant"),
            "VOL_H": Feature("VOL_H", 0.08, "f"),
            "RV_ALARM": Feature("RV_ALARM", rv, "flag",
                                label="ON" if rv else "OFF"),
            "LZ_EXP": Feature("LZ_EXP", lz, "r", label="normal"),
            "ILLIQ": Feature("ILLIQ", 8.0, "bps", label="low")}


def _inputs(seed=5):
    feats = {"SPY": _f(sh=0.08), "QQQ": _f(rv=1.0), "AAPL": _f(),
             "MSFT": _f(sh=-0.12)}
    return GovernorInputs(
        "2026-09-25", TICK, id_mapping(TICK, seed), feats,
        Feature("MODE_STRESS", 0.01, "p", label="low"),
        Feature("GAP_Z", 0.2, "z", label="normal"),
        {t: "C1" for t in TICK}, {"SPY": 0.05, "QQQ": 0.06, "AAPL": 0.04,
                                  "MSFT": 0.05},
        {t: 0.06 for t in TICK}, BookView(1.0, 0.8, 0.01, "ok", 2), 58,
        0.10)


class Scripted(RuleBasedBackend):
    """Rule backend whose answers can be replaced or made to fail."""

    def __init__(self, script=(), fp=MOCK_FINGERPRINT, fp_error=None):
        super().__init__()
        self.script = list(script)
        self.fp = fp
        self.fp_error = fp_error
        self.seen = []

    def fingerprint(self):
        if self.fp_error:
            raise self.fp_error
        return self.fp

    def generate_structured(self, messages, json_schema, **kw):
        self.seen.append(messages)
        if self.script:
            item = self.script.pop(0)
            if isinstance(item, Exception):
                raise item
            if item is not None:
                return LLMResult(item, parse_or_none(item),
                                 {"latency_s": 0.0})
        return super().generate_structured(messages, json_schema, **kw)


def test_success_translates_stances():
    inp = _inputs()
    out = run_governor(inp, Scripted(), seed=1)
    assert out.ok and out.fallback is None and len(out.attempts) == 1
    st = {a["id"]: a["stance"] for a in out.decision["assets"]}
    idm = inp.id_map
    assert st[idm["SPY"]] == "ADD" and st[idm["QQQ"]] == "REDUCE"
    assert st[idm["MSFT"]] == "EXIT" and st[idm["AAPL"]] == "ACCEPT"
    g = out.decision["global"]["gross_multiplier"]
    assert out.w_b_by_id[idm["SPY"]] == pytest.approx(g * 1.5 * 0.06)
    assert out.w_b_by_id[idm["QQQ"]] == pytest.approx(g * 0.5 * 0.06)
    assert out.w_b_by_id[idm["MSFT"]] == 0.0


def test_hold_keeps_current_weight():
    d = {"global": {"gross_multiplier": 0.5},
         "assets": [{"id": "A01", "stance": "HOLD"},
                    {"id": "A02", "stance": "ACCEPT"}]}
    w = translate(d, {"A01": 0.07, "A02": 0.02}, {"A01": 0.1, "A02": 0.1})
    assert w == {"A01": 0.07, "A02": 0.05}


def test_single_repair_attempt_succeeds():
    b = Scripted(script=["{not json"])
    out = run_governor(_inputs(), b, seed=1)
    assert out.ok and len(out.attempts) == 2
    assert not out.attempts[0]["valid"] and out.attempts[1]["valid"]
    repair = b.seen[1]
    assert repair[-2] == {"role": "assistant", "content": "{not json"}
    assert "Violations" in repair[-1]["content"]


def test_invalid_twice_forces_hold():
    inp = _inputs()
    bad = json.dumps({"global": {}, "assets": [], "summary": ""})
    out = run_governor(inp, Scripted(script=[bad, bad]), seed=1)
    assert not out.ok and out.fallback == "invalid_output"
    assert out.w_b_by_id == inp.by_id(inp.w_cur)
    assert out.risk_events[0]["kind"] == "llm_fallback"
    assert len(out.attempts) == 2


def test_rule_violation_is_repaired_or_held():
    inp = _inputs()
    b = RuleBasedBackend()
    good = b.decide(_prompt_user(inp))
    for a in good["assets"]:
        a.update(stance="ADD", evidence=["VOL_H"])        # P2/P3 violations
    raw = json.dumps(good)
    out = run_governor(inp, Scripted(script=[raw, raw]), seed=1)
    assert out.fallback == "invalid_output"
    assert any("P2" in v for v in out.attempts[0]["violations"])


def _prompt_user(inp):
    from agent.prompt import GlobalView, build_messages
    return build_messages(inp.asset_views(), inp.book,
                          GlobalView(inp.mode_stress, inp.gap_z,
                                     inp.base_gross()),
                          inp.cost_bps, inp.dd_warn)[1]["content"]


@pytest.mark.parametrize("exc,reason", [
    (LLMUnavailable("timeout"), "LLMUnavailable"),
    (LLMUnavailable("connection error"), "LLMUnavailable"),
    (ContextTooLarge("big"), "ContextTooLarge"),
    (LLMTruncated("cut"), "LLMTruncated")])
def test_failures_fall_back_to_hold(exc, reason):
    inp = _inputs()
    out = run_governor(inp, Scripted(script=[exc]), seed=1)
    assert out.fallback == reason and not out.ok
    assert out.w_b_by_id == inp.by_id(inp.w_cur)
    assert out.risk_events[0]["subject"] == reason


def test_fingerprint_mismatch_holds_without_calling():
    b = Scripted(fp="other|ollama-0.9")
    out = run_governor(_inputs(), b, seed=1,
                       pinned_fingerprint=MOCK_FINGERPRINT)
    assert out.fallback == "fingerprint_mismatch" and b.seen == []
    b2 = Scripted(fp_error=LLMUnavailable("down"))
    assert run_governor(_inputs(), b2, seed=1).fallback == "unavailable"


def test_default_timeout_passed_to_backend():
    seen = {}

    class Spy(RuleBasedBackend):
        def generate_structured(self, messages, json_schema, **kw):
            seen.update(kw)
            return super().generate_structured(messages, json_schema, **kw)
    run_governor(_inputs(), Spy(), seed=3)
    assert seen["timeout_s"] == 180.0 and seen["max_tokens"] == 1500
    assert seen["seed"] == 3


def test_gate_then_deanonymize_is_order_free():
    rng = np.random.default_rng(0)
    corr = np.full((4, 4), 0.3) + 0.7 * np.eye(4)
    sig = np.outer([0.01, 0.012, 0.015, 0.02], [0.01, 0.012, 0.015, 0.02])
    sigma = sig * corr
    prices = {"SPY": 400.0, "QQQ": 500.0, "AAPL": 200.0, "MSFT": 420.0}
    res = []
    for seed in (1, 2):
        inp = _inputs(seed)
        w_b = {inp.id_map[t]: w for t, w in zip(
            TICK, rng.uniform(0.02, 0.2, 4))} if seed == 1 else \
            {inp.id_map[t]: res[0]["per_ticker"][t]["w_b"] for t in TICK}
        res.append(gate_and_deanonymize(
            inp, w_b, {t: 0.0 for t in TICK}, prices, 50_000.0, sigma,
            {t: 0.001 for t in TICK}, {t: 1e9 for t in TICK}, 3.4))
    for t in TICK:
        assert res[0]["per_ticker"][t]["shares"] == \
            res[1]["per_ticker"][t]["shares"]
        assert res[0]["per_ticker"][t]["id"] == _inputs(1).id_map[t]
    w = np.array([res[0]["per_ticker"][t]["w_final"] for t in TICK])
    assert in_k(w, np.full(4, 0.10), ["C1"] * 4, GateLimits(), sigma)
    assert invert(_inputs(1).id_map)[res[0]["per_ticker"]["SPY"]["id"]] \
        == "SPY"
