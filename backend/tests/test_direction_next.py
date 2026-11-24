"""Tests of research/direction_next (synthetic data only, no network)."""

from __future__ import annotations

import ast
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from crypto.holdout import HoldoutViolation
from research import registry
from research.direction_next import exfunding, hl_data, rules

H = rules.HOUR_MS
T0 = rules._ms("2024-03-01T08:00:00")


def _bars(times, opens, closes, n=None, notional=None):
    n = n if n is not None else [5] * len(times)
    notional = notional if notional is not None else [1e6] * len(times)
    return pd.DataFrame({"open_time": times, "open": opens, "close": closes, "n": n, "notional": notional})


# ------------------------------------------------------------------ instants
def test_normalize_instant_jitter_and_tolerance():
    assert exfunding.normalize_instant(T0 + 7) == T0
    assert exfunding.normalize_instant(T0 - 499) == T0
    assert exfunding.normalize_instant(T0 + 60_000) == T0
    assert exfunding.normalize_instant(T0 + 61_000) is None
    assert exfunding.normalize_instant(T0 + 30 * 60_000) is None


# ------------------------------------------------------------------ capture arithmetic by hand
def test_long_receiver_capture_by_hand():
    bars = _bars([T0 - H, T0], opens=[101.0, 99.5], closes=[100.0, 99.0])
    st = pd.DataFrame({"time": [T0 + 3], "f": [-0.01]})
    ev = exfunding.build_events("X", bars, st, t_from_ms=T0, t_to_ms=T0)["events"]
    assert len(ev) == 1
    e = ev.iloc[0]
    assert e["s"] == -1 and math.isclose(e["k"], 0.01)
    assert math.isclose(e["x"], math.log(99.5 / 100.0), rel_tol=1e-12)  # long: price move as is
    assert math.isclose(e["G"], 0.01 + math.log(0.995), rel_tol=1e-12)
    assert math.isclose(e["a"], math.log(100.0 / 101.0), rel_tol=1e-12)
    assert math.isclose(e["b"], math.log(99.0 / 99.5), rel_tol=1e-12)


def test_short_receiver_capture_by_hand():
    bars = _bars([T0 - H, T0], opens=[100.0, 101.0], closes=[100.0, 101.0])
    st = pd.DataFrame({"time": [T0], "f": [0.005]})
    e = exfunding.build_events("X", bars, st, t_from_ms=T0, t_to_ms=T0)["events"].iloc[0]
    assert e["s"] == 1
    assert math.isclose(e["G"], 0.005 - math.log(1.01), rel_tol=1e-12)


def test_missing_and_tradeless_bars_are_excluded_and_counted():
    bars = _bars([T0 - H, T0, T0 + 2 * H], opens=[1, 1, 1], closes=[1, 1, 1], n=[3, 0, 3])
    st = pd.DataFrame({"time": [T0, T0 + 2 * H + 5, T0 + H + 30 * 60_000], "f": [-0.01, 0.01, 0.01]})
    r = exfunding.build_events("X", bars, st, t_from_ms=T0, t_to_ms=T0 + 5 * H)
    assert len(r["events"]) == 0
    c = r["counts"]
    assert c["no_trade_bar"] == 1 and c["missing_bar"] == 1 and c["off_hour"] == 1


def test_window_cut_and_f_prev_is_causal():
    times = [T0 + i * H for i in range(-1, 10)]
    bars = _bars(times, opens=[1.0] * len(times), closes=[1.0] * len(times))
    st = pd.DataFrame({"time": [T0 + i * H for i in range(0, 9)], "f": [0.001 * (i + 1) for i in range(9)]})
    ev = exfunding.build_events("X", bars, st, t_from_ms=T0 + 2 * H, t_to_ms=T0 + 4 * H)["events"]
    assert ev["T"].tolist() == [T0 + 2 * H, T0 + 3 * H, T0 + 4 * H]
    assert np.allclose(ev["f_prev"], [0.002, 0.003, 0.004])  # the settlement before, even if out of the window


