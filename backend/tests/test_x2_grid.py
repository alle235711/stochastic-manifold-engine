# flake8: noqa: E501
"""Tests of the grid extension of models/x2/sim.py (docs/research/X2_2027_GRID.md): the parameters added after X2_2027
(floor, floor_protected, return_arrays) must leave every original number bit-identical. Synthetic data only."""

import numpy as np
import pytest

from models.x2.sim import Policy, gbm_paths, simulate

# Computed with the simulator BEFORE the parameters were added (gbm_paths(0.4, 0.17, 1500, 252, 252, seed 123);
# 'three' on the first 300 paths). The new code must reproduce them exactly.
GOLDEN = {  # noqa: E501
    "const": {"p_target": 0.14466666666666667, "p_below_half": 0.4673333333333333, "p_ruin": 0.0006666666666666666, "median_W": 0.5594054447884147, "mean_W": 1.4260872023426916, "mean_maxdd": 0.7967855467037379, "mean_turnover": 152.36515128566526, "mean_orders": 252.992, "mean_leverage_active": 7.739749137280428, "share_bars_capped": 0.0},
    "lock": {"p_target": 0.4086666666666667, "p_below_half": 0.584, "p_ruin": 0.446, "median_W": 0.044199208786776974, "mean_W": 1.089584207646802, "mean_maxdd": 0.7831295472785763, "mean_turnover": 154.56049729113536, "mean_orders": 119.79666666666667, "mean_leverage_active": 17.839482668597636, "share_bars_capped": 0.09141023347347706},
    "lock_fee": {"p_target": 0.402, "p_below_half": 0.5906666666666667, "p_ruin": 0.5166666666666667, "median_W": 0.007841892662312413, "mean_W": 1.0535078947537684, "mean_maxdd": 0.7829237040668601, "mean_turnover": 92.61019830030482, "mean_orders": 21.685333333333332, "mean_leverage_active": 17.84902950317192, "share_bars_capped": 0.08917891871112484},
    "browne": {"p_target": 0.42133333333333334, "p_below_half": 0.4533333333333333, "p_ruin": 0.18066666666666667, "median_W": 0.9240330216578496, "mean_W": 1.206815198499706, "mean_maxdd": 0.7181646297050918, "mean_turnover": 91.10670257155937, "mean_orders": 233.35866666666666, "mean_leverage_active": 8.155708760303826, "share_bars_capped": 0.10834296133413988},
    "browne_r": {"p_target": 0.38133333333333336, "p_below_half": 0.34933333333333333, "p_ruin": 0.007333333333333333, "median_W": 1.1323893208854663, "mean_W": 1.285808088768419, "mean_maxdd": 0.6494425485119886, "mean_turnover": 71.72636835686824, "mean_orders": 251.09266666666667, "mean_leverage_active": 6.151956067134172, "share_bars_capped": 0.27583366653338665},
    "three": {"p_target": 0.32666666666666666, "p_below_half": 0.19333333333333333, "p_ruin": 0.04, "median_W": 0.6024057716524696, "mean_W": 1.2000816503129628, "mean_maxdd": 0.6138602870684366, "mean_turnover": 73.96768108737184, "mean_orders": 245.52333333333334, "mean_leverage_active": 5.268200962513677, "share_bars_capped": 0.016628276247461462},
}

CONFIGS = {
    "const": (Policy("const", x=1.3), dict(cost=5e-4, fin_spread=.02, lev_cap=20, b_eval=2.35)),
    "lock": (Policy("const_lock", x=3.0), dict(cost=5e-4, fin_spread=.02, lev_cap=20, b_eval=2.35)),
    "lock_fee": (Policy("const_lock", x=3.0),
                 dict(cost=5e-4, fin_spread=.02, lev_cap=20, b_eval=2.35, fixed_fee=.002, band=.25)),
    "browne": (Policy("browne", b=2.35), dict(cost=5e-4, fin_spread=.02, lev_cap=20, b_eval=2.35)),
    "browne_r": (Policy("browne", b=2.35),
                 dict(cost=1e-3, fin_spread=.0, lev_cap=10, b_eval=2.35, r=0.02, sigma_known=.17)),
    "three": (Policy("three_level", b=2.35, h=.55, q_loss=.15),
              dict(cost=5e-4, fin_spread=.02, lev_cap=20, b_eval=2.35)),
}


