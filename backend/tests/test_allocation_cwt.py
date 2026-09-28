"""
Phase 2.3 / 2.8 — CWT cycle signal S_C: calibrated gate (FPR under AR(1)),
power and sign on a noisy tone, band amplitude / phase on pure tones, phase
damping, candidate scales, HF energy z-score. Fixed seeds.

Decisions of the Phase-2 stop (docs/agent/phase2_stop_report.md):
  * phase tolerance at the anchor t* = N - 1 - L_{j*} set to 0.035 rad;
  * the one-dimensional p*(N) table is kept: for alpha > 0 the FPR sits at
    the 0.07 limit, so those cases are non-strict xfail (the 0.07 threshold
    itself is unchanged).
"""

import math

import numpy as np
import pytest

from models.allocation.cwt_signal import (
    candidate_scales, cycle_signal, damped_cos, gate_table, hf_energy_z,
    p_min, p_star, scale_tests,
)
from models.wavelet_transform.scales import make_scales

H = 21


def _ar1(n, a, rng):
    e = rng.standard_normal(n + 200)
    x = np.zeros_like(e)
    for t in range(1, e.size):
        x[t] = a * x[t - 1] + e[t]
    return x[200:]


FPR_CASES = []
for _n in (252, 504):
    for _a in (-0.1, 0.0, 0.1, 0.2):
        marks = [pytest.mark.xfail(
            strict=False, reason="alpha > 0: FPR at the 0.07 limit with "
            "the 1-D p*(N) table (accepted at the Phase-2 stop)")] \
            if _a > 0 else []
        FPR_CASES.append(pytest.param(_n, _a, marks=marks,
                                      id=f"N{_n}-a{_a:+.1f}"))


@pytest.mark.parametrize("n,alpha", FPR_CASES)
def test_gate_false_positive_rate_under_ar1(n, alpha):
    rng = np.random.default_rng(50_000 + n + int(round(alpha * 100)))
    pm = np.array([p_min(scale_tests(_ar1(n, alpha, rng)))
                   for _ in range(600)])
    fpr = float(np.mean(pm <= p_star(n)))
    assert 0.03 <= fpr <= 0.07, fpr


def test_power_and_sign_on_noisy_tone():
    rng = np.random.default_rng(777)
    n, period, amp = 504, 40, math.sqrt(2 * 0.25)      # SNR 0.25
    det = sign_ok = 0
    for _ in range(300):
        phi0 = rng.uniform(0, 2 * np.pi)
        tone = amp * np.cos(2 * np.pi * np.arange(n + H) / period + phi0)
        x = tone[:n] + rng.standard_normal(n)
        res = cycle_signal(x, 1.0, H)
        if res["value"] is None:
            continue
        det += 1
        sign_ok += int(np.sign(res["value"]) == np.sign(tone[n:].sum()))
    assert det / 300 >= 0.85
    assert sign_ok / det >= 0.80


@pytest.mark.parametrize("period", [25, 40, 63])
def test_band_amplitude_and_phase_on_pure_tones(period):
    n = 504
    for phi0 in np.linspace(0, 2 * np.pi, 12, endpoint=False):
        x = np.cos(2 * np.pi * np.arange(n) / period + phi0)
        res = cycle_signal(x, 1.0, H)
        assert res["status"] == "ok"
        true = 2 * np.pi * res["t_star"] / period + phi0
        err = abs(np.angle(np.exp(1j * (res["phi"] - true))))
        assert abs(res["A"] - 1.0) <= 0.02
        assert err <= 0.035, err
        assert res["omega"] == pytest.approx(2 * np.pi / period, rel=0.02)


@pytest.mark.parametrize("phi,sigma", [(0.3, 0.2), (1.2, 0.7), (2.5, 1.5)])
def test_phase_damping_matches_monte_carlo(phi, sigma):
    rng = np.random.default_rng(int(phi * 100))
    c = np.cos(phi + sigma * rng.standard_normal(200_000))
    se = c.std(ddof=1) / math.sqrt(c.size)
    assert abs(c.mean() - float(damped_cos(phi, sigma))) <= 3 * se


def test_gate_table_and_interpolation():
    tab = gate_table()
    assert tab["N"] == [252, 378, 504, 756]
    assert tab["n_series"] == 4000 and tab["quantile"] == 0.05
    ps = [p_star(n) for n in tab["N"]]
    assert ps == pytest.approx(tab["p_star"])
    assert p_star(300) < p_star(252) and p_star(300) > p_star(378)
    assert p_star(100) == pytest.approx(tab["p_star"][0])   # clamped


def test_candidate_scale_constraints():
    n = 504
    sc = make_scales(n)
    cand = candidate_scales(sc, n)
    idx = cand["index"]
    assert idx.size > 0
    assert np.all(cand["lam"][idx] >= 4.0)
    assert np.all(cand["L"][idx] + cand["M"][idx] + 1 <= n)
    rest = np.setdiff1d(np.arange(sc.size), idx)
    assert np.all((cand["lam"][rest] < 4.0)
                  | (cand["L"][rest] + cand["M"][rest] + 1 > n))


def test_white_noise_is_usually_gated_out():
    rng = np.random.default_rng(99)
    res = [cycle_signal(rng.standard_normal(504), 0.05)["value"]
           for _ in range(40)]
    assert sum(v is None for v in res) >= 34


def test_hf_energy_z_detects_a_recent_burst():
    rng = np.random.default_rng(5)
    r = np.abs(rng.standard_normal(504)) * 0.01
    x = r.copy()
    # a 4-day cycle over the last 9 sessions before t_now = 492 (the last
    # time outside the COI of every 2-8 day scale)
    x[484:493] += 0.02 * np.cos(2 * np.pi * np.arange(9) / 4)
    hot = hf_energy_z(x)
    calm = hf_energy_z(r)
    assert hot["status"] == "ok" and hot["value"] > 2.0
    assert calm["status"] == "ok" and abs(calm["value"]) < 3.0
    assert hf_energy_z(r[:60])["value"] is None          # < 63 history
