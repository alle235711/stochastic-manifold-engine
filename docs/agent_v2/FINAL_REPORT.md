# Elfo DSS v2 — report finale (Fasi 0–7)

## Stato

**Branch:** `claude/elfo-dss-v2`, creato da `claude/execution-agent` @ `47339a4` (Elfo v1). Un commit per fase più il commit finale, tutti pushati. Nessuna PR, nessun merge, nessun force-push.

**Che cosa c'è.** Un sistema di supporto decisionale su **portafogli simulati**, che non esegue ordini reali e non produce raccomandazioni personalizzate:
- **Daemon separato** con due orologi: EOD giornaliero e sentinella oraria. `server.py` e i suoi scheduler non sono stati toccati.
- **Universo:** 107 titoli (S&P 100 + DEFAULT_BASKET, filtri ADR-09) congelati per l'epoca v2.
- **Sei book da 1.000.000 USD simulati:** C, A, B, A0, X, H.
- **Uscite trasparenti** nel Risk Gate e **cascata decisionale** persistita per ogni (ciclo, book, asset).
- **Elfo v2 a due stadi:** una chiamata globale, poi chunk da 20 id anonimi.
- **Coda di revisione** con priorità deterministica e **book H** dell'analista.
- **Bridge verso l'Advisor:** modalità aggiuntiva dell'unico servizio Gemini, con contesto in sola lettura e validatore di grounding.
- **Nuova interfaccia `/agent`**, con glossario come fonte unica.

**Invarianti di neutralità e fedeltà:** tutti verificati da test automatici (tabella sotto).

**Limite principale:** questa macchina non ha GPU né Ollama. Il modello reale dell'Elfo **non è stato valutato**: la suite gira con un backend mock a regole, che verifica la macchina di misura e non l'Elfo. Fino al fingerprint fissato sulla macchina con GPU, il book B va in fallback HOLD.

## Sintesi per fase

| Fase | Commit | Contenuto | Esito |
|---|---|---|---|
| 0 | `ad1cf3b` | Baseline, audit v1, universo candidato, profilazione, fattibilità intraday, inventari | 107/109 ammessi; T_EOD proiettato 18 min con P = 1, quindi calcolo completo; 60m disponibili (730 sedute) |
| 1 | `3140d95` | Chiusura v1, config e universo v2, cache di mercato, motore a stadi | v1 senza dati (0 sedute); N4 verificato; T_EOD 651 s (P = 2) e 557 s (P = 4) |
| 2 | `f5fddec` | Uscite, Risk Gate v2, cascata, ciclo v2 | cricchetto su 10k traiettorie; ammissibilità su 10k casi; F1; primo passaggio contro MC |
| 3 | `350565a` | Fast-Pulse, coda di revisione, book X, calibrazione | tasso di allarme GBM dentro l'IC; N1 byte-identico; calibrazione reale z* 5,01 |
| 4 | `8bed4d6` | Prompt v2, governor v2, eval v2, GATE 2 | mock sopra tutte le soglie; protocollo congelato; epoca aperta |
| 5 | `741df1f` | Coda di revisione, Context Provider, bridge verso l'Advisor, route | N2, N3, F2 verificati |
| 6 | `aed1f49` | AgentMonitorPage v2 e glossario | frontend 68/68, build CI pulita |
| 7 | `f7a9767` | Daemon v2, replay di prova, documentazione | replay di prova di 60 sedute reali completo; suite 845 superati con i soli fallimenti preesistenti |

I dettagli sono nei report di fase `phase0_report.md` … `phase6_report.md`.

## Fase 7: integrazione, replay, documentazione

**Daemon v2** (`agent/daemon.py`, aggiunte; la CLI v1 è invariata e i suoi 9 test sono verdi).

`python -m agent.daemon --v2` avvia un solo `BlockingScheduler` con `ThreadPoolExecutor(2)` e quattro job, ciascuno con `max_instances = 1`:

| Job | Orario (New York) | Cosa fa |
|---|---|---|
| EOD | lun–ven 17:30 | aggiornamento della cache (daily + 60m) e ciclo v2 sotto `filelock` sul ledger |
| pulse | lun–ven 10:33–15:33 | aggiornamento 60m e Fast-Pulse |
| calibrazione | sabato 10:00 | calibrazione settimanale del pulse |
| heartbeat | ogni 60 s | battito nel ledger v2 |

