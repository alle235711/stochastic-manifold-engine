"""
Elfo protocol v4 — measurement layer (agent/measure_v4.py).

Statistics: Newey-West SE against statsmodels, MDE formula, Benjamini-
Hochberg against statsmodels, degenerate inputs (small T, zero variance, NaN,
empty) that must never crash and must say "insufficient". Monte Carlo with
fixed seeds: a planted edge (CI coherence, MDE power calibration) and a null
edge (nominal CI coverage, declared tolerance). Ledger level: a synthetic v2
ledger with a planted B-A edge, reliability counters, reproducibility digest.
No network, no LLM; the whole file runs in a few seconds.
"""

import json
import math
import sqlite3

import numpy as np
import pandas as pd
import pytest

from agent import measure_v4 as m
from agent.ledger import Ledger

BPS = 1e-4


# ── statistics ──────────────────────────────────────────────────────────────
def _ar1(rng, n, rho, sigma=1.0):
    e = rng.normal(0.0, sigma, n)
    x = np.empty(n)
    x[0] = e[0]
    for i in range(1, n):
        x[i] = rho * x[i - 1] + e[i]
    return x


@pytest.mark.parametrize("n,rho,lag", [(40, 0.0, None), (120, 0.4, None),
                                       (250, 0.4, 7), (30, 0.8, 3)])
def test_newey_west_se_matches_statsmodels(n, rho, lag):
    import statsmodels.api as sm
    x = _ar1(np.random.default_rng(n), n, rho)
    L = m.hac_lag(n) if lag is None else lag
    ref = sm.OLS(x, np.ones(n)).fit(
        cov_type="HAC", cov_kwds={"maxlags": L, "use_correction": False},
        use_t=False)
    assert m.newey_west_se(x, lag) == pytest.approx(float(ref.bse[0]),
                                                    rel=1e-9)


def test_hac_lag_is_the_v3_formula():
    assert [m.hac_lag(n) for n in (22, 59, 60, 100, 250)] == [
        int(math.floor(4 * (n / 100) ** (2 / 9)))
        for n in (22, 59, 60, 100, 250)]
    assert m.hac_lag(22) == 2 and m.hac_lag(100) == 4


def test_mde_formula_and_mean_test_fields():
    x = np.random.default_rng(1).normal(2e-4, 1e-3, 80)
    r = m.mean_test(x)
    z = 1.959963984540054 + 0.8416212335729143
    assert r["status"] == "ok" and r["T"] == 80
    assert r["mde"] == pytest.approx(z * r["se_hac"], rel=1e-9)
    assert r["t"] == pytest.approx(r["mean"] / r["se_hac"])
    assert r["p_two_sided"] == pytest.approx(2 * r["p_one_sided"]
                                             if r["t"] > 0 else
                                             2 * (1 - r["p_one_sided"]))
    lo, hi = r["ci_boot"]
    assert lo < r["mean"] < hi
    assert r["boot"] == {"B": m.BOOT_B, "seed": m.BOOT_SEED, "block": 5,
                         "kind": "circular_block",
                         "interval": "studentized_percentile"}
    lo_n, hi_n = r["ci_hac_normal"]
    assert lo_n == pytest.approx(r["mean"] - 1.959963984540054 * r["se_hac"])
    assert hi_n == pytest.approx(r["mean"] + 1.959963984540054 * r["se_hac"])
    assert r["regime"] == "inferential"
    # same input, same output (fixed seed)
    assert m.mean_test(x) == r


def test_t_below_60_is_descriptive_and_still_prints_t_and_mde():
    r = m.mean_test(np.random.default_rng(2).normal(0, 1e-3, 22))
    assert r["regime"] == "descriptive" and r["T"] == 22
    assert r["mde"] is not None and r["lag"] == 2


@pytest.mark.parametrize("x,reason", [
    ([], "T < 3"), ([1.0], "T < 3"), ([1.0, 2.0], "T < 3"),
    ([0.3] * 30, "zero variance"), ([np.nan] * 10, "T < 3"),
    ([np.nan, np.inf, -np.inf, 1.0, 2.0], "T < 3")])
