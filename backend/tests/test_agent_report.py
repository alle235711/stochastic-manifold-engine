"""
Phase 5 — protocol report: HAC lag and test against a hand-written
Newey-West, edge cases, book statistics by hand, returns attributed to the
deciding epoch and never aggregated across epochs, read-only ledger, CLI.
"""

import math

import numpy as np
import pandas as pd
import pytest
from scipy.stats import norm

from agent import report
from agent.cycle import BOOKS, run_cycle
from agent.ledger import ALL_STATE_TABLES
from agent.protocol import load_protocol
from agent_helpers import make_deps, test_config

REL = 1e-12


def test_hac_lag_formula_matches_the_protocol():
    proto = load_protocol()["primary_endpoint"]
    assert proto["hac_lag"] == "floor(4 * (T / 100) ** (2 / 9))"
    assert proto["alpha"] == report.ALPHA == 0.05
    for t in (3, 30, 100, 505, 935, 1000):
        assert report.hac_lag(t) == math.floor(4 * (t / 100) ** (2 / 9))
    assert [report.hac_lag(t) for t in (30, 100, 505, 1000)] == [3, 4, 5, 6]


def _newey_west_se(x, lag):
    x = np.asarray(x, dtype=float)
    n = x.size
    u = x - x.mean()
    s = u @ u / n
    for j in range(1, lag + 1):
        s += 2.0 * (1.0 - j / (lag + 1.0)) * (u[j:] @ u[:-j]) / n
    return math.sqrt(s / n)


def test_hac_test_matches_hand_newey_west():
    rng = np.random.default_rng(5)
    e = rng.normal(0.0, 0.01, 505)
    x = np.empty_like(e)
    x[0] = e[0]
    for t in range(1, x.size):                       # AR(1), phi = 0.5
        x[t] = 0.5 * x[t - 1] + e[t]
    x += 0.001
    out = report.hac_mean_test(x)
    assert out["lag"] == 5 and out["T"] == 505
    assert out["se"] == pytest.approx(_newey_west_se(x, 5), rel=REL)
    assert out["t"] == pytest.approx(x.mean() / out["se"], rel=REL)
    assert out["p_one_sided"] == pytest.approx(norm.sf(out["t"]), rel=REL)
    assert out["reject"] == (out["p_one_sided"] < 0.05)
    neg = report.hac_mean_test(-x)
    assert neg["p_one_sided"] == pytest.approx(1 - out["p_one_sided"],
                                               rel=1e-9)
    assert neg["reject"] is False                    # one-sided


def test_hac_edge_cases():
    assert report.hac_mean_test([])["status"] == "insufficient"
    assert report.hac_mean_test([0.1, 0.2])["status"] == "insufficient"
    deg = report.hac_mean_test(np.zeros(40))
    assert deg["status"] == "degenerate" and deg["se"] == 0.0
    assert deg["p_one_sided"] is None and deg["reject"] is None


def test_book_stats_by_hand():
    r = pd.Series([0.1, -0.2, 0.05])
    to = pd.Series([0.5, 0.0, 0.1])
    s = report.book_stats(r, to)
    assert s["T"] == 3
    assert s["total_return"] == pytest.approx(1.1 * 0.8 * 1.05 - 1, rel=REL)
    assert s["max_drawdown"] == pytest.approx(0.2, rel=REL)
    assert s["sharpe"] == pytest.approx(
        math.sqrt(252) * r.mean() / r.std(ddof=1), rel=REL)
    assert s["turnover_ann"] == pytest.approx(0.2 * 252, rel=REL)
    assert report.book_stats(pd.Series([], dtype=float),
                             pd.Series([], dtype=float)) == {"T": 0}
    up = report.book_stats(pd.Series([0.01, 0.02]), pd.Series([0.0, 0.0]))
    assert up["max_drawdown"] == 0.0


@pytest.fixture
def two_epochs(tmp_path):
    """10 sessions under one config, 10 under another: two epochs."""
    deps, sess = make_deps(tmp_path)
    days = sess[-20:]
    for d in days[:10]:
        run_cycle(deps, d)
    deps.cfg = test_config(min_trade_bps=400.0)      # new config hash
    for d in days[10:]:
        run_cycle(deps, d)
    return deps, days


def test_returns_follow_the_deciding_epoch(two_epochs):
    deps, days = two_epochs
    led = deps.ledger
    e1, e2 = [e["epoch_id"] for e in led.epochs()]
    rep = report.build_report(led.path, deps.cfg)
    by_id = {e["epoch_id"]: e for e in rep["epochs"]}
    assert set(by_id) == {e1, e2}
    # return at days[10] is earned on holdings decided at days[9] (epoch 1)
    assert by_id[e1]["sessions"] == [days[1], days[10]]
    assert by_id[e2]["sessions"] == [days[11], days[19]]
    for b in BOOKS:
        assert by_id[e1]["books"][b]["all"]["T"] == 10
        assert by_id[e2]["books"][b]["all"]["T"] == 9
    assert by_id[e1]["primary"]["T"] == 10 and by_id[e2]["primary"]["T"] == 9
    nav = {r["as_of"]: r["nav"] for r in led.nav_history("B")}
    ret = report.book_returns(*[report._load(led.path)[k]
                                for k in ("nav", "cycles", "fills")])
    row = ret[(ret.book == "B") & (ret.as_of == days[5])].iloc[0]
    assert row.r == pytest.approx(nav[days[5]] / nav[days[4]] - 1, rel=REL)
    assert not any(k in rep for k in ("primary", "books", "A_minus_C"))


def test_report_is_read_only_and_cli_writes_outputs(two_epochs, tmp_path):
    deps, days = two_epochs
    h = deps.ledger.state_hash(ALL_STATE_TABLES)
    out = tmp_path / "rep"
    assert report.main(["--ledger", str(deps.ledger.path), "--out",
                        str(out)]) == 0
    assert deps.ledger.state_hash(ALL_STATE_TABLES) == h
    md = (out / "report.md").read_text()
    assert md.count("## Epoch") == 2 and "never aggregated" in md
    nav = pd.read_csv(out / "nav.csv")
    assert len(nav) == 3 * 19
    with pytest.raises(FileNotFoundError):
        report.build_report(tmp_path / "missing.db", deps.cfg)
