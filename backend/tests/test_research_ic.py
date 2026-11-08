"""research.ic: daily Spearman IC on synthetic data with a KNOWN correlation, skip rule, HAC lag."""
# flake8: noqa: E501
import math

import numpy as np
import pandas as pd

from research import ic as ric


def _panel(rho, n_names, n_days, seed, discrete=False):
    rng = np.random.default_rng(seed)
    rows = []
    for d in range(n_days):
        z = rng.standard_normal(n_names)
        e = rng.standard_normal(n_names)
        ret = rho * z + math.sqrt(1 - rho ** 2) * e
        score = np.sign(z) * (np.abs(z) > 0.3) if discrete else z
        rows.append(pd.DataFrame({"session": d, "score": score, "ret": ret}))
    return pd.concat(rows, ignore_index=True)


def test_known_correlation_is_recovered():
    # For a bivariate normal, E[Spearman] = (6/pi) arcsin(rho/2)
    rho = 0.30
    expected = 6 / math.pi * math.asin(rho / 2)
    out = ric.ic_summary(_panel(rho, 300, 80, seed=1), h=1)
    assert abs(out["mean"] - expected) < 0.015
    assert out["T"] == 80 and out["n_days_skipped"] == 0
    assert out["t"] > 5          # a 0.29 IC over 80 days is overwhelming
    assert out["regime"] == "inferential"


def test_zero_correlation_gives_a_small_mean_and_no_discovery_flag_below_60_days():
    out = ric.ic_summary(_panel(0.0, 100, 40, seed=2), h=1)
    assert abs(out["mean"]) < 0.03
    assert out["regime"] == "descriptive"          # T < 60: never a discovery
    assert out["mde"] is not None and out["mde"] > 0


def test_ternary_scores_with_ties_use_average_ranks():
    out = ric.ic_summary(_panel(0.4, 200, 60, seed=3, discrete=True), h=1)
    assert out["mean"] > 0.1                        # ties do not break the estimator


def test_sessions_with_fewer_than_ten_names_are_skipped_and_reported():
    big = _panel(0.3, 50, 10, seed=4)
    small = pd.DataFrame({"session": 99, "score": np.arange(9.0), "ret": np.arange(9.0)})
    out = ric.ic_summary(pd.concat([big, small]), h=1)
    assert out["T"] == 10 and out["n_days_with_obs"] == 11 and out["n_days_skipped"] == 1


def test_constant_score_session_is_skipped():
    df = pd.DataFrame({"session": 0, "score": np.zeros(30), "ret": np.arange(30.0)})
    assert ric.daily_ic(df).empty


def test_hac_lag_is_at_least_h_minus_one():
    df = _panel(0.2, 60, 30, seed=5)
    from agent import measure_v4 as m4
    assert ric.ic_summary(df, h=1)["lag"] == m4.hac_lag(30) == 3        # floor(4 (30/100)^(2/9))
    assert ric.ic_summary(df, h=5)["lag"] == 4                          # max(3, h - 1)
    assert ric.ic_summary(df, h=10)["lag"] == 9


def test_nan_and_inf_rows_are_dropped():
    df = _panel(0.3, 40, 12, seed=6)
    df.loc[0, "ret"] = np.nan
    df.loc[1, "score"] = np.inf
    out = ric.ic_summary(df, h=1)
    assert out["n_obs"] == len(df) - 2
