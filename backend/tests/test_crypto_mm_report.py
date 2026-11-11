"""
Replay report consistency (crypto/mm/report.py): which return the tests use (net when the fee is known), the exact
identity linking `mean R` to the decomposition totals (to 1e-9), and the explanation of every day used / excluded.
Synthetic data only.
"""

import json
from datetime import date

import numpy as np
import pytest

from crypto.mm import report as rep
from crypto.mm import sources as src
from crypto.mm import synthetic as sy
from crypto.mm.policies import FrozenGLFTPolicy, GLFTInputs, NullPolicy, TouchPolicy
from crypto.mm.simulator import Agent, SimConfig, Simulator

MS = 1_000_000
S = 1_000_000_000
CAPITAL = 1000.0
SIM_STATS = {"events": 1, "trades": 1, "books": 1, "gaps": 0, "regressions": {}}


def _world(hours, *, fee, first=date(2024, 3, 1), with_funding=True):
    spec = sy.SynthSpec(
        start_ns=src.day_start_ns(first),
        duration_s=hours * 3600,
        A=0.4,
        k=0.6,
        sigma_bps=1.0,
        book_dt_s=2.0,
        xi_bps=0.2,
        seed=3,
    )
    cfg = SimConfig(
        tick=0.0001,
        order_qty=0.2,
        max_units=4,
        capital=CAPITAL,
        maker_fee=fee,
        participation_cap=None,
        horizons_ns=(5 * S, 30 * S),
        decomp_horizon_ns=30 * S,
    )
    agents = [
        Agent("null", NullPolicy(), 50 * MS, cfg),
        Agent("P0", TouchPolicy(), 50 * MS, cfg),
        Agent("P1", FrozenGLFTPolicy(GLFTInputs(0.3, 0.3, 0.6, 1.0, 0.01, 4, 0.2)), 200 * MS, cfg),
    ]
    funding = [(src.day_start_ns(first) + 8 * 3600 * S, 1e-4)] if with_funding else []
    sim = Simulator(agents, cfg, funding)
    sim.run(list(sy.generate(spec)))
    return agents


@pytest.fixture(scope="module")
def agents_fee():
    return _world(30.0, fee=0.0002)  # 1 complete UTC day + a partial second day (6 h)


@pytest.fixture(scope="module")
def agents_nofee():
    return _world(30.0, fee=None)


# ── the identities ─────────────────────────────────────────────────────────────────────────────
def test_mean_R_times_days_times_capital_equals_the_sum_of_the_decomposition(agents_fee):
    s = rep.summarize(agents_fee, fee_known=True)
    for key, a in s["per_agent"].items():
        r = a["reconciliation"]
        assert r["rows"] == 2 and r["days_used"] == 1 and r["days_excluded"] == 1, key
        # per-day identities: gross = initial + spread + markout + inventory - funding ; net = gross - fees
        assert r["max_gross_component_residual"] < 1e-9 and r["max_net_component_residual"] < 1e-9
        # mean R * |F| * C = sum of the P&L of the days used (gross and net), to 1e-9
        assert a["ret"]["mean"] * r["days_used"] * CAPITAL == pytest.approx(r["sum_gross_used"], abs=1e-9)
        assert a["ret_net"]["mean"] * r["days_used"] * CAPITAL == pytest.approx(r["sum_net_used"], abs=1e-9)
        assert r["mean_R_gross_error"] < 1e-12 and r["mean_R_net_error"] < 1e-12
        # all rows = days used + excluded days
        assert r["sum_gross_all"] == pytest.approx(r["sum_gross_used"] + r["sum_gross_excluded"], abs=1e-9)
        assert r["sum_net_all"] == pytest.approx(r["sum_net_used"] + r["sum_net_excluded"], abs=1e-9)
        # the totals over the days used are what the table shows: spread + markout + inventory* - funding = gross
        t = a["totals_used"]
        assert t["spread"] + t["markout"] + t["inventory"] + t["initial_inventory"] - t["funding"] == pytest.approx(
            t["gross"], abs=1e-9
        )
        assert t["gross"] - t["fees"] == pytest.approx(t["net"], abs=1e-9)
        # totals over every row (back-compat key) include the partial day
        assert a["totals"]["gross"] == pytest.approx(r["sum_gross_all"], abs=1e-9)


def test_the_partial_day_is_what_separates_mean_R_from_the_all_rows_total(agents_fee):
    """The mismatch seen on the real replay: sum over ALL rows / (C * days used) is not mean R."""
    a = rep.summarize(agents_fee, fee_known=True)["per_agent"]["P0@50ms"]
    r = a["reconciliation"]
    naive = r["sum_gross_all"] / (CAPITAL * r["days_used"])
    assert r["sum_gross_excluded"] != 0.0
    assert naive != pytest.approx(a["ret"]["mean"], abs=1e-9)
    assert naive - a["ret"]["mean"] == pytest.approx(r["sum_gross_excluded"] / (CAPITAL * r["days_used"]), abs=1e-12)


