"""Intraday Sniper: rule S0 and its calibration (pure)."""

import inspect

import numpy as np
import pandas as pd
import pytest

from agent.sniper import rules
from agent.sniper.calibrate import split_sessions
from agent.sniper.rules import FLAT, LONG, s0_decide
from agent.sniper.store import SniperStore
from sniper_helpers import SESSIONS, TARGET, populate

TH = {"shock": 0.8, "gap": 0.2}


def f(shock=0.5, gap=0.5, wv="ok", qd="ok", frac=0.5):
    return {"wv_status": wv, "qd_status": qd, "wv_shock_pctile": shock,
            "wv_shock_frac": frac, "qd_gap_pctile": gap}


def test_risk_flags_and_degraded_models():
    assert rules.risk_flags(f(0.8, 0.5), TH) == (True, False)
    assert rules.risk_flags(f(0.5, 0.2), TH) == (False, True)
    assert rules.risk_flags(f(0.9, 0.1, wv="degraded"), TH) == (False, True)
    assert rules.risk_flags(f(0.9, 0.1, "degraded", "degraded"), TH) == \
        (False, False)
    assert rules.risk_flags({"wv_status": "ok", "qd_status": "ok",
                             "wv_shock_pctile": None,
                             "qd_gap_pctile": None}, TH) == (False, False)


def test_no_significant_scale_is_never_a_shock():
    """Ties at zero intensity: a high percentile alone is not a shock."""
    assert rules.risk_flags(f(0.95, frac=0.0), TH) == (False, False)
    assert rules.risk_flags(f(0.95, frac=None), TH) == (False, False)
    assert rules.risk_flags(f(0.95, frac=0.5), TH) == (True, False)


def test_first_decision_enters_unless_risk():
    assert s0_decide(f(), TH, FLAT, True, [], 2).target == LONG
    d = s0_decide(f(0.95), TH, FLAT, True, [], 2)
    assert d.target == FLAT and d.reason_code == "RISK_SHOCK"
    assert d.evidence == ["wv_shock_pctile"]


def test_exit_is_immediate_on_shock_or_gap():
    assert s0_decide(f(0.9), TH, LONG, False, [False], 2).target == FLAT
    d = s0_decide(f(gap=0.1), TH, LONG, False, [False], 2)
    assert d.target == FLAT and d.reason_code == "RISK_GAP"
    d = s0_decide(f(0.9, 0.1), TH, LONG, False, [False], 2)
    assert d.reason_code == "RISK_SHOCK_GAP"
    assert s0_decide(f(), TH, LONG, False, [True], 2).target == LONG


def test_reentry_needs_two_clear_bars():
    d = s0_decide(f(), TH, FLAT, False, [True], 2)
    assert d.target == FLAT and d.reason_code == "AWAIT_CONFIRM"
    assert s0_decide(f(), TH, FLAT, False, [None], 2).target == FLAT
    assert s0_decide(f(), TH, FLAT, False, [False], 2).target == LONG
    assert s0_decide(f(), TH, FLAT, False, [False, True], 3).target == FLAT
    assert s0_decide(f(), TH, FLAT, False, [False, False], 3).target == LONG


def test_both_models_degraded_behaves_like_bh():
    g = f(wv="degraded", qd="degraded")
    assert s0_decide(g, TH, FLAT, True, [], 2).target == LONG
    assert s0_decide(g, TH, LONG, False, [False], 2).target == LONG


def test_calibration_uses_feature_quantiles_only():
    rng = np.random.default_rng(1)
    feats = [f(float(a), float(b)) for a, b in rng.uniform(size=(200, 2))]
    th = rules.calibrate_thresholds(feats, 0.9, 0.1)
    assert th["shock"] == pytest.approx(np.quantile(
        [x["wv_shock_pctile"] for x in feats], 0.9), abs=1e-6)
    assert th["gap"] == pytest.approx(np.quantile(
        [x["qd_gap_pctile"] for x in feats], 0.1), abs=1e-6)
    # no P&L, price or return input in the calibration API
    params = set(inspect.signature(rules.calibrate_thresholds).parameters)
    assert params == {"features", "q_shock", "q_gap", "min_obs"}
    with pytest.raises(ValueError):
        rules.calibrate_thresholds(feats[:10], 0.9, 0.1)


def test_cs_spread_median_within_sessions_and_floor(tmp_path):
    st = SniperStore(tmp_path / "s.db")
    populate(st, SESSIONS[:3])
    bars = st.bars(TARGET, "15m")
    sp = rules.cs_spread_median(bars, 1.0)
    assert sp["n"] == 3 * 25                       # 25 pairs per session
    assert sp["spread"] >= 1e-4
    hi = rules.cs_spread_median(bars, 500.0)
    assert hi["spread"] == 0.05 and hi["floored"]
    empty = rules.cs_spread_median(bars.iloc[:0], 1.0)
    assert empty["spread"] == 1e-4 and empty["floored"]


def test_split_sessions_is_disjoint_and_ordered():
    s = [f"d{i:02d}" for i in range(60)]
    sp = split_sessions(s, 10, 15)
    assert sp["warmup"] == s[:10] and sp["calibration"] == s[10:25]
    assert sp["evaluation"] == s[25:]
    assert max(sp["calibration"]) < min(sp["evaluation"])


def test_calibration_version_depends_on_inputs():
    a = rules.calibration_version("X", "15m", ["a", "b"], {"shock": 1},
                                  1e-4)
    b = rules.calibration_version("X", "15m", ["a", "b"], {"shock": 2},
                                  1e-4)
    assert a != b and a.startswith("s0-X-b-")
    assert pd.Series([a]).str.len().iloc[0] < 40