- Ogni job apre connessioni proprie con `busy_timeout` = 5000 ms, quindi EOD e pulse possono girare in parallelo.
- **CLI:** `--once [--as-of]`, `--pulse-once`, `--calibrate DATE`, `--rearm BOOK`. Con `"enabled": false` il processo esce con 0.
- È disponibile l'unità systemd `deploy/systemd/quantdesk-agent-v2.service`.
- **Test** (`test_agent_v2_daemon.py`, 3):
  - job e trigger, compreso il passaggio all'ora legale;
  - un EOD completo su dati sintetici con l'Elfo mock;
  - un secondo EOD concorrente rifiutato dal `filelock`;
  - `busy_timeout`; CLI disabilitata e riarmo.

**Replay v2** (`agent/replay_v2.py`) e **report del protocollo v2** (`agent/report_v2.py`).
- Stesso codice del live (`run_cycle_v2`, `run_pulse`) su una copia congelata e indicizzata per contenuto della cache di mercato, con asserzioni anti look-ahead.
- La rough volatility si calcola una sola volta per ticker e si tronca per seduta (D8 della v1). Le 107 esecuzioni complete e i punti di riferimento GAP_Z sono pre-calcolati in un pool `spawn`.
- **Ripristinabile:** cicli, pulse e calibrazioni sono idempotenti.
- Smoke di CI: `test_agent_v2_replay.py`, 2 test.

### Replay di prova (eseguito)