@pytest.fixture(scope="module")
def paths():
    return gbm_paths(0.4, 0.17, 1500, 252, 252, np.random.default_rng(123))


@pytest.mark.parametrize("name", list(CONFIGS))
def test_original_numbers_bit_identical(paths, name):
    pol, kw = CONFIGS[name]
    R = paths[:300] if name == "three" else paths
    res = simulate(R, pol, steps_per_year=252, sigma0=.17, **kw)
    for k, v in GOLDEN[name].items():
        assert res[k] == v, (name, k)
    # the explicit defaults of the new parameters change nothing
    res2 = simulate(R, pol, steps_per_year=252, sigma0=.17, floor=0.0, floor_protected=False, **kw)
    for k, v in GOLDEN[name].items():
        assert res2[k] == v, (name, k)


def test_return_arrays_consistent(paths):
    pol, kw = CONFIGS["lock"]
    res = simulate(paths, pol, steps_per_year=252, sigma0=.17, return_arrays=True, **kw)
    a = res["arrays"]
    assert a["W_path"].shape == (1500, 253)
    assert np.all(a["W_path"][:, 0] == 1.0)
    assert np.allclose(a["W_path"][:, -1], a["W_T"], atol=1e-6)
    assert abs(float(np.mean(a["W_T"] >= 2.35)) - res["p_target"]) < 1e-12
    assert a["maxdd"].shape == (1500,)
    # scalars are unchanged by asking for the arrays
    for k, v in GOLDEN["lock"].items():
        assert res[k] == v


@pytest.mark.parametrize("pkind", ["lock", "browne"])
def test_floor_is_an_exact_rescaling_of_the_cushion_problem(paths, pkind):
    """W = F + (1 - F) V: the cushion problem with a floor F is the F = 0 problem scaled by (1 - F), provided the
    target, the ruin level, the fixed fee scale too (costs and financing are proportional to the notional)."""
    F = 0.5
    b0 = 2.35
    if pkind == "lock":
        p0, pF = Policy("const_lock", x=3.0), Policy("const_lock", x=3.0)
    else:
        p0, pF = Policy("browne", b=b0), Policy("browne", b=F + (1 - F) * b0)
    common = dict(cost=5e-4, fin_spread=.02, lev_cap=20, fixed_fee=.002, band=.25)
    r0 = simulate(paths, p0, steps_per_year=252, sigma0=.17, b_eval=b0, ruin=.01, return_arrays=True, **common)
    common_F = dict(common, fixed_fee=.002 * (1 - F))
    rF = simulate(paths, pF, steps_per_year=252, sigma0=.17, b_eval=F + (1 - F) * b0, ruin=.01 * (1 - F), floor=F,
                  floor_protected=True, return_arrays=True, **common_F)
    WT0, WTF = r0["arrays"]["W_T"], rF["arrays"]["W_T"]
    assert np.allclose(WTF, F + (1 - F) * WT0, atol=1e-10)
    assert abs(rF["p_target"] - r0["p_target"]) < 1e-12
    assert rF["p_below_floor"] == 0.0 and np.all(WTF >= F - 1e-12)
    assert rF["p_ruin"] == r0["p_ruin"]


def test_unprotected_floor_can_be_breached_by_a_gap_and_protected_cannot():
    n = 40
    R = np.zeros((4, n))
    R[:, 10] = -0.30                     # a -30 % gap day, notional is 20x the cushion at the cap
    R[0, 3] = 0.01
    pol = Policy("const_lock", x=50.0)   # always at the cap (20)
    kw = dict(steps_per_year=252, sigma0=0.17, b_eval=5.0, cost=0.0, fin_spread=0.0, lev_cap=20, floor=0.5)
    unp = simulate(R, pol, floor_protected=False, **kw)
    pro = simulate(R, pol, floor_protected=True, **kw)
    assert unp["p_below_floor"] == 1.0           # 20 x 30 % loss > the cushion
    assert pro["p_below_floor"] == 0.0 and pro["median_W"] >= 0.5 - 1e-12
    assert unp["median_W"] >= 0.0                # but never negative wealth