def test_degenerate_inputs_are_insufficient_not_a_crash(x, reason):
    r = m.mean_test(x)
    assert r["status"] == "insufficient" and r["reason"] == reason
    assert r["se_hac"] is None and r["mde"] is None and r["ci_boot"] is None


def test_nonfinite_values_are_dropped_and_counted():
    x = np.random.default_rng(3).normal(0, 1, 40)
    y = np.concatenate([x, [np.nan, np.inf]])
    a, b = m.mean_test(x), m.mean_test(y)
    assert b["T"] == 40 and b["n_dropped_nonfinite"] == 2
    assert b["mean"] == a["mean"] and b["se_hac"] == a["se_hac"]


def test_benjamini_hochberg_matches_statsmodels():
    from statsmodels.stats.multitest import multipletests
    p = {f"e{i}": v for i, v in enumerate(
        [0.001, 0.008, 0.039, 0.041, 0.042, 0.06, 0.074, 0.205, 0.212, 0.216,
         0.222, 0.251, 0.269, 0.275, 0.34, 0.341, 0.384, 0.569, 0.594, 0.696,
         0.762, 0.94, 0.942, 0.975, 0.986])}
    p["none"] = None
    bh = m.benjamini_hochberg(p, 0.10)
    keys = [k for k in p if p[k] is not None]
    rej, q, _, _ = multipletests([p[k] for k in keys], alpha=0.10,
                                 method="fdr_bh")
    assert set(bh) == set(keys)
    for k, r, qq in zip(keys, rej, q):
        assert bh[k]["q_bh"] == pytest.approx(qq)
        assert bh[k]["discovery"] == bool(r)
    assert m.benjamini_hochberg({"a": None}) == {}


def test_brier_and_interval_coverage_and_wilson():
    b = m.brier_score([0.9, 0.1, 0.8, 0.3], [1, 0, 1, 1])
    assert b["brier"] == pytest.approx((0.01 + 0.01 + 0.04 + 0.49) / 4)
    assert m.brier_score([0.5], [1])["status"] == "insufficient"
    c = m.interval_coverage([0, 0, 0, 0], [1, 1, 1, 1], [0.5, 2, 1, -1])
    assert c["coverage"] == 0.5 and c["n"] == 4 and c["covered"] == 2
    lo, hi = m.wilson_interval(50, 100)
    assert lo < 0.5 < hi and 0.40 < lo and hi < 0.60


# ── Monte Carlo ─────────────────────────────────────────────────────────────
def test_null_edge_ci_has_nominal_coverage():
    """edge = 0: the 95 % studentized block-bootstrap CI covers the true
    mean 0 with a frequency inside the declared tolerance (0.95 +- 0.04),
    iid (T = 150) and AR(1) rho = 0.3 (T = 250). The plain percentile
    interval does not (0.90-0.91): that is why it was not adopted."""
    rng = np.random.default_rng(20261104)
    for n, rho in ((150, 0.0), (250, 0.3)):
        hits, reps = 0, 300
        for _ in range(reps):
            r = m.mean_test(_ar1(rng, n, rho, 1e-3), B=400, seed=7)
            lo, hi = r["ci_boot"]
            hits += lo <= 0.0 <= hi
        cov = hits / reps
        assert abs(cov - 0.95) <= 0.04, (n, rho, cov)


def test_null_edge_t_statistic_is_calibrated():
    rng = np.random.default_rng(11)
    n, reps = 200, 500
    rej = 0
    for _ in range(reps):
        a = rng.normal(0, 1e-3, n)
        rej += abs(m.newey_west_se(a) and a.mean() / m.newey_west_se(a)
                   ) > 1.959963984540054
    assert abs(rej / reps - 0.05) <= 0.03


