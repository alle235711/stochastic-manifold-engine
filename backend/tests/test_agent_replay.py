"""
Phase 5 — replay: frozen snapshot provider, no look-ahead (features and
ledger unchanged by any perturbation of the future), rough volatility once
per ticker (D8) equal to per-session runs, separable and resumable passes,
CLI guards, and the CI smoke replay of 60 sessions (synthetic market, fake
models, rule-based LLM, APPROVED configuration).
"""

import json
from pathlib import Path

import pandas as pd
import pytest

from agent import fast_loop, replay
from agent.config import config_hash, load_config
from agent.cycle import BOOKS, CycleDeps, run_cycle
from agent.eval.mock_backend import RuleBasedBackend
from agent.fast_loop import (
    FeaturesMissing, LiveModels, feature_key, model_params, run_fast_loop,
)
from agent.feature_store import FeatureStore
from agent.ledger import ALL_STATE_TABLES, Ledger
from agent.providers import FrameProvider, HistoricalProvider, save_snapshot
from agent.sim import FakeModels, synthetic_frames
from agent_helpers import check_invariants
from models.allocation.compiler import COMPILER_VERSION
from models.allocation.rough import extract_rough

CFG = load_config()                     # approved: min trade 100 bps
SYMS = list(CFG.universe.symbols)
ANCHOR = model_params(CFG)["rough_anchor"]
NS = "replay:test"


@pytest.fixture(scope="module")
def snap(tmp_path_factory):
    root = tmp_path_factory.mktemp("snapshots")
    frames, fx = synthetic_frames(SYMS, n_days=1000, start="2021-01-04",
                                  seed=11)
    sid = save_snapshot(frames, fx, root, {"source": "test"})
    prov = HistoricalProvider.load(root / sid)
    sessions = replay.replay_sessions(prov, SYMS)
    return {"root": root, "sid": sid, "frames": frames, "fx": fx,
            "provider": prov, "sessions": sessions}


def _models(prov):
    return replay.ReplayModels(FakeModels(), prov, ANCHOR)


def _features(tmp: Path, prov, sessions, name="features.db", **kw):
    store = FeatureStore(tmp / name)
    res = replay.run_features_pass(CFG, prov, _models(prov), store,
                                   sessions, NS, **kw)
    return store, res


def _books(tmp: Path, prov, store, sessions, name="ledger.db", **kw):
    led = Ledger(tmp / name)
    res = replay.run_books_pass(CFG, prov, store, led, kw.pop(
        "backend", RuleBasedBackend()), sessions, NS, **kw)
    return led, res


def _perturbed_after(snap, day: str) -> FrameProvider:
    cut = pd.Timestamp(day)
    frames = {}
    for s, f in snap["frames"].items():
        f = f.copy()
        late = f.index > cut
        f.loc[late, ["Open", "High", "Low", "Close"]] *= 1.7
        f.loc[late, "Volume"] *= 3.0
        frames[s] = f
    fx = snap["fx"].copy()
    fx[fx.index > cut] *= 0.8
    return FrameProvider(frames, fx)


# ── snapshot and provider ────────────────────────────────────────────────
def test_snapshot_round_trip_and_content_hash(snap, tmp_path):
    prov = snap["provider"]
    assert prov.snapshot == snap["sid"]
    for s, f in snap["frames"].items():
        assert (prov.frames[s].to_numpy() == f.to_numpy()).all()
        assert prov.frames[s].index.equals(f.index)
    assert (prov.eurusd_series.to_numpy() == snap["fx"].to_numpy()).all()
    meta = json.loads((snap["root"] / snap["sid"] / "meta.json").read_text())
    assert meta["snapshot_id"] == snap["sid"] and meta["symbols"] == \
        sorted(SYMS)
    bad = tmp_path / snap["sid"]
    bad.mkdir()
    for name in ("bars.csv", "eurusd.csv"):
        (bad / name).write_bytes((snap["root"] / snap["sid"] / name)
                                 .read_bytes())
    raw = (bad / "eurusd.csv").read_bytes()
    (bad / "eurusd.csv").write_bytes(raw.replace(b"1.1", b"1.2", 1))
    with pytest.raises(ValueError, match="content hash"):
        HistoricalProvider.load(bad)


