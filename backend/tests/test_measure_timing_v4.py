"""
Elfo protocol v4 — S-TIMING family (agent/measure_timing_v4.py).

Pure algebra of the decomposition G = EXPOSURE + SELECTION + TIMING on
synthetic panels (including shorts), its behaviour on constructed books
(identical to buy-and-hold, constant active weights, perfect foresight,
constant half exposure in a falling market), and the ledger level: a
synthetic v2 ledger built with the real Ledger accounting (fills at the open,
commissions, slippage, marks at the close) whose net active return must
reconcile with EXPOSURE + SELECTION + TIMING + EXECUTION + COSTS to 1e-9,
plus the report_v2 end to end (sections, JSON without NaN, per-asset CSV).
No network, no LLM.
"""

import json
import sqlite3

import numpy as np
import pandas as pd
import pytest

from agent import measure_timing_v4 as mt
from agent import measure_v4 as m4
from agent import report_v2
from agent.config import load_config_v2
from agent.ledger import CostInputs, Ledger, OrderSpec


def panel(seed, T=40, N=7, drift=0.0, vol=0.01):
    rng = np.random.default_rng(seed)
    return rng.normal(drift, vol, (T, N))


# ── identity ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("seed", range(12))
def test_identity_exposure_selection_timing_equals_g(seed):
    rng = np.random.default_rng(seed)
    T, N = int(rng.integers(5, 60)), int(rng.integers(2, 15))
    R = panel(seed, T, N)
    W = rng.normal(0.0, 0.3, (T, N))        # signed: includes shorts
    assert (W < 0).any()
    d = mt.decompose(W, R)
    assert abs(d["identity_residual"]) < 1e-12
    assert d["exposure"] + d["selection"] + d["timing"] == pytest.approx(
        d["G"], abs=1e-12)
    assert d["tau"].sum() == pytest.approx(d["timing"], abs=1e-13)
    # per-asset table adds up to the same terms
    assert d["static_term"].sum() == pytest.approx(
        d["exposure"] + d["selection"], abs=1e-12)
    assert d["timing_term"].sum() == pytest.approx(d["timing"], abs=1e-12)


def test_ew_bh_weights_drift_and_sum_to_one():
    R = panel(1, 30, 5)
    B = mt.ew_bh_weights(R)
    assert np.allclose(B.sum(axis=1), 1.0)
    assert np.allclose(B[0], 0.2)
    # row t+1 is row t drifted by the returns of session t
    nxt = B[0] * (1 + R[0])
    assert np.allclose(B[1], nxt / nxt.sum())


def test_book_identical_to_buy_and_hold_has_all_terms_zero():
    R = panel(2, 30, 6)
    d = mt.decompose(mt.ew_bh_weights(R), R)
    for k in ("G", "exposure", "selection", "timing"):
        assert d[k] == 0.0
    assert np.all(d["tau"] == 0.0)


def test_constant_active_weights_have_zero_timing_exactly():
    R = panel(3, 50, 6)
    BH = mt.ew_bh_weights(R)
    c = np.array([0.1, -0.05, 0.0, 0.2, -0.1, 0.03])
    d = mt.decompose(BH + c, R)             # a_it = c_i for every t
    assert np.max(np.abs(d["tau"])) < 1e-15
    assert abs(d["timing"]) < 1e-14
    assert d["G"] == pytest.approx(d["exposure"] + d["selection"],
                                   abs=1e-12)


def test_constant_weights_timing_is_only_the_drift_of_the_benchmark():
    """Constant w is NOT constant a (the benchmark drifts): TIMING equals
    minus the timing of the drifting 1/N portfolio against its own mean."""
    R = panel(4, 50, 6)
    w = np.full(6, 1 / 6)
    d = mt.decompose(np.tile(w, (50, 1)), R)
    BH = mt.ew_bh_weights(R)
    drift = -((BH - BH.mean(axis=0)) * R).sum()
    assert d["timing"] == pytest.approx(drift, abs=1e-12)
    assert abs(d["timing"]) < 0.05 * np.abs(R).sum() * 0.1


def test_perfect_foresight_timing_positive_and_permuted_is_null():
    R = panel(5, 60, 8)
    W = np.sign(R) / 8
    perfect = mt.decompose(W, R)["timing"]
    assert perfect > 0
    vals = []
    for s in range(400):
        p = np.random.default_rng(1000 + s).permutation(len(R))
        vals.append(mt.decompose(W[p], R)["timing"])
    assert abs(np.mean(vals)) < 0.05 * perfect
    assert np.mean(vals) < 0.1 * perfect
    assert max(vals) < perfect


def test_half_exposure_in_a_falling_market_is_exposure_not_timing():
    R = panel(6, 60, 10, drift=-0.005, vol=0.01)
    W = np.full_like(R, 0.5 / 10)
    d = mt.decompose(W, R)
    assert d["exposure"] > 0
    assert abs(d["timing"]) < 0.05 * d["exposure"]
    assert d["G"] > 0


def test_decompose_rejects_shape_mismatch():
    with pytest.raises(ValueError):
        mt.decompose(np.zeros((3, 2)), np.zeros((3, 3)))


