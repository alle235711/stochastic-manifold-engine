"""Shared pytest hooks: tests marked `ollama` need a real local model and
are skipped unless RUN_OLLAMA=1 (they never run in CI)."""

import os

import pytest


def pytest_collection_modifyitems(config, items):
    if os.environ.get("RUN_OLLAMA") == "1":
        return
    skip = pytest.mark.skip(reason="needs a real Ollama model "
                                   "(set RUN_OLLAMA=1)")
    for item in items:
        if "ollama" in item.keywords:
            item.add_marker(skip)
