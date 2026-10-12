# Elfo DSS v2 — report della Fase 0 (audit, profilazione, fattibilità)

Nessun codice di produzione in questa fase. Script in `backend/agent/diagnostics/v2/`, output in `docs/agent_v2/phase0/`.

## 0.1 Git e baseline

- **Ref dell'Elfo v1:** `claude/execution-agent` @ `47339a4` ("Record the CI fix and project closure…"), identico a `origin/claude/execution-agent`. Il branch `claude/elfo-dss-v2` parte da lì.
- **Accesso al remote:** l'URL è HTTPS e la shell non ha un credential helper; fetch e push funzionano con `git -c credential.helper='!gh auth git-credential' …` (gh è autenticato come `alle235711`).
- **Suite backend** (`pytest tests/ --continue-on-collection-errors`, 8 min 13 s): **731 superati, 5 falliti, 1 saltato (`ollama`), 2 xfail, 2 xpass, 1 errore di raccolta**. Output completo in `phase0/baseline_pytest.txt`.

| Fallimento preesistente | Atteso dal task | Osservato |
|---|---|---|
| `test_dislocation_hunter` | 4 | 4 |
| `test_markov_backtest` | 1 | 1 |
| `test_screener_tier_c` | 1 | **0: passa** |
| `test_quant_api` (errore di raccolta: variabile d'ambiente mancante, D10 della v1) | — | 1 |

  Il sesto "fallimento noto" è quindi, su questa macchina, l'errore di raccolta di `test_quant_api` (già documentato nella v1). Senza `--continue-on-collection-errors` pytest si interrompe su quell'errore: tutte le esecuzioni della v2 usano quel flag, come la v1.
- **Suite frontend:** 56/56 (11 suite, Jest 27 via craco).

## 0.2 Audit della v1 contro `ELFO_TASK.md`

**Stato del protocollo v1.**

| Oggetto | Valore |
|---|---|
| Protocollo `agent/protocol/elfo_protocol_v1.json` | congelato, SHA-256 `51e32ab0…95023` (verificato) |
| Prompt `agent/prompts/elfo_system_v1.md` | `ccc2d07e…a72` (verificato) |
| Modelfile | `f66d5d04…7a5` (verificato) |
| Config v1 (hash canonico) | `929563c0…5187`, `"enabled": false` |
| Fingerprint del modello | `null`: mai fissato (nessuna GPU né Ollama) |
| Ledger live `backend/data/agent_ledger.db` | **non esiste** |
| Epoche aperte / sessioni registrate / cicli live | **0 / 0 / 0** |
| Replay eseguiti | nessuno (solo lo smoke sintetico dei test, in directory temporanee) |

**Nomi reali dei file e scostamenti dalla mappa del §C.** Tutti i file "modificati" della mappa esistono con quel nome. Mancano dalla mappa alcuni moduli v1 che la v2 deve toccare o affiancare:

| File v1 reale | Ruolo | Trattamento in v2 |
|---|---|---|
| `agent/cycle.py` | ciclo giornaliero C/A/B (live e replay) | resta per la v1; il ciclo v2 (6 book, uscite, cascata) va in un modulo nuovo `agent/cycle_v2.py` |
| `agent/prompt.py`, `agent/schema.py` | costruzione del prompt e schema/validatore | estesi in modo additivo per i due prompt v2 |
| `agent/feature_store.py` | store delle feature compilate | riusato con una chiave v2 (namespace, universo, versione T1) |
| `agent/providers.py` | interfaccia dei provider (`FrameProvider`) | la cache di mercato la implementa |
| `agent/readonly.py` | viste in sola lettura per l'API | esteso per le route v2 |
| `agent/replay.py`, `agent/report.py`, `agent/eval/*` | replay, report di protocollo, suite di valutazione | affiancati da versioni v2 |
| `lib/agentMonitor.js` (frontend) | helper puri del monitor | affiancato da `lib/agentMonitorV2.js` |
| `models/allocation/compiler.py` | Compiler | refactoring a comportamento invariato: `ticker_parts` + `compile_from_parts` (T1 separabile) |

Frontend: `src/components/agent/` e `src/content/` non esistono ancora (nuove directory, come da mappa).

**Problemi aperti ereditati dalla v1** (da `docs/agent/FINAL_REPORT.md`):
1. modello reale mai valutato, fingerprint non fissato (serve la macchina con GPU);
2. replay completo mai lanciato;
3. `yarn eslint src/` non funziona (manca `eslint.config.js` per ESLint 9); il lint effettivo è quello di CRA in `yarn build`;
4. limiti noti del modello: S_QD quasi nullo (D4), Ŝ_H nullo nel ~60% delle date sul basket v1 (D6), σ* sempre vincolante (D7);
5. chiusure straordinarie non modellate dal calendario NYSE;
6. rettifiche retroattive di Yahoo sui prezzi auto-adjusted (in v2 la cache di mercato le rileva e riscarica la storia del ticker).

## 0.3 Universo candidato

- **Fonte S&P 100:** tabella "constituents" di https://en.wikipedia.org/wiki/S%26P_100, revisione `1377086985` (ultima modifica 27 settembre 2026), scaricata il 2026-09-28 alle 22:15 UTC. Fonte verificabile: nessun ticker proviene da conoscenza non verificata. La tabella ha 101 righe (GOOG e GOOGL sono entrambe presenti).
- **DEFAULT_BASKET:** 16 ticker da `services/screener/basket.py`. L'unione conta **109 candidati** (8 ticker solo nel basket: SOFI, MARA, RIOT, SOXL, TQQQ, SPY, QQQ, IWM).
- **Filtri ADR-09** su barre giornaliere yfinance auto-adjusted dal 2019-01-02 all'ultima seduta chiusa (2026-09-28): storia ≥ 756 sedute, ADV a 21 giorni ≥ 50 M USD, prezzo ≥ 5 USD.

| Esito | Ticker |
|---|---|
| Inclusi | **107** |
| Esclusi | **GEV** (storia 628 sedute, quotata dal 2024-03-27), **SNDK** (storia 407, quotata dal 2025-02-13) |

L'ADV minima fra gli inclusi è 338 M USD (EMR), la storia minima 1440 sedute (SOFI). Nessun ticker è stato escluso per prezzo o liquidità; `BRK.B` è servito da Yahoo come `BRK-B`, `BNY` con il proprio simbolo. Tabella completa: `phase0/universe_candidates.md`.

Nota: l'universo contiene coppie quasi duplicate (GOOG/GOOGL) ed ETF sovrapposti ai titoli (SPY, QQQ, IWM, TQQQ, SOXL). Il budget per cluster del Gate e la contrazione dei vertici del grafo metrico (masse divise fra i membri fusi) li gestiscono; si segnala per la lettura dei risultati.

## 0.4 Profilazione

Macchina: 8 CPU logiche, 7,5 GiB di RAM (circa 1,4 GiB disponibili durante le misure, swap pieno), nessuna GPU. Suite di test non in esecuzione. Dettagli in `phase0/profile.{md,json}`.

**Modelli per-ticker (T1), 20 ticker:**

| Modello | Mediana (s) | p95 (s) |
|---|---|---|
| Rough volatility (storia dal 2021-01-04) | 8,19 | 9,76 |
| CWT (ciclo + energia HF, 504 rendimenti) | 0,011 | 0,018 |
| Totale per ticker | 8,21 | 9,77 |

**Modelli trasversali (T2):**

| N | QD (s) | Grafo metrico, default del servizio (s) | Grafo cluster Λ = 0 (s) |
|---|---|---|---|
| 16 | 0,18 | 2,12 | 1,86 |
| 50 | 0,95 | 1,87 | 2,02 |
| 100 | 3,90 | 2,08 | 1,96 |
| 120 (13 serie sintetiche) | 4,33 | 2,20 | 2,02 |

- Risk Gate con N = 120: circa 1 ms.
- Compiler su 107 ticker con payload reali: 1,16 s. La rough vol seriale su tutti i ticker costa 825 s.
- Ricostruzione una tantum del riferimento GAP_Z (36 grafi): circa 75 s, solo al primo ciclo.
- Feature nulle su 107 ticker al 2026-09-28: S_C nullo per 98 ticker (per costruzione, ciclo non significativo), NU_TOP nullo per 28, tutte le altre complete; k dei cluster = 2.
- **LLM:** latenza per chunk da 20 righe **non misurabile**: su questa macchina non ci sono GPU né Ollama (come in v1).

**Proiezione di T_EOD** (chunk da 5, p95 per ticker, T0 ≈ 5 s, T2 a N = 100, T3 = Compiler + 4 Gate):

| P | T1 (s) | T_EOD (s) |
|---|---|---|
| 1 | 1075 | 1089 (18 min) |
| 2 | 537 | 551 |
| 4 | 293 | 307 |
| 6 = min(cpu − 2, 8) | 195 | 210 (3,5 min) |

**Memoria per worker:** il picco RSS di un worker `spawn` con un task rough + CWT è 500 MiB. La misura include la reimportazione del modulo principale dello script di profilazione; il valore del motore reale si misura in Fase 1. Con P = 6 servirebbero fino a circa 3 GiB, più della RAM disponibile oggi su questa macchina. Per questo in Fase 1 il numero di worker ha anche un limite di memoria: min(cpu − 2, 8, RAM disponibile / 600 MiB), almeno 1. Poiché i risultati non dipendono da P (invariante N4), il limite non cambia le decisioni.

**Decisione (ADR-02): calcolo completo sull'universo.** T_EOD resta sotto i 30 minuti anche con P = 1, quindi il fallback a tier non si attiva.

## 0.5 Fattibilità intraday

Dettagli in `phase0/intraday.{md,json}`.

- **Download:** yfinance 60m per i 107 ticker in batch da 50, periodo di 730 giorni: 11,4 s, nessun ticker mancante.
- **Profondità storica:** 730 sedute (prima barra 2023-10-30); per alcuni ticker 658. È ampiamente sufficiente per il profilo di varianza (60 sedute) e per la calibrazione (250 sedute).
- **Struttura:** 7 barre per seduta (sei ore piene dalle 09:30 più la mezz'ora 15:30–16:00). Le mezze sedute hanno 3 barre e sono 7 nello storico: 2023-11-24, 2024-07-03, 2024-11-29, 2024-12-24, 2025-07-03, 2025-11-28, 2025-12-24. Aggiungo quindi le chiusure anticipate alle 13:00 in `agent/nyse.py`.
- **Fuso orario:** yf.download multi-ticker restituisce gli intraday in UTC. La cache li conserva in UTC; `bar_end` = min(inizio + 60 min, chiusura della seduta).
- **Ultima barra chiusa** (regola: fine ≤ ora − 3 min): per 106 ticker su 107 la barra 15:30–16:00 del 2026-09-28; per un ticker la barra precedente.
- **Ritardo fra fine barra e disponibilità:** **non misurato**, perché l'esecuzione è avvenuta alle 18:17 di New York, a mercato chiuso. Lo script `intraday_feasibility.py` fa i 3 campionamenti se lanciato durante una seduta; la cache registra comunque il ritardo osservato a ogni aggiornamento (`fetch_log`).

## 0.6 Inventario del frontend

- **Pacchetti dell'ADR-08 confermati** in `package.json`: `@radix-ui/react-tooltip`, `-dialog`, `-tabs`, `-hover-card`, `-scroll-area`, `-toast`; `vaul` 1.1 (con il wrapper `components/ui/drawer.jsx`); `recharts` 3.6; `sonner` 2; `lucide-react`. Nessuna dipendenza nuova serve.
- **`AgentMonitorPage.jsx`** (641 righe), in sola lettura:
  - riquadri di heartbeat, epoca, ultimo ciclo e fingerprint;
  - card dei book C, A e B con `HaltDialog` (conferma HALT digitata);
  - grafico del NAV normalizzato;
  - tabella dell'ultimo ciclo e pannelli dell'Elfo e della telemetria;
  - polling di 60 s con contatore di sequenza e flag di mount.

  Gli helper puri sono in `lib/agentMonitor.js` (157 righe) e le chiamate in `lib/api.js` (`fetchAgent*`, `postAgentHalt`).
- **Test:** `AgentMonitorPage.test.jsx` (9) e `agentMonitor.test.js` (7).
  - Jest 27 con `react-dom/client` e `act`, senza testing-library.
  - `recharts` ha un mock virtuale pass-through; `react-router-dom` ha un mock virtuale negli altri test di pagina.
  - Il moduleNameMapper di craco mappa `@/`.
- Il client SSE esistente (`streamQuantAdvisor`) legge i frame `data:` via `fetch` e `ReadableStream`: la chat dell'Advisor v2 riusa lo stesso schema.

## 0.7 Inventario dell'Advisor

- `services/quant_agent.py` (769 righe) è l'unico servizio Gemini (`google-generativeai`, `gemini-2.5-flash`). La libreria emette un FutureWarning di deprecazione, che non riguarda la v2.
- **`QuantAgentService`:**
  - `__init__` configura la chiave e il modello di default (`SYSTEM_INSTRUCTION`);
  - modelli per modalità: `_oraculum_model()` (`ORACULUM_SYSTEM_INSTRUCTION`) e `_advisor_model()` (`ADVISOR_SYSTEM_INSTRUCTION`);
  - metodi `analyze`, `analyze_stream`, `systemic_analyze`, `advisor_stream`;
  - singleton di modulo `quant_agent`.
- **Formato SSE:** eventi `{"type":"context",…}` una volta, poi `{"type":"delta","text":…}`, poi `{"type":"done"}`, oppure `{"type":"error","message":…}`. Le route (`routes/quant_agent.py`) li serializzano come `data: {json}\n\n` in una `StreamingResponse` (`text/event-stream`, no-cache).
- **Journal:** `advisor_stream` scrive le previsioni in `journal/entries.json` (fire-and-forget). Il nuovo `elfo_explain_stream` **non** deve farlo (ADR-06).
- **Test esistenti:**
  - `test_oraculum_advisor.py`: `_FakeModel` con `generate_content_async(stream=True)` e servizio creato con `__new__`;
  - `test_advisor_prompt_framing.py`, `test_advisor_journal.py`, `test_advisor_sentiment.py`, `test_auto_screener.py`.

  Il pattern di mock di Gemini è quindi già disponibile.

## 0.8 GATE 0: decisioni applicate (pre-approvate)

| Decisione | Valore |
|---|---|
| Universo | S&P 100 + DEFAULT_BASKET con i filtri ADR-09: **107 ticker**, congelati in `agent/universe_v2.csv` (Fase 1.2) |
| NAV | 1.000.000 USD per book |
| Modalità di calcolo | calcolo completo sull'universo (nessun tier) |
| Book X e H | approvati e attivi |
| Email | disattivate |

Le altre voci marcate "pending" nella tabella D (uscite, pulse, coda di revisione) restano `pending_approval: true` in `agent_config_v2.json` fino al congelamento del protocollo al GATE 2. Poiché il protocollo di esecuzione non prevede gate umani, lì verranno consolidate.

Una decisione in più, non fissata dalla specifica: la soglia β della divergenza dell'Elfo (§3.4) è **0,0025**, cioè 25 bps del NAV. È registrata in `v2_decisions` della config.
