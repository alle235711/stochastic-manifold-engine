"""crypto.annreact: capture rule, no look-ahead, units, holdout sentinel, statistics, one-shot gate, boundaries. No network."""
import ast
import io
import json
import zipfile
from pathlib import Path

import httpx
import numpy as np
import pytest

from crypto import bulk, holdout
from crypto.annreact import capture as cap
from crypto.annreact import data as io_
from crypto.annreact import parsers, rules, stats, study
from research import registry

PKG = Path(__file__).resolve().parents[1] / "crypto" / "annreact"
T0 = 1_700_000_000_250          # s0 = 1_700_000_000_000


def _bars(secs, hi, lo):
    t = np.array([T0 // 1000 * 1000 + 1000 * s for s in secs], dtype=np.int64)
    return t, np.array(hi, float), np.array(lo, float)


def test_bars_from_trades_hand_built():
    ts = [1000, 1999, 1500, 3000, 3001]
    px = [10.0, 12.0, 9.0, 5.0, 6.0]
    t, hi, lo, cl = cap.bars_from_trades(ts, px)
    assert t.tolist() == [1000, 3000] and hi.tolist() == [12.0, 6.0] and lo.tolist() == [9.0, 5.0] and cl.tolist() == [12.0, 6.0]
    assert cap.bars_from_trades([], [])[0].size == 0


def test_capture_long_is_exit_low_over_entry_high_and_short_is_mirrored():
    t, hi, lo = _bars([0, 3, 300], [1.00, 1.10, 1.30], [0.99, 1.05, 1.20])
    g, st = cap.capture(t, hi, lo, T0, 3, 300)
    assert st == "ok" and g == pytest.approx(np.log(1.20 / 1.10))
    gs, st = cap.capture(t, hi, lo, T0, 3, 300, side=-1)
    assert st == "ok" and gs == pytest.approx(np.log(1.05 / 1.30))


def test_slot_is_half_open_five_seconds():
    t, hi, lo = _bars([8, 300], [1.0, 1.0], [1.0, 1.0])          # first bar at s0 + 8 = D + 5: outside [3, 8)
    assert cap.capture(t, hi, lo, T0, 3, 300)[1] == "no_entry"
    t, hi, lo = _bars([7, 305], [1.0, 1.0], [1.0, 1.0])          # exit bar at 305: outside [300, 305)
    assert cap.capture(t, hi, lo, T0, 3, 300)[1] == "no_exit"
    t, hi, lo = _bars([7, 304], [2.0, 1.0], [1.0, 1.0])
    assert cap.capture(t, hi, lo, T0, 3, 300) == (pytest.approx(np.log(0.5)), "ok")
    t, hi, lo = _bars([2, 4, 300], [9.0, 2.0, 1.0], [9.0, 1.0, 1.0])   # a bar before s0 + D is never the entry
    assert cap.capture(t, hi, lo, T0, 3, 300)[0] == pytest.approx(np.log(0.5))


def test_truncation_invariance_no_look_ahead():
    rng = np.random.default_rng(1)
    secs = np.arange(-100, 1000)
    hi = 1 + rng.random(secs.size)
    lo = hi - 0.1
    t, hi, lo = _bars(secs, hi, lo)
    ib = cap.first_bar(t, T0 // 1000 * 1000, 3)
    hi2, lo2 = hi.copy(), lo.copy()
    hi2[ib + 1:] = 99.0                                            # replace everything after the entry bar
    lo2[ib + 1:] = 98.0
    assert cap.first_bar(t, T0 // 1000 * 1000, 3) == ib and hi2[ib] == hi[ib]
    ix = cap.first_bar(t, T0 // 1000 * 1000, 300)
    hi3, lo3 = hi.copy(), lo.copy()
    hi3[ix + 1:] = 99.0
    lo3[ix + 1:] = 98.0
    assert cap.capture(t, hi3, lo3, T0, 3, 300) == cap.capture(t, hi, lo, T0, 3, 300)
    assert cap.capture(t[: ix + 1], hi[: ix + 1], lo[: ix + 1], T0, 3, 300) == cap.capture(t, hi, lo, T0, 3, 300)


def _reference_cluster_ci(v, c):            # verbatim logic of docs/research/direction_3/quickcheck_futlaunch.cluster_ci
    rng = np.random.default_rng(20261116)
    uniq, inv = np.unique(c, return_inverse=True)
    s = np.bincount(inv, weights=v, minlength=uniq.size)
    n = np.bincount(inv, minlength=uniq.size).astype(float)
    pick = rng.integers(0, uniq.size, size=(2000, uniq.size))
    m = s[pick].sum(1) / n[pick].sum(1)
    return [float(np.quantile(m, 0.05)), float(np.quantile(m, 0.95))]


def test_bootstrap_is_the_exploration_one_and_lower95_is_its_lower_end():
    rng = np.random.default_rng(3)
    v, c = rng.normal(0.01, 0.05, 80), rng.integers(0, 60, 80)
    s = stats.summary(v, c)
    assert s["ci90"] == _reference_cluster_ci(v, c) and s["lower95"] == s["ci90"][0]
    assert s["mde"] == pytest.approx(2.486 * s["se"]) and s["n"] == 80
    v2 = v.copy()
    v2[:5] = np.nan
    assert stats.summary(v2, c)["n"] == 75


def test_gate_c1_three_conditions_and_labels():
    fam_ok = {"FL": {"n": 50, "mean": 0.01}, "SL": {"n": 25, "mean": 0.002}}
    assert stats.gate_c1({"mean": 0.011, "lower95": 0.002, "mde": 0.013}, fam_ok)["passed"]
    g = stats.gate_c1({"mean": 0.011, "lower95": 0.0009, "mde": 0.013}, fam_ok)
    assert not g["passed"] and g["label"] == "not confirmed (power)"
    g = stats.gate_c1({"mean": 0.0049, "lower95": 0.002, "mde": 0.004}, fam_ok)
    assert not g["passed"] and g["label"] == "not confirmed"
    g = stats.gate_c1({"mean": 0.011, "lower95": 0.002, "mde": 0.013}, {"FL": {"n": 50, "mean": 0.01}, "SL": {"n": 25, "mean": -0.001}})
    assert not g["passed"]
    small = {"FL": {"n": 50, "mean": 0.01}, "SL": {"n": 19, "mean": -0.001}}        # below 20 events: not required
    assert stats.gate_c1({"mean": 0.011, "lower95": 0.002, "mde": 0.013}, small)["passed"]
    assert stats.gate_c1({"mean": -0.002, "lower95": -0.01, "mde": 0.02}, fam_ok)["label"] == "not confirmed"


def test_without_best_days_removes_the_days_with_the_largest_sums():
    v = np.array([0.5, 0.4, 0.01, -0.01, 0.02])
    c = np.array([1, 1, 2, 3, 4])
    w = stats.without_best_days(v, c, 1)
    assert w["n"] == 3 and w["mean"] == pytest.approx(0.02 / 3)


def _zip(text: str) -> bytes:
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("x.csv", text)
    return b.getvalue()


def test_aggtrades_parser_header_units_and_mixed_units():
    ms = 1_700_000_000_123
    plain = _zip(f"1,10.5,2,1,1,{ms},true,true\n2,11.5,2,2,2,{ms + 1},false,true\n")
    ts, px = parsers.parse_aggtrades_zip(plain)
    assert ts.tolist() == [ms, ms + 1] and px.tolist() == [10.5, 11.5]
    head = _zip(f"agg_trade_id,price,quantity,first_trade_id,last_trade_id,transact_time,is_buyer_maker\n1,10.5,2,1,1,{ms},true\n")
    assert parsers.parse_aggtrades_zip(head)[0].tolist() == [ms]
    micro = _zip(f"1,10.5,2,1,1,{ms * 1000 + 999},true,true\n")                 # spot files from 2025: microseconds
    assert parsers.parse_aggtrades_zip(micro)[0].tolist() == [ms]
    mixed = _zip(f"1,10.5,2,1,1,{ms},true,true\n2,10.5,2,1,1,{ms * 1000},true,true\n")
    with pytest.raises(bulk.BulkTimestampError):
        parsers.parse_aggtrades_zip(mixed)


def _client(files: dict) -> httpx.Client:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.method in ("GET", "HEAD")
        for k, v in files.items():
            if str(req.url).endswith(k):
                return httpx.Response(200, content=v)
        return httpx.Response(404)
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_holdout_day_is_never_requested_and_a_sentinel_row_raises():
    late = 1_785_540_600_000 + 15 * 60_000                         # 2026-07-31 23:45: t0 + 20 min falls on 2026-08-01
    with pytest.raises(holdout.HoldoutViolation):
        io_.event_days(late, rules.HOLDOUT_DAY)
    t0 = 1_785_497_411_662                                         # 2026-07-31 11:30:11 UTC, last event of the file
    assert io_.event_days(t0, rules.HOLDOUT_DAY) == ["2026-07-31"]
    sentinel = holdout.holdout_start_ms() + 5
    z = _zip(f"1,10.5,2,1,1,{t0 + 1000},true\n2,10.5,2,1,1,{sentinel},true\n")
    c = _client({"XUSDT-aggTrades-2026-07-31.zip": z})
    with pytest.raises(holdout.HoldoutViolation):
        io_.bars_aggtrades(c, "futures/um", "XUSDT", t0, rules.HOLDOUT_DAY)
    with pytest.raises(RuntimeError):
        io_.event_days(1_704_067_200_000 + 5, "2024-01-01")        # exploration stage refuses a 2024 day


def test_window_is_cut_by_the_label_of_the_second_and_checksum_is_enforced():
    t0 = 1_700_000_000_774
    a = t0 - rules.WINDOW_BEFORE_MS                                # ...820_774: the second ...820_000 is OUTSIDE
    rows = [(a + 100, 7.0), (a + 300, 8.0), (t0 + 3100, 9.0), (t0 + rules.WINDOW_AFTER_MS + 500, 1.0)]
    z = _zip("".join(f"{i},{p},1,1,1,{t},true\n" for i, (t, p) in enumerate(rows)))
    import hashlib
    good = hashlib.sha256(z).hexdigest() + "  f.zip\n"
    df, info = io_.bars_aggtrades(_client({"aggTrades-2023-11-14.zip": z, "aggTrades-2023-11-14.zip.CHECKSUM": good.encode()}),
                                  "futures/um", "XUSDT", t0, "2024-01-01")
    assert info["checksum_verified"] and df["open_time"].tolist() == [(a + 300) // 1000 * 1000, (t0 + 3100) // 1000 * 1000]
    with pytest.raises(RuntimeError, match="checksum"):
        io_.bars_aggtrades(_client({"aggTrades-2023-11-14.zip": z, "aggTrades-2023-11-14.zip.CHECKSUM": b"00  f.zip\n"}),
                           "futures/um", "XUSDT", t0, "2024-01-01")


def test_event_set_is_pinned_by_hash_and_counts(monkeypatch):
    ev = study.load_events()
    assert ev.groupby("fam").size().to_dict() == {"AD": 36, "DL": 94, "FL": 56, "SL": 30}
    assert ev["t0"].max() < rules.CONFIRM_END_MS and ev["t0"].min() >= rules.CONFIRM_START_MS
    assert not ev.duplicated(["fam", "ticker", "t0"]).any()
    monkeypatch.setattr(rules, "EVENTS_SHA256", "0" * 64)
    with pytest.raises(SystemExit):
        study.load_events()


def test_confirm_is_one_shot_and_needs_e0(monkeypatch, tmp_path):
    reg = tmp_path / "r.jsonl"
    monkeypatch.setattr(study, "REGISTRY", reg)
    git = {"git_commit": "x", "git_dirty": False}
    with pytest.raises(SystemExit, match="pre-registration"):
        study.cmd_confirm()
    registry.append_trial(study.S_PREREG, label="exploratory", metrics={}, path=reg, git=git)
    with pytest.raises(SystemExit, match="E0"):
        study.cmd_confirm()
    registry.append_trial(study.S_E0, label="exploratory", metrics={"passed": False}, path=reg, git=git)
    with pytest.raises(SystemExit, match="E0"):
        study.cmd_confirm()
    registry.append_trial(study.S_C1_START, label="confirmatory", metrics={}, path=reg, git=git)
    with pytest.raises(SystemExit, match="one-shot"):
        study.cmd_confirm()


def test_committed_registry_chain_and_order():
    assert registry.verify(study.REGISTRY) >= 1
    names = [t["study"] for t in registry.read_trials(study.REGISTRY)]
    assert names[0] == study.S_PREREG
    if study.S_C1 in names:
        assert names.count(study.S_C1) == 1 and names.count(study.S_C1_START) == 1
        assert names.index(study.S_PREREG) < names.index(study.S_C1_START) < names.index(study.S_C1)


def test_boundaries_public_get_only():
    bad = []
    for f in PKG.glob("*.py"):
        tree = ast.parse(f.read_text())
        for n in ast.walk(tree):
            mods = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""] if isinstance(n, ast.ImportFrom) else []
            for m in mods:
                if m.split(".")[0] in {"agent", "services", "execution", "reader", "models", "ib_insync", "integrations", "ccxt"} \
                        or m.startswith(("crypto.thinbook", "crypto.forcedflow")):
                    bad.append(f"{f.name}: {m}")
            if isinstance(n, ast.Attribute) and n.attr in {"post", "put", "patch", "delete"}:
                bad.append(f"{f.name}: .{n.attr}")
    assert not bad, bad
    for name in ("rules.py", "capture.py", "stats.py", "parsers.py"):
        src = (PKG / name).read_text()
        assert "httpx" not in src and "open(" not in src
