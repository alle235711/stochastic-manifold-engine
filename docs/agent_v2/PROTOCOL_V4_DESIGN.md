# Elfo DSS v2 — protocollo v4: design (Fase 0, sola lettura)

Data: 2026-11-04. Base: `origin/main` @ `1060d78` (PR #9, #10, #11 incluse).
Scopo: preparare protocollo v4 e una nuova epoca **senza avviare nulla**.
Scopo del progetto: esclusivamente ricerca e conoscenza.

## 0. Fonti lette

`CLAUDE.md`; `backend/agent/{protocol/elfo_protocol_v3.json, epoch_v2.py, cycle_v2.py, pulse.py, daemon.py, report_v2.py, config.py, nyse.py, agent_config_v2.json, governor.py}`;
`docs/agent_v2/*`; `docs/review/CLEANUP_2026-11.md`; `tests/test_agent_v2_*.py`.
Per l'elenco delle voci "v4" non basta `main`: le voci sono nominate solo in
`CLAUDE.md` (sezione "Elfo DSS v2": «il protocollo v4 (pin del fingerprint, guardia sui
riferimenti scaduti, retry di `noop_stale`) non esiste ancora») e nei due
documenti di revisione che vivono su branch non uniti, letti in sola lettura:
`origin/review/audit-2026-11-03:docs/review/AUDIT_2026-11-03.md` (§ "Elfo, epoca
v3 / protocollo v4" e problema n. 4) e
`origin/review/triage-2026-10-08:docs/review/TRIAGE_2026-10-08.md` (§ 2, tabella
dei dieci rischi, colonna "v4 / compatibile"). Nessun branch è stato toccato.

## (a) Che cosa i documenti indicano come lavoro "v4"

| # | Voce | Dove è nominata |
|---|---|---|
| V4-1 | Pin del fingerprint del modello (`llm.pinned_fingerprint: null`) | CLAUDE.md; audit; triage n. 2 |
| V4-2 | Guardia sui riferimenti EOD scaduti nel pulse | CLAUDE.md; audit; triage n. 3 |
| V4-3 | Retry / gestione di `noop_stale` (oggi stato finale) | CLAUDE.md; audit; triage n. 4 |
| V4-4 | Barre a copertura parziale marcate `run_done` | audit; triage n. 7 |

Tutti i rischi "compatibili" del triage (nn. 1, 5, 6, 8, 9, 10) sono **già
applicati** da PR #11 (`tests/test_agent_v2_hardening.py`): non sono lavoro v4.
Anche `docs/ibkr/IBKR_SETUP.md` e `docs/ibkr/PROGRESS.md` citano "protocollo v4"
per l'uso di IBKR nella cache di Elfo, e i documenti `mssa`/`neural_operator_gp`
per il cablaggio degli adattatori: **fuori ambito** (richiesta esplicita:
mssa e nogp non si cablano; IBKR nella cache di Elfo non è richiesto e mescolerebbe
serie con aggiustamenti diversi).

## (b) Per ciascuna voce

### V4-1 Pin del fingerprint

- **Stato.** `agent_config_v2.json: llm.pinned_fingerprint = null`. Il controllo
  esiste in `governor.run_governor_v2` (`if pinned_fingerprint and fp != pinned:
  → fallback global:fingerprint_mismatch`) ma con `null` è spento. L'identità di
  epoca registra `model_fingerprint: None`; il fingerprint osservato è solo in
  `llm_calls.telemetry`. `python -m agent.daemon --v2 --repin-model` **non fa
  quello che il nome dice**: `main_v2` ignora il flag e, con `enabled: true`,
  avvia `serve_v2`; il ramo `--repin-model` di `main` riguarda solo la
  configurazione v1 (`agent.llm.setup.pin_fingerprint` scrive su
  `agent_config.json`).
- **File.** `agent/daemon.py` (`main_v2`), `agent/llm/setup.py`, `agent/config.py`,
  `agent/agent_config_v2.json`.
- **Modifica proposta.** (i) `--v2 --repin-model` pinna in `agent_config_v2.json`
  (stessa derivazione digest Ollama + versione di `agent.llm.setup`, validazione
  della configurazione dopo la scrittura, nessun avvio del daemon); (ii) con
  `hardening.require_pinned_fingerprint` (v4) il daemon (`serve_v2`, `--once`,
  `--pulse-once`) si rifiuta di partire con `enabled: true` e fingerprint nullo;
  (iii) il pin è un passo **registrato prima del primo ciclo v4**: cambia
  `epoch_config_hash` e quindi l'id d'epoca, come già avverte il v3 («Pinning
  changes the config: it is a new protocol version (v4) and a new epoch»).
- **Rischio per le invarianti.** Nessuna delle N1–N5/F1–F2 (non toccano il
  fingerprint). Rischio operativo: il pin cambia l'hash di config *dopo* la
  firma del protocollo. Mitigazione: il protocollo v4 registra l'hash di
  config con `pinned_fingerprint: null` (`hashes.config_pre_pin`) e dichiara che
  l'hash effettivo dell'epoca è nel ledger (`epochs.config_hash`); il report
  v4 verifica la coerenza (§ misura c).

### V4-2 Guardia sui riferimenti scaduti nel pulse

- **Stato.** `pulse.frozen_references` prende l'ultimo EOD compilato con data
  `< session`, senza limite d'età. Dopo un `noop_stale` (che non scrive record
  compilati: si esce prima del Fast Loop) il pulse del giorno dopo usa
  $C_{t-1}$, $\hat\sigma_1$ e i livelli di uscita **di giorni prima**.
  `compute.staleness_max_sessions = 5` esiste ma il pulse non lo usa.
- **File.** `agent/pulse.py` (`run_pulse`), `agent/config.py`.
- **Modifica proposta.** Con `hardening.pulse_reference_max_age_sessions = 1`:
  se il riferimento non è l'EOD della sessione precedente (età in sessioni NYSE
  > 1) il pulse non calcola eventi, non emette item di review e non esegue fill
  su X; scrive una riga `pulse_runs` per barra con stato `stale_reference` (non
  è "done": se il riferimento torna fresco, p.es. dopo il recupero delle 19:00 di
  una sessione precedente, la barra viene valutata) e restituisce
  `status: stale_reference`. È l'opzione proposta dal triage (`refs.as_of ==
  previous_session(session)`); `staleness_max_sessions = 5` non è riusato (vedi
  domande aperte).
- **Rischio.** Cambia X e la coda di review nei giorni con riferimento vecchio
  (come dichiara il triage); per questo è v4. N1 (neutralità del pulse sui libri
  C/A/B/A0) non è toccata: il pulse scrive solo le proprie tabelle, la review
  queue e X. Con `hardening: null` (config v3) il comportamento è identico al v3.

### V4-3 Retry di `noop_stale`

- **Stato.** `cycle_v2.run_cycle_v2`: basta **un** ticker su 107 senza barra
  del giorno per registrare `noop_stale` su tutti i libri; `noop_stale ∈ FINAL`
  e il recupero delle 19:00 (`run_eod_recovery_v2`) esegue l'EOD solo per una
  sessione **senza alcun record di ciclo**: la sessione è persa anche se il dato
  arriva alle 18:00. Il problema non è silenzioso (item `data_quality`).
- **File.** `agent/cycle_v2.py` (`FINAL`, `run_cycle_v2`), `agent/daemon.py`
  (`run_eod_recovery_v2`), test `test_recovery_leaves_a_noop_stale_session_alone`.
- **Modifica proposta.** Con `hardening.noop_stale_retry`: `noop_stale` non è
  più finale per `run_cycle_v2` (rieseguibile; `record_cycle` è già un upsert),
  e il recupero delle 19:00 riesegue l'EOD anche per le sessioni i cui record
  sono **tutti** `noop_stale`, dopo un nuovo `refresh_daily`. Il retry è
  limitato alla stessa sera (finestra `RECOVERY_WINDOW`, prima dell'apertura
  della sessione successiva): rieseguire dopo l'apertura genererebbe ordini
  per un Open già avvenuto. Il numero di tentativi è registrato in
  `cycles.detail.attempt`. Se il ticker manca ancora, resta `noop_stale` (finale
  dopo il recupero). Nessuna esecuzione con universo ridotto.
- **Rischio.** Cambia l'esito dei giorni con un ticker in ritardo (da "persa" a
  "recuperata"), quindi v4. N1–N4 non toccate; le invarianti F1/F2 valgono sul
  ciclo che viene registrato. Regressione da evitare: i record `noop_stale`
  precedenti non devono lasciare ordini PENDING o item di review duplicati
  (`emit_eod` è idempotente per chiave).

### V4-4 Barre a copertura parziale

- **Stato.** `pulse.run_pulse` (riga `run_done` + `put_run(... "status": "done")`):
  una barra 60m è marcata fatta anche se solo una parte dell'universo l'ha
  ricevuta (ritardo tipico di Yahoo dopo i 3 minuti di grace). I ticker in
  ritardo non vengono mai valutati su quella barra. `n_scored` è registrato.
- **File.** `agent/pulse.py` (`run_pulse`, `IntradayStore.run_done`), `agent/config.py`.
- **Modifica proposta.** Con `hardening.pulse_min_bar_coverage`: una barra con
  copertura `n_scored / n_universe` sotto soglia è **scartata** (nessun evento,
  nessun item, nessun fill su X); si scrive `pulse_runs.status =
  partial_discarded` (con copertura nel `detail`). `run_done` considera fatte
  solo le righe `done`/`no_calibration`: la barra viene riesaminata al pulse
  successivo con i dati nel frattempo arrivati. L'ultima barra scorabile
  (15:30) non ha un pulse successivo: resta scartata e conteggiata.
- **Rischio.** Cambia gli eventi e X (v4). Un evento perso su una barra
  scartata è ripreso dalla barra successiva (lo z è cumulato dalla chiusura
  precedente). Non tocca `models/pulse/` (matematica invariata).

## (c) Che cosa NON è documentato con precisione (domande aperte, non inventate)

1. **Soglia di copertura minima** delle barre (V4-4): i documenti dicono «copertura minima», non il valore. Implementato come parametro **registrato nel protocollo, non calibrato**: `0.95` (scelta conservativa, discardare è più prudente di valutare dati incompleti). Da confermare.
2. **Età massima del riferimento** (V4-2): il triage propone l'uguaglianza con la sessione precedente; `staleness_max_sessions = 5` non è documentato per il pulse. Scelto 1 (più conservativo).
3. **Politica di retry** (V4-3): documentato solo «job di recupero, p.es. alle 19:00». Numero di tentativi, orari, e se procedere con un universo ridotto escludendo il ticker in ritardo **non** sono documentati. Scelto: un solo job (19:00 esistente), stessa sera, universo intero o nulla.
4. **Etichetta d'epoca.** `agent_config_v2.json` ha `"epoch": "v2"` (letterale) e il protocollo v3 ha `"epoch": "v2"`; l'audit lo segnala. L'identità d'epoca cambia comunque per `protocol_hash` e `config_hash`. Non rinomino l'etichetta (toccherebbe ledger, readonly, rotte, UI).
5. **Orizzonti forward, punteggi e blocco del bootstrap** per il livello di misura: non documentati in nessun file (v3 pre-registra solo l'endpoint HAC). Pre-registrati qui con una scelta dichiarata (vedi `elfo_protocol_v4.json`).
6. **Che cosa fare dei risultati della v3.** `CLAUDE.md` dice che lo stato di esecuzione non è tracciato nel repo e nessun ledger è committato: non so se il demone v3 abbia mai girato. Il runbook prevede la verifica locale, non la presuppone. Se esiste un ledger v3, dove va archiviato (nome) è una scelta del runbook.
7. **Soglie `eval_v2`** (latenza p95 ≤ 60 s, ciclo ≤ 600 s) irraggiungibili su CPU: già annotato nel v3; non modificate. Il modello reale non è mai stato valutato (`agent.eval.runner_v2 --backend ollama`).
8. **Output probabilistici persistiti.** Elfo v2 non emette previsioni probabilistiche: Brier e copertura degli intervalli non hanno un oggetto naturale. Applicati alle sole soglie di allarme del pulse (tasso osservato contro α nominale) e implementati come funzioni generiche; se esistono altri output probabilistici da misurare, vanno indicati.
9. **Il daemon v2 gira in produzione?** Non verificabile dal repo né dal cloud.
10. **Chiusura straordinaria / mezze giornate non modellate** (es. lutti nazionali): `nyse.py` non le modella; un `noop_stale` può esserne l'effetto. Non modificato.

## Calendario NYSE dell'epoca v4 (da `backend/agent/nyse.py`)

Target: `as_of` 2026-11-16 → 2026-12-17 (inclusi).

- Giorni feriali nell'intervallo: 24. Chiusure intere: **2026-11-26** (Thanksgiving). **23 sessioni**.
- Mezza giornata (chiusura 13:00 NY): **2026-11-27** (day after Thanksgiving). Nessun'altra (24-dic e 3-lug cadono fuori).
- Prima sessione: 2026-11-16; ultima: 2026-12-17 (gli ordini dell'EOD del 17 si eseguono il 18).
- Rendimenti disponibili: T ≤ 22 (il rendimento di una sessione richiede il NAV precedente); i libri nascono a 1.000.000 USD alla prima sessione.
- Con T ≈ 22 la regola pre-registrata «T < 60 ⇒ descrittivo» **si applica per tutta la finestra**: il report stampa sempre T e MDE e non emette alcun verdetto.

Quantità illustrativa (non una misura): nel trial replay con Elfo simulato
(`docs/agent_v2/phase7_trial_report.md`: B−A = −0,42 bps/sessione, t = −0,26, T = 59)
l'errore standard HAC implica σ ≈ 12 bps/sessione, quindi per T = 22
SE ≈ 2,7 bps e MDE ≈ (1,960 + 0,842) · 2,7 ≈ 7,5 bps/sessione. L'ordine di
grandezza dice che in questa finestra solo un edge molto grande sarebbe
distinguibile da zero: «edge = 0 ± X» è l'esito atteso e valido.

## Come si collegano le parti (Fasi 1–3)

- `agent_config_v2.json` riceve una sezione `hardening` (opzionale nel modello: `null` ⇒ semantica v3 bit a bit; `epoch_config_hash` la omette quando è `null`, quindi la configurazione v3 conserva l'hash v3 e il controllo di compatibilità del ledger è eseguibile su entrambe le configurazioni).
- `elfo_protocol_v4.json` eredita v3 (che resta byte per byte identico), registra `supersedes`, `amendment_log`, endpoint, regole di analisi, hash.
- `agent/measure_v4.py` è il livello di misura, richiamato da `report_v2`.
- Procedura locale: `docs/agent_v2/EPOCH_V4_RUNBOOK.md` (documentata, non automatica).

## Emendamento pre-epoca del 2026-11-05: famiglia S-TIMING (timing vs buy-and-hold)

Solo misura (`agent/measure_timing_v4.py`, chiamato da `report_v2`); nessun file del percorso decisionale è toccato e P1 (B − A) resta l'unico endpoint primario. Registrato in `elfo_protocol_v4.json` (chiave `timing_family`, voce in `amendment_log`; nessuna v5).

**Benchmark.** Buy-and-hold equal-weight (EW-BH) dell'universo congelato: 1/N su ogni titolo alla chiusura precedente la prima seduta dell'epoca, mai ribilanciato (i pesi derivano con i prezzi).

**Definizioni** (aritmetiche, non composte). Seduta t = 1..T, titolo i = 1..N: r_it = rendimento semplice close-to-close dalle chiusure aggiustate della market cache (la stessa fonte di prezzo del NAV); w_bit = q_it · P_i,t−1 / NAV_b,t−1, con q_it la quantità **dopo** i fill dell'apertura di t (somma cumulata dei fill del ledger) — la posizione decisa alla chiusura t−1 che guadagna il rendimento di t; pesi con segno (le posizioni corte sono ammesse). a_it = w_bit − wBH_it, ā_i = media_t a_it, r̄_i = media_t r_it, Ā = media_i ā_i, R̄ = media_i r̄_i.

**Identità esatta.** G = Σ_t Σ_i a_it r_it = ESPOSIZIONE + SELEZIONE + TIMING, con ESPOSIZIONE = T·N·Ā·R̄, SELEZIONE = T·Σ_i (ā_i − Ā)(r̄_i − R̄), TIMING = Σ_t τ_t, τ_t = Σ_i (a_it − ā_i) r_it (poiché Σ_t (a_it − ā_i) = 0).

**Riconciliazione col ledger.** Il ledger esegue all'apertura di t, quindi il NAV non è Σ w r. Esattamente: NAV_t − NAV_t−1 = Σ q_it (P_it − P_i,t−1) + Σ dq_it (P_i,t−1 − open_it) − Σ (commissione + slippage), dove open_it è il prezzo di riferimento registrato del fill (per le uscite intraday del book X, il prezzo intraday). I tre addendi, divisi per NAV_t−1, sono Σ w r, **ESECUZIONE** e **COSTI**; quindi Σ_t (R_bt − R^BH_t) = ESPOSIZIONE + SELEZIONE + TIMING + ESECUZIONE + COSTI (cinque termini; test di riconciliazione a 1e-9). ESECUZIONE e COSTI sono descrittivi e fuori dalla famiglia inferenziale; COSTI = rendimento netto − lordo del ledger (`measure_v4.book_returns`).

**Inferenza.** Endpoint inferenziale = solo TIMING: la serie τ_t di ciascun book con `measure_v4.mean_test` (SE HAC Newey–West, IC bootstrap studentizzato a blocchi, MDE; T < 60 ⇒ descrittivo, nessun flag). Famiglia **S-TIMING** = `TM:B, TM:A, TM:A0, TM:C, TM:X, TM:H`, con la propria correzione Benjamini–Hochberg (q = 0,10, p a due code), separata dalla famiglia secondaria di `measure_v4`. ESPOSIZIONE, SELEZIONE, ESECUZIONE, COSTI, x_b = (Π(1+R_net) − 1) − (Π(1+R_BH) − 1) e la tabella per titolo (`timing_assets.csv`: ā_i, r̄_i, T·ā_i·r̄_i, Σ_t (a_it − ā_i) r_it) sono solo stime puntuali descrittive. Nessun pass/fail.

**Cautele dichiarate.**
- ā_i è una media sull'intero campione: τ è centrata con una stima (distorsione O(1/T)); con poche sedute TIMING è leggermente sottostimato in modulo.
- Pesi costanti non implicano a costante, perché l'EW-BH deriva: con w costante TIMING vale meno il «timing» del portafoglio 1/N rispetto alla propria media (piccolo, non zero). TIMING è esattamente 0 quando a_it è costante nel tempo (o il book coincide con l'EW-BH).
- Il caso «batte il BH senza abilità» (esposizione netta costante del 50 % in un mercato in calo) ha ESPOSIZIONE > 0 e TIMING ≈ 0.
- Le chiusure sono aggiustate: una ri-aggiustatura durante l'epoca cambia r_it retroattivamente.
- Il report richiede `--market-cache`; senza, la sezione dichiara «non calcolata».

**Hash.** Il file di protocollo entra nell'identità d'epoca (`protocol_hash` → `epoch_id`), non in `epoch_config_hash` né nel fingerprint pinnato: vedi `EPOCH_V4_RUNBOOK.md` §3.
