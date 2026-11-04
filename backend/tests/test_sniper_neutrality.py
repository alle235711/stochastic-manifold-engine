"""Intraday Sniper: neutrality towards the Elfo v2 EOD epoch (approval:
the v2 cycle, protocol v3 and their databases are never touched)."""

import sqlite3
from pathlib import Path

import pytest

from agent.config import (
    BACKEND_DIR, epoch_config_hash, file_sha256, load_config_v2,
)
from agent.ledger import Ledger
from agent.sniper.replay import run_replay
from agent.sniper.store import SniperStore, protected_paths
from sniper_helpers import PEERS, SESSIONS, TARGET, populate, sniper_cfg

EPOCH_HASH = "10991274f144e85a1891cfeebed1d477f3db2baf64bd46cf73213969e7c05bb2"
V2_FILES = ("agent/agent_config_v2.json",
            "agent/protocol/elfo_protocol_v4.json", "agent/cycle_v2.py",
            "agent/governor.py", "agent/prompts/elfo_global_v2.md",
            "agent/prompts/elfo_assets_v2.md", "agent/universe_v2.csv")


def _epoch_hash():
    """Epoch config hash with a null model pin: the local pin
    (`--v2 --repin-model`) is an operational step after the protocol."""
    cfg = load_config_v2()
    return epoch_config_hash(cfg.model_copy(update={
        "llm": cfg.llm.model_copy(update={"pinned_fingerprint": None})}))


def _digest():
    return {f: file_sha256(BACKEND_DIR / f) for f in V2_FILES}


def test_sniper_run_leaves_the_v2_epoch_untouched(tmp_path, monkeypatch):
    before_hash = _epoch_hash()
    before = _digest()
    assert before_hash == EPOCH_HASH
    opened = []
    real = sqlite3.connect

    def spy(database, *a, **k):
        opened.append(str(database))
        return real(database, *a, **k)
    monkeypatch.setattr(sqlite3, "connect", spy)
    db = tmp_path / "r.db"
    st = SniperStore(db)
    populate(st, SESSIONS)
    st.close()
    out = run_replay(sniper_cfg(), TARGET, SESSIONS[0], SESSIONS[-1],
                     "none", db, offline=True, peers=list(PEERS))
    assert out["steps"] > 0
    monkeypatch.setattr(sqlite3, "connect", real)
    assert _epoch_hash() == before_hash == EPOCH_HASH
    assert _digest() == before
    root = str(tmp_path.resolve())
    paths = [p.replace("file:", "").split("?")[0] for p in opened]
    assert paths and all(str(Path(p).resolve()).startswith(root)
                         for p in paths), paths


@pytest.mark.parametrize("rel", ["data/agent_ledger_v2.db",
                                 "data/market_cache.db",
                                 "data/agent_intraday.db",
                                 "data/agent_features_v2.db",
                                 "data/paper_broker.db"])
def test_store_refuses_protected_databases(rel):
    p = BACKEND_DIR / rel
    assert p.resolve() in protected_paths()
    with pytest.raises(ValueError, match="protected"):
        SniperStore(p)


def test_env_overrides_are_protected_too(tmp_path, monkeypatch):
    p = tmp_path / "elsewhere_v2.db"
    monkeypatch.setenv("AGENT_V2_LEDGER_DB", str(p))
    with pytest.raises(ValueError):
        SniperStore(p)
    # the agent Ledger itself still refuses PaperBroker's database
    monkeypatch.setenv("PAPER_BROKER_DB", str(tmp_path / "pb.db"))
    with pytest.raises(Exception):
        Ledger(tmp_path / "pb.db")


# ── the simulated signals never move the books (spec §4.2, test 9) ───────
BOOK_TABLES = ("books", "positions", "orders", "fills", "nav_snapshots",
               "decisions", "risk_events", "llm_calls")
SNIPER_TABLES = ("bars", "fx", "sessions", "payloads", "events",
                 "s0_calibration")


# wall-clock columns of the existing Sniper code, different between any two
# runs of the same replay: timing of the features, creation instant of the
# S0 calibration
WALL_CLOCK = {("payloads", "compute_ms"), ("s0_calibration", "created_utc")}


def _books_dump(db):
    """Every books' table of a replay database, sorted, without the
    WALL_CLOCK columns."""
    import json as _json
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    out = {}
    for t in BOOK_TABLES + SNIPER_TABLES + ("steps",):
        cols = [r[1] for r in conn.execute(f"PRAGMA table_info('{t}')")
                if (t, r[1]) not in WALL_CLOCK]
        sel = ", ".join(cols)
        rows = conn.execute(f"SELECT {sel} FROM {t} ORDER BY "
                            f"{sel}").fetchall()
        out[t] = _json.dumps(rows, default=repr)
    conn.close()
    return out


@pytest.mark.parametrize("rule", ["breakout_z", "s0_filter"])
def test_books_identical_with_signals_on_or_off(tmp_path, rule):
    from agent.sniper.signal_config import load_signal_config
    scfg = load_signal_config().model_copy(update={
        "profile_sessions": 5, "ewma_init_sessions": 3,
        "ewma_max_sessions": 6, "z_star": 0.5, "direction_rule": rule})
    outs, dumps = {}, {}
    for name, iv in (("off", None), ("on", "5m")):
        db = tmp_path / f"{name}.db"
        st = SniperStore(db)
        populate(st, SESSIONS)
        st.close()
        outs[name] = run_replay(sniper_cfg(), TARGET, SESSIONS[0],
                                SESSIONS[-1], "none", db, offline=True,
                                peers=list(PEERS), signals_interval=iv,
                                scfg=scfg)
        dumps[name] = _books_dump(db)
    assert outs["on"]["state_hash"] == outs["off"]["state_hash"]
    assert outs["on"]["steps"] == outs["off"]["steps"]
    for t in dumps["off"]:
        assert dumps["on"][t] == dumps["off"][t], t
    sig = outs["on"]["signals"]
    assert sig["n_signals"] > 0 and sig["rule"] == rule
    assert sig["n_void"] == 0
    exits = sig["exits"]
    assert exits["tp"] + exits["sl"] + exits["expiry"] == sig["stats"]["n"]
