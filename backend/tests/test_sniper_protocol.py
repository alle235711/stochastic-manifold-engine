"""Intraday Sniper: the frozen protocol v1 matches the artefacts (config and
prompt); any change needs a new protocol version."""

import pytest

from agent.config import file_sha256
from agent.sniper.config import SNIPER_CONFIG_PATH, load_sniper_config
from agent.sniper.governor import prompt_path
from agent.sniper.protocol import (
    check_protocol, load_sniper_protocol, protocol_path, require_protocol,
    write_protocol,
)


def test_frozen_sniper_protocol_matches_config_and_prompt():
    cfg = load_sniper_config()
    p = load_sniper_protocol(1)
    assert p is not None and p["frozen"] is True and p["version"] == 1
    assert p["hashes"]["sniper_config_file"] == \
        file_sha256(SNIPER_CONFIG_PATH)
    assert p["hashes"]["prompt"] == file_sha256(prompt_path(cfg))
    assert check_protocol(cfg, p) == []
    assert require_protocol(cfg)["version"] == 1


def test_protocol_content():
    p = load_sniper_protocol(1)
    cfg = load_sniper_config()
    ids = [e["id"] for e in p["endpoints"]["primary"]]
    assert ids == ["S0-BH", "S-S0"]
    assert p["endpoints"]["alpha"] == 0.05
    assert "one-sided HAC" in p["endpoints"]["test"]
    assert p["sessions"]["warmup"] == cfg.s0.warmup_sessions == 10
    assert p["sessions"]["calibration"] == cfg.s0.calibration_sessions == 15
    ref = p["sessions"]["replay_reference"]
    assert ref["calibration"][1] < ref["evaluation"][0]
    tab = p["mde"]["table"]
    assert [r["sessions"] for r in tab] == [20, 35, 60, 120, 250, 500]
    mdes = [r["mde_bps"] for r in tab]
    assert all(a > b > 0 for a, b in zip(mdes, mdes[1:]))


def test_a_frozen_protocol_is_never_overwritten(tmp_path):
    assert protocol_path(1).exists()
    with pytest.raises(FileExistsError):
        write_protocol(load_sniper_config(), tmp_path / "x.db", 1)


def test_a_changed_config_breaks_the_check():
    from sniper_helpers import sniper_cfg
    bad = check_protocol(sniper_cfg(), load_sniper_protocol(1))
    assert any("sniper_config_canonical" in b for b in bad)
