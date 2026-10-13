"""The IBKR clientId registry: one id per consumer, all distinct, the
outcome tracker no longer shares the Sniper's 53, env overrides work and
collisions are refused; the consumers take their id from the registry.
Test 3 of the IBKR data layer."""

import ast
from pathlib import Path

import pytest

from integrations.ibkr import client_ids
from integrations.ibkr.client_ids import DEFAULTS, ENV_VARS, client_id, \
    registry

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for var in ENV_VARS.values():
        monkeypatch.delenv(var, raising=False)


def test_defaults_match_the_documented_table():
    assert DEFAULTS == {"app": 17, "chain_recorder": 51, "iv_history": 52,
                        "sniper": 53, "outcome_tracker": 54, "archive": 55,
                        "probe": 59}
    assert set(ENV_VARS) == set(DEFAULTS)
    assert ENV_VARS["app"] == "IBKR_CLIENT_ID"
    assert ENV_VARS["sniper"] == "IBKR_SNIPER_CLIENT_ID"
    assert ENV_VARS["outcome_tracker"] == "IBKR_OUTCOME_CLIENT_ID"


def test_ids_are_distinct_and_outcome_tracker_is_not_the_sniper():
    reg = registry()
    assert len(set(reg.values())) == len(reg)
    assert client_id("outcome_tracker") != client_id("sniper")
    assert client_id("outcome_tracker") == 54


def test_env_override(monkeypatch):
    monkeypatch.setenv("IBKR_CLIENT_ID", "21")
    monkeypatch.setenv("IBKR_OUTCOME_CLIENT_ID", "60")
    assert client_id("app") == 21 and client_id("outcome_tracker") == 60


def test_collision_and_bad_values_are_refused(monkeypatch):
    monkeypatch.setenv("IBKR_OUTCOME_CLIENT_ID", "53")
    with pytest.raises(ValueError, match="53"):
        client_id("app")
    monkeypatch.setenv("IBKR_OUTCOME_CLIENT_ID", "x")
    with pytest.raises(ValueError):
        registry()
    with pytest.raises(KeyError):
        client_ids.client_id("nobody")


def _source(rel):
    return (BACKEND / rel).read_text(encoding="utf-8")


@pytest.mark.parametrize("rel,name", [
    ("automation/outcome_tracker.py", "outcome_tracker"),
    ("services/intraday_bars.py", "sniper"),
    ("services/market_data.py", "app"),
    ("integrations/ibkr/probe.py", "probe"),
    ("agent/data/ibkr_archive.py", "archive"),
])
def test_consumers_use_the_registry(rel, name):
    src = _source(rel)
    assert "client_ids import client_id" in src
    tree = ast.parse(src)
    literal = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and
               getattr(n.func, "id", getattr(n.func, "attr", None)) in
               ("client_id", "registry_id") and n.args and
               isinstance(n.args[0], ast.Constant)]
    assert name in {n.args[0].value for n in literal}


@pytest.mark.parametrize("rel,name", [
    ("integrations/ibkr/chain_recorder.py", "chain_recorder"),
    ("integrations/ibkr/iv_history.py", "iv_history"),
])
def test_scripts_use_the_registry(rel, name):
    src = _source(rel)
    assert f'CLIENT_ID_NAME = "{name}"' in src
    assert "connect_ibkr(client_id(CLIENT_ID_NAME))" in src


def test_no_hard_coded_ibkr_port_or_client_id_left():
    for rel in ("automation/outcome_tracker.py", "services/market_data.py",
                "services/intraday_bars.py"):
        tree = ast.parse(_source(rel))
        consts = {n.value for n in ast.walk(tree)
                  if isinstance(n, ast.Constant)}
        assert 7497 not in consts and "7497" not in consts, rel
    tree = ast.parse(_source("automation/outcome_tracker.py"))
    assert 53 not in {n.value for n in ast.walk(tree)
                      if isinstance(n, ast.Constant)}