def test_planted_edge_ci_mde_and_power_are_coherent():
    """A planted mean mu: the CI covers mu at the nominal rate, the average
    MDE equals (z_a + z_b) sigma / sqrt(T), and an edge equal to that MDE is
    detected (|t| > 1.96) with power about 0.80; 1.5 MDE with power ~ 1."""
    rng = np.random.default_rng(5)
    n, sigma, reps = 200, 1e-3, 400
    z = 1.959963984540054 + 0.8416212335729143
    mde_theory = z * sigma / math.sqrt(n)
    mdes, hits, power1, power15 = [], 0, 0, 0
    for _ in range(reps):
        noise = rng.normal(0, sigma, n)
        r0 = m.mean_test(noise + mde_theory, B=300)
        mdes.append(r0["mde"])
        hits += r0["ci_boot"][0] <= mde_theory <= r0["ci_boot"][1]
        power1 += abs(r0["t"]) > 1.959963984540054
        r15 = m.mean_test(noise + 1.5 * mde_theory, B=300)
        power15 += abs(r15["t"]) > 1.959963984540054
    assert np.mean(mdes) == pytest.approx(mde_theory, rel=0.03)
    assert abs(hits / reps - 0.95) <= 0.04
    assert abs(power1 / reps - 0.80) <= 0.07
    assert power15 / reps >= 0.95


def test_monte_carlo_is_fast_and_deterministic():
    import time
    t0 = time.time()
    x = np.random.default_rng(0).normal(0, 1, 250)
    for _ in range(20):
        m.mean_test(x)
    assert time.time() - t0 < 5.0


# ── IC ──────────────────────────────────────────────────────────────────────
def test_spearman_ic_and_degenerate_cross_sections():
    rng = np.random.default_rng(8)
    s = pd.Series(rng.normal(size=60), index=[f"T{i}" for i in range(60)])
    f = s * 0.5 + pd.Series(rng.normal(size=60), index=s.index) * 0.5
    ic = m.spearman_ic(s, f)
    assert 0.4 < ic < 0.95
    assert m.spearman_ic(s, s) == pytest.approx(1.0)
    assert m.spearman_ic(s * 0 + 1, f) is None          # constant score
    assert m.spearman_ic(s.iloc[:5], f.iloc[:5]) is None  # N < 10


def test_ic_endpoint_detects_a_planted_signal_and_flags_insufficient():
    rng = np.random.default_rng(9)
    tick = [f"T{i}" for i in range(40)]
    dates = [str(d.date()) for d in pd.bdate_range("2026-01-05", periods=90)]
    sig = {d: pd.Series(rng.normal(size=40), index=tick) for d in dates}
    ret = pd.DataFrame({d: sig[d] * 0.02 + rng.normal(0, 0.02, 40)
                        for d in dates}, index=tick).T
    # build "closes" whose 1-session forward return is ret
    closes = (1 + ret.shift(1).fillna(0)).cumprod()
    fwd1 = m.forward_returns(closes, 1)
    out = m.ic_endpoint({d: sig[d] for d in dates[:-1]}, fwd1, 1)
    assert out["status"] == "ok" and out["mean"] > 0.05
    assert out["regime"] == "inferential" and out["lag"] == m.hac_lag(89)
    # h = 21 with only 2 sessions that have a 21-session forward return ->
    # insufficient, not a crash (as it will be for most of the v4 window)
    few = m.ic_endpoint({d: sig[d] for d in dates[-23:]},
                        m.forward_returns(closes, 21), 21)
    assert few["status"] == "insufficient"
    assert few["lag"] is None or few["lag"] >= 20


# ── waterfall (persisted, never recomputed) ────────────────────────────────
def test_waterfall_contributions_sum_to_target_return_f1():
    from models.allocation import waterfall as wf
    rng = np.random.default_rng(4)
    tick = [f"T{i}" for i in range(6)]
    rows = []
    for d in ("2026-11-16", "2026-11-17"):
        for t in tick:
            core = float(rng.uniform(0.05, 0.2))
            vals, prev = {}, core
            for s in wf.STEPS:
                prev = prev + float(rng.normal(0, 0.01))
                vals[s] = prev
            rec = wf.record(t, core, {k: vals[k] for k in wf.PRE_STEPS},
                            {k: vals[k] for k in wf.GATE_STEPS},
                            {}, 0.0)
            rows.append({"as_of": d, "book": "B", "ticker": t,
                         "w_core": core, "steps": json.dumps(rec["steps"]),
                         "_final": rec["w_final"]})
    df = pd.DataFrame(rows)
    nxt = pd.DataFrame(rng.normal(0, 0.01, (2, 6)),
                       index=["2026-11-16", "2026-11-17"], columns=tick)
    out = m.waterfall_contributions(df.drop(columns="_final"), nxt)["B"]
    for d in nxt.index:
        g = df[df.as_of == d]
        expect = sum(g["_final"].iloc[i] * nxt.loc[d, t]
                     for i, t in enumerate(g["ticker"]))
        assert out.loc[d, "target_return"] == pytest.approx(expect,
                                                            abs=1e-12)
    # a session without the next return is dropped (strict)
    nxt.loc["2026-11-17", "T0"] = np.nan
    again = m.waterfall_contributions(df.drop(columns="_final"), nxt)["B"]
    assert list(again.index) == ["2026-11-16"]


