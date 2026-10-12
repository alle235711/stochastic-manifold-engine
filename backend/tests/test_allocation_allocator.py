"""
Phase 2.6 / 2.8 — allocator (books C and A) and the data gate.
"""

import numpy as np
import pytest

from models.allocation.allocator import (
    AllocatorParams, combined_signal, core_weights, data_gate,
    gross_exposure, propose, tilt,
)
from models.allocation.features import (
    DISABLED, FAILED, NOT_SIGNIFICANT, Feature, missing,
)

P = AllocatorParams()


def _feats(vol, s_h=None, s_c=None, rv=0.0, nu=0.0, lz=1.0, hf=0.0,
           illiq=8.0):
    def opt(name, v, unit="z/21d", status=NOT_SIGNIFICANT):
        return missing(name, unit, status) if v is None else \
            Feature(name, v, unit)
    return {"VOL_H": opt("VOL_H", vol, "fraction", FAILED),
            "S_H": opt("S_H", s_h), "S_C": opt("S_C", s_c),
            "RV_ALARM": Feature("RV_ALARM", rv, "flag"),
            "NU_TOP": Feature("NU_TOP", nu, "flag"),
            "LZ_EXP": Feature("LZ_EXP", lz, "ratio"),
            "HF_Z": Feature("HF_Z", hf, "z"),
            "ILLIQ": Feature("ILLIQ", illiq, "bps")}


def _glob(gap=None, s_qd=None):
    g = {}
    g["GAP_Z"] = missing("GAP_Z", "z", DISABLED) if gap is None \
        else Feature("GAP_Z", gap, "z")
    g["MODE_STRESS"] = missing("MODE_STRESS", "p", FAILED) if s_qd is None \
        else Feature("MODE_STRESS", s_qd, "p")
    return g


def _universe(rng, n=16):
    tick = [f"T{i:02d}" for i in range(n)]
    vol = rng.uniform(0.03, 0.2, n)
    return tick, vol


def test_neutral_proposal_equals_core():
    rng = np.random.default_rng(0)
    tick, vol = _universe(rng)
    per = {t: _feats(v, s_h=0.0, s_c=None) for t, v in zip(tick, vol)}
    out = propose(tick, per, _glob(gap=0.5, s_qd=0.0), P)
    core = np.array([out["w_C"][t] for t in tick])
    np.testing.assert_allclose(core, (1 / vol) / np.sum(1 / vol), rtol=1e-12)
    np.testing.assert_allclose([out["w_A"][t] for t in tick], core,
                               rtol=1e-12)
    assert out["g"] == 1.0
    assert sum(out["w_hat"].values()) == pytest.approx(1.0, abs=1e-12)


def test_tilt_normalised_and_haircuts_only_reduce():
    rng = np.random.default_rng(1)
    for _ in range(200):
        tick, vol = _universe(rng, int(rng.integers(3, 17)))
        per = {t: _feats(v, s_h=float(rng.normal(0, 0.1)),
                         s_c=float(rng.normal(0, 0.1))
                         if rng.random() < 0.3 else None,
                         rv=float(rng.random() < 0.2),
                         nu=float(rng.random() < 0.2),
                         lz=float(rng.uniform(0, 4)),
                         hf=float(rng.normal(0, 2)))
               for t, v in zip(tick, vol)}
        out = propose(tick, per, _glob(gap=float(rng.normal(0, 2)),
                                       s_qd=float(rng.uniform(0, 1))), P)
        w_hat = np.array([out["w_hat"][t] for t in tick])
        w_a = np.array([out["w_A"][t] for t in tick])
        r = np.array([out["haircut"][t] for t in tick])
        assert w_hat.sum() == pytest.approx(1.0, abs=1e-12)
        assert np.all(r <= 1.0) and np.all(r > 0)
        assert np.all(w_a <= out["g"] * w_hat + 1e-15)
        assert P.g_min <= out["g"] <= 1.0
        assert w_a.sum() <= 1.0 + 1e-12


def test_permutation_equivariance():
    rng = np.random.default_rng(2)
    tick, vol = _universe(rng)
    per = {t: _feats(v, s_h=float(rng.normal(0, 0.05)),
                     rv=float(rng.random() < 0.3))
           for t, v in zip(tick, vol)}
    g = _glob(gap=1.7, s_qd=0.1)
    base = propose(tick, per, g, P)
    perm = list(rng.permutation(tick))
    other = propose(perm, {t: per[t] for t in perm}, g, P)
    for key in ("w_C", "w_hat", "w_A", "signal", "haircut"):
        for t in tick:
            assert other[key][t] == pytest.approx(base[key][t], rel=1e-12)


def test_none_handling():
    s, flag = combined_signal(None, None, 1.0, 0.5)
    assert s == 0.0 and flag
    s, flag = combined_signal(None, 0.2, 1.0, 0.5)
    assert s == pytest.approx(0.1) and not flag
    w = core_weights([0.1, None, 0.2, float("nan"), -0.1])
    assert w[1] == 0 and w[3] == 0 and w[4] == 0
    assert w.sum() == pytest.approx(1.0)
    assert np.all(tilt(np.array([0.5, 0.5]), np.array([10.0, -10.0]), 0.5,
                       0.1) == pytest.approx([0.75, 0.25]))


def test_gross_exposure_formula():
    assert gross_exposure(None, None, 0.25, 0.5, 0.25) == 1.0
    assert gross_exposure(0.8, 0.0, 0.25, 0.5, 0.25) == 1.0
    assert gross_exposure(3.0, None, 0.25, 0.5, 0.25) == pytest.approx(0.5)
    assert gross_exposure(None, 0.6, 0.25, 0.5, 0.25) == pytest.approx(0.7)
    assert gross_exposure(9.0, 1.0, 0.25, 0.5, 0.25) == 0.25


def test_data_gate():
    rng = np.random.default_rng(3)
    tick, vol = _universe(rng)
    per = {t: _feats(v, s_h=0.01) for t, v in zip(tick, vol)}
    g = _glob(gap=None, s_qd=0.0)                      # GAP_Z disabled
    ok = data_gate(per, g, "2026-09-25", "2026-09-25")
    assert ok["ok"] and ok["n_expected"] == 16 * 5 + 1
    assert not data_gate(per, g, "2026-09-24", "2026-09-25")["ok"]
    assert data_gate(per, g, None, "2026-09-25")["reason"] == "stale_data"
    bad = dict(per)
    for t in tick[:6]:                                  # 6 * 5 = 30 None
        bad[t] = _feats(None, s_h=None)
        bad[t]["RV_ALARM"] = missing("RV_ALARM", "flag", FAILED)
        bad[t]["LZ_EXP"] = missing("LZ_EXP", "ratio", FAILED)
        bad[t]["ILLIQ"] = missing("ILLIQ", "bps", FAILED)
    res = data_gate(bad, g, "2026-09-25", "2026-09-25")
    assert res["n_none"] == 30 and not res["ok"]        # 30/81 > 1/3
    few = dict(per)
    few[tick[0]] = _feats(None, s_h=None)               # 2 None
    assert data_gate(few, g, "2026-09-25", "2026-09-25")["ok"]
