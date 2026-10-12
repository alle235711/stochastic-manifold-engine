"""
pytest plugin — sorted dump of the Elfo v2 ledger after one EOD.
================================================================================
Compatibility check of the Elfo v2 ledger (same procedure as PR #4): after
a test that uses the `v2env` fixture of tests/test_agent_v2_daemon.py (in
practice test_eod_end_to_end_and_filelock), every table of the ledger is
dumped in name order, one header line per table and every row ORDER BY all
of its columns, and the SHA-256 of the dump is printed. Run it on the base
and on the branch: the two hashes must coincide.

    cd backend && PYTHONPATH=tests/plugins ../venv/bin/pytest \
        "tests/test_agent_v2_daemon.py::test_eod_end_to_end_and_filelock" \
        -q -s -p no:cacheprovider -p ledger_dump_plugin

LEDGER_DUMP_OUT=<file> also writes the dump itself. This file is not
collected as a test (no test_ prefix) and is inert unless loaded with -p.
"""

import hashlib
import os
import sqlite3

import pytest


def dump(path):
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    lines = []
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
    for t in tables:
        cols = [r[1] for r in conn.execute(f"PRAGMA table_info('{t}')")]
        order = ", ".join(f'"{c}"' for c in cols)
        lines.append(f"## {t} ({', '.join(cols)})")
        for row in conn.execute(f'SELECT * FROM "{t}" ORDER BY {order}'):
            lines.append(f"{t}|{row!r}")
    conn.close()
    return lines


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    yield
    if "v2env" in item.funcargs:
        tmp = item.funcargs["v2env"][2]
        lines = dump(tmp / "ledger.db")
        blob = "\n".join(lines).encode()
        h = hashlib.sha256(blob).hexdigest()
        out = os.environ.get("LEDGER_DUMP_OUT")
        if out:
            with open(out, "w") as f:
                f.write("\n".join(lines) + "\n")
        print(f"\nLEDGER_DUMP rows={len(lines)} sha256={h}")