`python -m agent.replay_v2 trial --sessions 60 --snapshot 5d00d41f2b657b5f`, su dati reali.
- **Snapshot:** cache di mercato congelata, SHA-256 `5d00d41f2b657b5f…`, daily fino al 2026-09-28.
- **Periodo:** ultime 60 sedute (2026-07-06 → 2026-09-28), tutti e sei i book, strato intraday attivo.
- **Elfo:** backend **mock a regole** (qui non c'è Ollama). **Il replay verifica la macchina, non l'Elfo:** i rendimenti di B e l'endpoint primario non hanno valore statistico.

| Voce | Valore |
|---|---|
| Sedute | 60/60 `done` |
| Tempo totale | 1.638 s: pre-calcolo 911 s (107 rough complete + 795 gap di riferimento, 5 worker), poi circa 12 s per seduta (EOD + pulse) |
| Strato intraday | 59 sedute con pulse (la prima non ha un EOD precedente), 354 run orari (6 barre chiuse per seduta, dalle 10:30 alle 15:30), 13 calibrazioni settimanali con z* fra 4,96 e 5,11 |
| Eventi pulse | 493 `protective_breach_intraday`, 117 `target_reached_intraday`, 56 `shock_down`, 51 `breakout_up`, 2 `systemic_pulse` |
| Uscite (livelli) | 388 trigger protettivi, 45 obiettivi, 1.779 sedute di cooldown (su tutti i book con uscite) |
| Uscite eseguite | A 96 e B 94 all'apertura, slippage medio rispetto al livello −1,03% e −1,08%; X 93 intraday (−1,42%) e 26 all'apertura |
| Chiamate LLM | 390, tutte valide al primo tentativo (mock): 1 globale + ⌈eleggibili/20⌉ chunk, cioè 7 chiamate in 30 sedute e 6 nelle altre 30 (asset esclusi per uscita o cooldown: da 0 a 24 per seduta) |
| Cascata | 38.413 record; residuo F1 massimo 1,7e-18 |
| Book H | identico a B in ogni seduta: nessuna azione dell'analista, test H − B "degenerate" |

**NAV finali:** C 983.927, A 978.382, B 976.156, A0 980.482, X 973.663, H 976.156 USD.

**Endpoint primario** (solo per verificare la macchina): media di d = r_B − r_A pari a −4,2e-5, SE HAC 1,6e-4, p = 0,60 su T = 59. Report completo: `phase7_trial_report.md`; manifest: `phase7_trial_manifest.json`.

Il primo run ha rivelato un errore nella finalizzazione di H: la commissione usava il cambio EUR/USD della seduta successiva, e un trade al limite del minimo divergeva da B. H ora usa il cambio della seduta della decisione, il test sintetico verifica H = B esattamente e il replay è stato rieseguito da zero.

### Comandi per il replay completo (NON lanciato)

Da `backend/`:

```bash
../venv/bin/python -m agent.data.market_cache refresh --h60      # cache aggiornata
../venv/bin/python -m agent.replay_v2 snapshot                    # congela → <SHA>
# sulla macchina con GPU, dopo agent.llm.setup --create --pin e l'eval reale:
../venv/bin/python -m agent.replay_v2 run --snapshot <SHA> --from 2023-01-04 --backend ollama --intraday
../venv/bin/python -m agent.report_v2 --ledger data/replay_v2/<RUN_ID>/ledger.db
# variante senza GPU (verifica della macchina, non dell'Elfo):
../venv/bin/python -m agent.replay_v2 run --snapshot <SHA> --from 2023-01-04 --backend mock --intraday
```

- **Finestre:** il daily copre dal 2023-01-04 (935+ sedute); lo strato intraday si attiva solo dove esistono barre 60m, circa dal novembre 2023. La calibrazione ha bisogno di almeno 60 sedute di storia 60m.
- **Durata stimata su questa macchina** (estrapolata dal replay di prova): pre-calcolo circa 30–40 min (107 rough complete e circa 1.700 punti GAP_Z; nella prova 795 punti più le 107 rough hanno richiesto 911 s), poi circa 12 s per seduta, cioè circa 3 h per 940 sedute, più la latenza dell'LLM (6–7 chiamate per seduta, p95 ≤ 60 s).
- **Ripresa:** si rilancia lo stesso comando; SIGINT e SIGTERM terminano la seduta in corso.

## Test

**Suite backend completa** (`pytest tests/ --continue-on-collection-errors`, 10 min 49 s; output in `final_pytest.txt`):

| Voce | Baseline (Fase 0) | Finale |
|---|---|---|
| Superati | 731 | **845** |
| Falliti | 5 | **5, gli stessi** |
| Saltati | 1 (`ollama`) | 3 (`ollama` v1, `ollama` v2, `slow`) |
| xfail / xpass | 2 / 2 | 2 / 2 |
| Errori di raccolta | 1 (`test_quant_api`) | 1, lo stesso |

**Fallimenti preesistenti invariati:** `test_dislocation_hunter` ×4, `test_markov_backtest` ×1, più l'errore di raccolta di `test_quant_api` (variabile d'ambiente mancante).
- Il task indicava anche un fallimento in `test_screener_tier_c`: su questa macchina quel test **passa**, sia in baseline sia alla fine.
- I "6 fallimenti noti" corrispondono quindi a 5 fallimenti più 1 errore di raccolta, invariati.
- Nessun test v1 è stato modificato, a parte la riscrittura del test della pagina frontend v1, sostituita dalla v2.

**Da dove vengono i 114 superati in più:**
- **92** test nuovi della v2 (94 raccolti, di cui 2 saltati: `slow` e `ollama`) in 12 file:

| File | Test |
|---|---|
| `test_agent_v2_config` | 19 |
| `test_agent_v2_market_cache` | 7 |
| `test_agent_v2_engine` | 5 + 1 `slow` |
| `test_allocation_exits_v2` | 12 |
| `test_agent_v2_cycle` | 6 |
| `test_pulse_v2` | 5 |
| `test_agent_v2_pulse` | 7 |
| `test_agent_v2_elfo` | 9 + 1 `ollama` |
| `test_agent_v2_review` | 4 |
| `test_agent_v2_advisor` | 13 |
| `test_agent_v2_daemon` | 3 |
| `test_agent_v2_replay` | 2 |

- **22** esecuzioni in più del test strutturale v1 `test_structural_paper_trading_only` (niente `ib_insync`, niente `execution.PaperBroker`), che è parametrizzato su ogni file di `agent/` e ora copre anche i 22 moduli nuovi.

**Benchmark `slow`** (eseguito a parte con `RUN_SLOW=1`): T_EOD sull'universo reale, vedi Tempi.

**Frontend:** 68/68 (13 suite); `CI=true yarn build` pulita, senza warning.

