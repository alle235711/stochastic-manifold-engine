"""
C0/C1 boundaries (AST, not text): public data only, no keys, no order API, independent of Elfo / Reader / execution.

C1 adds backend/models/market_making (pure maths). `crypto` may import exactly that subpackage of `models` and
nothing else from it; `models/market_making` imports only the standard library, numpy and scipy, and does no I/O.

C2 adds crypto/record_equity (Alpaca stock MARKET DATA). It needs a key pair, so exactly two exemptions exist and are
pinned here: credentials.py may name ALPACA_API_KEY_ID / ALPACA_API_SECRET_KEY (and is the only reader of a secret
and the only importer of dotenv), alpaca.auth_message may build the documented auth frame. Every host in the
package is the market-data stream host; no trading host or trading path, no HTTP client, data channels only.

thinbook (Kraken Futures public data + Hyperliquid read-only info queries) has exactly one pinned exemption: the
Hyperliquid info endpoint takes its read-only queries as a POST body, so crypto/thinbook/net.py::hyperliquid_info is the
only `.post(` call allowed in the tree; it refuses every query type outside HL_READ_ONLY_TYPES and posts only to
HL_INFO_URL. Every other thinbook module is GET-only through PublicGet and names no host.
"""

import ast
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
# research/ is shared with the Reader (trial_log, holdout_guard import agent.*): only our registry is in scope here
MM_MODELS = sorted((BACKEND / "models" / "market_making").rglob("*.py"))
FILES = sorted(
    list((BACKEND / "crypto").rglob("*.py"))
    + [BACKEND / "research" / "registry.py", BACKEND / "research" / "__init__.py"]
    + MM_MODELS
)
ALLOWED_MODELS_SUBPACKAGE = "models.market_making"
FORBIDDEN_IMPORTS = (
    "agent",
    "services",
    "models",
    "execution",
    "reader",
    "ib_insync",
    "integrations",
    "binance",
    "ccxt",
    "hmac",
    "cryptography",
    "jwt",
    "alpaca",
)
WRITE_VERBS = {"post", "put", "patch", "delete"}
FORBIDDEN_STRINGS = re.compile(
    r"/order|newOrder|apiKey|api_key|secret|X-MBX-APIKEY|signature|listenKey|/account|/userDataStream", re.IGNORECASE
)


def test_there_are_files_to_scan():
    assert len(FILES) >= 15 and len(MM_MODELS) >= 7
    assert any(f.parent.name == "record_equity" for f in FILES)


def _absolute_imports(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            yield node.module or ""


def test_no_forbidden_imports():
    bad = []
    for f in FILES:
        for n in _absolute_imports(ast.parse(f.read_text())):
            top = n.split(".")[0]
            if top == "models" and (n == ALLOWED_MODELS_SUBPACKAGE or n.startswith(ALLOWED_MODELS_SUBPACKAGE + ".")):
                continue  # the one allowed dependency: crypto/mm -> pure market-making maths
            if top in FORBIDDEN_IMPORTS:
                bad.append(f"{f.name}: {n}")
    assert not bad, bad


MM_ALLOWED_TOP = {
    "__future__",
    "math",
    "dataclasses",
    "typing",
    "numpy",
    "scipy",
    "collections",
    "itertools",
    "functools",
    "bisect",
}
IO_CALLS = {"open", "print", "input", "exec", "eval", "__import__"}
IO_ATTRS = {
    "read_text",
    "write_text",
    "read_bytes",
    "write_bytes",
    "mkdir",
    "unlink",
    "system",
    "popen",
    "environ",
    "getenv",
    "savetxt",
    "loadtxt",
    "save",
    "load",
    "to_csv",
    "tofile",
    "fromfile",
}


def test_market_making_models_are_pure():
    """models/market_making: stdlib maths + numpy/scipy only, no I/O, no environment (C1 brief)."""
    bad = []
    for f in MM_MODELS:
        tree = ast.parse(f.read_text())
        bad += [f"{f.name}: import {n}" for n in _absolute_imports(tree) if n.split(".")[0] not in MM_ALLOWED_TOP]
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn = node.func
                if isinstance(fn, ast.Name) and fn.id in IO_CALLS:
                    bad.append(f"{f.name}:{node.lineno} {fn.id}()")
                if isinstance(fn, ast.Attribute) and fn.attr in IO_ATTRS:
                    bad.append(f"{f.name}:{node.lineno} .{fn.attr}()")
            if isinstance(node, ast.Attribute) and node.attr == "environ":
                bad.append(f"{f.name}:{node.lineno} environ")
    assert not bad, bad


def _docstring_nodes(tree):
    ids = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body:
            first = n.body[0]
            if (
                isinstance(first, ast.Expr)
                and isinstance(first.value, ast.Constant)
                and isinstance(first.value.value, str)
            ):
                ids.add(id(first.value))
    return ids


EQ = BACKEND / "crypto" / "record_equity"
CREDENTIALS = EQ / "credentials.py"
ALPACA = EQ / "alpaca.py"
CREDENTIAL_NAMES = {"ALPACA_API_KEY_ID", "ALPACA_API_SECRET_KEY"}


def _allowed_key_string(f: Path, value: str, func: str) -> bool:
    """The two pinned C2 exemptions (see the module docstring); nothing else may name a key or secret."""
    if f == CREDENTIALS and value in CREDENTIAL_NAMES:
        return True
    return f == ALPACA and value == "secret" and func == "auth_message"


def _constants_with_function(tree):
    """(constant node, name of the innermost enclosing function or '')."""
    out = []

    def visit(node, fn):
        for ch in ast.iter_child_nodes(node):
            name = ch.name if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)) else fn
            if isinstance(ch, ast.Constant) and isinstance(ch.value, str):
                out.append((ch, fn))
            visit(ch, name)

    visit(tree, "")
    return out


