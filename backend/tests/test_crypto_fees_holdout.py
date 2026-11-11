"""crypto.fees (null = unknown, never assumed) and crypto.holdout (hard guard)."""

import json
from datetime import date

import pytest

from crypto import holdout
from crypto.fees import FeeBook, FeeConfigError


def _book(tmp_path, spot):
    p = tmp_path / "fees.json"
    p.write_text(json.dumps({"_comment": "x", "binance": {"spot": spot}}))
    return FeeBook.load(p)


def test_shipped_fee_file_is_unknown_except_the_user_provided_binance_usdm_tier():
    """C2: the user gave Binance USDⓈ-M maker 0.02 % / taker 0.05 %; everything else stays unknown (null)."""
    fb = FeeBook.load()
    for ex in ("binance", "bybit", "okx"):
        for mk in ("spot", "usdm"):
            for role in ("maker", "taker"):
                v = fb.rate(ex, mk, "BTCUSDT", role)
                if (ex, mk) == ("binance", "usdm"):
                    assert v == {"maker": 0.0002, "taker": 0.0005}[role]
                else:
                    assert v is None
    assert fb.provenance("binance", "usdm")["source"] and fb.provenance("binance", "usdm")["as_of"] == "2026-11-11"
    assert not fb.known("binance", "spot", "BTCUSDT") and fb.known("binance", "usdm", "SONYUSDT")


def test_null_fee_is_none_not_zero_and_override_wins(tmp_path):
    fb = _book(tmp_path, {"maker": None, "taker": 0.001, "symbol_overrides": {"ABCUSDT": {"maker": 0.0002}}})
    assert fb.rate("binance", "spot", "XYZUSDT", "maker") is None
    assert fb.rate("binance", "spot", "ABCUSDT", "maker") == 0.0002
    assert fb.rate("binance", "spot", "ABCUSDT", "taker") == 0.001
    assert fb.rate("nope", "spot", "X", "maker") is None
    assert fb.known("binance", "spot", "ABCUSDT") and not fb.known("binance", "spot", "XYZUSDT")


@pytest.mark.parametrize("bad", ["0.1", True, 0.5, -0.5])
def test_implausible_or_mistyped_fee_is_rejected(tmp_path, bad):
    with pytest.raises(FeeConfigError):
        _book(tmp_path, {"maker": bad, "taker": None})


# ── holdout ──
def test_rolling_holdout_start_is_calendar_month_aligned():
    assert holdout.rolling_holdout_start(date(2026, 11, 8)) == date(2026, 8, 1)
    assert holdout.rolling_holdout_start(date(2026, 11, 30)) == date(2026, 8, 1)
    assert holdout.rolling_holdout_start(date(2026, 2, 1)) == date(2025, 11, 1)
    assert holdout.rolling_holdout_start(date(2027, 1, 15)) == date(2026, 10, 1)


def test_freeze_can_only_make_the_guard_stricter(tmp_path):
    f = tmp_path / "f.json"
    f.write_text(json.dumps({"holdout_start": "2026-08-01"}))
    assert holdout.holdout_start(date(2027, 6, 1), f) == date(2026, 8, 1)  # does not roll forward
    f.write_text(json.dumps({"holdout_start": "2027-01-01"}))
    assert holdout.holdout_start(date(2026, 11, 8), f) == date(2026, 8, 1)  # a later freeze cannot loosen it
    assert holdout.holdout_start(date(2026, 11, 8), tmp_path / "missing.json") == date(2026, 8, 1)


def test_shipped_freeze_matches_c0_start():
    assert holdout.frozen_holdout_start() == date(2026, 8, 1)


def test_months_and_windows():
    t = date(2026, 11, 8)
    assert holdout.is_allowed_month("2026-07", t) and not holdout.is_allowed_month("2026-08", t)
    assert holdout.allowed_months(date(2026, 5, 20), t) == ["2026-05", "2026-06", "2026-07"]
    lim = holdout.holdout_start_ms(t)
    holdout.assert_window(lim - 10, lim, today=t)  # half-open: ending AT the start is fine
    with pytest.raises(holdout.HoldoutViolation):
        holdout.assert_window(lim - 10, lim + 1, today=t)
    with pytest.raises(holdout.HoldoutViolation):
        holdout.assert_times_clean([lim - 1, lim], today=t)
    holdout.assert_times_clean([lim - 1], today=t)
    assert (
        holdout.clip_end_ms(None, t) == lim
        and holdout.clip_end_ms(lim + 5, t) == lim
        and holdout.clip_end_ms(7, t) == 7
    )
