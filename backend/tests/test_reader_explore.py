"""reader.explore: E0 on a synthetic world (news, universe, prices) with a known relation between news and returns."""
# flake8: noqa: E501
import json
from datetime import date

import numpy as np
import pandas as pd
import pytest

from reader import explore as E
from reader import timing as T
from reader.archiver.store import NewsStore
from reader.history.prices import PricePanel
from reader.ratelimit import QuotaExhausted
from reader_e0_helpers import (FIRST, LAST, TICKERS, FakeGemini, build_news, build_prices, build_universe, cfg_for,
                               headline, lm_csv, utc_8am_ny)
from research.trial_log import TrialLog


def world(tmp_path, extra_news=()):
    build_news(tmp_path / "news.db", extra=extra_news)
    build_universe(tmp_path / "hist")
    build_prices(tmp_path / "prices.db")
    lm_csv(tmp_path / "lm.csv")
    return tmp_path


def args_for(tmp_path, *more):
    base = ["e0", "--history-dir", str(tmp_path / "hist"), "--news-db", str(tmp_path / "news.db"),
            "--prices-db", str(tmp_path / "prices.db"), "--trial-log", str(tmp_path / "trials.jsonl"),
            "--out", str(tmp_path / "out"), "--lm-dictionary", str(tmp_path / "lm.csv")]
    return E.build_parser().parse_args(base + list(more))


def run(tmp_path, *more, call=None, **gem):
    args = args_for(tmp_path, *more)
    return E.run_e0(args, cfg_for(tmp_path, **gem), gemini_call=call)


# ------------------------------------------------------------------------------ the guard (no override)
@pytest.mark.parametrize("frm,to", [("2026-01-05", "2026-01-30"), ("2026-10-01", "2026-10-30"),
                                    ("2025-12-20", "2026-01-12"), ("2025-12-24", "2025-12-31")])
def test_holdout_and_beyond_are_refused_before_anything_is_opened(tmp_path, frm, to, capsys):
    # nothing exists on disk: a refusal must happen before any database is touched
    rc = E.run_e0(args_for(tmp_path, "--from", frm, "--to", to), cfg_for(tmp_path), gemini_call=FakeGemini())
    assert rc == 4
    assert "REFUSED" in capsys.readouterr().err
    assert not (tmp_path / "trials.jsonl").exists() and not (tmp_path / "scores.db").exists()


def test_before_the_safe_start_is_refused(tmp_path):
    assert run(tmp_path, "--from", "2025-06-02", "--to", "2025-06-30") == 4


def test_the_exit_dates_count_for_the_guard(tmp_path):
    # the last signal day 2025-12-29 is in development, its h=5 exit (2026-01-06) is in the holdout
    assert run(tmp_path, "--from", "2025-12-22", "--to", "2025-12-29") == 4


def test_the_default_window_is_july_2025():
    assert (E.DEFAULT_FROM, E.DEFAULT_TO) == ("2025-07-01", "2025-07-31")
    assert E.HORIZONS == (1, 5) and E.TRIAL_LABEL == "exploratory" and E.TRIAL_NUMBER == 0


# ------------------------------------------------------------------------------ pipeline pieces
def test_funnel_counts_and_filters(tmp_path):
    extra = [
        {"headline": "T01 shares are trading higher after report", "symbols": ["T01"], "created_at": utc_8am_ny(date(2025, 7, 2)), "updated_at": utc_8am_ny(date(2025, 7, 2))},
        {"headline": "Market roundup", "symbols": ["T01", "T02", "T03", "T04"], "created_at": utc_8am_ny(date(2025, 7, 2)), "updated_at": utc_8am_ny(date(2025, 7, 2))},
        {"headline": "T01 other provider story", "symbols": ["T01"], "source": "reuters", "created_at": utc_8am_ny(date(2025, 7, 2)), "updated_at": utc_8am_ny(date(2025, 7, 2))},
        {"headline": "T01 before the safe start", "symbols": ["T01"], "created_at": "2025-06-30T15:00:00Z", "updated_at": "2025-06-30T15:00:00Z"},
        {"headline": "T01 after the window", "symbols": ["T01"], "created_at": "2025-08-01T00:00:00Z", "updated_at": "2025-08-01T00:00:00Z"},   # 20:00 on 31 July -> OPEN(1 Aug)
        {"headline": "Unknown ticker news", "symbols": ["NOTINUNIVERSE"], "created_at": utc_8am_ny(date(2025, 7, 2)), "updated_at": utc_8am_ny(date(2025, 7, 2))},
        {"headline": "T01 unusual summary", "summary": "Shares are trading lower today", "symbols": ["T01"], "created_at": utc_8am_ny(date(2025, 7, 2)), "updated_at": utc_8am_ny(date(2025, 7, 2))},
    ]
    w = world(tmp_path, extra)
    store = NewsStore(w / "news.db", readonly=True)
    uni, _, surv = E.load_universe_maps(w / "hist", ["2025-07"])
    rows, f = E.build_rows(store, uni, FIRST, LAST, safe_start=date(2025, 7, 1))
    n_sessions = 22
    assert surv is True
    assert f.excluded_price_move_headline == 1 and f.excluded_price_move_summary_only == 1
    assert f.after_relevance == f.benzinga_items_in_range - 1                         # the 4-symbol roundup
    texts = {r.headline for r in rows}
    assert "Market roundup" not in texts and "T01 other provider story" not in texts and "T01 before the safe start" not in texts
    assert "T01 after the window" not in texts and "Unknown ticker news" not in texts
    assert len(rows) == n_sessions * len(TICKERS) == f.after_dedup_items
    assert all(r.auction.kind == "OPEN" for r in rows)                                 # all published at 08:00 NY
    assert f.pairs_outside_window_or_auction == 1                                      # the 31-July-evening item goes to OPEN(1 Aug), outside the window