def test_provider_never_serves_future_bars(snap):
    prov, sess = snap["provider"], snap["sessions"]
    for d in sess[::97]:
        bars = prov.bars(SYMS, d)
        assert all(f.index.max() == pd.Timestamp(d) for f in bars.values())
        fx = snap["fx"]
        assert prov.eurusd(d) == fx[fx.index <= pd.Timestamp(d)].iloc[-1]


def test_replay_window_starts_at_the_approved_date(snap):
    sess = snap["sessions"]
    assert sess[0] >= replay.DEFAULT_START == "2023-01-04"
    assert sess == sorted(sess) and len(set(sess)) == len(sess)
    nxt = replay.session_stepper(sess[:3])
    assert nxt(sess[0]) == sess[1] and nxt(sess[2]) > sess[2]


def test_compiled_record_round_trip_is_lossless(snap, tmp_path):
    prov, d = snap["provider"], snap["sessions"][150]
    store = FeatureStore(tmp_path / "f.db")
    comp = fast_loop.compute_compiled(d, CFG, prov.bars(SYMS, d),
                                      _models(prov), store, "k")
    rec = fast_loop.compiled_record(comp)
    back = fast_loop.compiled_from_record(json.loads(json.dumps(rec)))
    assert back["features"] == comp["features"]            # Feature objects
    assert back["global"] == comp["global"]
    assert back["clusters"]["labels"] == comp["clusters"]["labels"]
    assert (back["risk"]["sigma_daily"] == comp["risk"]["sigma_daily"]).all()
    for k in ("spreads", "adv_usd", "closes", "sigma1"):
        assert back["risk"][k] == list(comp["risk"][k]), k
    assert fast_loop.compiled_record(back) == rec


# ── look-ahead ───────────────────────────────────────────────────────────
def test_features_do_not_depend_on_future_data(snap, tmp_path):
    d = snap["sessions"][200]
    recs = []
    for i, prov in enumerate((snap["provider"], _perturbed_after(snap, d))):
        store = FeatureStore(tmp_path / f"f{i}.db")
        run_fast_loop(d, CFG, prov.bars(SYMS, d), _models(prov), store,
                      namespace=NS)
        recs.append(store.get_compiled(d, COMPILER_VERSION,
                                       feature_key(CFG, NS)))
    assert recs[0] is not None and recs[0] == recs[1]


def test_books_do_not_depend_on_future_data(snap, tmp_path):
    sess = snap["sessions"][300:310]
    hashes = []
    for i, prov in enumerate((snap["provider"],
                              _perturbed_after(snap, sess[-1]))):
        store, _ = _features(tmp_path, prov, sess, name=f"f{i}.db")
        led, res = _books(tmp_path, prov, store, sess, name=f"l{i}.db")
        assert res["status"] == {"done": len(sess)}
        hashes.append(led.state_hash(ALL_STATE_TABLES))
    assert hashes[0] == hashes[1]


# ── rough volatility once per ticker (D8), with the REAL model ──────────
def test_d8_truncation_equals_per_session_runs():
    frames, fx = synthetic_frames(["X"], n_days=400, seed=3)
    df = frames["X"].copy()
    for i in (50, 200):                        # two invalid proxy days
        df.iloc[i, :4] = df["Close"].iloc[i]
    prov = FrameProvider({"X": df}, fx)
    params = {"window": 63, "z_in": 2.0, "m": 10, "z_out": 1.0}
    rm = replay.ReplayModels(LiveModels(), prov, str(df.index[0].date()))
    live = LiveModels()
    n_star = next(n for n in range(300, 400)
                  if replay.rough_ready(df.iloc[:n], params))
    assert n_star == 315 + 2 + 2               # need + invalid days + diffs
    for n in (n_star - 1, n_star, n_star + 1, 350, 400):
        direct = live.rough(df.iloc[:n], params)
        via = rm.rough(df.iloc[:n], params, ticker="X")
        assert direct["status"] == ("degraded" if n < n_star else "ok")
        assert via["status"] == direct["status"]
        assert extract_rough(via) == extract_rough(direct)
        if n >= n_star:
            ref = replay.truncate_rough(direct, n)
            for k in ("H_ret", "H_vol", "regimes"):
                assert via[k] == ref[k], (n, k)
    assert rm.stats == {"rough_full": 1, "rough_direct": 1,
                        "rough_truncated": 4}