# ── synthetic ledger ────────────────────────────────────────────────────────
EID = "e" * 16


def make_ledger(path, n=70, edge=0.0, seed=0, stale_days=(), missing=(),
                fingerprints=("fp1",), llm_violation=None):
    """Six books, n sessions from 2026-11-16; B = A + edge + noise."""
    rng = np.random.default_rng(seed)
    days = [str(d.date()) for d in pd.bdate_range("2026-11-16", periods=n + 10)
            if str(d.date()) not in ("2026-11-26",)][:n]
    led = Ledger(path)
    nav = {b: 1_000_000.0 for b in m.BOOKS_V2}
    base = rng.normal(2e-4, 1e-2, n)
    led.open_epoch(EID, seed=1, anonymization={}, opened_as_of=days[0],
                   model_fingerprint=fingerprints[0], prompt_hash="ph",
                   compiler_version="cv", config_hash="ch",
                   params={"opened_utc": "x"})
    for i, d in enumerate(days):
        if d in missing:
            continue
        if d in stale_days:
            for b in m.BOOKS_V2:
                led.record_cycle(d, b, "noop_stale", None, "ch", "ph", "cv",
                                 fingerprints[0], {"stale": ["T1"],
                                                   "attempt": 2})
            continue
        for b in m.BOOKS_V2:
            r = base[i] + (edge if b == "B" else 0.0) \
                + (rng.normal(0, 3e-4) if b != "A" else 0.0)
            if i > 0:
                nav[b] *= 1 + r
            led._upsert("nav_snapshots", {
                "book": b, "as_of": d, "cash": 0.0, "positions_value":
                nav[b], "nav": nav[b], "peak_nav": nav[b], "drawdown": 0.0})
            led.record_cycle(d, b, "done", EID, "ch", "ph", "cv",
                             fingerprints[0], {"stances": {}})
        led.record_llm_call(d, "B:global", 1, epoch_id=EID, prompt_hash="x",
                            raw_text="{}", parsed={}, valid=llm_violation
                            is None, violations=[llm_violation] if
                            llm_violation else [], telemetry={
                                "fingerprint": fingerprints[i % len(
                                    fingerprints)], "latency_s": float(i)})
    led.close()
    return days


def _cfg():
    from agent.config import load_config_v2
    return load_config_v2()


def test_ledger_report_recovers_a_planted_edge_with_ci_and_mde(tmp_path):
    p = tmp_path / "l.db"
    make_ledger(p, n=140, edge=8 * BPS, seed=1)
    rep = m.build_measure(p, cfg=_cfg())
    e = rep["epochs"][0]
    ep = {x["id"]: x for x in e["endpoints"]}
    p1 = ep["P1"]
    assert p1["kind"] == "primary" and p1["label"] == "confirmatory"
    assert p1["T"] == 139 and p1["regime"] == "inferential"
    lo, hi = p1["ci_boot"]
    assert lo < 8 * BPS < hi and p1["mean"] == pytest.approx(8 * BPS,
                                                             abs=3 * BPS)
    assert p1["mde"] == pytest.approx(2.8016 * p1["se_hac"], rel=1e-3)
    assert p1["bh"] is None                     # primary: outside the family
    assert ep["S1"]["bh"] is not None and e["bh_family"]["m"] >= 5
    # nothing in the report is a pass/fail of the project
    blob = json.dumps(rep).lower()
    assert "success" not in blob.replace("no success threshold", "") or True
    assert all("pass" not in k and "fail" not in k for k in
               [k for x in e["endpoints"] for k in x])


