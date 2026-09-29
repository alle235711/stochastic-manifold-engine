"""
Elfo DSS v2, Phase 1.2 — v2 configuration: strict validation, canonical
hash, frozen universe with its SHA-256, anonymous ids A001..., worker count.
"""

import copy
import json

import pytest
from pydantic import ValidationError

from agent.anonymize import id_mapping
from agent.config import (
    CONFIG_V2_PATH, UNIVERSE_V2_PATH, AgentConfigV2, canonical_json,
    config_hash, file_sha256, load_config, load_config_v2,
    pending_parameters, read_universe_csv,
)

RAW = json.loads(CONFIG_V2_PATH.read_text())


def _with(path, value):
    raw = copy.deepcopy(RAW)
    node = raw
    keys = path.split(".")
    for k in keys[:-1]:
        node = node[k]
    node[keys[-1]] = value
    return raw


def test_v2_config_loads_and_dumps_to_the_file():
    cfg = load_config_v2()
    assert cfg.enabled is True and cfg.epoch == "v2"   # activated 2026-09-30
    assert canonical_json(cfg) == canonical_json(RAW)
    assert cfg.costs.initial_nav_usd == 1_000_000.0
    assert cfg.books.protocol == ("C", "A", "B", "A0")
    assert cfg.books.X.enabled and cfg.books.H.enabled
    assert cfg.email.enabled is False
    assert cfg.compute.mode == "full"


def test_v1_config_is_untouched():
    assert config_hash(load_config()) == \
        "929563c0bb2f962a4592ce398560d90fd24879c2c5b07661d7dfbdc6914b5187"


def test_universe_is_frozen_sorted_and_hashed():
    cfg = load_config_v2()
    syms = cfg.symbols
    assert len(syms) == 107 == cfg.universe.n_symbols
    assert list(syms) == sorted(syms) and len(set(syms)) == len(syms)
    assert file_sha256(UNIVERSE_V2_PATH) == cfg.universe.sha256
    assert {"GEV", "SNDK"}.isdisjoint(syms)
    assert {"SOFI", "TQQQ", "SPY", "AAPL", "BRK.B"} <= set(syms)
    assert tuple(read_universe_csv(UNIVERSE_V2_PATH)) == syms


def test_universe_hash_mismatch_is_rejected(tmp_path):
    bad = tmp_path / "u.csv"
    bad.write_text(UNIVERSE_V2_PATH.read_text() + "ZZZZ,,,x\n")
    raw = _with("universe.file", str(bad))
    p = tmp_path / "cfg.json"
    p.write_text(json.dumps(raw))
    with pytest.raises(ValueError, match="SHA-256"):
        load_config_v2(p)


def test_hash_is_canonical_and_sensitive(tmp_path):
    h = config_hash(load_config_v2())
    p = tmp_path / "cfg.json"
    p.write_text(json.dumps(RAW, indent=5, sort_keys=True))
    assert config_hash(load_config_v2(p)) == h
    assert config_hash(AgentConfigV2.model_validate(
        _with("exits.k_s", 3.0))) != h


@pytest.mark.parametrize("path,value", [
    ("config_version", 1), ("epoch", "v1"), ("anonymization.id_width", 2),
    ("compute.start_method", "fork"), ("schedule.executor_threads", 4),
    ("books.protocol", ["C", "A", "B"]), ("exits.f_t", 1.5),
    ("pulse.alpha_td", 0.0), ("llm.base_url", "http://10.0.0.1:1/v1"),
    ("universe.sha256", "x" * 64)])
def test_invalid_values_are_rejected(path, value):
    with pytest.raises(ValidationError):
        AgentConfigV2.model_validate(_with(path, value))


def test_extra_keys_are_rejected():
    raw = _with("compute.surprise", 1)
    with pytest.raises(ValidationError):
        AgentConfigV2.model_validate(raw)


def test_pending_groups_until_the_protocol_is_frozen():
    pend = [x["path"] for x in pending_parameters(load_config_v2())]
    assert set(pend) <= {"exits", "pulse", "review"}


def test_anonymous_ids_are_three_digit_and_seeded():
    syms = list(load_config_v2().symbols)
    m1 = id_mapping(syms, 42, "A", 3)
    m2 = id_mapping(syms, 42, "A", 3)
    assert m1 == m2
    assert sorted(m1.values()) == [f"A{i:03d}" for i in range(1, 108)]
    assert id_mapping(syms, 43, "A", 3) != m1


def test_worker_count_formula_and_memory_cap():
    c = load_config_v2().compute
    assert c.workers(8, 1e6) == 6          # min(cpu - 2, 8)
    assert c.workers(16, 1e6) == 8         # capped at max_workers
    assert c.workers(8, 700.0) == 2        # 700 MiB / 300 MiB
    assert c.workers(8, 10.0) == 1         # never below 1
    assert c.workers(2, 1e6) == 1