def test_d8_falls_back_when_the_history_is_not_a_prefix(snap):
    prov = snap["provider"]
    rm = _models(prov)
    s = SYMS[0]
    f = prov.frames[s]
    other = f.loc[f.index >= pd.Timestamp(ANCHOR)].iloc[5:300]
    rm.rough(other, model_params(CFG)["rough"], ticker=s)
    rm.rough(other, model_params(CFG)["rough"], ticker=None)
    assert rm.stats["rough_direct"] == 2 and rm.stats["rough_truncated"] == 0


# ── pass 1: features ─────────────────────────────────────────────────────
def test_features_pass_is_resumable(snap, tmp_path):
    prov, sess = snap["provider"], snap["sessions"][400:412]
    store, r1 = _features(tmp_path, prov, sess[:5])
    assert (r1["computed"], r1["skipped"], r1["complete"]) == (5, 0, True)
    r2 = replay.run_features_pass(CFG, prov, _models(prov), store, sess, NS)
    assert (r2["computed"], r2["skipped"]) == (7, 5)
    clean, _ = _features(tmp_path, prov, sess, name="clean.db")
    key = feature_key(CFG, NS)
    assert store.compiled_dates(COMPILER_VERSION, key) == sess
    for d in sess:
        assert store.get_compiled(d, COMPILER_VERSION, key) == \
            clean.get_compiled(d, COMPILER_VERSION, key)


def test_features_pass_stops_on_request(snap, tmp_path):
    import threading
    ev = threading.Event()
    ev.set()
    _, res = _features(tmp_path, snap["provider"], snap["sessions"][:3],
                       stop=ev)
    assert res["computed"] == 0 and res["complete"] is False


# ── pass 2: books ────────────────────────────────────────────────────────
def test_books_pass_is_cache_only_and_recovers(snap, tmp_path):
    prov, sess = snap["provider"], snap["sessions"][420:428]
    empty = FeatureStore(tmp_path / "empty.db")
    with pytest.raises(FeaturesMissing):
        _books(tmp_path, prov, empty, sess, name="first.db")
    with pytest.raises(AssertionError, match="pass 2 called a model"):
        replay.NoModels().rough(None, {})
    store, _ = _features(tmp_path, prov, sess)
    led, res = _books(tmp_path, prov, store, sess, name="first.db")
    assert res["complete"]
    ref, _ = _books(tmp_path, prov, store, sess, name="ref.db")
    assert led.state_hash(ALL_STATE_TABLES) == \
        ref.state_hash(ALL_STATE_TABLES)


class _StopDuringGovernor(RuleBasedBackend):
    """Sets the stop event inside the k-th LLM call (cycle step 5)."""

    def __init__(self, stop, k):
        super().__init__()
        self.stop, self.k, self.n = stop, k, 0

    def generate_structured(self, *a, **kw):
        self.n += 1
        if self.n == self.k:
            self.stop.set()
        return super().generate_structured(*a, **kw)


def test_books_pass_resumes_to_the_same_state(snap, tmp_path):
    import threading
    prov, sess = snap["provider"], snap["sessions"][440:452]
    store, _ = _features(tmp_path, prov, sess)
    stop = threading.Event()
    led, r1 = _books(tmp_path, prov, store, sess, name="resumed.db",
                     backend=_StopDuringGovernor(stop, 5), stop=stop)
    assert r1["status"] == {"done": 4, "interrupted": 1}
    assert not r1["complete"]
    assert led.cycle(sess[4], "A") is None             # cut inside a cycle
    led, r2 = _books(tmp_path, prov, store, sess, name="resumed.db")
    assert r2["status"] == {"already_done": 4, "done": 8} and r2["complete"]
    ref, _ = _books(tmp_path, prov, store, sess, name="straight.db")
    h = ref.state_hash(ALL_STATE_TABLES)
    assert led.state_hash(ALL_STATE_TABLES) == h
    _, r3 = _books(tmp_path, prov, store, sess, name="straight.db")
    assert r3["status"] == {"already_done": len(sess)}
    assert ref.state_hash(ALL_STATE_TABLES) == h        # idempotent


