"""
test_predict_degenerato.py — POC / stress test for the Predictive Mathematics Engine
================================================================================
Pure-math validation of the 4 predictive modules + ParameterField builder.
NO NETWORK. Uses synthetic inputs + degraded / edge cases (zero volume,
3σ price spike, degraded geometry, zero volatility).

Run:  cd /app/backend && python test_predict_degenerato.py

Validates:
  * ParameterField: full mapping + degraded fallbacks (no NaN).
  * Fokker-Planck:  mass conservation (∫p·dx ≈ 1), positivity (p ≥ 0),
                    stability (finite), monotone CDF, sensible VaR / prob_up,
                    behaviour with jumps and zero volatility.
  * HJB:            finite value/policy grids, action ∈ {LONG,FLAT,SHORT},
                    confidence ∈ [0,1].
  * Heat kernel:    finite heat evolution, diffusion smooths (variance ↓),
                    cross-asset risk finite.
  * Holomorphic:    finite residue series + valid regime/type, robust to zero
                    volume and to a 3σ price spike.
"""

from __future__ import annotations

import sys
import math
import numpy as np
import pytest

from models.parameter_field import build_parameter_field, ParameterField
from models.fokker_planck import solve_fokker_planck
from models.hjb_solver import solve_hjb
from models.heat_kernel import build_correlation_graph, propagate_heat
from models.holomorphic import detect_singularity

PASS = "\033[92mPASS\033[0m"
FAIL = "\033[91mFAIL\033[0m"

_failures: list = []


def check(name: str, cond: bool, detail: str = "") -> None:
    status = PASS if cond else FAIL
    print(f"  [{status}] {name}" + (f"  — {detail}" if detail else ""))
    if not cond:
        _failures.append(name)


@pytest.fixture(scope="module")
def _fields():
    """Builds the (full, degraded) ParameterFields once; same call as main()."""
    return test_parameter_field()


@pytest.fixture
def field_full(_fields):
    return _fields[0]


@pytest.fixture
def field_degraded(_fields):
    return _fields[1]


@pytest.fixture(autouse=True)
def _fail_on_check():
    """check() only prints; under pytest a failed check must fail the test."""
    before = len(_failures)
    yield
    assert len(_failures) == before, f"failed checks: {_failures[before:]}"


def _dx(res):
    g = res["x_grid"]
    return g[1] - g[0]


def _mass(pdf, dx):
    return float(np.sum(pdf) * dx)


# ─────────────────────────────────────────────────────────────────────────────
def test_parameter_field():
    print("\n== ParameterField Builder ==")
    f = build_parameter_field(
        200.0,
        obstruction_index=0.6, convergence_score=0.25, max_beta1=3.0,
        affine_discriminant=0.4, lambda_max=2.5, n_signal=4,
    )
    check("full field not degraded", not f.degraded)
    check("lambda_j = 2.5*OI", abs(f.lambda_j - 2.5 * 0.6) < 1e-6, f"{f.lambda_j}")
    check("sigma_base = 0.15+0.3*conv", abs(f.sigma_base - (0.15 + 0.3 * 0.25)) < 1e-6, f"{f.sigma_base}")
    check("kappa = 1+2*beta1", abs(f.kappa - (1.0 + 2.0 * 3.0)) < 1e-6, f"{f.kappa}")
    check("all params finite", all(math.isfinite(v) for v in
          [f.lambda_j, f.sigma_base, f.kappa, f.theta, f.sigma_const]))
    check("theta within ±25% of price", 150.0 <= f.theta <= 250.0, f"{f.theta}")
    check("sigma_const finite & bounded", 0.05 <= f.sigma_const <= 1.5, f"{f.sigma_const}")

    # degraded: missing inputs -> safe fallbacks
    d = build_parameter_field(200.0, obstruction_index=None, convergence_score=None,
                              max_beta1=None, lambda_max=None, n_signal=None)
    check("degraded flagged", d.degraded)
    check("degraded fallbacks", abs(d.lambda_j - 0.05) < 1e-9 and abs(d.sigma_base - 0.20) < 1e-9
          and abs(d.kappa - 1.0) < 1e-9 and abs(d.theta - 200.0) < 1e-9)
    check("degraded mu(price)=0", abs(float(d.mu(200.0))) < 1e-9)

    # NaN injection must not propagate
    n = build_parameter_field(float("nan"), obstruction_index=0.5, convergence_score=0.2,
                              max_beta1=1.0, lambda_max=1.0, n_signal=2)
    check("NaN price -> degraded & finite", n.degraded and math.isfinite(n.theta))
    return f, d