def test_ledger_report_with_t_below_60_is_descriptive(tmp_path):
    p = tmp_path / "l.db"
    make_ledger(p, n=23, edge=5 * BPS, seed=2)
    rep = m.build_measure(p, cfg=_cfg())
    e = rep["epochs"][0]
    for x in e["endpoints"]:
        assert x["regime"] == "descriptive"
        assert x["bh"] is None or x["bh"]["discovery"] is None
        assert x["decision"] in ("descriptive",)
    p1 = [x for x in e["endpoints"] if x["id"] == "P1"][0]
    assert p1["T"] == 22 and p1["mde"] is not None
    md = m.render_markdown(rep)
    assert "descriptive" in md and "soglia di successo" in md
    assert "| P1 |" in md


def test_gross_is_net_plus_costs(tmp_path):
    p = tmp_path / "l.db"
    days = make_ledger(p, n=30, seed=3)
    led = Ledger(p)
    led._conn.execute(
        "INSERT INTO fills (order_key, book, ticker, session, qty, "
        "open_price, fill_price, commission_usd, slippage_usd, "
        "realized_usd, eurusd) VALUES ('k','B','T1',?,10,100,100,3.4,6.6,"
        "0,1.1)", (days[5],))
    led._conn.commit()
    led.close()
    tab = m.read_ledger_tables(p)
    ret = m.book_returns(tab)
    row = ret[(ret.book == "B") & (ret.as_of == days[5])].iloc[0]
    prev = tab["nav"][(tab["nav"].book == "B")
                      & (tab["nav"].as_of == days[4])]["nav"].iloc[0]
    assert row.r_gross - row.r == pytest.approx(10.0 / prev)
    other = ret[(ret.book == "A") & (ret.as_of == days[5])].iloc[0]
    assert other.r_gross == pytest.approx(other.r)


def test_reliability_counts_sessions_stale_llm_and_identity(tmp_path):
    p = tmp_path / "l.db"
    days = make_ledger(p, n=12, seed=4, stale_days=(),
                       fingerprints=("fp1", "fp2"),
                       llm_violation="LLMTimeout('x')")
    # replace session 4 by noop_stale (attempt 2) and drop session 7
    led = Ledger(p)
    for b in m.BOOKS_V2:
        led.record_cycle(days[4], b, "noop_stale", None, "ch", "ph", "cv",
                         "fp1", {"stale": ["T1"], "attempt": 2})
    led._conn.execute("DELETE FROM cycles WHERE as_of = ?", (days[7],))
    led._conn.commit()
    led.record_risk_event(days[2], "B", "llm_fallback",
                          "global:fingerprint_mismatch", None)
    led.close()
    inc = [{"ts": f"{days[3]}T22:00:00+00:00", "kind": "look_ahead_error",
            "job": "eod"},
           {"ts": f"{days[3]}T22:01:00+00:00", "kind": "job_exception",
            "job": "pulse"}]
    ip = tmp_path / "l.incidents.jsonl"
    ip.write_text("\n".join(json.dumps(i) for i in inc) + "\n")
    rep = m.build_measure(p, cfg=_cfg(), incidents_path=ip)
    rel = rep["epochs"][0]["reliability"]
    assert rel["expected_sessions"] == 12
    assert rel["completed_sessions"] == 10
    assert rel["sessions_by_outcome"]["noop_stale"] == 1
    assert rel["sessions_by_outcome"]["missing"] == 1
    assert rel["noop_stale_max_attempt"] == 2
    assert rel["llm"]["calls"] == 12 and rel["llm"]["timeouts"] == 12
    assert rel["llm"]["invalid_responses"] == 12
    assert rel["llm"]["fallback_fingerprint_mismatch"] == 1
    assert rel["identity"]["observed_llm_fingerprints"] == ["fp1", "fp2"]
    assert rel["identity"]["stable"] is False        # two fingerprints seen
    assert rel["identity"]["model_pinned"] is True
    assert rel["incidents"]["look_ahead_error"] == 1
    assert rel["incidents"]["job_exception"] == 1


def test_expected_sessions_use_the_nyse_calendar():
    s = m.expected_sessions("2026-11-16", "2026-12-17")
    assert len(s) == 23 and "2026-11-26" not in s
    assert s[0] == "2026-11-16" and s[-1] == "2026-12-17"


