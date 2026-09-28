"""
agent/diagnostics/v2/close_v1.py — Phase 1.1: formal closure of the v1 epoch
(READ-ONLY: no v1 record is modified).

Collects, for the v1 archives (ledger backend/data/agent_ledger.db or
AGENT_LEDGER_DB, feature store, replay ledgers under backend/data/replay/):
existence, SHA-256 of the files, cycles and epochs recorded, and, for every
ledger found, the pre-registered v1 report (agent.report.build_report, which
opens the ledger with mode=ro). It also records the hashes of the frozen v1
artefacts (config, protocol, prompt, Modelfile). Output:
docs/agent_v2/v1_closure.{json,md}.

    cd backend && ../venv/bin/python -m agent.diagnostics.v2.close_v1
"""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from agent.config import (
    BACKEND_DIR, config_hash, file_sha256, load_config,
    resolve_storage_path,
)
from agent.protocol import PROTOCOL_PATH

DOCS = Path(__file__).resolve().parents[4] / "docs" / "agent_v2"
ARTEFACTS = {
    "config": BACKEND_DIR / "agent" / "agent_config.json",
    "protocol": PROTOCOL_PATH,
    "prompt": BACKEND_DIR / "agent" / "prompts" / "elfo_system_v1.md",
    "modelfile": BACKEND_DIR / "agent" / "llm" / "Modelfile.elfo",
}


def _ledger_facts(path: Path) -> Dict[str, Any]:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        q = {"cycles": "SELECT COUNT(*) FROM cycles",
             "sessions": "SELECT COUNT(DISTINCT as_of) FROM cycles",
             "epochs": "SELECT COUNT(*) FROM epochs",
             "first": "SELECT MIN(as_of) FROM cycles",
             "last": "SELECT MAX(as_of) FROM cycles"}
        return {k: conn.execute(v).fetchone()[0] for k, v in q.items()}
    finally:
        conn.close()


def collect() -> Dict[str, Any]:
    cfg = load_config()
    out: Dict[str, Any] = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "config_hash_canonical": config_hash(cfg),
        "artefacts": {k: {"path": str(p.relative_to(BACKEND_DIR)),
                          "sha256": file_sha256(p)}
                      for k, p in ARTEFACTS.items()},
        "model_fingerprint": cfg.llm.pinned_fingerprint,
        "ledgers": []}
    live = resolve_storage_path(cfg.storage.ledger_db,
                                cfg.storage.ledger_db_env)
    feats = resolve_storage_path(cfg.storage.features_db,
                                 cfg.storage.features_db_env)
    candidates: List[Path] = [live] + sorted(
        (BACKEND_DIR / cfg.storage.replay_dir).glob("*.db"))
    for p in candidates:
        rec: Dict[str, Any] = {"path": str(p), "exists": p.exists()}
        if p.exists():
            from agent.report import build_report
            rec["sha256"] = file_sha256(p)
            rec.update(_ledger_facts(p))
            rec["report"] = build_report(p, cfg)
        out["ledgers"].append(rec)
    out["features_db"] = {"path": str(feats), "exists": feats.exists(),
                          "sha256": file_sha256(feats) if feats.exists()
                          else None}
    return out


def markdown(d: Dict[str, Any]) -> str:
    lines = ["# Chiusura formale dell'epoca v1 (Fase 1.1)", "",
             "Report in sola lettura: nessun record v1 è stato modificato.",
             "", "## Artefatti congelati della v1", "",
             "| Artefatto | Percorso | SHA-256 |", "|---|---|---|"]
    for k, v in d["artefacts"].items():
        lines.append(f"| {k} | `{v['path']}` | `{v['sha256']}` |")
    lines += ["", f"Hash canonico della config v1: "
              f"`{d['config_hash_canonical']}`; fingerprint del modello: "
              f"`{d['model_fingerprint']}` (mai fissato).", "",
              "## Archivi", "", "| Ledger | Esiste | Sessioni | Epoche | "
              "SHA-256 |", "|---|---|---|---|---|"]
    for r in d["ledgers"]:
        sha = f"`{r['sha256'][:16]}…`" if r.get("sha256") else "—"
        lines.append(f"| `{r['path']}` | {'sì' if r['exists'] else 'no'} | "
                     f"{r.get('sessions', '—')} | {r.get('epochs', '—')} | "
                     f"{sha} |")
    f = d["features_db"]
    lines.append(f"| feature store `{f['path']}` | "
                 f"{'sì' if f['exists'] else 'no'} | — | — | "
                 f"{f['sha256'] or '—'} |")
    reported = [r for r in d["ledgers"] if r.get("report")]
    lines += ["", "## Statistiche per book ed endpoint v1", ""]
    if not reported:
        lines += [
            "Nessun ledger v1 esiste su questa macchina: la v1 non ha "
            "registrato alcun ciclo live (`\"enabled\": false`, fingerprint "
            "del modello mai fissato) e il replay completo non è mai stato "
            "lanciato. Lo smoke replay di CI scrive in directory temporanee "
            "dei test e usa dati sintetici con LLM mock, quindi non è un "
            "dato dell'epoca.", "",
            "- Statistiche per book (C, A, B): **non disponibili** (0 "
            "sessioni).",
            "- Endpoint primario v1 (media di r_B − r_A dopo il cutoff, HAC "
            "Newey–West, unilaterale al 5%): **non calcolabile** (T = 0).",
            "- Epoca v1: chiusa senza dati. Le statistiche v1 e v2 non si "
            "aggregano mai; la v2 riparte da cassa."]
    else:
        for r in reported:
            lines.append(f"### `{r['path']}`")
            lines.append("```json")
            lines.append(json.dumps(r["report"], indent=2, default=str)[:6000])
            lines.append("```")
    return "\n".join(lines) + "\n"


def main() -> int:
    d = collect()
    DOCS.mkdir(parents=True, exist_ok=True)
    (DOCS / "v1_closure.json").write_text(json.dumps(d, indent=2,
                                                     default=str) + "\n")
    (DOCS / "v1_closure.md").write_text(markdown(d))
    print(markdown(d))
    return 0


if __name__ == "__main__":
    sys.exit(main())
