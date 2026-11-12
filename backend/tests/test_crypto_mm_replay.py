"""
C1 Phase 3: streaming sources in the real formats, the frozen split for recorded data (inactive by default),
holdout before any download, the simulator's fill rule and latency, the daily P&L identity inside the replay,
anti look-ahead (future perturbation and the estimator guard), and the CLI end to end on synthetic data.
"""

import hashlib
import json
from datetime import date, datetime, timezone

import httpx
import numpy as np
import pytest

from crypto import holdout
from crypto.bulk import BulkClient, BulkError
from crypto.fees import FeeBook
from crypto.mm import rec_split as rs
from crypto.mm import sources as src
from crypto.mm import synthetic as sy
from crypto.mm.__main__ import main
from crypto.mm.calibrate import Collector, calibrate
from crypto.mm.events import Book, Gap, Trade
from crypto.mm.policies import AdaptiveGLFTPolicy, FrozenGLFTPolicy, GLFTInputs, NullPolicy, TouchPolicy, View
from crypto.mm.simulator import Agent, SimConfig, Simulator
from models.market_making import LookAheadError
from research import registry as reg

TODAY = date(2026, 11, 9)
MS = 1_000_000
S = 1_000_000_000
NO_FEES = FeeBook({"binance": {"usdm": {"maker": None, "taker": None, "symbol_overrides": {}}}})


class NoNet:
    """A bulk client that fails the test if anything tries to download."""

    def __init__(self):
        self.calls = []

    def fetch_to_file(self, key, dest, **kw):
        self.calls.append(key)
        raise AssertionError(f"network access attempted: {key}")

    def fetch(self, key, **kw):
        self.calls.append(key)
        raise AssertionError(f"network access attempted: {key}")


def _spec(day, hours, **kw):
    base = dict(A=0.3, k=0.6, sigma_bps=1.0, book_dt_s=2.0, xi_bps=0.2, seed=3)
    base.update(kw)
    return sy.SynthSpec(start_ns=src.day_start_ns(day), duration_s=hours * 3600, **base)


def _split_file(tmp_path, start, end, frozen="2026-11-09T00:00:00Z"):
    p = tmp_path / "rec_split.json"
    p.write_text(json.dumps({"dev_start": start, "dev_end": end, "frozen_at": frozen, "note": "test"}))
    return p


# ── sources ─────────────────────────────────────────────────────────────────────────────────────


def test_recorder_files_roundtrip_and_a_split_is_required(tmp_path):
    ev = list(sy.generate(_spec(date(2026, 11, 10), 1.0)))
    root = tmp_path / "rec"
    sy.write_rec(ev, root, "SYNUSDT")
    lo, hi = src.day_start_ns(date(2026, 11, 10)), src.day_start_ns(date(2026, 11, 11))
    with pytest.raises(src.SourceError):
        list(src.iter_rec(root, "SYNUSDT", lo, hi, split=None))
    split = rs.load(_split_file(tmp_path, "2026-11-10T00:00:00Z", "2026-11-11T00:00:00Z"))
    got = list(src.iter_rec(root, "SYNUSDT", lo, hi, split=split))
    assert [(e.ts, type(e).__name__) for e in got] == [
        (e.ts, type(e).__name__) for e in sorted(ev, key=lambda e: (e.ts, 1 if isinstance(e, Trade) else 2))
    ]
    assert all(isinstance(e.ex_ms, int) for e in got if isinstance(e, Trade))  # rx - ex diagnostics available
    tight = rs.load(_split_file(tmp_path, "2026-11-10T00:00:00Z", "2026-11-10T00:30:00Z"))
    with pytest.raises(holdout.HoldoutViolation):
        list(src.iter_rec(root, "SYNUSDT", lo, hi, split=tight))  # window beyond dev_end refused


