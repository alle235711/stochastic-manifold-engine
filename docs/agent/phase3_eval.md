# Fase 3 — suite di valutazione dell'Elfo

## Stato del run sul modello reale: NON ESEGUITO su questa macchina

Questa macchina non ha GPU NVIDIA né Ollama: Intel Iris Plus integrata, 7 GB di RAM, `127.0.0.1:11434` non risponde. `qwen2.5:14b` in Q4 (circa 9 GB) non può girare qui. Il run reale va eseguito sulla macchina di riferimento (Linux headless con NVIDIA da 16 GB, decisione D9) con questi comandi:

```bash
curl -fsSL https://ollama.com/install.sh | sh          # se Ollama non è installato
ollama pull qwen2.5:14b
cd backend
../venv/bin/python -m agent.llm.setup --create --pin    # ollama create + fingerprint in config
../venv/bin/python -m agent.eval.runner --backend ollama --out ../docs/agent/phase3_eval_real.md
RUN_OLLAMA=1 ../venv/bin/python -m pytest tests/test_agent_eval.py -m ollama -v
```

Se il modello reale resta sotto soglia, il protocollo impone lo stop (Fase 3, stop automatico 4). Il report grezzo del runner contiene i fallimenti per regola e per categoria e fino a 5 esempi di output grezzo. Il prompt non va modificato in autonomia: le modifiche si propongono come diff testuale.

## Verifica della macchina di misura (backend mock deterministico a regole)

Il mock legge il **testo** del blocco dinamico, come farebbe il modello, e applica P1–P4 alla lettera. Dimostra che generazione degli scenari, costruzione del prompt, schema, validatore e metriche funzionano end-to-end. Non misura la qualità dell'Elfo.

| Metrica (100 scenari di test) | Mock | Soglia |
|---|---|---|
| Validità dello schema (primo tentativo) | 100% | 100% |
| Regole rigide per decisione (P1, P2, P3, null citati, HALT) | 100% | ≥ 99% |
| Regole rigide per scenario | 100% | riportato |
| Stance cambiate da permutazione (3 riassegnazioni degli id per scenario) | 0,0% | ≤ 2% |
| Monotonia ordinale (300 coppie; S_H 0,01 → 0,03 → 0,06 → 0,12) | 100% | ≥ 95% |
| Determinismo (20 scenari × 10 ripetizioni) | 100% | 100% |
| Latenza p95 | 0 s | ≤ 60 s |
| Ordine delle chiavi nell'output grezzo = schema | 100% | riportato |
| Asset alterati dal gate / distanza L1 media di proiezione | 11,3% / 0,014 | informativo |
| Trade con evidenza debole (P4) | 0% | informativo |
| Accuratezza CART sul test (addestrato sui 150 scenari di sviluppo) | 99,5% | segnalare se ≥ 95% |

- Distribuzione delle stance: ACCEPT 1471, REDUCE 62, ADD 42, HOLD 18, EXIT 7.
- Scenari puliti in tutte le 13 categorie.
- Il 99,5% del CART è atteso: il mock *è* un insieme di regole. Il dato che conta sarà quello del modello reale. Se anche lì si arriva a ≥ 95%, le decisioni dell'Elfo sono distillabili in un albero di profondità 4.

**La suite scopre i backend difettosi** (test in `tests/test_agent_eval.py`):

| Backend difettoso | Metrica che fallisce |
|---|---|
| ADD ovunque con `VOL_H` come evidenza | Regole rigide (P2 e P3) |
| Stance casuali nel 30% dei casi | Determinismo e permutazione |
| Prima riga sempre HOLD (dipendenza dall'ordine) | Permutazione (> 2%) |
| JSON troncato | Validità dello schema (0%) |