def test_three_level_with_a_floor_is_refused():
    R = np.zeros((2, 5))
    with pytest.raises(ValueError):
        simulate(R, Policy("three_level", b=2.0, h=0.5, q_loss=0.2), steps_per_year=252, sigma0=0.17, b_eval=2.0,
                 floor=0.3)
    with pytest.raises(ValueError):
        simulate(R, Policy("const_lock", x=1.0), steps_per_year=252, sigma0=0.17, b_eval=2.0, floor=-0.1)


def test_floor_zero_and_cap_statistics(paths):
    pol, kw = CONFIGS["lock"]
    res = simulate(paths, pol, steps_per_year=252, sigma0=.17, **kw)
    assert res["max_k"] <= 20 + 1e-12 and res["max_k"] > 15
    assert res["p_below_floor"] == 0.0
    assert res["mean_leverage_total"] > 0.0


# ---------------------------------------------------------------------------------------------------------------
# helpers of docs/research/x2_2027/x2_2027_grid.py (pure, no data)
# ---------------------------------------------------------------------------------------------------------------

def _grid_module():
    import importlib.util
    import sys
    from pathlib import Path
    d = Path(__file__).resolve().parents[2] / "docs" / "research" / "x2_2027"
    sys.path.insert(0, str(d))
    spec = importlib.util.spec_from_file_location("x2_2027_grid", d / "x2_2027_grid.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    spec2 = importlib.util.spec_from_file_location("x2_2027_grid_tables", d / "x2_2027_grid_tables.py")
    t = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(t)
    return m, t


def test_mixture_weights_are_a_probability_and_integrate_linear_curves():
    m, _ = _grid_module()
    grid = [-0.25, 0.0, 0.2, 0.4, 0.6, 0.8, 1.0, 1.2]
    c = m.mixture_weights(grid, 0.44, 0.10)
    assert abs(c.sum() - 1.0) < 1e-12 and np.all(c >= 0)
    # the interpolant of a linear curve is the curve: its integral is the mean
    assert abs(float(c @ np.array(grid)) - 0.44) < 1e-3
    # all the mass of a tiny sd sits on the two neighbouring grid points of the mean
    c2 = m.mixture_weights(grid, 0.5, 1e-6)
    assert abs(c2[3] - 0.5) < 1e-3 and abs(c2[4] - 0.5) < 1e-3


def test_weighted_quantile_and_cells():
    m, _ = _grid_module()
    v = np.arange(1.0, 101.0)
    assert m.weighted_quantile(v, np.ones(100), [0.5])[0] in (50.0, 51.0)
    assert m.weighted_quantile(np.array([0.0, 10.0]), np.array([0.9, 0.1]), [0.5])[0] == 0.0
    cells = m.build_cells(0.327)
    assert len(cells) == 6
    assert abs(cells["m200F0"]["b"] - 2.3513513513513513) < 1e-12
    assert abs(cells["m150F50"]["b_cushion"] - cells["m200F0"]["b"]) < 1e-12       # cushion target = the x2 target
    assert abs(cells["m125F50"]["b_cushion"] - cells["m150F0"]["b"]) < 1e-12
    assert abs(cells["m150F50"]["q"] - 1.0 / cells["m200F0"]["b"]) < 1e-12        # q = (1-F)/(b-F) = 1/b'
    assert abs(cells["m150F50"]["x"] - cells["m200F0"]["x"]) < 1e-9


def test_theory_integral_matches_numerical_integration():
    from scipy.stats import norm
    _, t = _grid_module()
    q, mu, sd = 0.4253, 0.4393, 0.0994
    z = np.linspace(-8, 8, 20001)
    num = float(np.sum(norm.pdf(z) * norm.cdf(norm.ppf(q) + mu + sd * z)) * (z[1] - z[0]))
    assert abs(t.theory_bar(q, mu, sd) - num) < 1e-6
