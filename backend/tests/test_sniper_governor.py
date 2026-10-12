"""Intraday Sniper: book S governor (mock backend), prompt anonymity and
schema."""

import json
import re
from datetime import timedelta

import pandas as pd
import pytest

from agent.config import file_sha256
from agent.sniper.clock import utc
from agent.sniper.data import StoreBarProvider
from agent.sniper.features import (
    MARKET_KEYS, PAYLOAD_KEYS, compute_market_payload, decision_payload,
)
from agent.sniper.governor import (
    ACTIONS, REASON_CODES, build_messages, build_schema, prompt_file_hash,
    prompt_path, run_sniper,
)
from agent.sniper.store import SniperStore
from services.local_llm import estimate_tokens
from sniper_helpers import FakeBackend, populate, sniper_cfg

CFG = sniper_cfg()
NOW = utc("2025-11-25 15:03")
CLOSE = utc("2025-11-25 21:00")


def payload(**over):
    m = {k: 0.5 for k in MARKET_KEYS}
    m.update({"wv_status": "ok", "qd_status": "ok", "wv_ridge_age": 34,
              "wv_shock_age": 3, "wv_b28_age": 11, "qd_n_assets": 11})
    m.update(over)
    p = decision_payload(m, "FLAT", 10, True, 0.52)
    p.update({k: v for k, v in over.items() if k.startswith("st_")})
    return p


def run(be, p=None, **kw):
    return run_sniper(CFG, p or payload(), be, now=kw.get("now", NOW),
                      close_utc=CLOSE, preload=kw.get("preload", False))


# ── outcomes ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("action,target", [("BUY", "LONG"), ("SELL", "FLAT"),
                                           ("FLAT", "FLAT")])
def test_valid_actions_map_to_long_flat_targets(action, target):
    be = FakeBackend(action=action)
    out = run(be)
    assert out.ok and out.target == target and out.action == action
    assert out.call["valid"] and out.call["telemetry"]["fingerprint"] == \
        "fp-test"


@pytest.mark.parametrize("mode,reason", [
    ("timeout", "LLMUnavailable"), ("invalid_json", "invalid_output"),
    ("schema", "invalid_output"), ("down", "unavailable")])
def test_failures_fall_back_without_retry(mode, reason):
    be = FakeBackend(mode)
    out = run(be)
    assert not out.ok and out.fallback == reason and out.target is None
    assert len(be.calls) <= 1                      # never a second call
    assert out.call["valid"] is False and out.call["violations"]


def test_evidence_rules():
    for ev in (["qd_gap_rel", "wv_ar1", "qd_fidelity", "wv_b28_z"],
               ["not_a_key"], ["wv_ar1", "wv_ar1"]):
        out = run(FakeBackend(evidence=ev))
        assert out.fallback == "invalid_output", ev
    out = run(FakeBackend(evidence=["wv_b28_z"]), payload(wv_b28_z=None))
    assert out.fallback == "invalid_output"
    assert "null" in out.call["violations"][0]
    assert run(FakeBackend(evidence=[])).ok


def test_buy_is_invalid_when_entries_are_blocked():
    out = run(FakeBackend(action="BUY"), payload(st_entry_allowed=False))
    assert out.fallback == "invalid_output"
    assert run(FakeBackend(action="FLAT"),
               payload(st_entry_allowed=False)).ok


def test_pinned_fingerprint_mismatch_falls_back():
    cfg = sniper_cfg(**{"llm.pinned_fingerprint": "other"})
    be = FakeBackend()
    out = run_sniper(cfg, payload(), be, now=NOW, close_utc=CLOSE)
    assert out.fallback == "fingerprint_mismatch" and not be.calls


def test_no_llm_call_after_the_close():
    be = FakeBackend()
    out = run(be, now=utc("2025-11-25 21:03"))
    assert out.fallback == "after_close" and not be.calls


def test_call_parameters_and_preload():
    be = FakeBackend()
    run(be, preload=True)
    c = be.calls[0]
    assert (c["seed"], c["max_tokens"], c["timeout_s"]) == (20260928, 150,
                                                            120.0)
    assert be.preloads == 1


# ── schema and prompt ────────────────────────────────────────────────────
def test_schema_is_strict_and_closed():
    s = build_schema()
    assert s["additionalProperties"] is False
    assert s["required"] == ["action", "reason_code", "evidence"]
    assert s["properties"]["action"]["enum"] == list(ACTIONS)
    assert s["properties"]["reason_code"]["enum"] == list(REASON_CODES)
    ev = s["properties"]["evidence"]
    assert ev["maxItems"] == 3 and ev["items"]["enum"] == list(PAYLOAD_KEYS)


def test_prompt_documents_long_flat_and_feature_ages():
    text = prompt_path(CFG).read_text()
    assert "BUY = be LONG" in text and "SELL and FLAT" in text
    assert "_age" in text and "two-sided" in text
    assert prompt_file_hash(CFG) == file_sha256(prompt_path(CFG))


def test_prompt_is_anonymous_and_short(tmp_path):
    """Real payload of real-looking prices: no ticker, date, time or price
    reaches the model."""
    names = ["AAPL", "MSFT", "GOOGL", "AMZN", "META", "NVDA"]
    st = SniperStore(tmp_path / "s.db")
    from sniper_helpers import SESSIONS
    b5 = populate(st, SESSIONS[:7], tickers=names)
    t = utc(pd.Timestamp(f"{SESSIONS[6]} 11:00").tz_localize(
        "America/New_York"))
    mp = compute_market_payload(StoreBarProvider(st, timedelta(minutes=3)),
                                CFG, "AAPL", names[1:], t,
                                t + pd.Timedelta(minutes=3))
    p = decision_payload(mp.features, "LONG", 18, True, 0.51)
    msgs = build_messages(CFG, p)
    text = json.dumps(msgs)
    for n in names:
        assert n not in text
    assert not re.search(r"20\d\d-\d\d-\d\d", text)
    assert not re.search(r"\b\d{1,2}:\d\d\b", text)
    prices = set()
    for df in b5.values():
        for c in ("Open", "High", "Low", "Close"):
            for v in df[c].to_numpy()[-400:]:
                prices.update({f"{v:.2f}", f"{v:.4f}"})
    user = msgs[1]["content"]
    nums = re.findall(r"-?\d+\.\d+", user)
    assert not prices & set(nums)
    assert all(abs(float(x)) < 50 for x in nums)
    assert estimate_tokens(msgs) < 1000
    assert user.count("\n") == len(PAYLOAD_KEYS)