def test_two_passes_equal_a_single_pass(snap, tmp_path):
    prov, sess = snap["provider"], snap["sessions"][460:470]
    store, _ = _features(tmp_path, prov, sess)
    two, _ = _books(tmp_path, prov, store, sess, name="two.db")
    one = Ledger(tmp_path / "one.db")
    deps = CycleDeps(CFG, one, FeatureStore(tmp_path / "one_f.db"), prov,
                     _models(prov), RuleBasedBackend(),
                     next_session=replay.session_stepper(sess),
                     feature_namespace=NS)
    for d in sess:
        assert run_cycle(deps, d)["status"] == "done"
    assert one.state_hash(ALL_STATE_TABLES) == \
        two.state_hash(ALL_STATE_TABLES)


# ── CLI ──────────────────────────────────────────────────────────────────
def test_cli_passes_and_guards(snap, tmp_path, monkeypatch):
    monkeypatch.setattr(replay, "SNAPSHOT_DIR", snap["root"])
    monkeypatch.setattr(replay, "REPLAY_DIR", tmp_path / "replay")
    monkeypatch.setenv("AGENT_FEATURES_DB", str(tmp_path / "features.db"))
    monkeypatch.setattr(fast_loop, "LiveModels", FakeModels)  # no real run
    sess = snap["sessions"][-6:]
    win = ["--snapshot", snap["sid"], "--from", sess[0], "--to", sess[-1]]
    assert replay.main(["features"] + win) == 0
    man = json.loads((tmp_path / "replay" / f"features-{snap['sid']}.json")
                     .read_text())
    assert man["runs"][-1]["result"]["computed"] == len(sess)
    assert replay.main(["books"] + win + ["--backend", "mock"]) == 0
    run_id = replay.default_run_id(snap["sid"], CFG, "mock")
    led = Ledger(tmp_path / "replay" / f"{run_id}.db")
    assert len(led.nav_history("A")) == len(sess)
    assert CFG.llm.pinned_fingerprint is None
    with pytest.raises(SystemExit, match="pin"):
        replay.main(["books"] + win + ["--backend", "ollama"])
    with pytest.raises(SystemExit, match="unknown snapshot"):
        replay.main(["features", "--snapshot", "nope"])
    with pytest.raises(SystemExit, match="no session"):
        replay.main(["features", "--snapshot", snap["sid"], "--from",
                     "2031-01-01"])


# ── CI smoke replay: 60 sessions, approved configuration ────────────────
def test_ci_smoke_replay_60_sessions(tmp_path):
    cfg = load_config()
    assert cfg.costs.min_trade_bps == 100.0
    assert cfg.costs.initial_nav_usd == 50_000.0
    res = replay.smoke(tmp_path, 60, cfg)
    cutoff = str(cfg.protocol.llm_training_cutoff)
    first, last = res["sessions"]
    assert res["n_sessions"] == 60 and first <= cutoff < last
    assert res["features"]["computed"] == 60 and res["features"]["complete"]
    assert res["books"]["status"] == {"done": 60} and res["books"]["complete"]
    assert res["rough"] == {"rough_full": 16, "rough_truncated": 960}
    led = Ledger(Path(res["ledger"]))
    for b in BOOKS:
        check_invariants(led, b)
        assert len(led.nav_history(b)) == 60
        assert led.fills(b), b
    for b in ("C", "A"):                       # the Phase-4 deadlock is gone
        snap_b = led.last_snapshot(b)
        assert len(led.positions(b)) == len(SYMS)
        assert snap_b["positions_value"] / snap_b["nav"] > 0.4
    (ep,) = led.epochs()
    assert ep["config_hash"] == config_hash(cfg)
    rep = json.loads(Path(res["report"]["json"]).read_text())
    (e,) = rep["epochs"]
    assert e["protocol_hash_ok"] and e["n_pre"] == 29 and e["n_post"] == 30
    assert e["primary"]["T"] == 30 and e["primary"]["status"] == "ok"
    assert e["pre_cutoff"]["contaminable"] is True
    assert set(rep) == {"ledger", "generated_utc", "protocol",
                        "llm_training_cutoff", "epochs"}
    md = Path(res["report"]["markdown"]).read_text()
    assert "CONTAMINABLE" in md and "Primary" in md
    nav = pd.read_csv(res["report"]["nav_csv"])
    assert len(nav) == 3 * 59 and set(nav.book) == set(BOOKS)
