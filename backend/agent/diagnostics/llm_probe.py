"""
llm_probe.py — Phase 0.5 LLM environment probe (non-blocking).
================================================================================
    cd backend && ../venv/bin/python -m agent.diagnostics.llm_probe

Collects nvidia-smi (GPU, total / free VRAM), `ollama --version` and
whether qwen2.5:14b is listed. Downloads nothing and changes no system
configuration. If the model is present it runs a smoke test on the
OpenAI-compatible endpoint: response_format json_schema (three ordered keys,
one enum), schema validity, identity over 3 repetitions (temperature 0,
fixed seed) and raw key order == schema order. Writes
docs/agent/phase0/llm_probe.json.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from typing import Any, Dict, List

from agent.diagnostics._data import DOCS_DIR

BASE_MODEL = "qwen2.5:14b"
BASE_URL = "http://127.0.0.1:11434/v1"
SEED = 20260928

SMOKE_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "evidence": {"type": "string", "maxLength": 80},
        "verdict": {"type": "string", "enum": ["LOW", "MID", "HIGH"]},
        "note": {"type": "string", "maxLength": 80},
    },
    "required": ["evidence", "verdict", "note"],
    "additionalProperties": False,
}
SMOKE_MESSAGES = [
    {"role": "system", "content": "Answer only with JSON matching the "
     "schema. Keys in this order: evidence, verdict, note."},
    {"role": "user", "content": "A number is 7 on a scale 0-10. Classify "
     "it as LOW (<4), MID (4-6) or HIGH (>6)."},
]


def _run(cmd: List[str]) -> Dict[str, Any]:
    if shutil.which(cmd[0]) is None:
        return {"available": False, "output": f"{cmd[0]} not found"}
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        return {"available": out.returncode == 0,
                "output": (out.stdout or out.stderr).strip()}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"available": False, "output": str(exc)}


def smoke_test() -> Dict[str, Any]:
    import jsonschema
    from openai import OpenAI
    client = OpenAI(base_url=BASE_URL, api_key="ollama", timeout=180.0)
    raws = []
    for _ in range(3):
        resp = client.chat.completions.create(
            model=BASE_MODEL, messages=SMOKE_MESSAGES, temperature=0,
            seed=SEED, max_tokens=200,
            response_format={"type": "json_schema", "json_schema": {
                "name": "smoke", "schema": SMOKE_SCHEMA, "strict": True}})
        raws.append(resp.choices[0].message.content)
    parsed = [json.loads(r) for r in raws]
    valid = []
    for p in parsed:
        try:
            jsonschema.validate(p, SMOKE_SCHEMA)
            valid.append(True)
        except jsonschema.ValidationError:
            valid.append(False)
    order = list(SMOKE_SCHEMA["properties"])
    return {"raw": raws, "schema_valid": valid,
            "identical_over_3": len(set(raws)) == 1,
            "key_order_matches_schema": [list(p) == order for p in parsed]}


def main() -> None:
    gpu = _run(["nvidia-smi", "--query-gpu=name,memory.total,memory.free",
                "--format=csv,noheader"])
    version = _run(["ollama", "--version"])
    listing = _run(["ollama", "list"])
    present = listing["available"] and BASE_MODEL in listing["output"]
    report: Dict[str, Any] = {"nvidia_smi": gpu, "ollama_version": version,
                              "ollama_list": listing,
                              "base_model_present": present}
    if present:
        try:
            report["smoke_test"] = smoke_test()
        except Exception as exc:                      # report, never raise
            report["smoke_test"] = {"error": repr(exc)}
    else:
        report["commands_to_run"] = [
            "curl -fsSL https://ollama.com/install.sh | sh",
            f"ollama pull {BASE_MODEL}",
            "cd backend && ../venv/bin/python -m agent.diagnostics.llm_probe",
        ]
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    (DOCS_DIR / "llm_probe.json").write_text(json.dumps(report, indent=1))
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