def test_recorder_gaps_are_read_from_the_event_log(tmp_path):
    root = tmp_path / "rec"
    (root / "_meta").mkdir(parents=True)
    t0 = src.day_start_ns(date(2026, 11, 10))
    lines = [
        {"type": "gap", "market": "usdm", "start_ns": t0 + 10 * S, "end_ns": t0 + 12 * S},
        {"type": "gap", "market": "spot", "start_ns": t0 + 20 * S, "end_ns": t0 + 21 * S},
        {"type": "heartbeat"},
    ]
    (root / "_meta" / "events.jsonl").write_text("\n".join(json.dumps(x) for x in lines))
    assert src.rec_gaps(root, "usdm", t0, t0 + 86400 * S) == [Gap(t0 + 12 * S, t0 + 10 * S)]


def test_rec_split_refuses_a_split_frozen_after_looking(tmp_path):
    split = rs.load(
        _split_file(tmp_path, "2026-11-10T00:00:00Z", "2026-11-24T00:00:00Z", frozen="2026-11-12T00:00:00Z")
    )
    regp = tmp_path / "r.jsonl"
    with pytest.raises(rs.RecSplitError):  # a split "frozen" in the future is not frozen
        rs.check_not_peeked(split, regp, now=datetime(2026, 11, 11, tzinfo=timezone.utc))
    now = datetime(2026, 11, 20, tzinfo=timezone.utc)
    rs.check_not_peeked(split, regp, now=now)  # empty registry: fine
    reg.append_trial(
        "crypto_mm_replay",
        label="exploratory",
        metrics={},
        config={"source": "bulk"},
        path=regp,
        now=datetime(2026, 11, 11, tzinfo=timezone.utc),
        git={"git_commit": None, "git_dirty": None},
    )
    rs.check_not_peeked(split, regp, now=now)  # a bulk run does not count
    reg.append_trial(
        "crypto_mm_calibrate",
        label="exploratory",
        metrics={},
        config={"source": "rec"},
        path=regp,
        now=datetime(2026, 11, 11, tzinfo=timezone.utc),
        git={"git_commit": None, "git_dirty": None},
    )
    with pytest.raises(rs.RecSplitError):
        rs.check_not_peeked(split, regp, now=now)
    bad = tmp_path / "bad.json"
    bad.write_text(
        json.dumps(
            {
                "dev_start": "2026-11-12T00:00:00Z",
                "dev_end": "2026-11-10T00:00:00Z",
                "frozen_at": "2026-11-09T00:00:00Z",
            }
        )
    )
    with pytest.raises(rs.RecSplitError):
        rs.load(bad)
    assert len(split.sha256) == 64 and split.describe()["dev_end"].startswith("2026-11-24")


def test_bulk_files_with_and_without_header_give_the_same_stream(tmp_path):
    ev = list(sy.generate(_spec(date(2024, 3, 1), 0.5)))
    sy.write_bulk_days(ev, tmp_path / "h", "SYNUSDT", header=True)
    sy.write_bulk_days(ev, tmp_path / "n", "SYNUSDT", header=False)
    sy.write_bulk_days(ev, tmp_path / "a", "SYNUSDT", header=True, trades_dataset="aggTrades")
    a = list(src.iter_bulk_day(NoNet(), tmp_path / "h", "SYNUSDT", date(2024, 3, 1), today=TODAY))
    b = list(src.iter_bulk_day(NoNet(), tmp_path / "n", "SYNUSDT", date(2024, 3, 1), today=TODAY))
    c = list(
        src.iter_bulk_day(NoNet(), tmp_path / "a", "SYNUSDT", date(2024, 3, 1), trades_dataset="aggTrades", today=TODAY)
    )
    assert a == b == c and len(a) > 100
    # exchange-time clock at ms resolution; taker side from is_buyer_maker
    tr = [e for e in a if isinstance(e, Trade)]
    assert all(e.ts % MS == 0 for e in a) and {e.aggr for e in tr} == {-1, 1}


def test_bulk_holdout_is_refused_before_any_download(tmp_path):
    """A window that only ENDS in the holdout is refused whole: not even its allowed first day is downloaded."""
    client = NoNet()
    with pytest.raises(holdout.HoldoutViolation):
        list(src.iter_bulk(client, tmp_path, "SYNUSDT", date(2026, 7, 31), date(2026, 8, 2), today=TODAY))
    assert client.calls == []


