# Fase 4 — report (protocollo, daemon, route)

## Componenti

| Passo | File | Contenuto |
|---|---|---|
| 4.1 | `backend/agent/protocol/elfo_protocol_v1.json` | Protocollo **congelato**, registrato prima di qualunque replay o ciclo live. SHA-256 **`51e32ab0cacbea5e461832543c6489beb8669731ee0051c37ec609be49b95023`**, registrato con ogni epoca. Dettagli sotto. |
| 4.2 | `backend/agent/cycle.py`, `backend/agent/daemon.py` | Ciclo unico per live e replay, e daemon. Dettagli sotto. |
| 4.2 | `backend/agent/fast_loop.py` | Opzioni dei modelli: rough vol ancorata al 2021-01-04 con W = 252 e soglie calibrate per W = 252 (D2, D8); dinamica quantistica solo ZOH con autovettori degli attraversamenti (D5); grafo di default per il gap e grafo con Λ = 0 per i cluster (D3). |
| 4.2 | `backend/agent/feature_store.py` | `agent_features.db` (`AGENT_FEATURES_DB`), WAL, solo feature compilate. Anche il riferimento di GAP_Z sta qui: 36 gap ogni 21 sedute, ricostruiti retroattivamente alla prima esecuzione. |
| 4.2 | `backend/agent/providers.py` | `FrameProvider` (tronca ad as_of, con assert contro il look-ahead; sarà la base dello `HistoricalProvider` della Fase 5) e `YahooProvider` per il live. |
| 4.2 | `backend/agent/nyse.py` | Calendario NYSE con le regole di `pandas.tseries.holiday`. Coincide con le date reali di SPY dal 2023, tranne la chiusura straordinaria del 2025-01-09 (lutto nazionale), che non è modellata e renderebbe il ciclo un no-op. |
| 4.2 | `backend/agent/sim.py` | Mercato sintetico e payload finti ma strutturalmente fedeli, per i test e per lo smoke replay in CI. |
| 4.3 | `backend/routes/agent.py`, `backend/agent/readonly.py` | Route sottili. Dettagli sotto. |
| 4.4 | `deploy/systemd/quantdesk-agent.service`, `docs/agent/operations.md`, `start_app.sh`, `CLAUDE.md` | Unit utente con `Restart=on-failure` e `SIGTERM` (non installata; istruzioni in `operations.md`); flag `--with-agent` (senza flag il comportamento non cambia; `bash -n` ok); sezione "Execution Agent (Elfo)" in CLAUDE.md. |

**Contenuto del protocollo (4.1).**
- Book C, A e B.
- Endpoint primario: media di d = r^B − r^A, con errore standard HAC di Newey–West, lag ⌊4(T/100)^{2/9}⌋, test unilaterale al 5%, solo sulle sessioni dopo il cutoff.
- Endpoint secondari: lo stesso test prima del cutoff (marcato contaminabile), A − C, Sharpe, max drawdown, turnover, accuratezza di distillazione.
- Epoche: (fingerprint, hash del prompt, versione del compiler, hash della config), mai aggregate fra loro.

**Ciclo (`cycle.py`).**
1. Freschezza dei dati: se manca la barra della sessione, no-op registrato.
2. Fill all'Open. I costi usano dati fino alla sessione precedente. Un halt manuale annulla gli ordini pendenti; un halt da kill switch lascia eseguire la liquidazione.
3. Mark al close, snapshot del NAV, kill switch e input della perdita giornaliera.
4. Fast Loop, gate sui dati, apertura dell'epoca: id da una permutazione con seed e COST_BPS calcolato una volta per epoca, come approvato.
5. Governor (book B).
6. Risk Gate per ogni book e ordini per la sessione successiva.
7. Record del ciclo. È idempotente su (as_of, book); i passi sono atomici, e un ciclo interrotto si completa rieseguendolo.

**Daemon (`daemon.py`).**
- CLI `python -m agent.daemon [--once --as-of DATE] [--rearm BOOK] [--repin-model]`.
- `BlockingScheduler` più `CronTrigger` lun–ven alle 17:30 America/New_York, coalesce, grace di 6 h, un'istanza.
- `enabled: false` → log ed exit 0.
- Heartbeat ogni 60 s.
- SIGTERM: il passo in corso finisce, poi il processo esce.

**Route (4.3).**
- GET `status`, `books`, `books/{book}/nav`, `decisions?limit=` (ticker de-anonimizzati, stance, reason_code, evidence, binding, summary) e `llm-calls?limit=`, su SQLite con URI `mode=ro`.
- Unica mutazione: `POST /api/agent/halt` con `confirm: "HALT"`. Nessun endpoint di riarmo.
- Registrata in `server.py` con +2 righe, senza toccare gli scheduler. `server.py` ha già 263 messaggi flake8, fra cui E402 su tutti gli import che seguono `load_dotenv()`, voluti. L'unico messaggio nuovo è lo stesso E402 sulla riga di import aggiunta; non ho riformattato il file perché riordinare quegli import cambierebbe il caricamento della configurazione.

## Test (4.5)

