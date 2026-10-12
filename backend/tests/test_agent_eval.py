"""
Phase 3.5 — Elfo evaluation suite: scenario generator, the full suite on the
deterministic rule-based mock (CI verification of the measuring machinery),
detection of faulty backends, CART, and the model setup CLI. The run on the
real model is marked `ollama` (skipped unless RUN_OLLAMA=1).
"""

import json
import random
import shutil
from collections import Counter

import httpx
import numpy as np
import pytest

from agent.eval import cart
from agent.eval.generator import CATEGORIES, generate
from agent.eval.mock_backend import RuleBasedBackend
from agent.eval.runner import run_suite
from agent.llm import setup as llm_setup
from services.local_llm import OllamaIntrospection


@pytest.fixture(scope="module")
def mock_metrics():
    return run_suite(RuleBasedBackend())


def test_generator_split_and_categories():
    scen = generate()
    assert len(scen) == 250
    assert Counter(s.split for s in scen) == {"dev": 150, "test": 100}
    assert Counter(s.category for s in scen) == dict(CATEGORIES)
    again = generate()
    assert [s.features["X03"]["S_H"].value for s in scen] == \
        [s.features["X03"]["S_H"].value for s in again]
    cats = {s.category: s for s in scen}
    assert cats["mode_stress_high"].mode_stress.label == "high"
    assert cats["drawdown_warning"].book.dd_label == "warning"
    assert cats["gap_high_no_warning"].gap_z.label == "high"
    nulls = sum(f.value is None for s in scen
                if s.category == "widespread_nulls"
                for fs in s.features.values() for f in fs.values())
    assert nulls > 500


def test_mock_meets_every_threshold(mock_metrics):
    m = mock_metrics
    assert all(m["passes"].values()), m["passes"]
    assert m["n_test"] == 100 and m["monotonic_pairs"] == 300
    assert m["raw_key_order_ok"] == 1.0
    assert m["cart_test_accuracy"] is not None
    assert 0.0 <= m["gate_altered_fraction"] <= 1.0


class _BadRules(RuleBasedBackend):
    def decide(self, text):
        d = super().decide(text)
        for a in d["assets"]:
            a.update(stance="ADD", evidence=["VOL_H"])
        return d


class _Noisy(RuleBasedBackend):
    def __init__(self):
        super().__init__()
        self.rng = random.Random(0)

    def decide(self, text):
        d = super().decide(text)
        for a in d["assets"]:
            if self.rng.random() < 0.3:
                a.update(stance="HOLD", evidence=[],
                         reason_code="COST_INERTIA")
        return d


class _RowOrder(RuleBasedBackend):
    def decide(self, text):
        d = super().decide(text)
        d["assets"][0].update(stance="HOLD", evidence=[],
                              reason_code="COST_INERTIA")
        return d


class _Invalid(RuleBasedBackend):
    def generate_structured(self, messages, json_schema, **kw):
        res = super().generate_structured(messages, json_schema, **kw)
        res.raw_text = res.raw_text[:-5]
        res.parsed = None
        return res


def test_suite_detects_rule_violations():
    m = run_suite(_BadRules(), n_det=2, n_rep=2)
    assert not m["passes"]["rule_compliance"]
    assert m["violations_by_rule"]["P2"] > 0


def test_suite_detects_nondeterminism_and_instability():
    m = run_suite(_Noisy(), n_det=5, n_rep=3)
    assert not m["passes"]["determinism"]
    assert not m["passes"]["permutation"]


def test_suite_detects_row_order_dependence():
    m = run_suite(_RowOrder(), n_det=2, n_rep=2)
    assert m["permutation_change"] > 0.02
    assert m["passes"]["determinism"]


def test_suite_detects_invalid_json():
    m = run_suite(_Invalid(), n_det=2, n_rep=2)
    assert m["schema_validity"] == 0.0
    assert not m["passes"]["schema_validity"]


def test_cart_learns_a_depth_two_rule_deterministically():
    rng = np.random.default_rng(1)
    x = rng.uniform(-1, 1, (400, 3))
    y = ["ADD" if a > 0.2 else ("EXIT" if b < -0.5 else "ACCEPT")
         for a, b, _c in x]
    tree = cart.fit(x, y, max_depth=4)
    assert cart.accuracy(tree, x, y) == 1.0
    assert cart.predict(cart.fit(x, y), x) == cart.predict(tree, x)
    shallow = cart.fit(x, y, max_depth=1)
    assert cart.accuracy(shallow, x, y) < 1.0


# -- model setup CLI ----------------------------------------------------------
def test_modelfile_matches_config():
    from agent.config import load_config
    text = llm_setup.MODELFILE.read_text()
    assert text == ("FROM qwen2.5:14b\nPARAMETER num_ctx 8192\n"
                    "PARAMETER temperature 0\n")
    assert llm_setup.modelfile_sha256() == load_config().llm.modelfile_sha256


def _intro(models, fail=False):
    def handler(request):
        if fail:
            raise httpx.ConnectError("refused")
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": models})
        return httpx.Response(200, json={"version": "0.9.1"})
    return OllamaIntrospection(client=httpx.Client(
        transport=httpx.MockTransport(handler)))


def test_setup_cli_paths(tmp_path):
    from agent.config import CONFIG_PATH, load_config
    cfg = tmp_path / "agent_config.json"
    shutil.copy(CONFIG_PATH, cfg)
    assert llm_setup.main([], intro=_intro([], fail=True),
                          config_path=cfg) == 3
    assert llm_setup.main([], intro=_intro([]), config_path=cfg) == 2
    models = [{"name": "qwen2.5:14b", "digest": "base"},
              {"name": "elfo-qwen2.5-14b:latest", "digest": "sha256:e1"}]
    ran = []

    class Done:
        returncode = 0

    def runner(cmd, check=False):
        ran.append(cmd)
        return Done()
    assert llm_setup.main(["--create", "--pin"], intro=_intro(models),
                          runner=runner, config_path=cfg) == 0
    assert ran[0][:3] == ["ollama", "create", "elfo-qwen2.5-14b"]
    assert ran[0][-1].endswith("Modelfile.elfo")
    assert load_config(cfg).llm.pinned_fingerprint == \
        "sha256:e1|ollama-0.9.1"
    assert json.loads(CONFIG_PATH.read_text())["llm"][
        "pinned_fingerprint"] is None                  # real file untouched


@pytest.mark.ollama
def test_real_model_meets_the_thresholds():
    from services.local_llm import default_backend
    backend = default_backend()
    backend.preload()
    m = run_suite(backend)
    assert all(m["passes"].values()), m