# ─────────────────────────────────────────────────────────────────────────────
def test_fokker_planck(field_full, field_degraded):
    print("\n== Fokker-Planck PDE Solver (Chang-Cooper + Crank-Nicolson + Merton jump) ==")
    res = solve_fokker_planck(field_full, N=400)
    dx = _dx(res)
    for tag in ("pdf_t1", "pdf_t5", "pdf_t21"):
        pdf = np.array(res[tag])
        m = _mass(pdf, dx)
        check(f"{tag} mass≈1", abs(m - 1.0) < 1e-3, f"mass={m:.6f}")
        check(f"{tag} positivity (min≥-1e-9)", float(pdf.min()) >= -1e-9, f"min={pdf.min():.2e}")
        check(f"{tag} all finite", np.all(np.isfinite(pdf)))

    # CDF monotone (use t21)
    cdf = np.cumsum(np.array(res["pdf_t21"])) * dx
    check("t21 CDF monotone non-decreasing", bool(np.all(np.diff(cdf) >= -1e-9)))

    # diffusion spreads over time: var(t21) > var(t1)
    x = np.array(res["x_grid"])
    def _var(pdf):
        pdf = np.array(pdf)
        mean = np.sum(x * pdf) * dx
        return float(np.sum((x - mean) ** 2 * pdf) * dx)
    v1, v5, v21 = _var(res["pdf_t1"]), _var(res["pdf_t5"]), _var(res["pdf_t21"])
    check("variance grows with horizon", v21 > v5 > v1, f"v1={v1:.3f} v5={v5:.3f} v21={v21:.3f}")

    # sensible economics
    price = field_full.current_price
    check("E[price t21] within ±30%", 0.7 * price <= res["expected_price_t21"] <= 1.3 * price,
          f"{res['expected_price_t21']}")
    check("VaR95 t21 < expected", res["var_95_t21"] < res["expected_price_t21"])
    check("prob_up_t5 ∈ [0,1]", 0.0 <= res["prob_up_t5"] <= 1.0, f"{res['prob_up_t5']}")
    check("prob_up_t21 ∈ [0,1]", 0.0 <= res["prob_up_t21"] <= 1.0)

    # degraded field still solves cleanly
    resd = solve_fokker_planck(field_degraded, N=300)
    md = _mass(np.array(resd["pdf_t21"]), _dx(resd))
    check("degraded FP mass≈1", abs(md - 1.0) < 1e-3, f"mass={md:.6f}")
    check("degraded FP finite", np.all(np.isfinite(np.array(resd["pdf_t21"]))))

    # edge: zero volatility (tiny sigma) - should not blow up
    zero_vol = build_parameter_field(100.0, obstruction_index=0.0, convergence_score=0.0,
                                     max_beta1=0.0, affine_discriminant=0.0,
                                     lambda_max=0.0, n_signal=1)
    rz = solve_fokker_planck(zero_vol, N=300)
    check("low-vol FP mass≈1", abs(_mass(np.array(rz["pdf_t21"]), _dx(rz)) - 1.0) < 1e-3)
    check("low-vol FP finite", np.all(np.isfinite(np.array(rz["pdf_t21"]))))

    # edge: very high jump intensity (stress mass conservation under jumps)
    hi_jump = build_parameter_field(100.0, obstruction_index=1.0, convergence_score=0.5,
                                    max_beta1=5.0, affine_discriminant=1.0,
                                    lambda_max=4.0, n_signal=2)
    rj = solve_fokker_planck(hi_jump, N=400)
    check("high-jump FP mass≈1", abs(_mass(np.array(rj["pdf_t21"]), _dx(rj)) - 1.0) < 1e-3,
          f"lambda_j={hi_jump.lambda_j}")
    check("high-jump FP positivity", float(np.array(rj["pdf_t21"]).min()) >= -1e-9)


