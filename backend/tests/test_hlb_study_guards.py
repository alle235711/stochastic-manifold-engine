"""Guards of crypto/hlb/study.py: only registered specs are evaluated; validation needs the frozen line and runs once.

Offline: the registry is a temporary file, load_inputs and the book are never reached on refusal paths.
"""

import json

import pytest

from crypto.hlb import study
from research import registry


@pytest.fixture()
def reg(tmp_path, monkeypatch):
    path = tmp_path / "registry.jsonl"
    monkeypatch.setattr(study, "REGISTRY", path)
    monkeypatch.setattr(study, "RESULTS", tmp_path)
    return path


def _spec(tmp_path, name="s1"):
    f = tmp_path / f"{name}.json"
    f.write_text(json.dumps({"name": name, "cumulative_trials": 70,
                             "cells": [{"hyp": "H1", "k": 3, "h": 1, "side": 1, "tiers": [0]}]}, sort_keys=True))
    return f


def test_unregistered_spec_is_refused(reg, tmp_path):
    registry.append_trial("t", label="exploratory", config={"x": 1}, metrics={}, path=reg)
    with pytest.raises(SystemExit, match="not registered"):
        study._registered_spec(_spec(tmp_path))


def test_registered_spec_is_accepted_and_carries_its_line(reg, tmp_path):
    f = _spec(tmp_path)
    sha = study.hashlib.sha256(f.read_bytes()).hexdigest()
    e = registry.append_trial("t", label="exploratory", config={"spec_sha256": sha}, metrics={}, path=reg)
    s = study._registered_spec(f)
    assert s["_line"] == e["entry_hash"] and s["_frozen"] is False


def test_validation_refuses_non_frozen_or_wrong_token(reg, tmp_path, monkeypatch):
    f = _spec(tmp_path)
    sha = study.hashlib.sha256(f.read_bytes()).hexdigest()
    e = registry.append_trial("t", label="exploratory", config={"spec_sha256": sha}, metrics={}, path=reg)
    monkeypatch.setattr(study, "load_inputs", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no load")))
    with pytest.raises(SystemExit, match="frozen"):
        study.run_validation(f, e["entry_hash"])
    f2 = _spec(tmp_path, "s2")
    sha2 = study.hashlib.sha256(f2.read_bytes()).hexdigest()
    e2 = registry.append_trial("t", label="exploratory", config={"spec_sha256": sha2, "frozen": True}, metrics={},
                               path=reg)
    with pytest.raises(SystemExit, match="frozen"):
        study.run_validation(f2, e["entry_hash"])  # token of another line
    assert e2["entry_hash"] != e["entry_hash"]


def test_validation_is_one_shot(reg, tmp_path, monkeypatch):
    f = _spec(tmp_path)
    sha = study.hashlib.sha256(f.read_bytes()).hexdigest()
    e = registry.append_trial("t", label="exploratory", config={"spec_sha256": sha, "frozen": True}, metrics={},
                              path=reg)
    registry.append_trial("t", label="confirmatory", config={"validation_of": e["entry_hash"], "stage": "start"},
                          metrics={}, path=reg)
    monkeypatch.setattr(study, "load_inputs", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no load")))
    with pytest.raises(SystemExit, match="one shot"):
        study.run_validation(f, e["entry_hash"])
