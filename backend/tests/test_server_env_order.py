"""
server.py must load backend/.env before importing any project module.

services.market_data reads IBKR_* at import time and is pulled in
transitively by the model imports at the top of server.py; if load_dotenv()
ran after them, .env would be ignored for those keys (IBKR_ENABLED stayed
"true" and IBKR_CLIENT_ID stayed 1 whatever the file said).
"""

import ast
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1] / "server.py"
PROJECT_PACKAGES = ("models", "services", "routes", "utils", "alerts",
                    "journal", "automation", "execution", "agent",
                    "backtesting", "integrations")


def _first_line(tree, pred):
    lines = [n.lineno for n in tree.body if pred(n)]
    return min(lines) if lines else None


def _is_project_import(node):
    if isinstance(node, ast.ImportFrom) and node.module:
        return node.module.split(".")[0] in PROJECT_PACKAGES
    if isinstance(node, ast.Import):
        return any(a.name.split(".")[0] in PROJECT_PACKAGES for a in node.names)
    return False


def _is_load_dotenv(node):
    return (isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
            and getattr(node.value.func, "id", None) == "load_dotenv")


def test_dotenv_is_loaded_before_project_imports():
    tree = ast.parse(SERVER.read_text(encoding="utf-8"))
    dotenv_line = _first_line(tree, _is_load_dotenv)
    first_import = _first_line(tree, _is_project_import)
    assert dotenv_line is not None, "server.py no longer calls load_dotenv()"
    assert first_import is not None
    assert dotenv_line < first_import, (
        f"load_dotenv() at line {dotenv_line} runs after the first project "
        f"import at line {first_import}: IBKR_* from .env would be ignored")