def test_bulk_holdout_day_itself_never_reaches_the_client(tmp_path):
    client = NoNet()
    with pytest.raises(holdout.HoldoutViolation):
        list(src.iter_bulk(client, tmp_path, "SYNUSDT", date(2026, 8, 1), date(2026, 8, 1), today=TODAY))
    assert client.calls == []


def test_bulk_missing_column_is_an_error_not_a_guess(tmp_path):
    p = tmp_path / src.bulk_day_key("bookTicker", "XUSDT", date(2024, 1, 1))
    p.parent.mkdir(parents=True)
    p.write_bytes(sy._zip("x.csv", [[1, 2, 3]], ["update_id", "weird", "cols"]))
    t = tmp_path / src.bulk_day_key("trades", "XUSDT", date(2024, 1, 1))
    t.parent.mkdir(parents=True)
    t.write_bytes(sy._zip("t.csv", [], ["id", "price", "qty", "quote_qty", "time", "is_buyer_maker"]))
    with pytest.raises(src.SourceError):
        list(src.iter_bulk_day(NoNet(), tmp_path, "XUSDT", date(2024, 1, 1), today=TODAY))


def test_fetch_to_file_streams_and_verifies_the_checksum(tmp_path):
    payload = b"x" * 3_000_000
    good = hashlib.sha256(payload).hexdigest()

    def handler(req):
        if req.url.path.endswith(".CHECKSUM"):
            return httpx.Response(200, text=f"{good}  f.zip")
        if "missing" in req.url.path:
            return httpx.Response(404)
        return httpx.Response(200, content=payload)

    c = BulkClient(transport=httpx.MockTransport(handler), sleep=lambda s: None)
    assert c.fetch_to_file("data/f.zip", tmp_path / "f.zip") and (tmp_path / "f.zip").read_bytes() == payload
    assert c.fetch_to_file("data/missing.zip", tmp_path / "m.zip") is False and not (tmp_path / "m.zip").exists()

    def bad(req):
        if req.url.path.endswith(".CHECKSUM"):
            return httpx.Response(200, text="0" * 64)
        return httpx.Response(200, content=payload)

    c2 = BulkClient(transport=httpx.MockTransport(bad), sleep=lambda s: None)
    with pytest.raises(BulkError):
        c2.fetch_to_file("data/g.zip", tmp_path / "g.zip")
    assert not (tmp_path / "g.zip").exists() and not (tmp_path / "g.zip.part").exists()


def test_tick_inference():
    assert src.infer_tick([100.00, 100.02, 100.04, 99.98]) == pytest.approx(0.02)
    assert src.infer_tick([0.0005, 0.0010, 0.0025]) == pytest.approx(0.0005)


# ── simulator ───────────────────────────────────────────────────────────────────────────────────


def _cfg(**kw):
    base = dict(
        tick=0.01,
        order_qty=1.0,
        max_units=5,
        capital=1000.0,
        maker_fee=None,
        participation_cap=None,
        min_requote_ns=0,
        horizons_ns=(1 * S,),
        decomp_horizon_ns=1 * S,
    )
    base.update(kw)
    return SimConfig(**base)


def _p0_world(mode="through"):
    L = 100 * MS
    cfg = _cfg(fill_mode=mode)
    a = Agent("P0", TouchPolicy(), L, cfg)
    t0 = 1_700_000_000 * S  # 2023-11-14
    ev = [
        Book(t0, 100.00, 100.02, 5, 5),  # visible at t0 + L + 1: bid placed then, live at t0 + 2L + 1
        Trade(t0 + 150 * MS, 99.99, 1.0, -1),  # through, but the order is not live yet (latency)
        Trade(t0 + 300 * MS, 100.00, 1.0, -1),  # touch: never a fill
        Trade(t0 + 350 * MS, 99.99, 1.0, 1),  # wrong aggressor
        Trade(t0 + 400 * MS, 99.99, 0.4, -1),  # strictly through after live: FILL at 100.00
        Book(t0 + 500 * MS, 100.00, 100.02, 5, 5),
    ]
    return a, cfg, ev


