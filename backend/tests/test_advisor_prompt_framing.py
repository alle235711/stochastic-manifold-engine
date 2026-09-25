"""
Tests for the sandbox_backtest framing fix in ADVISOR_SYSTEM_INSTRUCTION
(services/quant_agent.py) and the new FIXED_SCREENING_QUERY
(automation/auto_screener.py).

Pure string-content assertions — no Gemini call, no network.
"""

from __future__ import annotations

from services.quant_agent import ADVISOR_SYSTEM_INSTRUCTION
from automation.auto_screener import FIXED_SCREENING_QUERY


def test_system_prompt_explains_the_backtest_strategy_mismatch():
    instr = ADVISOR_SYSTEM_INSTRUCTION
    assert "DAILY-" in instr and "REBALANCING" in instr
    assert "STRUCTURALLY DIFFERENT" in instr
    assert "swing trade" in instr.lower()


def test_system_prompt_says_backtest_must_never_be_decisive():
    instr = ADVISOR_SYSTEM_INSTRUCTION
    assert "NEVER be the decisive reason to discard a swing setup" in instr


def test_system_prompt_lists_legitimate_discard_reasons():
    instr = ADVISOR_SYSTEM_INSTRUCTION
    assert "dispersion_label" in instr
    assert "legitimate, sufficient" in instr
    assert "you do not need the backtest to" in instr.lower() or "you do not need the backtest" in instr


def test_system_prompt_no_longer_has_old_unqualified_always_reference():
    instr = ADVISOR_SYSTEM_INSTRUCTION
    # The old mandate told the model to ALWAYS reference sandbox_backtest and
    # treat it as THE realism anchor against every other module, with no
    # qualification about strategy mismatch — that exact framing must be gone.
    assert "ALWAYS\n  reference them explicitly" not in instr
    assert "treat it as the realism anchor against the" not in instr


def test_system_prompt_keeps_the_concentration_flag_caveat():
    instr = ADVISOR_SYSTEM_INSTRUCTION
    assert "return_concentration_flag = HIGH" in instr
    assert "top5_pct_of_return" in instr


def test_system_prompt_keeps_the_commission_paragraph_untouched():
    instr = ADVISOR_SYSTEM_INSTRUCTION
    assert "`sandbox_backtest.commission_per_trade_eur` is the ACTUAL flat per-order" in instr


def test_fixed_screening_query_contains_required_phrases():
    q = FIXED_SCREENING_QUERY.lower()
    for phrase in ["dislocation hunter", "kaplan-meier", "value-trap", "fineco",
                   "mean-reversion", "limite", "take-profit", "invalidazione"]:
        assert phrase in q, f"missing required phrase: {phrase!r}"


def test_fixed_screening_query_mentions_both_verdicts():
    q = FIXED_SCREENING_QUERY
    assert "INTERESSANTE" in q
    assert "DA SCARTARE" in q
