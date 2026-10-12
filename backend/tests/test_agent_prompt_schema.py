"""
Phase 3.3 — Elfo prompt (verbatim file, static prefix, dynamic block) and the
decision schema with its semantic validator.
"""

import copy
import json
import re

import jsonschema
import pytest

from agent.prompt import (
    PROMPT_PATH, AssetView, BookView, GlobalView, asset_row, build_messages,
    fmt_sig, prompt_file_hash, split_prompt,
)
from agent.schema import (
    ASSET_ORDER, GLOBAL_ORDER, TOP_ORDER, build_schema, raw_key_order_ok,
    schema_errors, semantic_violations,
)
from models.allocation.features import Feature, missing

PROMPT_SHA256 = \
    "ccc2d07ee19c9dd4b093a6983f26dc81f341221f55b2a88ad1730b6402d7ba72"


def _feats(sh=0.041, sh_label="weak", tag="persist", sc=None, rv=0.0,
           lz=1.27, lz_label="normal", il="low"):
    f = {"S_H": missing("S_H", "z", "failed") if sh is None else
         Feature("S_H", sh, "z", label=sh_label, tag=tag),
         "S_C": missing("S_C", "z", "not_significant") if sc is None else
         Feature("S_C", sc, "z", label="moderate"),
         "VOL_H": Feature("VOL_H", 0.0842, "f"),
         "RV_ALARM": missing("RV_ALARM", "flag", "failed") if rv is None
         else Feature("RV_ALARM", rv, "flag",
                      label="ON" if rv else "OFF"),
         "LZ_EXP": missing("LZ_EXP", "r", "failed") if lz is None else
         Feature("LZ_EXP", lz, "r", label=lz_label),
         "ILLIQ": Feature("ILLIQ", 8.0, "bps", label=il)}
    return f


BOOK = BookView(1.0312, 0.25, 0.012, "ok", 3)
GLOB = GlobalView(Feature("MODE_STRESS", 0.004, "p", label="low"),
                  missing("GAP_Z", "z", "unavailable"), 0.71)


def test_prompt_file_is_frozen_and_split():
    assert prompt_file_hash() == PROMPT_SHA256
    static, dynamic = split_prompt()
    assert static.startswith(
        "[STATIC — identical on every call · elfo_system v1]")
    assert dynamic.startswith("[DYNAMIC — appended per call]")
    text = PROMPT_PATH.read_text()
    assert set(re.findall(r"\{\{(\w+)\}\}", text)) == {
        "DD_WARN", "COST_BPS", "NAV_IDX", "CASH_W", "DD", "DD_LABEL", "N",
        "MS", "MS_LABEL", "GZ", "GZ_LABEL", "G", "ASSET_TABLE"}
    for phrase in ("P1 Capital preservation.", "P5 Consistency.",
                   '"summary": at most 60 words, written in Italian.'):
        assert phrase in static


def test_example_row_matches_the_specification():
    row = asset_row(AssetView("A07", "C2", 0.062, 0.071, _feats()))
    assert row == "A07|C2|0.062|0.071|+0.041(weak,persist)|null|0.084|OFF|" \
                  "1.3(normal)|low"


def test_messages_static_prefix_identical_and_no_placeholders():
    a = [AssetView("A02", None, 0.0, 0.05, _feats(sh=None)),
         AssetView("A01", "C1", 0.06, 0.06, _feats(sh=0.0, tag="neutral"))]
    m1 = build_messages(a, BOOK, GLOB, 58, 0.10)
    m2 = build_messages(a[:1], BookView(0.9, 0.5, 0.2, "warning", 0), GLOB,
                        58, 0.10)
    assert m1[0] == m2[0] and m1[0]["role"] == "system"
    assert "about 58 bps" in m1[0]["content"]
    assert "warning (above 10%)" in m1[0]["content"]
    user = m1[1]["content"]
    assert "{{" not in user and "{{" not in m1[0]["content"]
    rows = user.splitlines()[-2:]
    assert rows[0].startswith("A01|C1|0.060|0.060|0(none)|")
    assert rows[1].startswith("A02|null|0.000|0.050|null|null|")
    assert "GAP_Z=null" in user and "MODE_STRESS=0.0040(low)" in user


def test_no_names_dates_or_prices_reach_the_prompt():
    from agent.governor import GovernorInputs
    tick = ["SPY", "AAPL", "TQQQ"]
    inp = GovernorInputs("2026-09-25", tick, {"SPY": "A02", "AAPL": "A03",
                                              "TQQQ": "A01"},
                         {t: _feats() for t in tick}, GLOB.mode_stress,
                         GLOB.gap_z, {t: "C1" for t in tick},
                         {t: 0.05 for t in tick}, {t: 0.06 for t in tick},
                         BOOK, 58, 0.10)
    msgs = build_messages(inp.asset_views(), BOOK, GLOB, 58, 0.10)
    blob = json.dumps(msgs)
    for bad in tick + ["2026", "09-25"]:
        assert bad not in blob


