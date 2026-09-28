# Execution Agent "Elfo" — report finale (Fasi 0–6)

## Stato

**Branch:** `claude/execution-agent`, pushato. Nessuna PR, nessun merge, nessun force-push.

**Cosa fa l'agente.**
- Un **daemon separato** gestisce tre portafogli **simulati** di 50.000 USD ciascuno:
  - **C**: core inverse-vol;
  - **A**: core più tilt e rischio deterministici;
  - **B**: A modulato dall'Elfo, un LLM locale (qwen2.5:14b tramite Ollama, solo loopback) vincolato da un Risk Gate deterministico.
- Solo paper trading: nessuna API d'ordine di `ib_insync`, nessuna connessione a IBKR, nessun import di `execution.PaperBroker`. Un test strutturale lo verifica su tutti i file di `agent/`, `routes/agent.py` e `services/local_llm.py`.
- `server.py` riceve soltanto il router di sola lettura `/api/agent` (+2 righe). I tre scheduler e `services/quant_agent.py`, che resta l'unico servizio Gemini, non sono stati toccati.

**Avanzamento delle fasi.**

| Fasi | Stato |
|---|---|
| 0–6 | Completate |
| Replay completo | **Non lanciato**, per istruzione; comandi più sotto |
| Parti sul modello reale | Rinviate alla macchina con la GPU (D9): questa macchina non ha una GPU NVIDIA né Ollama |

## Sintesi per fase

| Fase | Contenuto | Esito e decisioni |
|---|---|---|
| **0** — diagnostica | Contratto degli output dei modelli, test pre-registrato del gap spettrale, diagnostica descrittiva, sonda LLM | GAP_Z abilitata (ρ_s 0,728, IC [0,375; 0,845]). Finestra di replay dal 2023-01-04 al 2026-09-25: 935 sedute, 505 dopo il cutoff. GATE 0: D1–D11 approvate. |
| **1** — fondamenta | `agent_config.json` e `config.py` (pydantic strict, hash canonico, URL solo loopback); `execution/accounting.py` (fill puro estratto da PaperBroker); modello dei costi `models/allocation/costs.py`; ledger SQLite WAL `agent/ledger.py` | GATE 1: parametri consolidati, D5 (attraversamenti per coppia di livelli), D9 (Linux headless, NVIDIA 16 GB) |
| **2** — matematica | `models/allocation/` (feature, rough, CWT, QD, grafo, allocatore, Risk Gate, Compiler, tutti puri) più l'estensione additiva `near_crossings_by_pair` | Stop risolto: tolleranza di fase CWT 0,035 rad; k dei cluster con la regola log-ratio, test ≥ 18/20; tabella FPR a una dimensione (xfail non stretto per α > 0) |
| **3** — LLM | Modelfile (`f66d5d04…`), `services/local_llm.py`, prompt verbatim (`ccc2d07e…`), schema, governor (una sola riparazione, fallback HOLD), anonimizzazione, suite di 250 scenari, CART | Mock: tutte le soglie superate. **Modello reale: non valutato** (niente GPU qui). |
| **4** — operatività | Protocollo congelato (`51e32ab0…`), calendario NYSE, feature store, provider, Fast Loop, ciclo unico live/replay, daemon (17:30 New York), route in sola lettura con HALT, unit systemd, `start_app.sh --with-agent` | Riscontrato il deadlock fra trade minimo (20 bps) e turnover. **GATE 4:** NAV 50.000 USD invariato, trade minimo = commissione / 100 bps. |
| **5** — replay | Trade minimo portato a 100 bps (config `929563c0…`); cache dei record compilati; `HistoricalProvider` su snapshot indirizzati per contenuto; `agent/replay.py` (due passate separabili e ripristinabili, rough vol una volta per ticker, D8); `agent/report.py` (endpoint del protocollo per epoca); smoke CI di 60 sessioni | Smoke con la config approvata: C, A e B costruiscono 16/16 posizioni. Replay completo non lanciato. Dettagli in `phase5_report.md`. |
| **6** — frontend | Pagina `/agent` (`AgentMonitorPage`) in sola lettura, con polling ogni 60 s e halt per book con conferma HALT digitata a mano. Dettagli sotto. | 16 test Jest nuovi, suite frontend 56/56; **`CI=true yarn build` pulita** (exit 0, nessun warning) |