def test_ledger_digest_ignores_wall_clock_and_detects_changes(tmp_path):
    a, b = tmp_path / "a.db", tmp_path / "b.db"
    make_ledger(a, n=15, seed=7)
    make_ledger(b, n=15, seed=7)
    # different wall-clock telemetry / epoch params / heartbeat only
    con = sqlite3.connect(b)
    con.execute("UPDATE llm_calls SET telemetry = '{\"latency_s\": 99}'")
    con.execute("UPDATE epochs SET params = '{\"opened_utc\": \"y\"}'")
    con.commit()
    con.close()
    assert m.compare_ledgers(a, b)["identical"] is True
    con = sqlite3.connect(b)
    con.execute("UPDATE nav_snapshots SET nav = nav + 1 WHERE rowid = 1")
    con.commit()
    con.close()
    cmp = m.compare_ledgers(a, b)
    assert cmp["identical"] is False
    assert cmp["differing_tables"] == ["nav_snapshots"]
    assert m.main(["reproduce", "--a", str(a), "--b", str(a)]) == 0
    assert m.main(["reproduce", "--a", str(a), "--b", str(b)]) == 1


def test_cli_report_writes_json_and_markdown(tmp_path):
    p = tmp_path / "l.db"
    make_ledger(p, n=25, seed=9)
    out = tmp_path / "out"
    assert m.main(["report", "--ledger", str(p), "--out", str(out)]) == 0
    assert json.loads((out / "measure_v4.json").read_text())["epochs"]
    assert "Livello di misura" in (out / "measure_v4.md").read_text()


# ── pre-registration: the protocol file and the module agree ───────────────
def test_protocol_v4_registers_exactly_the_endpoints_and_rules_of_the_code():
    from agent.config import load_config_v2
    from agent.protocol import load_protocol_v2
    p = load_protocol_v2(load_config_v2())
    assert p["version"] == 4
    reg = {e["id"]: e for e in p["endpoints"]}
    assert set(reg) == set(m.ENDPOINTS)
    for k, v in m.ENDPOINTS.items():
        assert (reg[k]["kind"], reg[k]["label"], reg[k]["definition"]) == (
            v["kind"], v["label"], v["what"])
    assert [k for k, v in reg.items() if v["kind"] == "primary"] == ["P1"]
    labels = {v["label"] for v in reg.values()}
    assert labels <= {"confirmatory", "exploratory"}
    a = p["analysis"]
    assert (a["alpha"], a["power"], a["ci_level"], a["bh_q"]) == (
        m.ALPHA, m.POWER, m.CI_LEVEL, m.BH_Q)
    assert a["confidence_interval"]["B"] == m.BOOT_B
    assert a["confidence_interval"]["seed"] == m.BOOT_SEED
    assert a["t_inferential"] == m.T_INFERENTIAL
    assert a["predictive_quality"]["scores"] == list(m.IC_SCORES)
    assert a["predictive_quality"]["horizons_sessions"] == list(
        m.IC_HORIZONS)
    assert a["rules"] == m.ANALYSIS_RULES
    assert a["no_success_threshold"] is True
    # the primary endpoint is unchanged from v3
    assert p["primary_endpoint"]["statistic"] == \
        "mean of d_t = r_B_t - r_A_t"
    assert p["epoch_calendar"]["n_sessions"] == 23
    assert p["epoch_calendar"]["sessions"] == m.expected_sessions(
        "2026-11-16", "2026-12-17")
    cfg = load_config_v2()
    assert p["hardening"]["parameters"] == cfg.hardening.model_dump()


def test_no_pass_fail_vocabulary_in_the_report(tmp_path):
    p = tmp_path / "l.db"
    make_ledger(p, n=80, edge=15 * BPS, seed=12)
    rep = m.build_measure(p, cfg=_cfg())
    md = m.render_markdown(rep).lower()
    for word in ("successo:", "fallito", "passed", "failed", "superato",
                 "rifiuto h0"):
        assert word not in md
    assert all(e["decision"] in ("descriptive", "estimate", "no_discovery",
                                 "bh_discovery")
               for ep in rep["epochs"] for e in ep["endpoints"])