@pytest.mark.parametrize("x,sig,signed,out", [
    (0.041, 2, True, "+0.041"), (-0.0412, 2, True, "-0.041"),
    (1.27, 2, False, "1.3"), (0.00004, 2, False, "0.000040"),
    (12.3, 2, False, "12"), (0, 2, True, "0"), (1.0312, 3, False, "1.03")])
def test_fmt_sig(x, sig, signed, out):
    assert fmt_sig(x, sig, signed) == out


IDS = ["A01", "A02", "A03"]


def _decision(**over):
    d = {"global": {"evidence": ["BASE_GROSS"], "reason_code":
                    "WEAK_EVIDENCE", "regime": "RISK_ON",
                    "gross_multiplier": 1},
         "assets": [{"id": i, "evidence": [], "reason_code": "WEAK_EVIDENCE",
                     "stance": "ACCEPT"} for i in IDS],
         "summary": "ok"}
    d.update(over)
    return d


def test_schema_structure():
    s = build_schema(list(reversed(IDS)))
    jsonschema.Draft202012Validator.check_schema(s)
    assert list(s["properties"]) == TOP_ORDER
    assert list(s["properties"]["global"]["properties"]) == GLOBAL_ORDER
    item = s["properties"]["assets"]["items"]
    assert list(item["properties"]) == ASSET_ORDER
    assert item["properties"]["id"]["enum"] == IDS
    assert s["properties"]["assets"]["minItems"] == 3 == \
        s["properties"]["assets"]["maxItems"]
    assert s["properties"]["summary"]["maxLength"] == 600
    for node in (s, s["properties"]["global"], item):
        assert node["additionalProperties"] is False
    assert schema_errors(_decision(), s) == []
    bad = _decision()
    bad["global"]["gross_multiplier"] = 0.6
    bad["extra"] = 1
    assert len(schema_errors(bad, s)) == 2


FEATS = {"A01": _feats(sh=0.07, sh_label="moderate"),
         "A02": _feats(sh=None, rv=1.0),
         "A03": _feats(sh=0.012, sh_label="none", lz=None)}
LOW = Feature("MODE_STRESS", 0.01, "p", label="low")
HIGH = Feature("MODE_STRESS", 0.7, "p", label="high")
GZN = Feature("GAP_Z", 0.3, "z", label="normal")
GZH = Feature("GAP_Z", 2.5, "z", label="high")


def _rules(d, ms=LOW, gz=GZN, dd="ok"):
    return {(v["scope"], v["rule"])
            for v in semantic_violations(d, FEATS, ms, gz, dd)}


def test_validator_accepts_a_compliant_decision():
    d = _decision()
    d["assets"][0].update(evidence=["S_H"], stance="ADD",
                          reason_code="PERSISTENCE")
    assert _rules(d) == set()


def test_validator_rules():
    d = _decision()
    d["assets"][1]["id"] = "A01"                     # A01 twice, A02 missing
    assert {("A01", "ids"), ("A02", "ids")} <= _rules(d)
    d = _decision()
    d["assets"][1]["evidence"] = ["S_H"]             # S_H is null for A02
    d["global"]["evidence"] = ["GAP_Z"]
    assert {("A02", "null_evidence")} <= _rules(d)
    gz_null = missing("GAP_Z", "z", "unavailable")
    assert ("global", "null_evidence") in _rules(d, gz=gz_null)
    assert ("global", "P1") in _rules(_decision(), ms=HIGH)
    ok_p1 = _decision()
    ok_p1["global"].update(regime="RISK_OFF", gross_multiplier=0.5)
    assert ("global", "P1") not in _rules(ok_p1, ms=HIGH)
    assert ("global", "P1") in _rules(_decision(), gz=GZH, dd="warning")
    assert ("global", "P1") not in _rules(_decision(), gz=GZH, dd="ok")
    halt = copy.deepcopy(ok_p1)
    halt["global"]["regime"] = "HALT_REQUEST"
    assert ("global", "HALT") in _rules(halt, ms=HIGH, dd="ok")
    assert ("global", "HALT") not in _rules(halt, ms=HIGH, dd="warning")
    p2 = _decision()
    p2["assets"][0].update(evidence=["S_H", "VOL_H"], stance="ADD")
    assert ("A01", "P2") in _rules(p2)
    p3 = _decision()
    p3["assets"][2].update(evidence=["S_H"], stance="ADD")   # weak, LZ null
    p3["assets"][1].update(evidence=[], stance="ADD")        # RV on, no sig
    r = _rules(p3)
    assert ("A03", "P3") in r and ("A02", "P3") in r and ("A02", "P2") in r


def test_raw_key_order():
    good = json.dumps(_decision())
    assert raw_key_order_ok(good)
    d = _decision()
    d["assets"][0] = {"stance": "ACCEPT", "id": "A01", "evidence": [],
                      "reason_code": "WEAK_EVIDENCE"}
    assert not raw_key_order_ok(json.dumps(d))
    assert not raw_key_order_ok("not json")
