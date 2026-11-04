"""DATA ONLY, by construction, for every backend module that imports
ib_insync (not only the Intraday Sniper ones, tests/test_sniper_no_orders.py):
no order symbol is imported, named, read as an attribute or fetched with
getattr. AST, not text: comments and docstrings do not count. Test 1 of the
IBKR data layer."""

import ast
from pathlib import Path

import pytest

from test_sniper_no_orders import offences as sniper_offences

BACKEND = Path(__file__).resolve().parents[1]
FORBIDDEN = {"placeOrder", "Order", "MarketOrder", "LimitOrder", "StopOrder",
             "StopLimitOrder", "bracketOrder", "cancelOrder",
             "reqGlobalCancel", "whatIfOrder", "reqOpenOrders",
             "reqAllOpenOrders"}
SKIP_DIRS = {"tests", "venv", "node_modules", "__pycache__", ".git"}


def imports_ib_insync(tree) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(
                a.name.split(".")[0] == "ib_insync" for a in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and \
                (node.module or "").split(".")[0] == "ib_insync":
            return True
    return False


def ib_modules():
    out = []
    for path in sorted(BACKEND.rglob("*.py")):
        rel = path.relative_to(BACKEND)
        if SKIP_DIRS & set(rel.parts):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if imports_ib_insync(tree):
            out.append(path)
    return out


MODULES = ib_modules()


def offences(source: str):
    out = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            out += [f"import {a.name}" for a in node.names
                    if a.name.startswith("ib_insync.order")]
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod.startswith("ib_insync"):
                if mod.startswith("ib_insync.order"):
                    out.append(f"from {mod}")
                out += [f"from {mod} import {a.name}" for a in node.names
                        if a.name in FORBIDDEN or a.name == "*"]
        elif isinstance(node, ast.Name) and node.id in FORBIDDEN:
            out.append(f"name {node.id}")
        elif isinstance(node, ast.Attribute) and node.attr in FORBIDDEN:
            out.append(f"attribute .{node.attr}")
        elif isinstance(node, ast.Call) and \
                isinstance(node.func, ast.Name) and \
                node.func.id == "getattr" and len(node.args) > 1 and \
                isinstance(node.args[1], ast.Constant) and \
                node.args[1].value in FORBIDDEN:
            out.append(f"getattr {node.args[1].value}")
    return out


@pytest.mark.parametrize("path", MODULES,
                         ids=lambda p: str(p.relative_to(BACKEND)))
def test_no_order_api_in_ib_insync_modules(path):
    assert offences(path.read_text(encoding="utf-8")) == []


def test_every_known_ibkr_consumer_is_scanned():
    names = {str(p.relative_to(BACKEND)) for p in MODULES}
    assert {"services/market_data.py", "services/intraday_bars.py",
            "automation/outcome_tracker.py",
            "integrations/ibkr/chain_recorder.py",
            "integrations/ibkr/iv_history.py",
            "integrations/ibkr/connection.py",
            "integrations/ibkr/contracts.py"} <= names


def test_rule_is_a_superset_of_the_sniper_rule():
    for snippet in ("from ib_insync import MarketOrder", "ib.placeOrder(c, o)",
                    "o = Order(action='BUY')", "ib.cancelOrder(o)"):
        assert sniper_offences(snippet) and offences(snippet)


@pytest.mark.parametrize("snippet", [
    "from ib_insync import LimitOrder",
    "from ib_insync import *",
    "import ib_insync.order",
    "ib.whatIfOrder(contract, order)",
    "trades = ib.reqOpenOrders()",
    "ib.reqAllOpenOrders()",
    "ib.reqGlobalCancel()",
    "o = StopOrder('SELL', 1, 9.0)",
    "ib.bracketOrder('BUY', 1, 10, 11, 9)",
    "f = getattr(ib, 'whatIfOrder')",
])
def test_the_rule_catches_order_apis(snippet):
    assert offences(snippet)


def test_data_calls_are_allowed():
    src = ("from ib_insync import IB, Forex, Stock\n"
           "ib = IB()\n"
           "ib.reqMarketDataType(3)\n"
           "t = ib.reqMktData(Stock('AAPL', 'SMART', 'USD'))\n"
           "h = ib.reqHeadTimeStamp(Forex('EURUSD'), 'MIDPOINT', True, 2)\n"
           "b = ib.reqHistoricalData(Stock('AAPL', 'SMART', 'USD'), '', "
           "'1 D', '1 min', 'TRADES', False, 2)\n")
    assert offences(src) == []