def test_truncation_invariance_no_look_ahead():
    rng = np.random.default_rng(1)
    times = [T0 + i * H for i in range(-1, 60)]
    px = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, len(times))))
    op = px * np.exp(rng.normal(0, 0.002, len(times)))
    bars = _bars(times, opens=op.tolist(), closes=px.tolist())
    st = pd.DataFrame({"time": [T0 + 8 * i * H for i in range(7)], "f": rng.normal(0, 0.003, 7)})
    full = exfunding.build_events("X", bars, st, t_from_ms=T0, t_to_ms=T0 + 100 * H)["events"]
    cut_at = T0 + 33 * H
    tb = bars[bars["open_time"] < cut_at]
    ts = st[st["time"] < cut_at]
    trunc = exfunding.build_events("X", tb, ts, t_from_ms=T0, t_to_ms=T0 + 100 * H)["events"]
    keep = full[full["T"] + H <= cut_at].reset_index(drop=True)
    pd.testing.assert_frame_equal(keep, trunc.reset_index(drop=True))


def test_causal_capture_resigns_with_f_prev():
    ev = pd.DataFrame({"symbol": ["X", "X"], "T": [T0, T0 + H], "day": [0, 0], "f": [-0.004, 0.002],
                       "f_prev": [0.003, 0.001], "s": [-1.0, 1.0], "k": [0.004, 0.002], "x": [0.001, -0.0005],
                       "G": [0.005, 0.0015], "a": [0, 0], "b": [0, 0], "volume_plus": [1, 1]})
    c = exfunding.causal_capture(ev)
    # event 1: side short (f_prev > 0) but f < 0: pays 0.004; ln(O+/C-) = -s x = 0.001 -> short loses 0.001
    assert math.isclose(c["G"].iloc[0], -0.004 - 0.001, rel_tol=1e-12)
    # event 2: same side as the realised f: unchanged
    assert math.isclose(c["G"].iloc[1], 0.0015, rel_tol=1e-12)


# ------------------------------------------------------------------ statistics
def test_cluster_bootstrap_is_deterministic_and_cluster_aware():
    v = np.array([1.0, 1.0, 1.0, -1.0])
    d = np.array([1, 1, 1, 2])
    a = exfunding.cluster_bootstrap_mean(v, d, B=500, seed=7)
    b = exfunding.cluster_bootstrap_mean(v, d, B=500, seed=7)
    assert a == b
    assert a["n_days"] == 2 and math.isclose(a["mean"], 0.5)
    assert a["lo90"] == pytest.approx(-1.0) and a["hi90"] == pytest.approx(1.0)
    one = exfunding.cluster_bootstrap_mean(np.array([0.2, 0.4]), np.array([3, 3]), B=50, seed=1)
    assert one["lo90"] == pytest.approx(0.3) and one["hi90"] == pytest.approx(0.3)


def test_verdict_rule():
    assert exfunding.verdict({"mean": 0.004, "lo90": 0.0025}, 0.002) == "PASS"
    assert exfunding.verdict({"mean": 0.002, "lo90": -0.01}, 0.002) == "NEGATIVE"
    assert exfunding.verdict({"mean": 0.003, "lo90": 0.0}, 0.002) == "INDETERMINATE"
    assert exfunding.verdict({"mean": float("nan"), "lo90": float("nan")}, 0.002) == "NO_EVENTS"


def test_capacity_bound_arithmetic():
    ev = pd.DataFrame({"G": [0.004, 0.004], "volume_plus": [1e5, 1e3]})
    out = exfunding.capacity_bound(ev, cost=0.002, capital=1000.0, leverage=[5], phi=0.05, n_days=1.0)
    # min(5000, 5000) * 0.002 + min(5000, 50) * 0.002 = 10 + 0.1 -> /1000
    assert out["L5"] == pytest.approx(0.0101)
    assert out["events_per_day"] == 2


