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

EPOCH_HASH = "4a1ace25692eee384d2db62c91838b7764ad33c78440b8d1bdedd6c0f715d629"
V2_FILES = ("agent/agent_config_v2.json",
            "agent/protocol/elfo_protocol_v3.json", "agent/cycle_v2.py",
            "agent/governor.py", "agent/prompts/elfo_global_v2.md",
            "agent/prompts/elfo_assets_v2.md", "agent/universe_v2.csv")


def _digest():
    return {f: file_sha256(BACKEND_DIR / f) for f in V2_FILES}


def test_sniper_run_leaves_the_v2_epoch_untouched(tmp_path, monkeypatch):
    before_hash = epoch_config_hash(load_config_v2())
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
    assert epoch_config_hash(load_config_v2()) == before_hash == EPOCH_HASH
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