# ── synthetic ledger with the real accounting ──────────────────────────────
EID = "t" * 16
SYMS = ["T0", "T1", "T2", "T3", "T4", "T5"]
BOOKS = ("C", "A", "B", "A0", "X", "H")


def make_ledger(path, n=30, seed=0, syms=None):
    """Six books trading random whole-share orders at the Open (cost model on),
    marked at the close. Returns (days, closes DataFrame)."""
    SYMS = list(syms or globals()["SYMS"])
    rng = np.random.default_rng(seed)
    days = [str(d.date()) for d in pd.bdate_range("2026-11-16",
                                                  periods=n + 1)]
    close = np.empty((n + 1, len(SYMS)))
    opens = np.empty_like(close)
    close[0] = rng.uniform(50, 200, len(SYMS))
    opens[0] = close[0]
    for k in range(1, n + 1):
        opens[k] = close[k - 1] * (1 + rng.normal(0, 0.004, len(SYMS)))
        close[k] = opens[k] * (1 + rng.normal(0, 0.01, len(SYMS)))
    led = Ledger(path)
    led.open_epoch(EID, seed=1, anonymization={}, opened_as_of=days[0],
                   model_fingerprint="fp", prompt_hash="ph",
                   compiler_version="cv", config_hash="ch",
                   params={"opened_utc": "x"})
    for b in BOOKS:
        led.create_book(b, 1_000_000.0, days[0], description=b)
    for k, d in enumerate(days):
        for b in BOOKS:
            if k > 0:
                led.settle_session(
                    b, d, {t: CostInputs(open=float(opens[k, i]),
                                         spread=0.0008, sigma_d=0.01,
                                         adv_usd=1e9)
                           for i, t in enumerate(SYMS)}, 1.1)
            led.mark_to_market(b, d, {t: float(close[k, i])
                                      for i, t in enumerate(SYMS)})
            led.record_cycle(d, b, "done", EID, "ch", "ph", "cv", "fp",
                             {"stances": {}})
            if k < n:
                held = led.positions(b)
                orders = []
                for i, t in enumerate(SYMS):
                    q = float(held.get(t, {}).get("qty", 0.0))
                    tgt = float(rng.integers(0, 600))
                    if tgt != q:
                        orders.append(OrderSpec(t, tgt - q,
                                                note="test"))
                led.place_orders(b, d, days[k + 1], orders)
    led.close()
    cl = pd.DataFrame(close, index=days, columns=SYMS)
    op = pd.DataFrame(opens, index=days, columns=SYMS)
    return days, cl, op