# ------------------------------------------------------------------ holdout: sentinel rows
def test_parsers_drop_sentinel_rows_on_or_after_cutoff():
    last_ok = rules.CUTOFF_MS - H
    rows = [{"t": last_ok, "T": rules.CUTOFF_MS - 1, "o": "1", "h": "1", "l": "1", "c": "1", "v": "2", "n": 3},
            {"t": rules.CUTOFF_MS, "T": rules.CUTOFF_MS + H - 1, "o": "9", "h": "9", "l": "9", "c": "9", "v": "9",
             "n": 9}]
    out, cut = hl_data.parse_candles("X", rows)
    assert cut == 1 and [r[1] for r in out] == [last_ok]
    fr = [{"time": rules.CUTOFF_MS - H + 4, "fundingRate": "0.0001", "premium": "0"},
          {"time": rules.CUTOFF_MS + 3, "fundingRate": "0.5", "premium": "0"}]
    fo, fcut = hl_data.parse_funding("X", fr)
    assert fcut == 1 and len(fo) == 1 and fo[0][2] == pytest.approx(0.0001)


def _write_dataset(root: Path, candle_times, funding_times, *, tamper=False):
    files = {}
    for part in ("A", "B"):
        for name, col, times in (("candles_1h", "open_time", candle_times), ("funding", "time", funding_times)):
            t = [x for x in times if (x < rules.PART_SPLIT_MS) == (part == "A")]
            if name == "candles_1h":
                df = pd.DataFrame({"coin": "X", "open_time": t, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0,
                                   "volume": 1.0, "n": 1, "notional": 1.0})
            else:
                df = pd.DataFrame({"coin": "X", "time": t, "f": 0.0, "premium": 0.0})
            p = root / f"part{part}" / f"{name}.parquet"
            p.parent.mkdir(parents=True, exist_ok=True)
            df.to_parquet(p, index=False)
            files[f"part{part}/{name}.parquet"] = {"sha256": hl_data._sha256(p), "rows": len(df)}
    import json

    (root / "MANIFEST.json").write_text(json.dumps({"files": files}))
    if tamper:
        p = root / "partA" / "funding.parquet"
        p.write_bytes(p.read_bytes() + b"x")


def test_loader_rejects_holdout_rows_never_caught(tmp_path):
    ok = rules._ms("2026-05-01T00:00:00")
    _write_dataset(tmp_path, [ok], [ok, rules.CUTOFF_MS + 5])  # a sentinel row in part B funding
    a_c, a_f = hl_data.load_part(tmp_path, "A")
    assert len(a_c) == 1 and len(a_f) == 1
    reg = tmp_path / "reg.jsonl"
    e = registry.append_trial(rules.STUDY, label="confirmatory", metrics={}, config={"frozen": True}, path=reg,
                              git={"git_commit": None, "git_dirty": None})
    with pytest.raises(HoldoutViolation):
        hl_data.load_part(tmp_path, "B", entry_hash=e["entry_hash"], registry_path=reg)


def test_part_b_is_sealed(tmp_path):
    a = rules._ms("2026-05-01T00:00:00")
    b = rules._ms("2026-07-01T00:00:00")
    _write_dataset(tmp_path, [a, b], [a, b])
    with pytest.raises(hl_data.SealedPartError):
        hl_data.load_part(tmp_path, "B")
    reg = tmp_path / "reg.jsonl"
    expl = registry.append_trial(rules.STUDY, label="exploratory", metrics={}, config={"frozen": True}, path=reg,
                                 git={"git_commit": None, "git_dirty": None})
    with pytest.raises(hl_data.SealedPartError):
        hl_data.load_part(tmp_path, "B", entry_hash=expl["entry_hash"], registry_path=reg)
    conf = registry.append_trial(rules.STUDY, label="confirmatory", metrics={}, config={"frozen": True}, path=reg,
                                 git={"git_commit": None, "git_dirty": None})
    c, f = hl_data.load_part(tmp_path, "B", entry_hash=conf["entry_hash"], registry_path=reg)
    assert c["open_time"].tolist() == [b]