THINBOOK = BACKEND / "crypto" / "thinbook"
THINBOOK_NET = THINBOOK / "net.py"


def _calls_with_function(tree):
    """(call node, name of the innermost enclosing function or '')."""
    out = []

    def visit(node, fn):
        for ch in ast.iter_child_nodes(node):
            name = ch.name if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)) else fn
            if isinstance(ch, ast.Call):
                out.append((ch, fn))
            visit(ch, name)

    visit(tree, "")
    return out


def test_no_http_write_verbs_and_no_order_account_or_key_strings():
    bad = []
    for f in FILES:
        tree = ast.parse(f.read_text())
        docs = _docstring_nodes(tree)  # docstrings may DESCRIBE the prohibition; code strings may not mention it
        for node, fn in _calls_with_function(tree):
            if isinstance(node.func, ast.Attribute) and node.func.attr in WRITE_VERBS:
                if f == THINBOOK_NET and node.func.attr == "post" and fn == "hyperliquid_info":
                    continue  # the one pinned exemption (see the module docstring)
                bad.append(f"{f.name}:{node.lineno} .{node.func.attr}()")
        for node, fn in _constants_with_function(tree):
            if id(node) in docs or not FORBIDDEN_STRINGS.search(node.value):
                continue
            if not _allowed_key_string(f, node.value, fn):
                bad.append(f"{f.name}:{node.lineno} {node.value[:40]!r}")
    assert not bad, bad


# ── C2: the Alpaca market-data recorder ──────────────────────────────────────────────────────────
TRADING_TEXT = re.compile(
    r"api\.alpaca\.markets|paper-api|broker-api|/v2/orders|/v2/positions|/v2/account|trading_stream|"
    r"TRADING_STREAM|submit_order|TradingClient",
    re.IGNORECASE,
)


def test_record_equity_files_exist():
    names = {p.name for p in EQ.glob("*.py")}
    assert {"alpaca.py", "credentials.py", "runner.py", "__main__.py"} <= names


def test_crypto_never_mentions_an_alpaca_trading_host_or_path():
    """Not even in docstrings or comments: the whole text of every crypto file."""
    bad = [f"{f.relative_to(BACKEND)}" for f in FILES if TRADING_TEXT.search(f.read_text())]
    assert not bad, bad


def test_every_host_in_record_equity_is_the_market_data_stream():
    hosts = set()
    for f in EQ.glob("*.py"):
        tree = ast.parse(f.read_text())
        docs = _docstring_nodes(tree)  # the docstrings cite docs.alpaca.markets as a (non-reachable) source
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                hosts |= set(re.findall(r"[a-z0-9.-]+\.alpaca\.markets", node.value))
    assert hosts == {"stream.data.alpaca.markets"}, hosts


def test_record_equity_uses_no_http_client():
    bad = []
    for f in EQ.glob("*.py"):
        for n in _absolute_imports(ast.parse(f.read_text())):
            if n.split(".")[0] in {"httpx", "requests", "urllib", "urllib3", "aiohttp", "http"}:
                bad.append(f"{f.name}: {n}")
    assert not bad, bad