**flake8:** pulito su tutti i file backend toccati dalla v2 (64). Fanno eccezione i soli messaggi preesistenti di `services/quant_agent.py` e `routes/quant_agent.py`, dove i conteggi sono invariati perché i file sono stati estesi solo in modo additivo.

### Invarianti

| Invariante | Test | Esito |
|---|---|---|
| N1 sentinella | `test_agent_v2_pulse.py::test_n1_protocol_books_are_byte_identical` | C, A, B, A0 e feature store byte-identici con e senza pulse |
| N2 Advisor | `test_agent_v2_advisor.py::test_n2_…` | 50 richieste: hash di ledger, coda, intraday, cache, feature store e journal invariati |
| N3 analista | `test_agent_v2_review.py::test_n3_…` | C, A, B, A0 e X identici; cambia solo H, e solo per i rifiuti entro le 09:00 |
| N4 parallelismo | `test_agent_v2_engine.py::test_n4_…` | P = 0, 1 e 4 danno lo stesso hash del feature store |
| F1 cascata | `test_allocation_exits_v2.py`, `test_agent_v2_cycle.py`; replay reale | residuo ≤ 1e-12 su 10.000 casi casuali e su tutti i record (massimo 1,7e-18 su 38.413 reali) |
| F2 spiegazione | `test_agent_v2_advisor.py::test_f2_…` | contesto = record persistiti, campo per campo |

## Tempi

| Misura | Valore |
|---|---|
| T_EOD, universo reale di 107 ticker, cache fredda | 651 s con P = 2, 557 s con P = 4 (portatile i5-1035G1 con throttling), sotto la soglia di 30 min |
| T_EOD con cache di calcolo calda | T1 ≈ 0,7 s (lettura più hash degli input); T2 a regime ≈ 8 s (QD 3,9 s + 2 grafi) |
| Seduta di replay (EOD + pulse) | ≈ 12 s |
| Calcolo di una barra del pulse, 120 ticker | 2,9 ms per 7 barre (soglia 5 s) |
| Download | 60m per 107 ticker: 11 s (730 giorni); refresh daily completo: 23 s |
| Calibrazione del pulse | 250 sedute × 107 ticker: 7 s |

## Esiti della eval v2 (backend mock)

Validità 100% e 100%; regole 100% e 100%; permutazione 0%; monotonia 100% e 100%; determinismo 100%; invarianza per chunk 0%; latenza p95 0 s; ciclo di 100 asset in 0,008 s. **Modello reale non valutato** (`agent.eval.runner_v2 --backend ollama` è pronto).

## Hash e identità