def test_manifest_integrity(tmp_path):
    a = rules._ms("2026-05-01T00:00:00")
    _write_dataset(tmp_path, [a], [a], tamper=True)
    with pytest.raises(hl_data.IntegrityError):
        hl_data.load_part(tmp_path, "A")


def test_split_parts():
    df = pd.DataFrame({"t": [rules.PART_SPLIT_MS - 1, rules.PART_SPLIT_MS]})
    a, b = hl_data.split_parts(df, "t")
    assert a["t"].tolist() == [rules.PART_SPLIT_MS - 1] and b["t"].tolist() == [rules.PART_SPLIT_MS]


# ------------------------------------------------------------------ boundaries
def test_package_has_no_order_path_and_one_network_entry():
    pkg = Path(rules.__file__).resolve().parent
    banned = ("order", "cancel", "apikey", "api_key", "secret", "private", "exchange\"", "/exchange")
    for f in pkg.glob("*.py"):
        src = f.read_text(encoding="utf-8")
        tree = ast.parse(src)
        docstrings = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
                low = node.value.lower()
                for b in banned:
                    assert b not in low.replace("ordered", ""), f"{f.name}: string mentions {b!r}"
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                mod = getattr(node, "module", None) or ",".join(a.name for a in node.names)
                assert not any(x in mod for x in ("agent", "services", "execution", "ib_insync", "requests")), mod
        assert ".post(" not in src and "httpx" not in src, f.name


def test_q1_reads_discovery_only():
    src = (Path(rules.__file__).resolve().parent / "__main__.py").read_text(encoding="utf-8")
    assert 'period="validation"' not in src and "trial_id" not in src
    assert src.count('period="discovery"') == 2


def test_rules_are_coherent():
    assert rules.Q1["primary"]["threshold"] in rules.Q1["thresholds"]
    assert rules.Q2["primary"]["threshold"] in rules.Q2["thresholds"]
    assert rules.Q1["primary"]["cost"] in rules.Q1["costs"] and rules.Q2["primary"]["cost"] in rules.Q2["costs"]
    assert rules._ms(rules.PART_B["T_to_inclusive"]) + rules.HOUR_MS <= rules.CUTOFF_MS
    assert rules._ms(rules.PART_A["T_to_inclusive"]) + rules.HOUR_MS == rules.PART_SPLIT_MS
    assert rules._ms(rules.Q1["window"]["T_to_inclusive"]) + rules.HOUR_MS <= rules._ms("2025-01-01T00:00:00")


def test_hl_store_never_names_explore_v1():
    # tests/test_datakit.py "single reader" rule (already failing on main for crypto/forcedflow and crypto/annreact):
    # hl_data.py reads only its own dataset (direction_next_hl_v1), never explore_v1; QN1 goes through the loader.
    src = (Path(rules.__file__).resolve().parent / "hl_data.py").read_text(encoding="utf-8")
    assert "explore_v1" not in src and "datakit" not in src