def test_dedup_keeps_the_earliest_headline_of_a_stock_auction(tmp_path):
    d = date(2025, 7, 2)
    extra = [{"headline": headline("T01", 1, d)[:-1] + "X]", "symbols": ["T01"], "created_at": "2025-07-02T12:30:00Z",
              "updated_at": "2025-07-02T12:30:00Z"}]            # near-duplicate of T01's 08:00 headline, 30 minutes later
    w = world(tmp_path, extra)
    uni, _, _ = E.load_universe_maps(w / "hist", ["2025-07"])
    rows, f = E.build_rows(NewsStore(w / "news.db", readonly=True), uni, FIRST, LAST, safe_start=date(2025, 7, 1))
    assert f.dropped_by_dedup == 1 and len(rows) == 22 * len(TICKERS)


def test_holding_returns_cover_open_close_dividends_and_missing_prices():
    idx = pd.to_datetime(["2025-07-01", "2025-07-02", "2025-07-03", "2025-07-07", "2025-07-08"])
    op = pd.DataFrame({"A": [10, 11, 12, 13, 14.0]}, index=idx)
    cl = pd.DataFrame({"A": [10.5, 11.5, 12.5, 13.5, 14.5]}, index=idx)
    div = pd.DataFrame({"symbol": ["A"], "ex_date": [pd.Timestamp("2025-07-03")], "value": [0.5]})
    panel = PricePanel(open=op, high=cl, low=op, close=cl, volume=cl, raw_close=cl, dividends=div, basis="split_adjusted", source="t")
    tab = pd.DataFrame({"ticker": ["A", "A", "A", "ZZ"],
                        "auction": [T.Auction(date(2025, 7, 1), "OPEN"), T.Auction(date(2025, 7, 1), "CLOSE"),
                                    T.Auction(date(2025, 7, 3), "CLOSE"), T.Auction(date(2025, 7, 1), "OPEN")]})
    h1 = E.holding_returns(tab, panel, 1)
    assert h1[0] == pytest.approx(10.5 / 10 - 1)                       # OPEN(d) -> CLOSE(d)
    assert h1[1] == pytest.approx((11.5 + 0.0) / 10.5 - 1)             # CLOSE(d) -> CLOSE(d+1), no dividend in (d, d+1]
    assert h1[2] == pytest.approx(13.5 / 12.5 - 1)                     # ex-date 07-03 is the ENTRY session: not received
    assert np.isnan(h1[3])                                            # no prices for ZZ
    h2 = E.holding_returns(tab, panel, 2)
    assert h2[1] == pytest.approx((12.5 + 0.5) / 10.5 - 1)             # CLOSE(07-01) -> CLOSE(07-03) receives the 07-03 dividend
    assert h2[0] == pytest.approx((11.5 + 0.0) / 10 - 1)               # OPEN(07-01) -> CLOSE(07-02)
    h5 = E.holding_returns(tab, panel, 5)
    assert h5[0] == pytest.approx((14.5 + 0.5) / 10 - 1)               # OPEN(07-01) -> CLOSE(07-08): both dividends-days inside (07-03)
    h6 = E.holding_returns(tab, panel, 6)
    assert np.isnan(h6[0])                                            # exit session 07-09 is beyond the loaded prices