def test_only_credentials_reads_a_secret_and_imports_dotenv_and_only_the_recorder_cli_imports_it():
    for f in FILES:
        tree = ast.parse(f.read_text())
        imports = list(_absolute_imports(tree))
        rel = [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.level and n.module]
        rel += [a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.level for a in n.names]
        if f != CREDENTIALS:
            assert not any(n.split(".")[0] == "dotenv" for n in imports), f
            names = {c.value for c in ast.walk(tree) if isinstance(c, ast.Constant) and isinstance(c.value, str)}
            assert not (names & CREDENTIAL_NAMES), f
        if "credentials" in rel and f.parent == EQ:
            assert f.name in {"__main__.py", "runner.py"}, f  # runner imports only `redact`
        elif "credentials" in rel:
            raise AssertionError(f"{f} imports the credentials module")
    src = ast.parse(CREDENTIALS.read_text())
    consts = {c.value for c in ast.walk(src) if isinstance(c, ast.Constant) and isinstance(c.value, str)}
    assert CREDENTIAL_NAMES <= consts


def test_runner_uses_only_redact_from_credentials():
    tree = ast.parse((EQ / "runner.py").read_text())
    got = [a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == "credentials"
           for a in n.names]
    assert got == ["redact"]


def test_alpaca_subscribes_market_data_channels_only():
    import pytest

    from crypto.record_equity import alpaca

    assert set(alpaca.CHANNELS) == {"trades", "quotes"}
    msg = __import__("json").loads(alpaca.subscribe_message(["sony", "MDB"]))
    assert set(msg) == {"action", "trades", "quotes"} and msg["trades"] == ["MDB", "SONY"]
    for bad in ("trade_updates", "orders", "account"):
        with pytest.raises(ValueError):
            alpaca.subscribe_message(["X"], channels=["trades", bad])
    assert alpaca.stream_url("iex").startswith("wss://stream.data.alpaca.markets/")


def test_adapter_interface_has_no_trading_methods():
    from crypto.adapters.base import ExchangeAdapter

    names = {n.lower() for n in dir(ExchangeAdapter) if not n.startswith("_")}
    assert not [
        n
        for n in names
        if any(w in n for w in ("order", "trade_", "place", "cancel", "withdraw", "balance", "account", "sign"))
    ]


def test_crypto_reads_no_environment_secrets():
    """Literal env reads of secret-looking names: none (credentials.py reads ALPACA_* through named constants,
    pinned by test_only_credentials_reads_a_secret_and_imports_dotenv_and_only_the_recorder_cli_imports_it)."""
    env_reads = []
    for f in FILES:
        for node in ast.walk(ast.parse(f.read_text())):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("getenv", "get")
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                v = node.args[0].value.upper()
                if any(w in v for w in ("KEY", "SECRET", "TOKEN", "PASSWORD")):
                    env_reads.append(f"{f.name}: {v}")
    assert not env_reads, env_reads


def test_generated_data_is_gitignored():
    text = (BACKEND.parent / ".gitignore").read_text()
    assert "backend/data/crypto/" in text


# ── thinbook: the pinned Hyperliquid read-only POST ──────────────────────────────────────────────
def test_thinbook_files_are_scanned():
    names = {p.name for p in THINBOOK.glob("*.py")}
    assert {"net.py", "parsers.py", "store.py", "fetch.py", "window.py"} <= names
    assert all(p in FILES for p in THINBOOK.glob("*.py"))


def test_thinbook_single_post_exemption_is_exactly_hyperliquid_info():
    posts = []
    for f in THINBOOK.glob("*.py"):
        for node, fn in _calls_with_function(ast.parse(f.read_text())):
            if isinstance(node.func, ast.Attribute) and node.func.attr in WRITE_VERBS:
                posts.append((f.name, node.func.attr, fn))
    assert posts == [("net.py", "post", "hyperliquid_info")], posts


def test_hyperliquid_info_refuses_non_whitelisted_types_without_network():
    import pytest

    from crypto.thinbook import net

    class Boom:
        def post(self, *a, **k):
            raise AssertionError("network used")

    for kind in ("order", "exchange", "clearinghouseState", "userFills", "metaAndAssetCtxs"):
        with pytest.raises(ValueError):
            net.hyperliquid_info({"type": kind}, client=Boom())


def test_hyperliquid_constants_are_pinned():
    from crypto.thinbook import net

    assert net.HL_READ_ONLY_TYPES == {"meta", "fundingHistory", "candleSnapshot"}
    assert net.HL_INFO_URL == "https://api.hyperliquid.xyz/info"


def test_thinbook_hosts_are_the_two_public_ones_and_no_exchange_path():
    allowed = {"futures.kraken.com", "api.hyperliquid.xyz"}
    hosts = set()
    for f in THINBOOK.glob("*.py"):
        text = f.read_text()
        assert "/exchange" not in text, f
        tree = ast.parse(text)
        docs = _docstring_nodes(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                hosts |= set(re.findall(r"https?://([A-Za-z0-9.-]+)", node.value))
    assert hosts <= allowed, hosts
