"""R1 boundaries: independent from agent/, read-only HTTP, no order API (AST, not text)."""
# flake8: noqa: E501

import ast
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
FILES = sorted((BACKEND / "reader").rglob("*.py"))
FORBIDDEN_MODULES = ("agent", "services", "models", "execution", "ib_insync", "alpaca")
WRITE_VERBS = {"post", "put", "patch", "delete"}


def test_there_are_files_to_scan():
    assert len(FILES) >= 8


# Slice R3: the ONE exception. The Gemini scorer calls the single Gemini service
# (services.quant_agent, additional mode) and must import it, lazily, inside a function.
# Anything else in reader/ stays independent from agent/, services/, models/.
ALLOWED_IMPORTS = {"reader/scorers.py": {"services.quant_agent"}}


def _rel(f: Path) -> str:
    return f.relative_to(BACKEND).as_posix()


def test_no_import_from_the_decision_code_or_a_broker_sdk():
    bad = []
    for f in FILES:
        for node in ast.walk(ast.parse(f.read_text())):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import) else
                     [node.module or ""] if isinstance(node, ast.ImportFrom) and not node.level else [])
            for n in names:
                if n.split(".")[0] in FORBIDDEN_MODULES and n not in ALLOWED_IMPORTS.get(_rel(f), set()):
                    bad.append(f"{f.name}: {n}")
    assert not bad, bad


def test_the_single_allowed_import_is_lazy_and_nothing_else_reaches_agent_or_services():
    tree = ast.parse((BACKEND / "reader" / "scorers.py").read_text())
    top_level = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    assert not any((getattr(n, "module", "") or "").startswith("services") for n in top_level)
    inside = [n for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and (n.module or "").startswith("services")]
    assert [n.module for n in inside] == ["services.quant_agent"]
    # and nowhere else in reader/ (explore.py reaches the service only through scorers.default_gemini_call)
    for f in FILES:
        if _rel(f) != "reader/scorers.py":
            for node in ast.walk(ast.parse(f.read_text())):
                assert not (isinstance(node, ast.ImportFrom) and (node.module or "").startswith("services")), f.name
    # research/ is the shared harness: it may use agent.measure_v4 / agent.nyse (unchanged) and nothing else of agent/
    for f in (BACKEND / "research").rglob("*.py"):
        for node in ast.walk(ast.parse(f.read_text())):
            if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "agent":
                assert node.module in ("agent",) and all(a.name in ("measure_v4", "nyse") for a in node.names), \
                    f"{f.name}: {node.module}"
            if isinstance(node, ast.Import):
                assert not any(a.name.split(".")[0] in ("services", "models", "execution", "ib_insync") for a in node.names)


def test_no_http_write_verbs_and_no_order_endpoint():
    bad = []
    for f in FILES:
        tree = ast.parse(f.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in WRITE_VERBS:
                bad.append(f"{f.name}:{node.lineno} .{node.func.attr}()")
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and "/orders" in node.value:
                bad.append(f"{f.name}:{node.lineno} order endpoint")
    assert not bad, bad


def test_the_gitignore_covers_the_news_database():
    text = (BACKEND.parent / ".gitignore").read_text()
    assert "backend/data/reader_news.db" in text
