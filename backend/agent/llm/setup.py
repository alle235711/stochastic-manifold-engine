"""
agent/llm/setup.py — derive the Elfo model and pin its fingerprint.
================================================================================
    cd backend && ../venv/bin/python -m agent.llm.setup            # check only
    cd backend && ../venv/bin/python -m agent.llm.setup --create --pin

1. the SHA-256 of agent/llm/Modelfile.elfo must equal
   llm.modelfile_sha256 in agent_config.json;
2. the base model (qwen2.5:14b) must be listed by Ollama's /api/tags,
   otherwise the command to pull it is printed (exit code 2; exit code 3
   when Ollama is not reachable at all);
3. --create runs `ollama create elfo-qwen2.5-14b -f agent/llm/Modelfile.elfo`
   (the only reliable way to set num_ctx: the OpenAI-compatible endpoint
   cannot, and the default context silently truncates long prompts);
4. the fingerprint is the derived model's digest (/api/tags) plus the Ollama
   version (/api/version); --pin writes it to llm.pinned_fingerprint, which
   opens a new epoch for the daemon.
Nothing is downloaded and no system configuration is changed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from collections import OrderedDict
from pathlib import Path
from typing import List, Optional

import httpx

from agent.config import CONFIG_PATH, load_config
from services.local_llm import LLMUnavailable, OllamaIntrospection

MODELFILE = Path(__file__).resolve().parent / "Modelfile.elfo"


def modelfile_sha256(path: Path = MODELFILE) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def base_model_present(intro: OllamaIntrospection, base: str) -> bool:
    r = intro.client.get(f"{intro.native_url}/api/tags")
    r.raise_for_status()
    names = {m.get("name") for m in r.json().get("models", [])}
    return base in names or f"{base}:latest" in names


def create_model(model: str, runner=subprocess.run) -> int:
    if shutil.which("ollama") is None and runner is subprocess.run:
        raise RuntimeError("ollama is not installed on this machine")
    cmd = ["ollama", "create", model, "-f", str(MODELFILE)]
    return int(runner(cmd, check=False).returncode)


def pin_fingerprint(fingerprint: str, path: Path = CONFIG_PATH) -> None:
    raw = json.loads(path.read_text(), object_pairs_hook=OrderedDict)
    raw["llm"]["pinned_fingerprint"] = fingerprint
    path.write_text(json.dumps(raw, indent=2, ensure_ascii=False) + "\n")
    load_config(path)                           # must still validate


def pin_fingerprint_v2(fingerprint: str, path: Optional[Path] = None) -> None:
    """Write llm.pinned_fingerprint into agent_config_v2.json (same JSON
    layout as the file, validated again after the write)."""
    from agent.config import CONFIG_V2_PATH, load_config_v2
    path = Path(path or CONFIG_V2_PATH)
    raw = json.loads(path.read_text(), object_pairs_hook=OrderedDict)
    raw["llm"]["pinned_fingerprint"] = fingerprint
    path.write_text(json.dumps(raw, indent=2, ensure_ascii=False) + "\n")
    load_config_v2(path)                        # must still validate


def pin_v2(intro: Optional[OllamaIntrospection] = None,
           config_path: Optional[Path] = None) -> int:
    """Pin the Elfo v2 model: the digest of the derived model (/api/tags)
    plus the Ollama version, written to agent_config_v2.json. Exit 3 when
    Ollama is not reachable, 2 when the model is missing, 1 when the
    Modelfile does not match the configuration; nothing is written then."""
    from agent.config import CONFIG_V2_PATH, load_config_v2
    path = Path(config_path or CONFIG_V2_PATH)
    cfg = load_config_v2(path)
    digest = modelfile_sha256()
    if digest != cfg.llm.modelfile_sha256:
        print(f"Modelfile hash {digest} != config "
              f"{cfg.llm.modelfile_sha256}", file=sys.stderr)
        return 1
    intro = intro or OllamaIntrospection(cfg.llm.native_url, cfg.llm.model)
    try:
        present = base_model_present(intro, cfg.llm.base_model)
        fp = intro.fingerprint() if present else None
    except httpx.HTTPError as exc:
        print(f"Ollama not reachable at {cfg.llm.native_url} ({exc})",
              file=sys.stderr)
        return 3
    except LLMUnavailable as exc:           # derived model not created yet
        print(f"{exc}: run `python -m agent.llm.setup --create`",
              file=sys.stderr)
        return 2
    if not present or not fp:
        print(f"base model missing: run `ollama pull {cfg.llm.base_model}`",
              file=sys.stderr)
        return 2
    print(f"fingerprint: {fp}")
    pin_fingerprint_v2(fp, path)
    print(f"pinned in {path.name} (changes the epoch config hash: new epoch)")
    return 0


def main(argv: Optional[List[str]] = None,
         intro: Optional[OllamaIntrospection] = None,
         runner=subprocess.run, config_path: Optional[Path] = None) -> int:
    ap = argparse.ArgumentParser(description="Derive and pin the Elfo model")
    ap.add_argument("--create", action="store_true")
    ap.add_argument("--pin", action="store_true")
    args = ap.parse_args(argv)
    path = Path(config_path or CONFIG_PATH)
    cfg = load_config(path)
    digest = modelfile_sha256()
    if digest != cfg.llm.modelfile_sha256:
        print(f"Modelfile hash {digest} != config "
              f"{cfg.llm.modelfile_sha256}", file=sys.stderr)
        return 1
    intro = intro or OllamaIntrospection(cfg.llm.native_url, cfg.llm.model)
    try:
        present = base_model_present(intro, cfg.llm.base_model)
    except httpx.HTTPError as exc:
        print(f"Ollama not reachable at {cfg.llm.native_url} ({exc}); "
              "install it (curl -fsSL https://ollama.com/install.sh | sh) "
              "and start it (ollama serve)", file=sys.stderr)
        return 3
    if not present:
        print(f"base model missing: run `ollama pull {cfg.llm.base_model}`",
              file=sys.stderr)
        return 2
    if args.create:
        code = create_model(cfg.llm.model, runner)
        if code != 0:
            return code
    fp = intro.fingerprint()
    print(f"fingerprint: {fp}")
    if args.pin:
        pin_fingerprint(fp, path)
        print("pinned in agent_config.json (new epoch)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