# ─────────────────────────────────────────────────────────────────────────────
def test_hjb(field_full, field_degraded):
    print("\n== Hamilton-Jacobi-Bellman Value Function ==")
    res = solve_hjb(field_full, gamma=2.0, N=300)
    check("action valid", res["optimal_action"] in {"LONG", "FLAT", "SHORT"}, res["optimal_action"])
    check("value finite", math.isfinite(res["value_at_current_price"]))
    check("value_grid finite", np.all(np.isfinite(np.array(res["value_grid"]))))
    check("policy ∈ {-1,0,1}", set(np.unique(res["policy_grid"])).issubset({-1, 0, 1}))
    check("confidence ∈ [0,1]", 0.0 <= res["confidence"] <= 1.0, f"{res['confidence']}")
    check("gamma echoed", abs(res["risk_aversion_used"] - 2.0) < 1e-6)

    # higher risk aversion -> fewer active (non-flat) grid points (more cautious)
    lo = solve_hjb(field_full, gamma=0.5, N=300)
    hi = solve_hjb(field_full, gamma=20.0, N=300)
    n_active_lo = int(np.count_nonzero(lo["policy_grid"]))
    n_active_hi = int(np.count_nonzero(hi["policy_grid"]))
    check("risk aversion reduces activity", n_active_hi <= n_active_lo,
          f"active lo={n_active_lo} hi={n_active_hi}")

    # degraded field (mu=0 everywhere) -> FLAT
    rd = solve_hjb(field_degraded, gamma=2.0, N=300)
    check("degraded HJB -> FLAT", rd["optimal_action"] == "FLAT", rd["optimal_action"])
    check("degraded HJB finite", np.all(np.isfinite(np.array(rd["value_grid"]))))


# ─────────────────────────────────────────────────────────────────────────────
def test_heat_kernel():
    print("\n== Heat Kernel Graph Propagator ==")
    rng = np.random.default_rng(7)
    n_assets = 8
    T = 120
    # build correlated returns: a common factor + idiosyncratic noise
    factor = rng.standard_normal(T)
    rets = np.zeros((T, n_assets))
    for i in range(n_assets):
        beta = 0.3 + 0.6 * (i / n_assets)
        rets[:, i] = beta * factor + 0.5 * rng.standard_normal(T)
    labels = [f"A{i}" for i in range(n_assets)]
    anchor = "A0"
    W = build_correlation_graph(rets, threshold=0.3)
    check("graph has edges", int(np.count_nonzero(W)) > 0, f"edges={int(np.count_nonzero(W))//2}")

    u0 = rng.uniform(0.2, 0.9, n_assets)
    res = propagate_heat(W, labels, anchor, u0)
    check("heat evolution per label", set(res["heat_evolution"].keys()) == set(labels))
    all_heat = np.array([res["heat_evolution"][l] for l in labels])
    check("heat finite", np.all(np.isfinite(all_heat)))
    check("heat non-negative", float(all_heat.min()) >= -1e-9)
    # heat diffusion reduces spatial variance across nodes over time
    var_t0 = float(np.var(all_heat[:, 0]))
    var_tend = float(np.var(all_heat[:, -1]))
    check("diffusion smooths (variance ↓)", var_tend <= var_t0 + 1e-9,
          f"var0={var_t0:.4f} varEnd={var_tend:.4f}")
    check("cross_asset_risk finite", math.isfinite(res["cross_asset_risk_score"]))
    check("lead_lag ranking present", len(res["lead_lag_ranking"]) == n_assets - 1)
    for d in res["lead_lag_ranking"]:
        check(f"lag finite ({d['ticker']})", math.isfinite(d["lag_estimate_days"])
              and d["direction"] in {"LEADS", "FOLLOWS"})
        break  # one representative check

    # degraded: disconnected graph (high threshold)
    Wd = build_correlation_graph(rng.standard_normal((60, 4)), threshold=0.99)
    rd = propagate_heat(Wd, ["X0", "X1", "X2", "X3"], "X0", np.full(4, 0.5))
    check("disconnected heat returns finite", math.isfinite(rd["cross_asset_risk_score"]))