def write_cache(path, cl, op, extra=()):
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE daily (ticker TEXT NOT NULL, date TEXT NOT NULL,
        open REAL, high REAL, low REAL, close REAL NOT NULL, volume REAL,
        PRIMARY KEY (ticker, date));""")
    for t in cl.columns:
        for d in cl.index:
            conn.execute("INSERT INTO daily VALUES (?,?,?,?,?,?,?)",
                         (t, d, float(op.at[d, t]), float(cl.at[d, t]),
                          float(cl.at[d, t]), float(cl.at[d, t]), 1e6))
    conn.commit()
    conn.close()


@pytest.fixture(scope="module")
def fx(tmp_path_factory):
    d = tmp_path_factory.mktemp("timing")
    days, cl, op = make_ledger(d / "l.db", n=30, seed=7)
    return {"dir": d, "ledger": d / "l.db", "days": days, "cl": cl,
            "op": op}


def _fills(path):
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return pd.read_sql_query("SELECT " + ", ".join(mt.FILL_COLUMNS)
                                 + " FROM fills", conn)
    finally:
        conn.close()


def _timing(fx):
    tab = m4.read_ledger_tables(fx["ledger"])
    ret = m4.book_returns(tab)
    return tab, ret, mt.build_timing(tab, ret, fx["cl"], SYMS, EID,
                                     "2024-09-19", _fills(fx["ledger"]))


def test_five_terms_reconcile_with_the_ledger_nav_to_1e_9(fx):
    tab, ret, t = _timing(fx)
    assert t["status"] == "ok" and set(t["books"]) == set(BOOKS)
    traded = False
    for b, v in t["books"].items():
        assert v["status"] == "ok" and v["T"] == 30
        assert abs(v["identity_residual"]) < 1e-12
        five = (v["exposure"] + v["selection"] + v["timing"]
                + v["execution"] + v["costs"])
        assert v["net_active"] == pytest.approx(five, abs=1e-9)
        assert abs(v["reconciliation_residual"]) < 1e-9
        traded |= abs(v["execution"]) > 1e-6
        # net active is the arithmetic NAV return minus the BH return
        rb = ret[ret.book == b].sort_values("as_of")["r"].to_numpy()
        assert v["net_compounded"] == pytest.approx(np.prod(1 + rb) - 1,
                                                    abs=1e-12)
    assert traded                                  # the test is not vacuous


def test_costs_term_equals_ledger_net_minus_gross(fx):
    tab, ret, t = _timing(fx)
    for b, v in t["books"].items():
        rb = ret[ret.book == b]
        assert v["costs"] == pytest.approx(
            float((rb["r"] - rb["r_gross"]).sum()), abs=1e-12)
        assert v["costs"] <= 0.0
    assert any(v["costs"] < 0 for v in t["books"].values())


def test_family_is_separate_descriptive_below_60_and_has_no_pass_fail(fx):
    _tab, _ret, t = _timing(fx)
    fam = t["bh_family"]
    assert fam["q"] == 0.10 and set(fam["members"]) <= {
        f"TM:{b}" for b in BOOKS}
    for v in t["books"].values():
        assert v["timing_test"]["regime"] == "descriptive"
        assert v["decision"] == "descriptive"
        assert v["bh"] is None or v["bh"]["discovery"] is None
        assert v["timing_test"]["T"] == 30
        assert v["timing_test"]["mde"] is not None
    blob = json.dumps(t).lower()
    for w in ("passed", "failed", "superato", "rifiuto h0"):
        assert w not in blob


def test_missing_prices_and_missing_closes_are_reported_not_crashes(fx):
    tab, ret, _ = _timing(fx)
    fl = _fills(fx["ledger"])
    no = mt.build_timing(tab, ret, None, SYMS, EID, "2024-09-19", fl)
    assert no["status"] == "no_asset_returns"
    bad = fx["cl"].drop(columns=["T5"])
    assert mt.build_timing(tab, ret, bad, SYMS, EID, "2024-09-19",
                           fl)["status"] == "missing_prices"
    assert mt.build_timing(tab, ret, fx["cl"], SYMS, EID,
                           "2024-09-19")["status"] == "no_fills"
    hole = fx["cl"].copy()
    hole.iloc[10, 0] = np.nan
    t = mt.build_timing(tab, ret, hole, SYMS, EID, "2024-09-19", fl)
    assert all(v["status"] == "missing_prices" for v in t["books"].values())


# ── report_v2 end to end ────────────────────────────────────────────────────
def test_report_v2_end_to_end_has_timing_sections_and_no_nan(tmp_path):
    cfg = load_config_v2()
    syms = list(cfg.symbols)
    traded = syms[:6]
    ledger = tmp_path / "e2e.db"
    _days, cl, op = make_ledger(ledger, n=30, seed=11, syms=traded)
    rng = np.random.default_rng(3)
    extra_c, extra_o = {}, {}
    for s in syms[6:]:                          # untraded universe members
        walk = float(rng.uniform(50, 200)) * np.cumprod(
            1 + rng.normal(0, 0.01, len(cl)))
        extra_c[s] = extra_o[s] = walk
    full_c = pd.concat([cl, pd.DataFrame(extra_c, index=cl.index)], axis=1)
    full_o = pd.concat([op, pd.DataFrame(extra_o, index=op.index)], axis=1)
    cache = tmp_path / "cache.db"
    write_cache(cache, full_c[syms], full_o[syms])
    rep = report_v2.build_report_v2(ledger, cfg=cfg, cache_path=cache)
    t = rep["timing_v4"]["epochs"][0]
    assert t["status"] == "ok" and set(t["books"]) == set(BOOKS)
    for v in t["books"].values():
        assert v["T"] == 30 and v["N"] == len(syms)
        assert abs(v["reconciliation_residual"]) < 1e-9
    assert any(abs(v["execution"]) > 1e-6 for v in t["books"].values())
    paths = report_v2.write_outputs(rep, tmp_path / "out")
    text = (tmp_path / "out" / "report.md").read_text()
    assert "S-TIMING" in text and "| TM:B |" in text
    js = (tmp_path / "out" / "report.json").read_text()
    json.loads(js, parse_constant=lambda c: pytest.fail(f"non-finite {c}"))
    assert "NaN" not in js and "Infinity" not in js
    csv = pd.read_csv(paths["timing_assets_csv"])
    assert len(csv) == len(BOOKS) * len(syms)
    assert set(csv.columns) == {"epoch", "book", "ticker", "abar", "rbar",
                                "static_term", "timing_term"}
    assert np.isfinite(csv[["abar", "rbar", "static_term",
                            "timing_term"]].to_numpy()).all()
    # without a market cache the section says so instead of failing
    bare = report_v2.build_report_v2(ledger, cfg=cfg)
    assert bare["timing_v4"]["epochs"][0]["status"] == "no_asset_returns"
    assert "Non calcolata" in report_v2.render_markdown(bare)


def test_protocol_registers_the_timing_family_as_a_pre_epoch_amendment():
    from agent.protocol import load_protocol_v2
    p = load_protocol_v2(load_config_v2())
    assert p["version"] == 4
    tf = p["timing_family"]
    assert tf["id"] == mt.FAMILY_ID
    assert tf["family"]["members"] == [f"TM:{b}" for b in mt.TIMING_BOOKS]
    assert tf["family"]["bh_q"] == m4.BH_Q
    assert "TM:B" not in {e["id"] for e in p["endpoints"]}
    assert [e["id"] for e in p["endpoints"]
            if e["kind"] == "primary"] == ["P1"]
    last = p["amendment_log"][-1]
    assert last["date"] == "2026-11-05" and last["version"] == 4
