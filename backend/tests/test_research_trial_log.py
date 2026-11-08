"""research.trial_log: append-only JSONL with a hash chain."""
# flake8: noqa: E501
import json
import threading

import pytest

from research.trial_log import GENESIS, TrialLog, TrialLogError, config_hash, git_state


def rec(**kw):
    base = {"study_id": "reader", "trial": 0, "label": "exploratory", "scorer": "gemini", "horizon": 5,
            "config_sha256": "c" * 64, "stats": {"mean": 0.01}}
    base.update(kw)
    return base


def test_append_builds_a_verifiable_chain(tmp_path):
    log = TrialLog(tmp_path / "t.jsonl")
    a = log.append(rec())
    b = log.append(rec(scorer="lm"))
    assert a["seq"] == 0 and a["prev_hash"] == GENESIS
    assert b["seq"] == 1 and b["prev_hash"] == a["row_hash"]
    assert log.verify() == (True, [])
    assert all(r["ts_utc"].endswith("Z") for r in log.read())


def test_repeating_a_configuration_is_counted_not_hidden(tmp_path):
    log = TrialLog(tmp_path / "t.jsonl")
    assert log.append(rec())["repeat"] == 0
    assert log.append(rec())["repeat"] == 1
    assert log.append(rec(horizon=1))["repeat"] == 0       # another evaluation
    assert log.append(rec(config_sha256="d" * 64))["repeat"] == 0


def test_edited_line_is_detected_and_refuses_extension(tmp_path):
    p = tmp_path / "t.jsonl"
    log = TrialLog(p)
    log.append(rec())
    log.append(rec(scorer="lm"))
    lines = p.read_text().splitlines()
    d = json.loads(lines[0])
    d["stats"]["mean"] = 0.5            # cosmetic edit of a result
    p.write_text(json.dumps(d) + "\n" + lines[1] + "\n")
    ok, problems = log.verify()
    assert not ok and any("edited" in x for x in problems)
    with pytest.raises(TrialLogError):
        log.append(rec())


def test_removed_or_reordered_line_is_detected(tmp_path):
    p = tmp_path / "t.jsonl"
    log = TrialLog(p)
    for s in ("a", "b", "c"):
        log.append(rec(scorer=s))
    lines = p.read_text().splitlines()
    p.write_text("\n".join([lines[0], lines[2]]) + "\n")      # middle line removed
    ok, problems = log.verify()
    assert not ok and problems
    p.write_text("\n".join([lines[1], lines[0], lines[2]]) + "\n")   # reordered
    assert not log.verify()[0]


def test_garbage_line_is_reported(tmp_path):
    p = tmp_path / "t.jsonl"
    p.write_text("not json\n")
    ok, problems = TrialLog(p).verify()
    assert not ok and "unreadable" in problems[0]


def test_there_is_no_api_to_modify_or_delete():
    public = {n for n in dir(TrialLog) if not n.startswith("_")}
    assert public == {"append", "check_rows", "read", "verify"}
    assert not {"update", "delete", "remove", "rewrite", "truncate"} & public


def test_concurrent_appends_keep_the_chain_valid(tmp_path):
    log = TrialLog(tmp_path / "t.jsonl")

    def work(i):
        for j in range(5):
            log.append(rec(scorer=f"s{i}", horizon=j))

    ts = [threading.Thread(target=work, args=(i,)) for i in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    ok, problems = log.verify()
    assert ok, problems
    assert len(log.read()) == 20


def test_config_hash_is_canonical_and_git_state_never_raises(tmp_path):
    assert config_hash({"a": 1, "b": 2}) == config_hash({"b": 2, "a": 1})
    st = git_state(tmp_path)           # not a repository
    assert st == {"commit": None, "dirty": None}