## Fase 6 — monitor frontend (sola lettura)

| File | Contenuto |
|---|---|
| `frontend/src/pages/quant/AgentMonitorPage.jsx` | La pagina. Dettagli sotto. |
| `frontend/src/lib/agentMonitor.js` | Trasformazioni pure, testabili senza React. Dettagli sotto. |
| `frontend/src/lib/api.js` | `fetchAgentStatus`, `fetchAgentBooks`, `fetchAgentNav(book)`, `fetchAgentDecisions(limit)`, `fetchAgentLlmCalls(limit)`, `postAgentHalt(book, confirm)` (timeout 15 s) |
| `frontend/src/App.js`, `frontend/src/config/navigation.js` | Route `/agent` e nuova sezione "Execution Agent" nella sidebar (icona `Bot`, stato BETA, badge PAPER) |
| `frontend/craco.config.js` | Jest mappa `^@/(.*)$` su `src/`, come l'alias webpack, così i test importano le primitive `components/ui` (craco fa un deep merge con la config di CRA) |

**Contenuto della pagina.**
- **Riquadri in alto:** heartbeat del daemon (età, stato vivo / in ritardo / fermo / assente, pid), epoca (id, data di apertura, compiler, hash della config), ultimo ciclo con lo stato per book, fingerprint del modello (segnala "non fissato").
- **Card dei book C, A e B:** NAV, variazione dal via, drawdown, ultimo ciclo (ordini, kill switch, fallback), stato ATTIVO/HALTED con il motivo, pulsante Halt.
- **NAV normalizzato:** grafico Recharts di NAV/NAV iniziale per i tre book, con riferimento a 1.
- **Tabella dell'ultimo ciclo:** una riga per ticker con w_A, stance, motivo ed evidenza dell'Elfo, w_B, pesi finali di C, A e B, azione e vincoli di B.
- **Pannelli dell'Elfo e della telemetria:**
  - sintesi dell'Elfo (summary; regime, moltiplicatore, motivo ed evidenza globali; fallback di B se presente);
  - telemetria LLM: validità al primo tentativo, latenza mediana e massima, tabella delle ultime 10 chiamate con token, `finish_reason` e violazioni.

**Primitive usate:** solo quelle esistenti (`PageHeader`, `Panel`, `StatTile`, `StatusBadge`, `Legend`, `ErrorBlock`, `SafeChart`, tema dei grafici, `AlertDialog` e `Input` di `components/ui`, Recharts, lucide, sonner). Nessuna dipendenza nuova.

**`lib/agentMonitor.js`.**
- Stato dell'heartbeat (≤ 3 min vivo, ≤ 10 min in ritardo, oltre fermo).
- NAV normalizzato su un asse di date comune.
- Ultimo ciclo con le tre colonne per ticker e la sintesi dell'Elfo.
- Card dei book.
- Righe e aggregati della telemetria (violazioni `{scope, rule}` rese come testo).
- Conferma HALT esatta.