# ─────────────────────────────────────────────────────────────────────────────
def test_holomorphic():
    print("\n== Holomorphic Singularity Detector ==")
    rng = np.random.default_rng(3)
    n = 252
    # trending series with positive drift
    prices = 100.0 * np.exp(np.cumsum(0.0008 + 0.01 * rng.standard_normal(n)))
    volumes = np.abs(1e6 * (1.0 + 0.3 * rng.standard_normal(n))) + 1e4
    eig = sorted(np.abs(rng.standard_normal(20) * 2.0 + 1.0), reverse=True)

    res = detect_singularity(prices, volumes, eigenvalues=eig)
    check("residue series non-empty", len(res["residue_series"]) > 0)
    check("residue finite", all(math.isfinite(v) for v in res["residue_series"]))
    check("winding int", isinstance(res["winding_number"], int))
    check("type valid", res["singularity_type"] in
          {"REGULAR", "POLE", "TOPOLOGICAL_BREAK", "ESSENTIAL_SINGULARITY"}, res["singularity_type"])
    check("regime valid", res["regime"] in {"TRENDING", "MEAN_REVERTING", "CHAOTIC"}, res["regime"])
    check("sing prob ∈ [0,1]", 0.0 <= res["singularity_probability"] <= 1.0)
    check("disk radius finite", math.isfinite(res["disk_radius"]))
    check("zeta finite", math.isfinite(res["zeta_score"]), f"{res['zeta_score']}")
    check("break flag bool", isinstance(res["structural_break_alert"], bool))

    # edge: 3σ price spike injected
    spiked = prices.copy()
    spiked[150] *= 1.30  # ~30% spike
    rs = detect_singularity(spiked, volumes, eigenvalues=eig)
    check("spike: residue series finite", all(math.isfinite(v) for v in rs["residue_series"]))
    check("spike: type valid", rs["singularity_type"] in
          {"REGULAR", "POLE", "TOPOLOGICAL_BREAK", "ESSENTIAL_SINGULARITY"})

    # edge: zero volume (all zeros) must not crash / produce NaN
    rz = detect_singularity(prices, np.zeros(n), eigenvalues=eig)
    check("zero-volume finite residue", all(math.isfinite(v) for v in rz["residue_series"]))
    check("zero-volume finite zeta", math.isfinite(rz["zeta_score"]))

    # edge: no eigenvalues -> zeta defaults to 1.0
    rn = detect_singularity(prices, volumes, eigenvalues=None)
    check("no-eigs zeta=1.0 default", abs(rn["zeta_score"] - 1.0) < 1e-9, f"{rn['zeta_score']}")


# ─────────────────────────────────────────────────────────────────────────────
def main():
    print("=" * 70)
    print("PREDICTIVE MATHEMATICS ENGINE — CORE POC / DEGRADED STRESS TEST")
    print("=" * 70)
    f_full, f_degraded = test_parameter_field()
    test_fokker_planck(f_full, f_degraded)
    test_hjb(f_full, f_degraded)
    test_heat_kernel()
    test_holomorphic()

    print("\n" + "=" * 70)
    if _failures:
        print(f"RESULT: {FAIL} — {len(_failures)} check(s) failed:")
        for n in _failures:
            print(f"   - {n}")
        sys.exit(1)
    print(f"RESULT: {PASS} — all core POC checks passed.")
    sys.exit(0)


if __name__ == "__main__":
    main()
