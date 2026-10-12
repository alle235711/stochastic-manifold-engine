"""No real orders, by construction: the Intraday Sniper code, the bar
sources, the supervisor, the read service and the API never import nor
call an order API of ib_insync (AST, not text: comments and docstrings do
not count). Test group 10 of the Intraday Sniper signals."""

import ast
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
FORBIDDEN = {"placeOrder", "Order", "MarketOrder", "LimitOrder",
             "StopOrder", "StopLimitOrder", "bracketOrder", "cancelOrder",
             "reqGlobalCancel"}
FILES = sorted(list((BACKEND / "agent" / "sniper").rglob("*.py")) + [
    BACKEND / "services" / "intraday_bars.py",
    BACKEND / "services" / "sniper_supervisor.py",
    BACKEND / "services" / "sniper_query.py",
    BACKEND / "routes" / "sniper.py"])


def offences(source: str):
    out = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.startswith("ib_insync.order"):
                    out.append(f"import {a.name}")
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
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id == "getattr" and len(node.args) > 1 and \
                isinstance(node.args[1], ast.Constant) and \
                node.args[1].value in FORBIDDEN:
            out.append(f"getattr {node.args[1].value}")
    return out


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(
    p.relative_to(BACKEND)))
def test_no_order_api_imported_or_called(path):
    assert path.exists()
    assert offences(path.read_text()) == []


def test_the_files_under_test_exist_and_cover_the_new_modules():
    names = {p.name for p in FILES}
    assert {"levels.py", "outcomes.py", "signals.py", "signal_store.py",
            "signal_config.py", "books.py", "daemon.py", "intraday_bars.py",
            "sniper_supervisor.py", "sniper_query.py",
            "sniper.py"} <= names


@pytest.mark.parametrize("snippet", [
    "from ib_insync import MarketOrder",
    "from ib_insync import *",
    "import ib_insync.order",
    "from ib_insync.order import LimitOrder",
    "ib.placeOrder(contract, order)",
    "trade = self.ib.cancelOrder(o)",
    "o = Order(action='BUY')",
    "f = getattr(ib, 'placeOrder')",
    "ib.bracketOrder('BUY', 1, 10, 11, 9)",
])
def test_the_rule_catches_order_apis(snippet):
    assert offences(snippet)


def test_data_only_ib_usage_is_allowed():
    src = ("from ib_insync import IB, Stock\n"
           "ib = IB()\n"
           "bars = ib.reqHistoricalData(Stock('AAPL', 'SMART', 'USD'), "
           "endDateTime='', durationStr='1 D', barSizeSetting='5 mins', "
           "whatToShow='TRADES', useRTH=True, formatDate=2)\n")
    assert offences(src) == []