# ── gross vs net ────────────────────────────────────────────────────────────────────────────────
def test_with_a_known_fee_the_tests_use_the_net_return(agents_fee):
    s = rep.summarize(agents_fee, fee_known=True)
    assert s["series"] == "net"
    p0 = s["per_agent"]["P0@50ms"]
    assert p0["ret_net"]["mean"] < p0["ret"]["mean"]  # fees are paid: strictly lower than gross
    assert p0["headline"] is p0["ret_net"] and p0["series"] == "net"
    t = next(x for x in s["tests"] if x["test"].startswith("P0@50ms vs null"))
    assert "net" in t["test"] and t["mean"] == p0["ret_net"]["mean"] and t["mean"] != p0["ret"]["mean"]
    assert p0["ret_net"]["mean"] == pytest.approx((p0["totals_used"]["net"]) / CAPITAL / p0["days"], abs=1e-12)
    # the null agent trades nothing: gross == net == 0
    assert s["per_agent"]["null@50ms"]["ret_net"]["mean"] == 0.0


def test_with_an_unknown_fee_only_gross_exists_and_is_labelled(agents_nofee):
    s = rep.summarize(agents_nofee, fee_known=False)
    assert s["series"] == "gross"
    p0 = s["per_agent"]["P0@50ms"]
    assert "ret_net" not in p0 and "fees" not in p0["totals_used"] and "net" not in p0["totals_used"]
    assert p0["headline"] is p0["ret"]
    assert all("gross" in t["test"] for t in s["tests"])
    r = p0["reconciliation"]
    assert "sum_net_used" not in r and r["mean_R_gross_error"] < 1e-12


# ── explanation of days used / excluded ────────────────────────────────────────────────────────────
def _meta(first="2024-03-01", last="2024-03-03", fee=0.0002):
    return {
        "symbol": "SYN",
        "source": "bulk",
        "window": f"{first}..{last}",
        "first_day": first,
        "last_day": last,
        "holdout_start": "2026-08-01",
        "maker_fee": fee,
        "funding_note": "x",
        "calibration_sha256": "0",
        "capital": CAPITAL,
        "order_notional": 20,
        "max_units": 4,
        "participation_cap": None,
        "gamma": 0.01,
        "fill_mode": "through",
        "horizons_ns": [5 * S, 30 * S],
    }


def test_report_lists_days_used_and_excluded_with_the_reason(tmp_path, agents_fee):
    summ = rep.write(tmp_path, agents_fee, _meta(), SIM_STATS)
    det = {d["day"]: d for d in summ["days_detail"]}
    assert det["2024-03-01"]["status"] == "used"
    assert det["2024-03-02"]["status"] == "excluded_partial"
    assert det["2024-03-02"]["covered_s"] == pytest.approx(6 * 3600, abs=60)  # 6 h of data on the second day
    assert "06:" in det["2024-03-02"]["reason"] or "05:" in det["2024-03-02"]["reason"]
    assert det["2024-03-03"]["status"] == "no_row"  # requested, but no market event
    md = (tmp_path / "report.md").read_text()
    assert "window requested: 2024-03-01..2024-03-03 (3 UTC days)" in md
    assert "days used in the statistics: 1" in md
    assert "excluded days: 2024-03-02 (excluded_partial); 2024-03-03 (no_row)" in md
    assert "## Reconciliation of mean R with the totals (exact)" in md and "## Days (requested window)" in md
    assert "| mean R gross | mean R net |" in md and "series: NET" in md
    saved = json.loads((tmp_path / "summary.json").read_text())
    assert saved["series"] == "net" and saved["days"] == 1 and len(saved["days_detail"]) == 3
    csv_head = (tmp_path / "daily.csv").read_text().splitlines()[0].split(",")
    assert csv_head[-1] == "covered_s"  # appended at the end: earlier column positions are unchanged


def test_report_without_fee_has_no_net_column_and_says_so(tmp_path, agents_nofee):
    rep.write(tmp_path, agents_nofee, _meta(fee=None), SIM_STATS)
    md = (tmp_path / "report.md").read_text()
    assert "series: GROSS" in md and "only the **gross** return exists" in md
    assert "mean R net" not in md


def test_when_no_day_is_complete_all_rows_are_used_and_nothing_is_hidden():
    agents = _world(3.0, fee=0.0002, with_funding=False)  # a single partial day
    s = rep.summarize(agents, fee_known=True)
    r = s["per_agent"]["P0@50ms"]["reconciliation"]
    assert r["rows"] == 1 and r["days_used"] == 1 and r["days_excluded"] == 0
    assert r["mean_R_net_error"] < 1e-12
    det = rep.days_detail(s["rows"], _meta(first="2024-03-01", last="2024-03-01"))
    assert [d["status"] for d in det] == ["used"]


def test_daily_csv_row_count_and_values_are_consistent_with_the_summary(tmp_path, agents_fee):
    summ = rep.write(tmp_path, agents_fee, _meta(), SIM_STATS)
    lines = (tmp_path / "daily.csv").read_text().splitlines()
    assert len(lines) == 1 + 3 * 2  # 3 agents x 2 rows (one complete day + one partial)
    hdr = lines[0].split(",")
    rows = [dict(zip(hdr, ln.split(","))) for ln in lines[1:]]
    p0 = [r for r in rows if r["policy"] == "P0" and r["partial"] == "False"]
    assert len(p0) == 1
    assert float(p0[0]["ret_net"]) == pytest.approx(summ["per_agent"]["P0@50ms"]["ret_net"]["mean"], abs=1e-12)
    assert np.isfinite(float(p0[0]["covered_s"]))
