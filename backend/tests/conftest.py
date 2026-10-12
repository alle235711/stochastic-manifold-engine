"""Shared pytest hooks: tests marked `ollama` need a real local model and
are skipped unless RUN_OLLAMA=1; tests marked `slow` are benchmarks on real
data, skipped unless RUN_SLOW=1 (neither ever runs in CI)."""

import os

import pytest

_GATES = {"ollama": ("RUN_OLLAMA", "needs a real Ollama model "
                                   "(set RUN_OLLAMA=1)"),
          "slow": ("RUN_SLOW", "benchmark on real data (set RUN_SLOW=1)")}


def pytest_collection_modifyitems(config, items):
    for mark, (env, reason) in _GATES.items():
        if os.environ.get(env) == "1":
            continue
        skip = pytest.mark.skip(reason=reason)
        for item in items:
            if mark in item.keywords:
                item.add_marker(skip)
