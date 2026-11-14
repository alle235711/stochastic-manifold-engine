"""crypto.forcedflow.events: equivalence with V1, R★ filters, causality (truncation invariance). No network."""

import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from crypto.forcedflow.events import declustered_candidates, detect, outcomes, window_grid, align
from crypto.forcedflow.rules import EventRule

ROOT = Path(__file__).resolve().parents[2]
V1_PATH = ROOT / "docs" / "research" / "direction_2" / "quickcheck_forced_flow.py"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "forcedflow" / "v1_equiv_2022_06.parquet"


def _v1():
    spec = importlib.util.spec_from_file_location("v1_quickcheck", V1_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _synthetic(n_days=15, seed=1, crashes=((3000, -0.07, -0.05), (3400, -0.06, +0.04), (1500, 0.08, -0.06))):
    """Random walk closes + OI with injected 15-minute crashes (bar index, price move, OI move)."""
    rng = np.random.default_rng(seed)
    n = n_days * 288
    idx = pd.date_range("2025-01-01 00:05", periods=n, freq="5min", tz="UTC")
    r = rng.normal(0, 0.002, n)
    oi = rng.normal(0, 0.001, n)
    for i, pm, om in crashes:  # a one-bar jump: the FIRST bar with |z15| >= 4 is the kept candidate (V1 declustering)
        r[i] += pm
        oi[i] += om
    close = pd.Series(100 * np.exp(np.cumsum(r)), index=idx)
    o = pd.Series(1e6 * np.exp(np.cumsum(oi)), index=idx)
    return close, o


def test_port_matches_v1_on_synthetic():
    v1 = _v1()
    close, oi = _synthetic()
    v1.START = pd.Timestamp("2025-01-01", tz="UTC").to_pydatetime()
    v1.END = pd.Timestamp("2025-01-16", tz="UTC").to_pydatetime()
    rows = [r for r in v1.events_for_symbol(close, oi, "X") if "_no_oi" not in r and r["w"] == 3 and r["Z"] == 4.0]
    grid = pd.date_range(v1.START + pd.Timedelta(minutes=5), v1.END, freq="5min", inclusive="left")
    C, O = align(grid, close, oi)
    kept, _, a = declustered_candidates(C, O, w=3, Z=4.0)
    assert [grid[i] for i in kept] == [r["t"] for r in rows]
    assert np.allclose([a["zoi"][i] for i in kept], [r["zoi"] for r in rows])
    assert np.allclose([a["r"][i] for i in kept], [r["r"] for r in rows])
    assert len(kept) >= 2


@pytest.mark.skipif(not FIXTURE.exists(), reason="fixture not built")
def test_port_matches_v1_on_one_month_of_2022():
    """Same candidates, same times, same r/z/zOI as V1's own function on 2022-06 (real data, no return computed)."""
    v1 = _v1()
    fx = pd.read_parquet(FIXTURE)
    v1.START = pd.Timestamp("2022-05-31", tz="UTC").to_pydatetime()
    v1.END = pd.Timestamp("2022-07-01", tz="UTC").to_pydatetime()
    grid = pd.date_range(v1.START + pd.Timedelta(minutes=5), v1.END, freq="5min", inclusive="left")
    n_total = 0
    for sym, g in fx.groupby("symbol"):
        close = g[g.kind == "close"].set_index("t")["value"].astype(float)
        oi = g[g.kind == "oi"].set_index("t")["value"].astype(float)
        close.index, oi.index = pd.DatetimeIndex(close.index), pd.DatetimeIndex(oi.index)
        rows = [r for r in v1.events_for_symbol(close, oi, sym) if "_no_oi" not in r and r["w"] == 3 and r["Z"] == 4.0]
        C, O = align(grid, close, oi)
        kept, _, a = declustered_candidates(C, O, w=3, Z=4.0)
        assert [grid[i] for i in kept] == [r["t"] for r in rows], sym
        assert np.allclose([a["z"][i] for i in kept], [r["z"] for r in rows]), sym
        assert np.allclose([a["zoi"][i] for i in kept], [r["zoi"] for r in rows]), sym
        n_total += len(kept)
    assert n_total > 0


def test_rstar_filters_and_counts():
    close, oi = _synthetic()
    ev = detect("X", close, oi, pd.Timestamp("2025-01-02", tz="UTC"), pd.Timestamp("2025-01-16", tz="UTC"))
    e = ev.events
    assert len(e) >= 1
    assert (e.r15 <= -0.04).all() and (e.z15 <= -4).all() and (e.zoi15 <= -2).all()
    # the crash with OI rising (bar 3400) and the up-move (bar 1500) are not events; the crash at 3000 is
    times = set(e["T"])
    assert close.index[3000] in times
    assert not any(abs((t - close.index[3400]).total_seconds()) < 1200 for t in times)
    assert not any(abs((t - close.index[1500]).total_seconds()) < 1200 for t in times)
    assert ev.counts["kept_up_moves"] >= 1 and ev.counts["kept_oi_not_collapsing"] >= 1


def test_event_detection_is_causal_truncation_invariance():
    """Replacing every price and OI after an instant K changes no event at T <= K."""
    close, oi = _synthetic(seed=3)
    ws, we = pd.Timestamp("2025-01-02", tz="UTC"), pd.Timestamp("2025-01-16", tz="UTC")
    base = detect("X", close, oi, ws, we).events
    K = close.index[3100]
    rng = np.random.default_rng(9)
    c2, o2 = close.copy(), oi.copy()
    m = c2.index > K
    c2[m] = c2[m] * np.exp(rng.normal(0, 0.05, m.sum()))
    o2[m] = o2[m] * np.exp(rng.normal(0, 0.05, m.sum()))
    alt = detect("X", c2, o2, ws, we).events
    a = base[base["T"] <= K].drop(columns=["eligible"]).reset_index(drop=True)
    b = alt[alt["T"] <= K].drop(columns=["eligible"]).reset_index(drop=True)
    pd.testing.assert_frame_equal(a, b, check_dtype=False)
    assert len(a) >= 1


def test_no_event_before_window_start_and_truncation_flag():
    close, oi = _synthetic(crashes=((300 + 288, -0.08, -0.06), (15 * 288 - 20, -0.08, -0.06)))
    ws, we = pd.Timestamp("2025-01-02", tz="UTC"), pd.Timestamp("2025-01-16", tz="UTC")
    ev = detect("X", close, oi, ws, we)
    assert (ev.events["T"] >= ws).all()
    late = ev.events[ev.events["T"] > we - pd.Timedelta(hours=4)]
    assert len(late) >= 1 and (~late["eligible"]).all()
    assert ev.events[ev.events["T"] <= we - pd.Timedelta(hours=5)]["eligible"].all()


def test_outcome_definition():
    idx = pd.date_range("2025-01-01 00:05", periods=3 * 288, freq="5min", tz="UTC")
    close = pd.Series(np.arange(1, len(idx) + 1, dtype=float), index=idx)
    ws, we = pd.Timestamp("2025-01-02", tz="UTC"), pd.Timestamp("2025-01-04", tz="UTC")
    grid = window_grid(ws, we)
    ev = pd.DataFrame({"i": [300], "T": [grid[300]]})
    out = outcomes(close, ev, ws, we, cells=[(1, 48), (0, 12)])
    C = close.reindex(grid).to_numpy()
    assert out["R_d1_h48"].iloc[0] == pytest.approx(C[349] / C[301] - 1)
    assert out["R_d0_h12"].iloc[0] == pytest.approx(C[312] / C[300] - 1)


def test_rule_constants_are_rstar():
    r = EventRule()
    assert (r.w, r.z_threshold, r.decluster_bars, r.max_r15, r.max_z15, r.max_zoi15) == (3, 4.0, 12, -0.04, -4.0, -2.0)
    assert (r.sigma_lookback, r.sigma_min_valid) == (288, 250)
