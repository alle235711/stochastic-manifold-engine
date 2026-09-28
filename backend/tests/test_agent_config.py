"""
Phase 1.1 — agent configuration: domains, canonical hash, local-only LLM
URLs, pending_approval listing.
"""

import copy
import json

import pytest
from pydantic import ValidationError

from agent.config import (
    CONFIG_PATH, AgentConfig, canonical_json, check_local_url, config_hash,
    load_config, pending_parameters,
)

RAW = json.loads(CONFIG_PATH.read_text())


def _with(path, value):
    raw = copy.deepcopy(RAW)
    node = raw
    keys = path.split(".")
    for k in keys[:-1]:
        node = node[k]
    node[keys[-1]] = value
    return raw


def test_config_loads_disabled_and_dumps_to_the_file():
    cfg = load_config()
    assert cfg.enabled is False
    assert canonical_json(cfg) == canonical_json(RAW)
    assert cfg.universe.symbols[0] == "PLTR" and len(cfg.universe.symbols) \
        == 16
    assert cfg.features.gap_z_enabled is True


def test_hash_is_canonical_and_sensitive(tmp_path):
    h = config_hash(load_config())
    assert len(h) == 64 and h == config_hash(load_config())
    reordered = json.loads(json.dumps(RAW), object_pairs_hook=lambda kv:
                           dict(reversed(kv)))
    p = tmp_path / "cfg.json"
    p.write_text(json.dumps(reordered, indent=3))
    assert config_hash(load_config(p)) == h           # order / whitespace
    changed = AgentConfig.model_validate(_with("limits.w_max", 0.09))
    assert config_hash(changed) != h


@pytest.mark.parametrize("url", [
    "http://localhost:11434/v1", "http://10.0.0.5:11434/v1",
    "https://api.openai.com/v1", "http://127.0.0.2:11434",
    "ftp://127.0.0.1/x"])
def test_rejects_non_local_llm_urls(url):
    with pytest.raises(ValueError):
        check_local_url(url)
    with pytest.raises(ValidationError):
        AgentConfig.model_validate(_with("llm.base_url", url))
    with pytest.raises(ValidationError):
        AgentConfig.model_validate(_with("llm.native_url", url))


def test_accepts_local_urls():
    assert check_local_url("http://127.0.0.1:11434/v1")


@pytest.mark.parametrize("path,value", [
    ("limits.w_max", 0.0), ("limits.w_max", 1.5), ("limits.dd_kill", 1.0),
    ("limits.cluster_budget", 0.05), ("limits.gross_max", 1.2),
    ("authority.gross_multipliers", [0.0, 0.5, 0.25, 1.0]),
    ("authority.gross_multipliers", [0.25, 1.0]),
    ("authority.stances.ADD", 1.0), ("authority.stances.EXIT", 0.1),
    ("llm.temperature", 0.7), ("llm.max_tokens", 9000),
    ("schedule.timezone", "Mars/Olympus"), ("schedule.hour", 24),
    ("schedule.intraday_sentinel", True), ("direction", "long_short"),
    ("universe.symbols", ["SPY", "SPY", "QQQ", "IWM", "AAPL"]),
    ("operations.dd_warn", 0.2), ("labels.mode_stress_high", 0.1),
    ("costs.ledger_currency", "EUR"), ("features.qd_sensitivity", True),
])
def test_domain_violations_are_rejected(path, value):
    with pytest.raises(ValidationError):
        AgentConfig.model_validate(_with(path, value))


def test_extra_keys_are_rejected():
    raw = copy.deepcopy(RAW)
    raw["limits"]["w_min"] = 0.0
    with pytest.raises(ValidationError):
        AgentConfig.model_validate(raw)


def test_pending_parameters_listed():
    pend = {p["path"]: p["values"] for p in pending_parameters(load_config())}
    assert set(pend) == {"protocol.llm_training_cutoff", "exposure",
                         "haircuts", "liquidity", "operations", "labels",
                         "computation"}
    assert pend["exposure"] == {"a": 0.25, "b": 0.5}
    assert pend["protocol.llm_training_cutoff"] == {"value": "2024-09-19"}
