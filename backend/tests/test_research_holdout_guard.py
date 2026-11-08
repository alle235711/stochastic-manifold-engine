"""research.holdout_guard: development data only; fails closed; no override."""
# flake8: noqa: E501
import json
from datetime import date

import pytest

from research import holdout_guard as hg


def test_windows_come_from_the_draft_protocol():
    w = hg.load_windows()
    assert (w.safe_start, w.dev_to) == (date(2025, 7, 1), date(2025, 12, 31))
    assert (w.holdout_from, w.holdout_to) == (date(2026, 1, 2), date(2026, 10, 30))


def test_the_e0_window_and_its_exits_are_allowed():
    hg.assert_development_only(date(2025, 7, 1), date(2025, 8, 8))
    hg.assert_development_only(date(2025, 7, 1), date(2025, 12, 31))


@pytest.mark.parametrize("a,b", [
    (date(2026, 1, 2), date(2026, 1, 30)),        # inside
    (date(2026, 10, 30), date(2026, 10, 30)),     # last holdout day
    (date(2025, 12, 15), date(2026, 1, 5)),       # straddles the start
    (date(2025, 12, 1), date(2026, 12, 1)),       # covers everything
    (date(2026, 5, 1), date(2026, 5, 5)),
])
def test_any_intersection_with_the_holdout_raises_holdout_locked(a, b):
    with pytest.raises(hg.HoldoutLockedError):
        hg.assert_development_only(a, b)


@pytest.mark.parametrize("a,b", [
    (date(2025, 6, 30), date(2025, 7, 10)),       # before the safe start (I3)
    (date(2025, 12, 1), date(2026, 1, 1)),        # exits past the development end, before the holdout
    (date(2026, 11, 2), date(2026, 11, 20)),      # quarantine
])
def test_outside_development_raises_the_guard_error(a, b):
    with pytest.raises(hg.WindowGuardError) as ei:
        hg.assert_development_only(a, b)
    assert not isinstance(ei.value, hg.HoldoutLockedError)


def test_fails_closed_when_the_protocol_is_missing_or_malformed(tmp_path):
    with pytest.raises(hg.WindowGuardError):
        hg.load_windows(tmp_path / "nope.json")
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"funnel": {"stage2": {}}}))
    with pytest.raises(hg.WindowGuardError):
        hg.load_windows(bad)


def test_inconsistent_windows_are_refused(tmp_path):
    p = tmp_path / "p.json"
    p.write_text(json.dumps({"funnel": {"stage2": {
        "safe_start": "2025-07-01", "development": {"from": "2025-07-01", "to": "2026-03-01"},
        "holdout": {"from": "2026-01-02", "to": "2026-10-30"}}}}))
    with pytest.raises(hg.WindowGuardError):
        hg.load_windows(p)


def test_there_is_no_override_parameter():
    import inspect
    params = set(inspect.signature(hg.assert_development_only).parameters)
    assert params == {"start", "end", "what", "windows"}