def test_plan_fits_or_samples_with_a_fixed_seed():
    rows = [E.Row(f"n{i}", f"T{i % 40:02d}", "C", "large", T.Auction(date(2025, 7, 1 + (i // 40) % 20 + (0 if (i // 40) % 20 < 3 else 4)), "OPEN"), "x", "h", "") for i in range(400)]
    p = E.make_plan(rows, batch_size=25, budget_requests=100, requests_per_day=250)
    assert not p.sampled and p.requests_full == 16 and len(p.selected) == p.n_stock_auctions
    q = E.make_plan(rows, batch_size=25, budget_requests=4, requests_per_day=250)
    assert q.sampled and q.requests_sample <= 4 and q.n_items_sample <= 100
    assert q.selected == E.make_plan(rows, batch_size=25, budget_requests=4, requests_per_day=250).selected
    assert q.as_dict()["sample_digest"] == E.make_plan(rows, batch_size=25, budget_requests=4, requests_per_day=250).as_dict()["sample_digest"]
    other = E.make_plan(rows, batch_size=25, budget_requests=4, requests_per_day=250, seed=1)
    assert other.selected != q.selected
    assert q.days_of_free_quota_full == pytest.approx(16 / 250)


# ------------------------------------------------------------------------------ end to end
def test_e0_end_to_end_reports_a_clearly_positive_ic_for_a_scorer_that_reads_the_news(tmp_path, capsys):
    world(tmp_path)
    call = FakeGemini()
    assert run(tmp_path, call=call) == 0
    log = TrialLog(tmp_path / "trials.jsonl")
    ok, problems = log.verify()
    assert ok, problems
    rows = log.read()
    got = {(r["scorer"], r["horizon"]): r for r in rows}
    assert set(got) == {(s, h) for s in ("gemini", "lm", "lm_full", "random") for h in (1, 5)}
    assert all(r["label"] == "exploratory" and r["trial"] == 0 and r["trial_name"] == "E0" and r["window"]["kind"] == "dev"
               and r["unit"] == "nyse_session" and r["study_id"] == "reader" for r in rows)
    assert len({r["config_sha256"] for r in rows}) == 1 and all(len(r["row_hash"]) == 64 for r in rows)
    g1, l1, r1 = (got[(s, 1)]["stats"] for s in ("gemini", "lm", "random"))
    assert g1["mean"] > 0.5 and l1["mean"] > 0.5                       # news determines the next-day move here
    assert abs(r1["mean"]) < 0.25 and g1["mean"] > r1["mean"]          # the random control has no information
    assert g1["T"] == 22 and g1["regime"] == "descriptive" and g1["mde"] > 0
    assert g1["n_obs"] == 22 * len(TICKERS) and g1["n_missing_prices"] == 0
    assert got[("gemini", 5)]["stats"]["lag"] == 4                       # max(hac_lag(22) = 2, h - 1 = 4)
    # scorers read headline + summary only: the fake saw no number field
    assert all("price" not in c.lower() for c in call.calls)
    md = next((tmp_path / "out").glob("e0_*.md")).read_text()
    assert "DESCRIPTIVE" in md and "SURVIVORSHIP" in md and "MDE" in md and "T (days)" in md
    js = json.loads(next((tmp_path / "out").glob("e0_*.json")).read_text())
    assert js["plan"]["sampled"] is False and js["label"] == "exploratory" and js["survivorship_bias"] is True
    assert js["results"]["gemini"]["1"]["T"] == 22 and js["gemini_usage"]["requests_ok"] == 22 * len(TICKERS) // 5 + 1


def test_rerunning_adds_repeat_lines_but_asks_gemini_nothing_new(tmp_path):
    world(tmp_path)
    call = FakeGemini()
    assert run(tmp_path, call=call) == 0
    n_calls = len(call.calls)
    assert run(tmp_path, call=call) == 0
    assert len(call.calls) == n_calls                                   # scores are persisted and never overwritten
    rows = TrialLog(tmp_path / "trials.jsonl").read()
    assert len(rows) == 16 and {r["repeat"] for r in rows} == {0, 1}      # a repeat is recorded, not hidden


def test_over_budget_draws_a_fixed_seed_sample_used_by_every_scorer(tmp_path):
    world(tmp_path)
    call = FakeGemini()
    assert run(tmp_path, "--budget-requests", "10", call=call) == 0       # 528 items need 106 requests of 5
    assert len(call.calls) == 10
    js = json.loads(next((tmp_path / "out").glob("e0_*.json")).read_text())
    p = js["plan"]
    assert p["sampled"] is True and p["requests_sample"] <= 10 and p["n_items_sample"] <= 50
    assert js["tables_summary"]["gemini"]["stock_auctions"] == js["tables_summary"]["lm"]["stock_auctions"] == \
        js["tables_summary"]["random"]["stock_auctions"] == p["n_stock_auctions_sample"]
    assert js["tables_summary"]["lm_full"]["stock_auctions"] == 22 * len(TICKERS)
    assert "SAMPLED" in next((tmp_path / "out").glob("e0_*.md")).read_text()
    first_digest = p["sample_digest"]
    assert run(tmp_path, "--budget-requests", "10", call=call) == 0
    assert len(call.calls) == 10                                          # same sample, nothing new to score
    last = json.loads(sorted((tmp_path / "out").glob("e0_*.json"))[-1].read_text())
    assert last["plan"]["sample_digest"] == first_digest


def test_quota_stop_writes_no_evaluation_and_a_rerun_completes(tmp_path):
    world(tmp_path)
    inner = FakeGemini()

    class Flaky:
        def __init__(self):
            self.ok_left = 3
            self.calls = inner.calls

        async def __call__(self, *a, **kw):
            if self.ok_left == 0:
                raise QuotaExhausted("2026-11-09", 250, 250)
            self.ok_left -= 1
            return await inner(*a, **kw)
    flaky = Flaky()
    assert run(tmp_path, "--budget-requests", "20", call=flaky) == 3
    assert not (tmp_path / "trials.jsonl").exists()                        # nothing evaluated, nothing registered
    assert not list((tmp_path / "out").glob("*")) if (tmp_path / "out").exists() else True
    flaky.ok_left = 10 ** 6
    assert run(tmp_path, "--budget-requests", "20", call=flaky) == 0
    assert len(inner.calls) == 20                                           # 3 before the stop + 17 after: no item asked twice
    assert len(TrialLog(tmp_path / "trials.jsonl").read()) == 8


def test_plan_only_scores_nothing_and_writes_nothing(tmp_path, capsys):
    world(tmp_path)
    call = FakeGemini()
    assert run(tmp_path, "--plan-only", call=call) == 0
    assert call.calls == [] and not (tmp_path / "trials.jsonl").exists()
    out = capsys.readouterr()
    assert "GEMINI PLAN" in out.err and json.loads(out.out)["plan"]["n_items"] == 22 * len(TICKERS)


def test_no_gemini_runs_the_dictionary_only_and_skips_the_random_control(tmp_path):
    world(tmp_path)
    assert run(tmp_path, "--no-gemini") == 0
    scorers = {r["scorer"] for r in TrialLog(tmp_path / "trials.jsonl").read()}
    assert scorers == {"lm", "lm_full"}


def test_missing_inputs_give_actionable_errors(tmp_path, capsys):
    assert run(tmp_path, "--plan-only", call=FakeGemini()) == 2             # no universe snapshot
    assert "universe" in capsys.readouterr().err
    build_universe(tmp_path / "hist")
    assert run(tmp_path, "--plan-only", call=FakeGemini()) == 2             # no news database
    assert "news" in capsys.readouterr().err


def test_gemini_key_is_required_only_when_something_is_to_be_scored(tmp_path, monkeypatch, capsys):
    world(tmp_path)
    monkeypatch.delenv("READER_GEMINI_API_KEY", raising=False)
    assert run(tmp_path) == 2
    assert "READER_GEMINI_API_KEY" in capsys.readouterr().err


# ------------------------------------------------------------------------------ gemini-probe
def probe(tmp_path, *more, call=None):
    args = E.build_parser().parse_args(["gemini-probe", *more])
    return E.run_gemini_probe(args, cfg_for(tmp_path), gemini_call=call)


def test_probe_sends_one_request_with_invented_headlines_and_prints_the_model_version(tmp_path, capsys):
    call = FakeGemini()
    assert probe(tmp_path, call=call) == 0
    err = capsys.readouterr().err
    assert len(call.calls) == 1 and "model_version   : fake-001" in err and "quota used today:" in err
    assert "AAPL" in call.calls[0] and "headline" in call.calls[0]


def test_probe_passes_the_thinking_parameter_it_is_asked_to_try(tmp_path):
    seen = []

    async def call(user, **kw):
        seen.append(kw["thinking_config"])
        return await FakeGemini()(user, **kw)
    assert probe(tmp_path, "--thinking-budget", "0", call=call) == 0
    assert probe(tmp_path, "--thinking-level", "minimal", call=call) == 0
    assert probe(tmp_path, call=call) == 0
    assert seen == [{"thinkingBudget": 0}, {"thinkingLevel": "minimal"}, None]


def test_probe_reports_a_failed_request_without_raising(tmp_path, capsys):
    async def call(user, **kw):
        raise RuntimeError("HTTP 404: model not found")
    assert probe(tmp_path, call=call) == 1
    assert "PROBE FAILED" in capsys.readouterr().err


def test_probe_needs_the_key_when_it_is_not_faked(tmp_path, monkeypatch):
    monkeypatch.delenv("READER_GEMINI_API_KEY", raising=False)
    assert probe(tmp_path) == 2