def test_simulator_never_fills_at_touch_or_within_latency():
    a, cfg, ev = _p0_world()
    Simulator([a], cfg).run(ev)
    d = a.days[-1]
    assert d.n_fills == 1 and d.n_buy == 1
    assert a.inv == pytest.approx(1.0) and a.cash == pytest.approx(-100.00)  # whole order at its limit price


def test_touch_mode_is_the_optimistic_sensitivity():
    a, cfg, ev = _p0_world("touch")
    Simulator([a], cfg).run(ev)
    assert a.days[-1].n_fills == 1 and a.inv == pytest.approx(1.0)  # filled earlier, at the touch (300 ms)
    a2, cfg2, ev2 = _p0_world("volume_through")
    Simulator([a2], cfg2).run(ev2)
    assert a2.inv == pytest.approx(0.4)  # only the volume printed through our price (Prop. 2.3 lower bound)


def test_cancel_is_effective_only_after_latency():
    L = 100 * MS
    cfg = _cfg()
    a = Agent("P0", TouchPolicy(), L, cfg)
    t0 = 1_700_000_000 * S
    ev = [
        Book(t0, 100.00, 100.02, 5, 5),
        Book(t0 + 300 * MS, 100.01, 100.03, 5, 5),  # bid moves up: requote at 401 ms, old cancel effective 501 ms
        Trade(t0 + 450 * MS, 99.99, 1.0, -1),  # through the OLD bid (100.00) before its cancel lands -> fill
        Trade(t0 + 600 * MS, 99.99, 1.0, -1),  # old bid gone; new bid (100.01, live 501 ms) also fills
        Book(t0 + 700 * MS, 100.01, 100.03, 5, 5),
    ]
    Simulator([a], cfg).run(ev)
    assert a.days[-1].n_fills == 2 and a.cash == pytest.approx(-(100.00 + 100.01))


def test_daily_identity_and_telescoping_inside_the_replay():
    ev = list(sy.generate(_spec(date(2024, 3, 1), 30.0, A=0.4, book_dt_s=1.0)))
    cfg = SimConfig(
        tick=0.0001,
        order_qty=0.2,
        max_units=4,
        capital=1000.0,
        maker_fee=0.0002,
        participation_cap=None,
        horizons_ns=(5 * S, 30 * S),
        decomp_horizon_ns=30 * S,
    )
    agents = [
        Agent("P0", TouchPolicy(), 50 * MS, cfg),
        Agent("P1", FrozenGLFTPolicy(GLFTInputs(0.3, 0.3, 0.6, 1.0, 0.01, 4, 0.2)), 200 * MS, cfg),
    ]
    sim = Simulator(agents, cfg, funding=[(src.day_start_ns(date(2024, 3, 1)) + 8 * 3600 * S, 1e-4)])
    sim.run(ev)
    for a in agents:
        assert len(a.days) == 2 and a.days[-1].n_fills > 50
        assert max(d.identity_residual for d in a.days) < 1e-9
        total = sum(d.decomposition["net"] for d in a.days)
        funding = sum(d.decomposition["funding"] for d in a.days)  # paid outside the trading cash
        assert total == pytest.approx(a.cash - funding + a.inv * sim.mid, abs=1e-8)  # telescoping across days
        assert a.days[0].decomposition["funding"] != 0.0 or a.days[0].end_units == 0