# ------------------------------------------------------------------ QN1b (minute bars, worst print)
def test_q1b_minute_capture_worst_prints_by_hand():
    from research.direction_next import q1b

    T = rules._ms("2024-03-01T08:00:00")
    m = q1b.MIN_MS
    bars = pd.DataFrame({"open_time": [T - 2 * m, T - m, T, T + m],
                         "high": [101.0, 100.6, 100.2, 99.9], "low": [99.0, 99.8, 99.0, 98.0],
                         "close": [100.0, 100.5, 99.5, 99.0], "count": [5, 5, 5, 5]})
    # long receiver (f < 0): buy at the HIGH of [T-2m, T-1m), sell at the LOW of [T+1m, T+2m)
    g = q1b.minute_capture(-0.01, T, bars, 1)
    assert g == pytest.approx(0.01 + math.log(98.0 / 101.0))
    # short receiver: sell at the LOW of the entry bar, buy back at the HIGH of the exit bar
    g = q1b.minute_capture(0.01, T, bars, 1)
    assert g == pytest.approx(0.01 - math.log(99.9 / 99.0))
    # close-to-close variant
    assert q1b.minute_capture(-0.01, T, bars, 1, worst=False) == pytest.approx(0.01 + math.log(99.0 / 100.5))
    # a missing or empty bar -> NaN
    assert math.isnan(q1b.minute_capture(-0.01, T, bars, 5))
    b2 = bars.copy()
    b2.loc[3, "count"] = 0
    assert math.isnan(q1b.minute_capture(-0.01, T, b2, 1))


def test_q1b_days_needed_and_sample():
    from research.direction_next import q1b

    assert q1b.days_needed(rules._ms("2024-03-01T00:00:00")) == ["2024-02-29", "2024-03-01"]
    assert q1b.days_needed(rules._ms("2024-03-01T08:00:00")) == ["2024-03-01"]
    ev = pd.DataFrame({"T": range(10), "symbol": ["X"] * 10})
    a = q1b.sample_events(ev, 4, 1)
    assert len(a) == 4 and a.equals(q1b.sample_events(ev, 4, 1))


# ------------------------------------------------------------------ QN4 (pre-instant drift, causal selector)
def test_q4_drift_by_hand_and_flat_at_the_instant():
    from research.direction_next import q4

    T = rules._ms("2024-03-01T08:00:00")
    m = q4.MIN_MS
    bars = pd.DataFrame({"open_time": [T - 61 * m, T - 60 * m, T - 3 * m],
                         "high": [100.5, 101.0, 103.0], "low": [99.5, 99.0, 102.0],
                         "close": [100.0, 100.2, 102.5], "count": [3, 3, 3]})
    assert q4.drift(1.0, T, bars) == pytest.approx(math.log(102.0 / 101.0))      # buy the high, sell the low
    assert q4.drift(-1.0, T, bars) == pytest.approx(-math.log(103.0 / 99.0))     # sell the low, buy back the high
    assert q4.drift(1.0, T, bars, worst=False) == pytest.approx(math.log(102.5 / 100.0))
    assert math.isnan(q4.drift(1.0, T, bars.iloc[:2]))
    assert q4.days_needed(rules._ms("2024-03-01T00:00:00")) == ["2024-02-29"]
    assert q4.days_needed(rules._ms("2024-03-01T08:00:00")) == ["2024-03-01"]


def test_q4_causal_events_use_previous_settlement_and_interval_filter():
    from research.direction_next import q4

    T0_ = rules._ms("2024-03-01T00:00:00")
    times = [T0_ + i * H for i in range(0, 25)]
    kl = pd.DataFrame({"open_time": times, "open": [100.0] * 25, "close": [101.0] * 25, "count": [5] * 25})
    fu = pd.DataFrame({"calc_time": [T0_ + 8 * H + 3, T0_ + 16 * H - 2, T0_ + 24 * H],
                       "last_funding_rate": [-0.004, 0.0001, -0.003], "funding_interval_hours": [8.0, 8.0, 1.0]})
    r = q4.causal_events("X", kl, fu, T0_, T0_ + 30 * H, 0.0025)
    c = r["causal"]
    # T=16h: f_prev = -0.004 (|.| >= 0.25 %) -> long, D = ln(101/100); T=24h: f_prev = 0.0001 -> not selected
    assert c["T"].tolist() == [T0_ + 16 * H]
    assert c["sigma"].tolist() == [1.0] and c["D_1h"].iloc[0] == pytest.approx(math.log(1.01))
    assert sorted(r["realised"]["T"].tolist()) == [T0_ + 8 * H, T0_ + 24 * H]
