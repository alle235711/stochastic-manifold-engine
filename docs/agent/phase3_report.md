# Fase 3 — report (LLM locale e Governor)

## Stato dell'ambiente

La macchina corrente non ha GPU NVIDIA né Ollama, verificato di nuovo all'inizio della fase. Come prevede la specifica ("se il modello base è assente, completa la fase nelle parti che non lo richiedono e riporta i comandi"):

- **non eseguiti qui:** `ollama create`, il fingerprint fissato in config, la suite sul modello reale;
- **tutto il resto è implementato e testato** con backend e trasporti HTTP simulati.

I comandi per la macchina con la GPU sono in `docs/agent/phase3_eval.md`.

## Componenti

| Passo | File | Contenuto |
|---|---|---|
| 3.1 | `backend/agent/llm/Modelfile.elfo`, `backend/agent/llm/setup.py` | Modelfile `FROM qwen2.5:14b`, `num_ctx 8192`, `temperature 0`. SHA-256 **`f66d5d04987103e95be8fb729221da5c102999085c6cf888b40093a73bd3c7a5`**, fissato in `llm.modelfile_sha256`. La CLI `python -m agent.llm.setup [--create] [--pin]` verifica lo hash, la presenza del modello base (codice 2 se manca, 3 se Ollama non risponde), esegue `ollama create` e scrive il fingerprint (digest da `/api/tags` \| versione da `/api/version`) in `llm.pinned_fingerprint`; questo apre una nuova epoca. |
| 3.2 | `backend/services/local_llm.py` | `OpenAICompatBackend.generate_structured(messages, json_schema, *, seed, max_tokens, timeout_s) -> LLMResult(raw_text, parsed, telemetry)`, `fingerprint()`, `preload()`. Dettagli sotto. |
| 3.3 | `backend/agent/prompts/elfo_system_v1.md`, `backend/agent/prompt.py`, `backend/agent/schema.py` | Prompt alla lettera, SHA-256 **`ccc2d07ee19c9dd4b093a6983f26dc81f341221f55b2a88ad1730b6402d7ba72`**, fissato anche in un test. Dettagli sotto. |
| 3.4 | `backend/agent/governor.py`, `backend/agent/anonymize.py` | Governor e anonimizzazione. Dettagli sotto. |
| 3.5 | `backend/agent/eval/` (`generator.py`, `mock_backend.py`, `runner.py`, `cart.py`) | 250 scenari con seed (150 sviluppo, 100 test, stratificati su 13 categorie); metriche solo sul test; CART minimo deterministico (Gini, profondità ≤ 4, split esaustivi). Esiti in `docs/agent/phase3_eval.md`. |

**Servizio LLM (3.2).**
- Client `openai` puntato su `127.0.0.1:11434/v1`: `response_format` json_schema strict, temperature 0, seed fisso, max_tokens 1500.
- Timeout di connessione 2 s e di lettura 180 s; nessun retry automatico (`max_retries=0`, per non alterare determinismo e tempi); concorrenza 1 tramite semaforo.
- `OllamaIntrospection` usa gli endpoint nativi: digest, versione e preload con `keep_alive=-1`.
- Guardie sul contesto: la chiamata è rifiutata se ⌈caratteri/3⌉ > 0,6·8192. Dopo la chiamata, `prompt_tokens` ≥ 8192 − 1500 significa prompt troncato e quindi output invalido.
- Telemetria: latenza, token, hash del prompt, opzioni.
- Variabili d'ambiente `LOCAL_LLM_*`; solo host di loopback.
- Non è un servizio Gemini: `services/quant_agent.py` non è stato toccato.

**Prompt e schema (3.3).**
- La parte statica è il messaggio di sistema, identico a ogni chiamata; il blocco dinamico va in coda come messaggio utente.
- Righe ordinate per id anonimo, 2 cifre significative (mai in notazione esponenziale), `null` per ogni `None`. La riga di esempio della specifica viene riprodotta carattere per carattere.
- Un prompt tipico pesa circa 5200 caratteri, cioè circa 1740 token stimati su un budget di 4915.
- Schema generato a ogni chiamata, con le proprietà nell'ordine della specifica, `additionalProperties: false` e tutti i campi obbligatori.
- Il validatore semantico controlla: id unici, nessun `null` citato come evidenza, P1, P2, P3, HALT_REQUEST solo con drawdown in stato warning.

**Governor (3.4).**
- Flusso: fingerprint (se diverso da quello fissato: fallback senza chiamare il modello) → preload → chiamata → validazione con **una sola** riparazione, che rimanda il testo grezzo più l'elenco delle violazioni → traduzione w^B = g·m(stance)·w^A, oppure w_cur per HOLD.
- Fallback con **book B in HOLD** e `risk_event`: timeout, connessione, contesto, troncamento, output ancora invalido dopo la riparazione, fingerprint diverso.
- Il Risk Gate lavora nell'ordine degli id anonimi e **de-anonimizza solo dopo** (`gate_and_deanonymize`).
- Id A01…A16 da una permutazione con seed per epoca.

## Scelte di dettaglio (da confermare o correggere)

1. **S_H con ρ̃ = 0** (τ̂² = 0, circa il 60% delle date secondo la Fase 0) si scrive `0(none)`, senza tag, perché né `persist` né `revert` hanno senso. Aggiungere un tag `neutral` estenderebbe il vocabolario del prompt congelato.
2. **P3 letto in modo stretto:** con `RV_ALARM` o `LZ_EXP` a `null`, ADD non è consentito, perché "OFF" e "normal" non sono certificabili.
3. **{{COST_BPS}}** è un input del Governor: negli scenari vale 58 bps, il round-trip dell'esempio della Fase 1. Nel daemon (Fase 4) propongo di calcolarlo una volta per epoca e arrotondarlo, così il prefisso statico resta identico fra le chiamate.
4. **{{DD_WARN}}** si scrive in percentuale ("10%").
5. **Metriche di qualità sul primo tentativo** del modello; la riparazione del Governor resta un meccanismo di produzione e non entra nella misura.

## Test

| File | Superati | Note |
|---|---|---|
| `test_local_llm.py` | 11 | contratto della richiesta, timeout 2/180 s, nessun retry, timeout e connessione → `LLMUnavailable`, guardia sul contesto prima della chiamata, troncamento, JSON invalido, introspezione e preload, solo loopback, env, concorrenza 1 |
| `test_agent_prompt_schema.py` | 15 | |
| `test_agent_governor.py` | 12 | |
| `test_agent_eval.py` | 9 + 1 saltato (`ollama`) | |

**Suite backend completa** (8 min 01 s): **650 superati** (603 + 47 nuovi), 1 saltato (`ollama`), 2 xfail e 2 xpass (FPR CWT, decisione della Fase 2), 5 falliti preesistenti, 1 errore di raccolta preesistente (`test_quant_api`). Nessuna regressione; flake8 pulito.

## Hash

| Oggetto | Hash |
|---|---|
| Config | `b6f59bb4e24955a02c1d479114855924afede5973d2d03421ac2c621a13a0d85` (aggiunti `llm.modelfile` e `llm.modelfile_sha256`) |
| Prompt | `ccc2d07ee19c9dd4b093a6983f26dc81f341221f55b2a88ad1730b6402d7ba72` |
| Modelfile | `f66d5d04987103e95be8fb729221da5c102999085c6cf888b40093a73bd3c7a5` |
| Fingerprint del modello | **non ancora fissato** (`null`): richiede la macchina con la GPU |