def test_no_look_ahead_future_perturbation_leaves_past_decisions_unchanged():
    ev = list(sy.generate(_spec(date(2024, 3, 1), 3.0, A=0.5, book_dt_s=0.5)))
    cut = ev[len(ev) // 2].ts

    def perturbed(e):
        if e.ts < cut:
            return e
        if isinstance(e, Trade):
            return e._replace(price=e.price * 1.01, qty=e.qty * 3)
        return e._replace(bid=e.bid * 1.01, ask=e.ask * 1.01)

    def run(stream):
        cfg = SimConfig(tick=0.0001, order_qty=0.2, max_units=4, capital=1000.0, maker_fee=None, participation_cap=0.05)
        ags = [
            Agent("P0", TouchPolicy(), 200 * MS, cfg),
            Agent("P1", FrozenGLFTPolicy(GLFTInputs(0.3, 0.3, 0.6, 1.0, 0.01, 4, 0.2)), 200 * MS, cfg),
            Agent("P2", AdaptiveGLFTPolicy(gamma=0.01, Q=4, delta0_bps=1.0, h_s=300, h_vol_s=300), 200 * MS, cfg),
        ]
        for a in ags:
            a.keep_decisions = True
        Simulator(ags, cfg).run(stream)
        return ags

    a1, a2 = run(ev), run([perturbed(e) for e in ev])
    L = 200 * MS
    for x, y in zip(a1, a2):
        past = [d for d in x.decisions if d[0] <= cut + L]
        assert len(past) > 100
        assert past == [d for d in y.decisions if d[0] <= cut + L]
        assert x.decisions != y.decisions  # the perturbation does matter afterwards


def test_estimator_guard_raises_if_a_policy_is_fed_the_future():
    p = AdaptiveGLFTPolicy(gamma=0.01, Q=3, delta0_bps=0.0, h_s=60, h_vol_s=60, n_min=0)
    t = 1_000 * S
    p.observe_book(Book(t, 99.99, 100.01, 1, 1))
    p.observe_trade(Trade(t + 10 * S, 99.95, 1.0, -1))
    p.observe_book(Book(t + 10 * S, 99.97, 99.99, 1, 1))
    v = View(t + 10 * S + 50 * MS, 100 * MS, 99.97, 99.99, 0.01, 0, True)  # 10 s event is NOT < t_dec − L
    with pytest.raises(LookAheadError):
        p.raw_quotes(v)


def test_gap_cancels_resting_orders_and_is_reported():
    L = 10 * MS
    cfg = _cfg()
    a = Agent("P0", TouchPolicy(), L, cfg)
    t0 = 1_700_000_000 * S
    ev = [
        Book(t0, 100.00, 100.02, 5, 5),
        Gap(t0 + 5 * S, t0 + 1 * S),
        Trade(t0 + 5 * S + 1, 99.0, 1.0, -1),
        Book(t0 + 6 * S, 100.00, 100.02, 5, 5),
    ]
    Simulator([a], cfg).run(ev)
    assert a.days[-1].n_fills == 0 and a.days[-1].gap_s == pytest.approx(4.0)


def test_participation_cap_blocks_quotes_until_the_market_traded_enough():
    L = 10 * MS
    cfg = _cfg(participation_cap=0.05)
    a = Agent("P0", TouchPolicy(), L, cfg)
    t0 = 1_700_000_000 * S
    ev = [
        Book(t0, 100.00, 100.02, 5, 5),
        Trade(t0 + 1 * S, 99.9, 1.0, -1),  # market volume 99.9 < 100 / 0.05
        Trade(t0 + 2 * S, 99.9, 1.0, -1),
        Book(t0 + 3 * S, 100.00, 100.02, 5, 5),
    ]
    Simulator([a], cfg).run(ev)
    assert a.days[-1].n_fills == 0 and a.days[-1].n_orders == 0


def test_null_agent_is_exactly_zero():
    a, cfg, ev = _p0_world()
    n = Agent("null", NullPolicy(), 100 * MS, cfg)
    Simulator([a, n], cfg).run(ev)
    assert n.days[-1].n_fills == 0 and n.days[-1].ret == 0.0 and n.days[-1].n_orders == 0


# ── calibration and CLI end to end ──────────────────────────────────────────────────────────────


def test_calibration_recovers_the_known_truth():
    spec = _spec(date(2024, 3, 1), 8.0, A=0.5, k=0.6, sigma_bps=1.2, xi_bps=0.25, book_dt_s=0.5)
    col = Collector([int(1 * S), int(60 * S)])
    for e in sy.generate(spec):
        col.feed(e)
    c = calibrate(col, h_grid_s=[60.0, 600.0], hawkes=False)
    g = c["glft"]
    assert g["k_per_bp"] == pytest.approx(0.6, rel=0.05)
    assert g["A_bid"] == pytest.approx(0.5, rel=0.12) and g["A_ask"] == pytest.approx(0.5, rel=0.12)
    assert g["sigma_bps"] == pytest.approx(1.2, rel=0.08)
    # permanent impact = markout of every sweep; at 60 s the overlap of horizons makes the HAC SE ~0.4 bp
    i0 = int(np.argmin(np.abs(np.asarray(c["depth_grid_bps"]) - c["delta0_bps"])))
    se60 = c["markout_by_depth"]["60.0"]["se_bps"][i0]
    assert abs(c["xi_bps"] - 0.25) < 3 * se60 and se60 < 0.6
    assert c["markout_by_depth"]["1.0"]["mean_bps"][i0] == pytest.approx(-0.25, abs=0.05)
    fb = c["fit"]["bid"]
    assert fb["k_ci"][0] <= 0.6 * 1.05 and fb["k_ci"][1] >= 0.6 * 0.95
    assert c["tick"] == pytest.approx(0.0001)


def _cli(args, regp, client=None):
    return main(
        args + ["--registry", str(regp)], client=client or NoNet(), fees=NO_FEES, registry_path=regp, today=TODAY
    )


def test_cli_bulk_end_to_end(tmp_path):
    spec = _spec(date(2024, 3, 1), 48.0, A=0.25, book_dt_s=4.0)
    sy.write_bulk_days(sy.generate(spec), tmp_path / "cache", "SYNUSDT")
    regp = tmp_path / "r.jsonl"
    common = ["--source", "bulk", "--symbols", "SYNUSDT", "--bulk-cache", str(tmp_path / "cache")]
    assert (
        _cli(
            [
                "calibrate",
                *common,
                "--from",
                "2024-03-01",
                "--to",
                "2024-03-01",
                "--out",
                str(tmp_path / "cal"),
                "--no-hawkes",
            ],
            regp,
        )
        == 0
    )
    cal = json.loads((tmp_path / "cal" / "SYNUSDT" / "calibration.json").read_text())
    assert cal["window"]["first_day"] == "2024-03-01" and cal["holdout"]["holdout_start"] == "2026-08-01"
    rargs = [
        "replay",
        *common,
        "--calibration-dir",
        str(tmp_path / "cal"),
        "--latency-ms",
        "50",
        "1000",
        "--no-funding",
        "--out",
        str(tmp_path / "rep"),
    ]
    assert _cli(rargs + ["--from", "2024-03-02", "--to", "2024-03-02"], regp) == 0
    out = tmp_path / "rep" / "SYNUSDT"
    md = (out / "report.md").read_text()
    assert "EXPLORATORY" in md and "unknown" in md and "Descriptive only" in md
    rows = (out / "daily.csv").read_text().splitlines()
    assert len(rows) == 1 + 4 * 2  # 4 policies x 2 latencies x 1 day
    summ = json.loads((out / "summary.json").read_text())
    assert summ["per_agent"]["null@50ms"]["ret"]["mean"] == 0.0
    assert all(v["max_identity_residual"] < 1e-9 for v in summ["per_agent"].values())
    assert "net" not in summ["per_agent"]["P1@50ms"]["totals"]  # unknown fee: no net figure anywhere
    # bulk: the daily file was read in full => complete day, with the reason in the Days table
    det = {d["day"]: d for d in summ["days_detail"]}
    assert det["2024-03-02"]["status"] == "used" and "read in full" in det["2024-03-02"]["reason"]
    assert "daily archive files read in full" in md
    trials = reg.read_trials(regp)
    assert [t["study"] for t in trials] == ["crypto_mm_calibrate", "crypto_mm_replay"]
    assert all(t["label"] == "exploratory" for t in trials) and reg.verify(regp) == 2
    # P1 in-sample is refused; a tampered calibration is refused
    with pytest.raises(SystemExit):
        _cli(rargs + ["--from", "2024-03-01", "--to", "2024-03-02"], regp)
    p = tmp_path / "cal" / "SYNUSDT" / "calibration.json"
    c = json.loads(p.read_text())
    c["glft"]["k_per_bp"] *= 1.1
    p.write_text(json.dumps(c))
    with pytest.raises(SystemExit):
        _cli(rargs + ["--from", "2024-03-02", "--to", "2024-03-02"], regp)


def test_cli_bulk_refuses_the_holdout_before_downloading(tmp_path):
    client = NoNet()
    with pytest.raises(holdout.HoldoutViolation):
        _cli(
            [
                "calibrate",
                "--source",
                "bulk",
                "--symbols",
                "XUSDT",
                "--from",
                "2026-08-01",
                "--to",
                "2026-08-02",
                "--bulk-cache",
                str(tmp_path),
            ],
            tmp_path / "r.jsonl",
            client,
        )
    assert client.calls == []


def test_cli_rec_requires_a_frozen_split_and_runs_inside_it(tmp_path, capsys):
    spec = _spec(date(2026, 11, 10), 48.0, A=0.2, book_dt_s=5.0)
    root = tmp_path / "rec"
    sy.write_rec(sy.generate(spec), root, "SYNUSDT")
    regp = tmp_path / "r.jsonl"
    common = ["--source", "rec", "--symbols", "SYNUSDT", "--rec-dir", str(root)]
    rc = _cli(
        ["calibrate", *common, "--from", "2026-11-10", "--to", "2026-11-10", "--out", str(tmp_path / "cal")], regp
    )
    assert rc == 2 and "frozen split" in capsys.readouterr().err and reg.read_trials(regp) == []
    split = _split_file(tmp_path, "2026-11-10T00:00:00Z", "2026-11-12T00:00:00Z", frozen="2026-11-08T12:00:00Z")
    common += ["--rec-split", str(split)]
    assert (
        _cli(
            [
                "calibrate",
                *common,
                "--from",
                "2026-11-10",
                "--to",
                "2026-11-10",
                "--out",
                str(tmp_path / "cal"),
                "--no-hawkes",
            ],
            regp,
        )
        == 0
    )
    assert (
        _cli(
            [
                "replay",
                *common,
                "--from",
                "2026-11-11",
                "--to",
                "2026-11-11",
                "--calibration-dir",
                str(tmp_path / "cal"),
                "--latency-ms",
                "200",
                "--policies",
                "null",
                "P0",
                "P2",
                "--out",
                str(tmp_path / "rep"),
            ],
            regp,
        )
        == 0
    )
    summ = json.loads((tmp_path / "rep" / "SYNUSDT" / "summary.json").read_text())
    assert summ["meta"]["rec_split"]["sha256"] == rs.load(split).sha256
    assert summ["sim"]["rx_minus_ex_median_ms"] is not None
    with pytest.raises(holdout.HoldoutViolation):  # outside the dev split
        _cli(
            [
                "replay",
                *common,
                "--from",
                "2026-11-12",
                "--to",
                "2026-11-12",
                "--calibration-dir",
                str(tmp_path / "cal"),
                "--out",
                str(tmp_path / "rep2"),
            ],
            regp,
        )
    assert np.isfinite(summ["per_agent"]["P0@200ms"]["ret"]["mean"])


def test_dates_lists_the_archive_without_downloading(capsys):
    class Index:
        def list_keys(self, prefix):
            days = ["2024-01-01", "2024-01-02", "2026-08-01"]
            ds = prefix.split("/")[4]
            extra = ["2024-01-03"] if ds == "trades" else []
            return [f"{prefix}X-{ds}-{d}.zip" for d in days + extra] + [f"{prefix}X-{ds}-2024-01-01.zip.CHECKSUM"]

        def fetch_to_file(self, *a, **k):
            raise AssertionError("no download")

    assert main(["dates", "--symbols", "xusdt", "--json"], client=Index(), today=TODAY) == 0
    r = json.loads(capsys.readouterr().out)["XUSDT"]
    assert r["days_with_book_and_trades"] == 3 and r["allowed_before_holdout"] == 2
    assert r["last_allowed"] == "2024-01-02" and r["in_holdout_not_readable"] == 1


def _degenerate_day(tmp_path):
    """Half spread 5.000 bp, Exp(k) mark ~1e-4 bp, mid nearly still: depths are delta0 + ~1e-4 bp (k*delta0 >> 700)."""
    spec = sy.SynthSpec(
        start_ns=src.day_start_ns(date(2024, 3, 1)),
        duration_s=6 * 3600,
        k=8000.0,
        sigma_bps=0.01,
        spread_ticks=1000,
        tick=0.0001,
        mid0=100.0,
        book_dt_s=5.0,
        seed=5,
        beyond_hs_rate=0.2,
    )
    sy.write_bulk_days(sy.generate(spec), tmp_path / "cache", "DEGUSDT")
    return tmp_path


def test_calibrate_cli_stops_with_a_pasteable_error_on_a_degenerate_symbol(tmp_path, capsys):
    _degenerate_day(tmp_path)
    regp = tmp_path / "r.jsonl"
    rc = _cli(
        [
            "calibrate",
            "--source",
            "bulk",
            "--symbols",
            "DEGUSDT",
            "--bulk-cache",
            str(tmp_path / "cache"),
            "--from",
            "2024-03-01",
            "--to",
            "2024-03-01",
            "--out",
            str(tmp_path / "cal"),
            "--no-hawkes",
            "--delta0-bps",
            "5.0",
        ],
        regp,
    )
    err = capsys.readouterr().err
    assert rc == 2 and "DEGUSDT bulk 2024-03-01..2024-03-01" in err and "degenerate" in err
    assert "delta0=5" in err and "(n, s, W)" in err
    assert not (tmp_path / "cal" / "DEGUSDT" / "calibration.json").exists() and reg.read_trials(regp) == []


def test_calibrate_function_stops_on_a_degenerate_global_fit(tmp_path):
    from crypto.mm.calibrate import CalibrationError

    _degenerate_day(tmp_path)
    col = Collector([int(1 * S)])
    for e in src.iter_bulk_day(NoNet(), tmp_path / "cache", "DEGUSDT", date(2024, 3, 1), today=TODAY):
        col.feed(e)
    with pytest.raises(CalibrationError) as ei:
        calibrate(col, delta0_bps=5.0, h_grid_s=[30.0, 120.0], hawkes=False, context="DEGUSDT test")
    assert "DEGUSDT test" in str(ei.value) and "(n, s, W)" in str(ei.value) and "exceeds 700" in str(ei.value)


def test_calibrate_stops_when_every_bandwidth_is_degenerate_and_skips_partial_ones(monkeypatch):
    from crypto.mm import calibrate as cm
    from crypto.mm.calibrate import CalibrationError

    col = Collector([int(1 * S)])
    for e in sy.generate(_spec(date(2024, 3, 1), 3.0, A=0.5, k=0.6, book_dt_s=1.0)):
        col.feed(e)
    real = cm.fm.select_bandwidth

    def fake(all_bad):
        def f(ts, depth, t0, t1, d0, grid, **kw):
            r = real(ts, depth, t0, t1, d0, grid, **kw)
            bad = {
                h: {"blocks": 3, "first_reason": "k*delta0 = 5000 exceeds 700", "first_sums": (4.0, 0.001, 60.0)}
                for h in (grid if all_bad else grid[:1])
            }
            r["skipped"] = bad
            return r

        return f

    monkeypatch.setattr(cm.fm, "select_bandwidth", fake(True))
    with pytest.raises(CalibrationError) as ei:
        calibrate(col, h_grid_s=[30.0, 120.0], hawkes=False, context="XUSDT window")
    msg = str(ei.value)
    assert "XUSDT window" in msg and "every bandwidth" in msg and "h=30s" in msg and "(n, s, W)=(4, 0.001, 60)" in msg
    monkeypatch.setattr(cm.fm, "select_bandwidth", fake(False))
    c = calibrate(col, h_grid_s=[30.0, 120.0], hawkes=False)
    assert c["bandwidth"]["best_h_s"] == 120.0 and list(c["bandwidth"]["scores"]) == ["120.0"]  # 30 s band skipped
    assert "30.0" in c["bandwidth"]["skipped"]["bid"]
