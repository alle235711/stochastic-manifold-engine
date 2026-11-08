"""research/registry.py: append-only, hash-chained, generic."""

import json
import math
from datetime import datetime, timezone

import pytest

from research import registry as reg

GIT = {"git_commit": "abc", "git_dirty": False}


def _add(path, n=1, **kw):
    out = []
    for i in range(n):
        out.append(
            reg.append_trial(kw.pop("study", "s"), label="exploratory", metrics={"i": i}, path=path, git=GIT, **kw)
        )
    return out


def test_append_writes_one_line_per_trial_and_chains_hashes(tmp_path):
    p = tmp_path / "t.jsonl"
    a, b = _add(p, 2, config={"x": 1}, dataset_window={"start": "2020-01-01"})
    lines = p.read_text().splitlines()
    assert len(lines) == 2
    assert a["prev_hash"] == "" and b["prev_hash"] == a["entry_hash"]
    assert json.loads(lines[1])["entry_hash"] == b["entry_hash"]
    assert reg.verify(p) == 2


def test_fields_label_and_config_hash(tmp_path):
    p = tmp_path / "t.jsonl"
    e1 = reg.append_trial(
        "crypto.x",
        label="confirmatory",
        metrics={"a": 1},
        config={"b": 1, "a": 2},
        path=p,
        git=GIT,
        now=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    e2 = reg.append_trial("crypto.x", label="exploratory", metrics={"a": 1}, config={"a": 2, "b": 1}, path=p, git=GIT)
    assert e1["config_hash"] == e2["config_hash"]  # key order does not matter
    assert e1["ts"].startswith("2026-01-01T00:00:00")
    assert e1["label"] == "confirmatory" and e1["git_commit"] == "abc"
    with pytest.raises(reg.RegistryError):
        reg.append_trial("s", label="maybe", metrics={}, path=p, git=GIT)
    with pytest.raises(reg.RegistryError):
        reg.append_trial("", label="exploratory", metrics={}, path=p, git=GIT)


def test_nan_and_inf_become_null_and_stay_valid_json(tmp_path):
    p = tmp_path / "t.jsonl"
    e = reg.append_trial(
        "s", label="exploratory", metrics={"m": float("nan"), "n": math.inf, "ok": 1.5}, path=p, git=GIT
    )
    assert e["metrics"] == {"m": None, "n": None, "ok": 1.5}
    json.loads(p.read_text())  # strict parse


def test_editing_deleting_or_reordering_a_line_breaks_the_chain(tmp_path):
    p = tmp_path / "t.jsonl"
    _add(p, 3)
    good = p.read_text().splitlines()
    p.write_text("\n".join([good[0], good[1].replace('"i":1', '"i":99'), good[2]]) + "\n")
    with pytest.raises(reg.RegistryError, match="entry_hash"):
        reg.verify(p)
    p.write_text("\n".join([good[0], good[2]]) + "\n")
    with pytest.raises(reg.RegistryError, match="prev_hash"):
        reg.verify(p)
    p.write_text("\n".join([good[1], good[0], good[2]]) + "\n")
    with pytest.raises(reg.RegistryError):
        reg.verify(p)


def test_append_never_touches_existing_bytes(tmp_path):
    p = tmp_path / "t.jsonl"
    _add(p, 2)
    before = p.read_bytes()
    _add(p, 1)
    after = p.read_bytes()
    assert after.startswith(before) and len(after) > len(before)


def test_module_has_no_update_or_delete_api():
    public = {n for n in dir(reg) if not n.startswith("_")}
    assert not {
        n for n in public if any(w in n.lower() for w in ("update", "delete", "remove", "rewrite", "overwrite"))
    }


def test_tail_of_a_big_file_chain_continues(tmp_path):
    p = tmp_path / "t.jsonl"
    _add(p, 50, config={"pad": "x" * 500})
    assert reg.verify(p) == 50
    e = _add(p, 1)[0]
    assert reg.read_trials(p)[-2]["entry_hash"] == e["prev_hash"]


def test_default_path_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("RESEARCH_REGISTRY_PATH", str(tmp_path / "x.jsonl"))
    assert reg.default_path() == tmp_path / "x.jsonl"