| Oggetto | Valore |
|---|---|
| Protocollo v2 (congelato) | **`ffc74339adbf0e161296a32b0d9440a6012c5c1db13c21cb00c5d266867bb061`** |
| Epoca v2 | `d0fa196e7c14ebd2`, aperta dal 2026-09-29 nel ledger live `backend/data/agent_ledger_v2.db` |
| Config (hash d'epoca, senza `enabled`) | `4ee0f80b8598b3e12207ac3c950184a06c7add1e00c013a3d3c0e1a5cdde8b70` |
| Universo (107) | `310cc841711dfc05cbb0f5b3e289bdeeb8cb29e7e12eb7cf6dba6afbc90686bf` |
| Prompt globale / asset | `a8b9f456…7112` / `5051587b…2f9c` |
| Modelfile | `f66d5d04…c7a5` (invariato) |
| Protocollo v1 sostituito | `51e32ab0…95023` (nessuna statistica aggregata) |
| Fingerprint del modello | `null`: fissarlo apre un'epoca successiva della v2 |

## Comandi

Da `backend/`:

```bash
# dati
../venv/bin/python -m agent.data.market_cache refresh --h60
# daemon (prerequisiti: "enabled": true in agent/agent_config_v2.json, Ollama con il modello fissato)
../venv/bin/python -m agent.daemon --v2                       # scheduler: EOD, pulse, calibrazione, heartbeat
../venv/bin/python -m agent.daemon --v2 --once --as-of 2026-09-29
../venv/bin/python -m agent.daemon --v2 --pulse-once
../venv/bin/python -m agent.daemon --v2 --calibrate 2026-10-03
../venv/bin/python -m agent.daemon --v2 --rearm B              # riarmo solo da CLI
# epoca, valutazione, replay, report
../venv/bin/python -m agent.epoch_v2 --as-of 2026-09-28
../venv/bin/python -m agent.eval.runner_v2 --backend mock|ollama
../venv/bin/python -m agent.replay_v2 snapshot | run | trial
../venv/bin/python -m agent.report_v2 --ledger PATH
# test
../venv/bin/pytest tests/ -q --continue-on-collection-errors
RUN_SLOW=1 BENCH_WORKERS=4 ../venv/bin/pytest tests/test_agent_v2_engine.py -k benchmark -s
RUN_OLLAMA=1 ../venv/bin/pytest tests/test_agent_v2_elfo.py -m ollama
```

Frontend: `cd frontend && yarn start` (pagina `/agent`), `CI=true yarn test --watchAll=false`, `CI=true yarn build`.

## Punti aperti

1. **Modello reale.** Sulla macchina con GPU servono: `agent.llm.setup --create --pin` (apre un'epoca successiva della v2), la eval v2 reale (se sotto soglia si applica lo stop da protocollo e il prompt non si modifica in autonomia) e il replay completo con `--backend ollama`.
2. **Ritardo intraday non misurato:** l'audit è avvenuto a mercato chiuso. `intraday_feasibility.py` e il `fetch_log` della cache lo misurano durante una seduta.
3. **Daemon spento** (`"enabled": false`). L'accensione non cambia l'epoca, perché l'hash d'epoca esclude `enabled`.
4. **Volume della coda.**
   - Con l'Elfo mock il replay genera circa 70 divergenze per seduta, perché β = 0,0025 è basso rispetto a pesi di circa 0,5%. Il volume reale dipende dall'Elfo reale; β è in `v2_decisions` e cambiarlo apre una nuova epoca.
   - Anche gli allarmi intraday `shock_down` e `breakout_up` sono stati circa 1,8 al giorno contro i circa 0,5 attesi in condizioni normali: nelle ultime settimane i movimenti orari sono stati più ampi della finestra di calibrazione.
5. **z* reale ≈ 5** per le code pesanti (gap sulle trimestrali). La prima barra concentra circa il 65% della varianza giornaliera (gap overnight più prima ora).
6. **Ticker senza barra:** come nella v1, se un solo ticker non ha la barra della seduta il ciclo è un no-op registrato (con 107 ticker il rischio cresce). Una possibile estensione è escludere il ticker con la feature `stale`.
7. **H in ritardo di un ciclo:** la decisione di H si finalizza all'EOD successivo, prima del regolamento, con le azioni entro le 09:00. L'effetto sui fill è identico, ma l'interfaccia la mostra con un giorno di ritardo.
8. **Contesto dell'Advisor:** con due o tre ticker il glossario è il primo elemento sacrificato dopo le liste e i book facoltativi, per stare nei 6000 token (elencato in `truncated`).
9. **Qualità del codice e verifiche mancanti:**
   - flake8: in `services/quant_agent.py` (23) e `routes/quant_agent.py` (13) restano i messaggi preesistenti, perché i file sono stati estesi solo in modo additivo; le righe nuove sono pulite.
   - `yarn eslint src/` resta non funzionante (manca `eslint.config.js`, come in v1); il lint effettivo è quello di CRA in `yarn build`.
   - La pagina non è stata vista in un browser: rendering, tooltip, drawer, chat e polling sono coperti dai test Jest.
10. **Limiti noti dei dati e dell'universo:**
    - bias di sopravvivenza dell'universo congelato (uguale per tutti i book);
    - coppie quasi duplicate (GOOG e GOOGL) ed ETF sovrapposti ai titoli;
    - chiusure straordinarie non modellate;
    - dati Yahoo non ufficiali e rettificabili: la cache rileva le rettifiche e il replay usa snapshot congelati.
11. **Tempi su questa macchina:** con circa 1,4 GiB di RAM disponibile, P è limitato dalla memoria (300 MiB per worker). La scalabilità da 2 a 4 worker è modesta per il throttling della CPU.
12. **File di runtime non committati:** `.logs/*` e `backend/journal/metric_ranges.json` risultano modificati dall'app e restano fuori dai commit, come in v1.