**Polling e memory leak.**
- **Timer:** un solo `setInterval` per mount, di 60 s, cancellato nel cleanup. Il callback è stabile (`useCallback` senza dipendenze), quindi un re-render non crea nuovi timer.
- **Richieste in volo:** ogni risposta passa da un contatore di sequenza (vince solo la più recente) e da un flag di mount (niente aggiornamenti dopo l'unmount). Il flag di mount è solo difensivo: in React 19 un `setState` dopo l'unmount è comunque un no-op, e una mutazione che lo rimuove non viene rilevata dai test.
- **StrictMode:** il doppio mount di sviluppo arma e disarma correttamente.
- **Errori:** in caso di errore l'ultimo snapshot resta visibile con il banner d'errore, che sparisce al poll successivo riuscito.

**Halt.**
- Il dialog è l'`AlertDialog` Radix esistente.
- Il pulsante di conferma resta disabilitato finché il campo non contiene esattamente `HALT`: maiuscole, nessuno spazio.
- Incolla e trascina sono bloccati, così la parola va digitata a mano.
- Invio: `POST /api/agent/halt`, poi toast con il comando CLI di riarmo e aggiornamento immediato della pagina.
- In caso di errore il dialog resta aperto e mostra il dettaglio del backend.
- Il pulsante è disabilitato se il book è già in halt.
- Nessun controllo di riarmo nell'interfaccia: il riarmo si fa solo da CLI.

**Test** (Jest 27, `react-dom/client` più `act`, senza testing-library, come i test esistenti).

`agentMonitor.test.js`, 7 test:
- conferma esatta;
- soglie dell'heartbeat;
- normalizzazione del NAV (un `null` non diventa 0: bug trovato dal test e corretto);
- ultimo ciclo, card e telemetria;
- URL, parametri e corpo del POST del client API (axios mockato).

`AgentMonitorPage.test.jsx`, 9 test:
- rendering di tutte le sezioni;
- **polling** con fake timer: una sola chiamata a `setInterval(…, 60000)`, la seconda fetch esattamente a 60 s, nessun nuovo intervallo su re-render, `clearInterval` sull'id giusto all'unmount, nessuna fetch nei 10 minuti successivi;
- risposta vecchia scartata dopo una più recente, risposta dopo l'unmount senza errori;
- halt: disabilitato per "halt", "Halt", "HALT " e simili, incolla bloccato, POST solo con `HALT`, poi toast, chiusura e refresh;
- errore del backend; annulla con reset del testo; book già in halt;
- ledger non inizializzato e fallback di B;
- errore API con ultimo snapshot mantenuto e ripresa.

Mutation check manuale:
- senza `clearInterval`, 7 test su 9 falliscono (il timer sopravvive e contamina i test successivi);
- senza il contatore di sequenza fallisce il test sull'ordine delle risposte;
- con una conferma tollerante su maiuscole e spazi fallisce il test dell'halt.

Output dei test senza warning.

**Build: `CI=true yarn build` pulita.** Exit 0, "Compiled successfully.", nessun warning. Il bundle `main.js` pesa circa 383 kB gzip, +27 kB per la pagina e il primo uso di `AlertDialog`.

Per arrivarci ho corretto i 7 warning `react-hooks/exhaustive-deps` preesistenti in 5 pagine storiche. Con `CI=true` CRA li trattava come errori, quindi la build in CI falliva. Ho toccato solo le dipendenze degli hook, senza cambiare logica né interfaccia:

| Pagina | Correzione | Comportamento |
|---|---|---|
| `HeatKernelPage` | `times` e `labels` in `useMemo([data])` | Valori identici; `evolutionData` non si ricalcola più a ogni render |
| `PredictiveDashboardPage` | `modules` in `useMemo([data])` | Identico (i test esistenti passano) |
| `QuantumGraphSpectrumPage` | `histogram`, `isolated` e `params` in `useMemo([data])` (3 warning) | Identico |
| `SupportMatrixPage` | `profile` e `rangeToken`, non usati dentro `load`, passano dalle dipendenze di `useCallback` a quelle dell'effect di caricamento | Il cambio di orizzonte o di intervallo ricarica ancora la matrice, come prima |
| `TopologicalScreenerPage` | L'effect di mount chiama il `load` del primo render tenuto in un `useRef`, con dipendenze `[]` | Fetch solo al mount, come prima. Aggiungere `load` alle dipendenze avrebbe fatto ripartire il fetch a ogni modifica del basket e a ogni selezione di riga. |

Nessuna `eslint-disable` aggiunta. Delle cinque pagine solo `PredictiveDashboardPage` ha test; le altre quattro non hanno test automatici né sono state provate in un browser.

## Hash e identità congelati

| Oggetto | Valore |
|---|---|
| Config approvata (`agent/agent_config.json`) | `929563c0bb2f962a4592ce398560d90fd24879c2c5b07661d7dfbdc6914b5187` (`"enabled": false`; cambierà quando verrà fissato il fingerprint) |
| Protocollo (`agent/protocol/elfo_protocol_v1.json`) | `51e32ab0cacbea5e461832543c6489beb8669731ee0051c37ec609be49b95023` |
| Prompt (`agent/prompts/elfo_system_v1.md`) | `ccc2d07ee19c9dd4b093a6983f26dc81f341221f55b2a88ad1730b6402d7ba72` |
| Modelfile (`agent/llm/Modelfile.elfo`) | `f66d5d04987103e95be8fb729221da5c102999085c6cf888b40093a73bd3c7a5` |
| Compiler | `compiler-v1` |
| Fingerprint del modello | **`null`**: da fissare sulla macchina con la GPU (`agent.llm.setup --pin`); apre una nuova epoca |

## Test

**Suite backend completa** a fine Fase 5 (8 min 54 s):
- **731 superati**, 1 saltato (`ollama`), 2 xfail e 2 xpass (FPR CWT, decisione della Fase 2);
- **5 falliti, tutti preesistenti e invariati dalla baseline 0.1**: 4 in `test_dislocation_hunter`, 1 in `test_markov_backtest`;
- **1 errore di raccolta preesistente** (`test_quant_api`, variabile d'ambiente mancante, D10).

Nella baseline della Fase 0 i test superati erano 458: l'agente ne aggiunge 273. **Frontend 56/56** (11 suite): i 40 test esistenti più i 16 nuovi della Fase 6. flake8 è pulito su tutti i file dell'agente; in `server.py` c'è solo l'E402 sulla riga aggiunta (vedi i punti aperti).

| Fase | Test nuovi (file: superati) |
|---|---|
| 1 | config 31, accounting 14, costi 9, ledger 15 |
| 2 | rough 20, CWT 15 + 2 xfail + 2 xpass, QD 6, grafo 9, allocatore 6, Risk Gate 8, Compiler 6, `near_crossings_by_pair` 6 |
| 3 | local LLM 11, prompt e schema 15, governor 12, valutazione 9 + 1 saltato (`ollama`) |
| 4 | ciclo 42, daemon 9, route 7 |
| 5 | replay 15, report 6 |
| 6 (frontend, Jest) | `agentMonitor` 7, `AgentMonitorPage` 9 |

## Valutazione dell'Elfo

- **Backend mock a regole** (verifica della macchina di misura, non della qualità dell'Elfo), 100 scenari di test:
  - schema valido al 100%;
  - regole rigide al 100%;
  - permutazione 0,0%;
  - monotonia 100%;
  - determinismo 100%;
  - CART di profondità 4 al 99,5%.

  Dettagli in `phase3_eval.md`.
- **Modello reale: NON valutato.** Il protocollo impone lo stop se resta sotto soglia; il prompt non si modifica in autonomia.
- **Endpoint del protocollo:** nessun numero reale esiste ancora. Lo smoke usa dati sintetici e l'LLM mock: i suoi p-value non hanno significato.

## Comandi (da `backend/`)

**1. Sulla macchina con la GPU (D9), una sola volta.**

```bash
curl -fsSL https://ollama.com/install.sh | sh                  # se Ollama manca
ollama pull qwen2.5:14b
../venv/bin/python -m agent.llm.setup --create --pin            # crea elfo-qwen2.5-14b e fissa il fingerprint in config
../venv/bin/python -m agent.eval.runner --backend ollama --out ../docs/agent/phase3_eval_real.md
RUN_OLLAMA=1 ../venv/bin/python -m pytest tests/test_agent_eval.py -m ollama -v
```

**2. Replay completo (NON eseguito).**

```bash
../venv/bin/python -m agent.replay snapshot                     # congela la storia dal 2019-01-02 all'ultima sessione chiusa → stampa <ID>
../venv/bin/python -m agent.replay features --snapshot <ID>     # passata 1: modelli e Compiler, 2023-01-04 → fine (CPU; stima Fase 0 ~2,5 h)
../venv/bin/python -m agent.replay books --snapshot <ID> --backend ollama   # passata 2: book C, A e B con l'Elfo (richiede il fingerprint fissato); stampa run_id e ledger
../venv/bin/python -m agent.report --ledger data/replay/<RUN_ID>.db          # report → data/replay/<RUN_ID>_report/{report.md, report.json, nav.csv}
```

- **Ripresa:** entrambe le passate si riprendono rilanciando lo stesso comando; SIGINT e SIGTERM fanno finire la sessione in corso.
- **Chi deve girare dove:** la passata 1 può girare anche qui; la passata 2 con `--backend ollama` richiede la GPU.
- **Durata della passata 2:** dominata dalla latenza LLM, 935 chiamate. Con la p95 massima ammessa dalla suite (60 s) il caso peggiore è circa 15,6 h; il resto del ciclo costa circa 0,03 s per sessione.
- **Replay con LLM mock:** `--backend mock` produce un run separato (run id `…-mock`). Non misura l'Elfo.
- **Run id:** `<ID>-<hash config[:8]>-<backend>`. Fissare il fingerprint modifica la config, quindi anche lo hash e il run id. Un cambio di prompt a config invariata apre invece una nuova epoca nello stesso ledger; il report non aggrega mai fra epoche.

**3. Smoke (l'unico eseguito).**

```bash
../venv/bin/python -m agent.replay smoke          # 60 sessioni a cavallo del cutoff, sintetico, LLM mock → data/replay/smoke/
../venv/bin/python -m pytest tests/test_agent_replay.py::test_ci_smoke_replay_60_sessions -v
```

**4. Daemon live.**

```bash
# prerequisiti: fingerprint fissato, "enabled": true in agent/agent_config.json (oggi false)
../venv/bin/python -m agent.daemon                              # scheduler lun–ven 17:30 America/New_York
../venv/bin/python -m agent.daemon --once --as-of 2026-09-25    # un solo ciclo
../venv/bin/python -m agent.daemon --rearm B                    # riarma un book (solo da CLI)
../venv/bin/python -m agent.daemon --repin-model                # nuovo fingerprint → nuova epoca
cd .. && ./start_app.sh --with-agent                            # app più daemon
# systemd: deploy/systemd/quantdesk-agent.service (istruzioni in docs/agent/operations.md)
```

- **Monitor:** pagina `/agent` del frontend (`cd frontend && yarn start`, oppure `./start_app.sh`). Mostra lo stato in sola lettura e permette l'halt di un book con conferma HALT digitata a mano.
- **Halt:** `POST /api/agent/halt` con `{"book": "B", "confirm": "HALT"}`.
- **Lettura:** `GET /api/agent/status | books | books/{book}/nav | decisions | llm-calls`.

## Punti aperti

1. **Modello reale.** Servono sulla macchina con la GPU: la suite di valutazione, il fingerprint fissato e la passata 2. Se la suite resta sotto soglia, stop da protocollo.
2. **Replay completo.** Non lanciato; il report finale del protocollo resta da produrre con i comandi del punto 2.
3. **Frontend.**
   - La pagina non è stata verificata visivamente in un browser: questa sessione non ne ha uno. Rendering, polling e halt sono coperti dai test Jest, con payload modellati sull'output reale di `agent/readonly.py`.
   - `yarn eslint src/` (il comando di CLAUDE.md) non funziona, perché nel repo manca un `eslint.config.js` per ESLint 9. Il lint effettivo è quello di CRA durante `yarn build`.
4. **Accensione.** `"enabled": false` fino alla decisione di partire con il live.
5. **Limiti noti del modello già discussi al GATE 0:**
   - S_QD praticamente nullo (D4);
   - ŝ_H nullo nel 60% circa delle date (D6);
   - σ* sempre vincolante, quindi circa il 40% di cassa strutturale (D7).
6. **Dipendenza di D8 da default privati.** `rough_ready` replica il controllo di sufficienza dei dati di `run_rough_volatility` leggendone i default privati (`_DEFAULTS`, `MIN_EXTRA_DAYS`). Un test al confine lo protegge.
7. **Chiusura straordinaria del 2025-01-09.** Il calendario NYSE non la modella. Nel replay non conta, perché il calendario viene dai dati; in live darebbe un `noop_stale` registrato.
8. **Rettifiche di Yahoo.** yfinance rettifica retroattivamente i prezzi auto-adjusted: per questo il replay usa uno snapshot congelato, e il report e il ledger citano il suo id.
9. **Test non automatici:** SIGTERM del daemon e percorso live `--once` (`YahooProvider` con i modelli reali), perché richiedono il thread principale o la rete.
10. **`server.py`.** L'unico nuovo messaggio flake8 è E402 sulla riga di import aggiunta, come per gli import vicini dopo `load_dotenv()`. I 263 messaggi preesistenti non sono stati riformattati.
11. **Artefatti di runtime (D11).** `.logs/backend.log` e `backend/journal/metric_ranges.json` risultano modificati nel working tree e non sono mai stati committati.
