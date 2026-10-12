"""
Phase 1.2 — execution.accounting.apply_fill is the verbatim extraction of
PaperBroker._apply_fill: equivalence on open / increase / reduce / close /
flip, and PaperBroker re-imports it under the old name.
"""

import ast
from pathlib import Path

import numpy as np
import pytest

from execution.accounting import apply_fill

BACKEND = Path(__file__).resolve().parents[1]


def _apply_fill_before(qty, avg, delta, price):
    """Verbatim copy of PaperBroker._apply_fill before the extraction."""
    new_qty = qty + delta
    realized = 0.0

    opening_or_increasing = qty == 0 or (qty > 0) == (delta > 0)
    if opening_or_increasing:
        denom = abs(qty) + abs(delta)
        new_avg = (abs(qty) * avg + abs(delta) * price) / denom \
            if denom else 0.0
    else:
        closing = min(abs(delta), abs(qty))
        direction = 1.0 if qty > 0 else -1.0
        realized = (price - avg) * closing * direction
        if abs(delta) <= abs(qty):
            new_avg = avg
        else:
            new_avg = price

    if abs(new_qty) < 1e-12:
        new_qty = 0.0
        new_avg = 0.0
    return new_qty, new_avg, realized


CASES = {
    "open_long": (0.0, 0.0, 10.0, 100.0),
    "open_short": (0.0, 0.0, -5.0, 50.0),
    "increase_long": (10.0, 100.0, 5.0, 110.0),
    "increase_short": (-10.0, 80.0, -4.0, 70.0),
    "reduce_long": (10.0, 100.0, -4.0, 120.0),
    "reduce_short": (-10.0, 80.0, 3.0, 60.0),
    "close_long": (10.0, 100.0, -10.0, 90.0),
    "close_short": (-7.0, 40.0, 7.0, 45.0),
    "flip_long_to_short": (10.0, 100.0, -15.0, 105.0),
    "flip_short_to_long": (-6.0, 30.0, 10.0, 25.0),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_apply_fill_equivalence_named_cases(name):
    assert apply_fill(*CASES[name]) == _apply_fill_before(*CASES[name])


def test_apply_fill_expected_values():
    assert apply_fill(0.0, 0.0, 10.0, 100.0) == (10.0, 100.0, 0.0)
    assert apply_fill(10.0, 100.0, 5.0, 110.0)[1] == pytest.approx(
        (10 * 100 + 5 * 110) / 15)
    assert apply_fill(10.0, 100.0, -4.0, 120.0) == (6.0, 100.0, 80.0)
    assert apply_fill(10.0, 100.0, -10.0, 90.0) == (0.0, 0.0, -100.0)
    assert apply_fill(10.0, 100.0, -15.0, 105.0) == (-5.0, 105.0, 50.0)


def test_apply_fill_equivalence_random():
    rng = np.random.default_rng(7)
    for _ in range(5000):
        qty = float(rng.integers(-50, 51))
        avg = float(rng.uniform(1, 500)) if qty else 0.0
        delta = float(rng.integers(-60, 61)) or 1.0
        price = float(rng.uniform(1, 500))
        assert apply_fill(qty, avg, delta, price) == \
            _apply_fill_before(qty, avg, delta, price)


def test_paperbroker_reimports_the_pure_function():
    tree = ast.parse((BACKEND / "execution" / "PaperBroker.py").read_text())
    imports = [n for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
               and n.module == "execution.accounting"]
    assert any(a.name == "apply_fill" and a.asname == "_apply_fill"
               for n in imports for a in n.names)
    defs = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
    assert "_apply_fill" not in defs


def test_paperbroker_behaviour_on_temp_db(tmp_path, monkeypatch):
    # the module-level singleton must not touch the real database
    monkeypatch.setenv("PAPER_BROKER_DB", str(tmp_path / "singleton.db"))
    from execution.PaperBroker import PaperBroker, _apply_fill
    assert _apply_fill is apply_fill
    pb = PaperBroker(db_path=str(tmp_path / "pb.db"), initial_cash=10_000)
    assert pb.execute("SPY", "buy", 10, 100.0)["ok"]
    assert pb.execute("SPY", "sell", 4, 110.0)["ok"]
    pos = {p["ticker"]: p for p in pb.list_positions()}
    assert pos["SPY"]["qty"] == 6 and pos["SPY"]["avg_price"] == 100.0
    acct = pb._account_row()
    assert acct["realized_pnl"] == pytest.approx(40.0)
    assert acct["cash"] == pytest.approx(10_000 - 1000 + 440)