| File | Superati | Contenuto |
|---|---|---|
| `test_agent_cycle.py` | 42 | Dettagli sotto |
| `test_agent_daemon.py` | 9 | `enabled=false` → exit 0 (anche con `--once`); `--rearm` e book sconosciuto; giorni non di sessione; trigger alle 17:30 di New York attraverso i cambi d'ora **USA (2026-03-08, 2026-11-01) ed EU (2026-03-29, 2026-10-25)**, solo giorni feriali, entrambi gli offset EST/EDT; campi del trigger; calendario (Venerdì Santo, 4 luglio osservato, Thanksgiving, Natale) |
| `test_agent_route.py` | 7 | GET su un ledger popolato; i GET non scrivono (hash dello stato identico, e la connessione `mode=ro` rifiuta le scritture); halt con conferma errata (400), book sconosciuto (404), valido (200); nessun endpoint di riarmo; ledger non inizializzato (le letture non creano il file); router registrato senza scheduler |

Contenuto di `test_agent_cycle.py`:
- **30 cicli** con mercato sintetico, modelli finti e LLM mock: gli invarianti della Fase 1 valgono a ogni ciclo (NAV = cassa + Σ q·mark; ΔNAV = realizzato + non realizzato − commissioni; q ≥ 0; cassa ≥ −1e-9), e tutti i book operano;
- **rieseguire un ciclo è idempotente** (hash identico di tutte le tabelle);
- **gli ordini scadono** se un ciclo viene saltato e non vengono mai eseguiti in ritardo;
- **un halt dalla route ferma il trading** al ciclo successivo (ordini annullati, nessun fill) e **`--rearm` ripristina** il book;
- **kill switch**: un crash porta il drawdown sopra il 15%, parte la liquidazione, il book va in HALTED e resta fermo;
- dati vecchi → no-op registrato;
- LLM irraggiungibile → B in HOLD con `risk_event`, mentre A opera;
- controllo strutturale su tutto `agent/`, `routes/agent.py` e `services/local_llm.py`: niente `ib_insync`, `execution.PaperBroker` o `placeOrder` (34 file);
- la config di test differisce da quella approvata **solo** nel trade minimo (vedi sotto).

**Suite backend completa** (7 min 18 s): **708 superati** (650 + 58 nuovi), 1 saltato (`ollama`), 2 xfail e 2 xpass (FPR CWT, decisione della Fase 2), 5 falliti preesistenti (4 in `test_dislocation_hunter`, 1 in `test_markov_backtest`), 1 errore di raccolta preesistente (`test_quant_api`). Nessuna regressione; flake8 pulito sui file toccati, tranne l'E402 in `server.py` descritto sopra.

In `agent/sim.py` ho corretto un bug del simulatore: i prezzi erano 50 + 150·u·exp(Σr), con un offset additivo che smorzava i rendimenti; ora sono P₀·exp(Σr).

## PROBLEMA DI PROGETTO: con i parametri approvati i book non si costruiscono

Il **trade minimo** approvato (commissione / 20 bps = 1.677 USD, cioè **3,4% del NAV** di 50.000 USD) interagisce con il **limite di turnover** (30%, che scala ogni Δw dello stesso fattore θ).

- **Dati sintetici, config approvata:** **0 fill in 30 cicli** per tutti e tre i book. Con la config di test (commissione / 500 bps) i book operano: 317 / 312 / 96 fill e gross di C pari a 0,49.
- **Pesi reali del core** (2026-09-25, Fase 0), da book vuoto:
  - il primo giorno si comprano solo SPY, QQQ e IWM (gross 0,108 contro un obiettivo di 0,586);
  - **dal secondo giorno non parte più nessun ordine**.
- **Effetto indipendente dal turnover:** **9 titoli su 16** hanno un peso obiettivo sotto il 3,4% del NAV, quindi non si possono comprare mai (PLTR, SOFI, MARA, RIOT, SOXL, TQQQ, META, TSLA, AMZN).

Opzioni misurate sugli stessi pesi reali (20 giorni da book vuoto):

| Opzione | Posizioni | Gross |
|---|---|---|
| Approvata (NAV 50k, 20 bps) | 3/16 | 0,108 |
| Book vuoto esente dal turnover | 7/16 | 0,372 |
| Turnover allocato sugli ordini più grandi | 7/16 | 0,372 |
| **Trade minimo = commissione/100 bps (≈ 335 USD, 0,7% NAV)** | **16/16 in 2 giorni** | **0,586** |
| **NAV iniziale 250.000 USD, 20 bps invariati** | **16/16 in 2 giorni** | **0,586** |
| Commissione/100 bps più book vuoto esente | 16/16 in 1 giorno | 0,586 |

Le regole approvate non sono state modificate: serve una decisione. Le due opzioni efficaci sono **equivalenti** nei numeri, perché la soglia è assoluta in USD:

- **NAV a 250.000 USD** conserva la disciplina "commissione ≤ 20 bps del nozionale";
- **commissione / 100 bps** accetta commissioni fino all'1% sui trade piccoli.

Le altre opzioni da sole non bastano.

## Stato

- **Config:** `enabled: false`; hash `b6f59bb4…`, invariato in questa fase.
- **Dati live:** nessun ciclo live è stato eseguito. Serve la macchina con la GPU per l'Elfo, oppure il mock.
- **Test:** `--once` e il percorso live (`YahooProvider` con i modelli reali) non sono coperti da test automatici, perché richiedono rete. Tutta la logica del ciclo è coperta tramite `FrameProvider`.
- **SIGTERM:** la gestione è implementata ma non testata automaticamente: il `BlockingScheduler` e i segnali richiedono il thread principale.
