# Intraday Sniper — pannello di controllo e segnali simulati: avanzamento

Registro delle fasi e delle decisioni prese in autonomia (una riga per fase,
poi le decisioni con la motivazione). Portafogli e segnali **simulati**:
nessun ordine reale.

## Fasi

| Fase | Stato | Commit | Nota |
|---|---|---|---|
| 0 — Ricognizione e porting | fatta | `feat(sniper-ui): phase 0` | base `origin/fix/compatible-hardening` @ `38ecb07`; 4 commit Sniper portati, `2f94c84` escluso; 86 test sniper verdi; hash del ledger v2 identici |
| 1 — `levels.py`, `outcomes.py` | fatta | `feat(sniper-ui): phase 1` | 91 test nuovi (test 1–5): P∞ e Pᵀ contro Monte Carlo con ponte browniano entro 3 SE, identità di martingala a 1e-12, optional stopping su barre con estremi esatti del ponte, Poisson-binomiale esatta |
| 2 — `intraday_bars.py`, `MarketDataRouter.intraday_bars` | fatta | `feat(sniper-ui): phase 2` | 11 test (gruppo 6): IBKR disabilitato/irraggiungibile/errore/senza permessi → Yahoo con motivo; barre chiuse; tag `source`; pacing 1 richiesta per barra; nessuna rete (socket bloccati) |
| 3 — Loop esteso (`signals.py`, intervallo, store) | fatta | `feat(sniper-ui): phase 3` | `signal_config.py`, `signal_store.py`, `signals.py`; `--interval`/`--backend`; replay `--signals`; 13 test nuovi (motore, stati, neutralità BH/S0 con `breakout_z` e `s0_filter`) |
| 4 — Supervisore e API | fatta | `feat(sniper-ui): phase 4` | `sniper_supervisor.py`, `sniper_query.py`, `routes/sniper.py`, 3 righe in `server.py`; 54 test (gruppi 7, 8, 10); smoke test del runner reale: avvio → `waiting_market` → SIGTERM in 0,3 s |
| 5 — Frontend | fatta | `feat(sniper-ui): phase 5` | stanza `/sniper`, 6 componenti, `lib/sniper.js`, 6 funzioni in `lib/api.js`; 25 test nuovi (20 suite / 140 test verdi, prima 18 / 115); `yarn build` senza warning |
| 6 — Replay e documentazione | fatta (replay non eseguibile qui) | `feat(sniper-ui): phase 6` | Yahoo bloccato (403): comando locale in `REPORT_SIGNALS.md`; `--signal-config` e report markdown nel replay (testati offline); `SIGNALS.md`, `CLAUDE.md`, rimando in `DESIGN.md` |

## Verifica finale

| Controllo | Esito |
|---|---|
| `pytest tests/ -q -p no:cacheprovider` | **1163 passed**, 4 skipped, 2 xfailed, 2 xpassed, 0 failed (609 s); base: 888 passed, 4 skipped, 2 xfailed, 2 xpassed |
| `flake8 agent/sniper services/intraday_bars.py services/sniper_supervisor.py routes/sniper.py` (+ `services/sniper_query.py`) | pulito |
| `CI=true yarn test --watchAll=false` | 20 suite, 140 test (base 18 / 115) |
| `yarn build` | compilato senza warning |
| `git diff --name-only 38ecb07 --` file vietati di Elfo v2 | vuoto |
| hash del ledger v2, base / branch finale | `c04e0219…f227859` / `c04e0219…f227859` (dump identici con `cmp`) |
| `python -m agent.sniper.protocol --check` | nessuna discrepanza, nessun drift del codice |
| test "nessun ordine" (AST) | verde, con controlli negativi |

## Fase 0 — dettagli

**Base.** `origin/claude/elfo-dss-v2` (`4a7403a`) **non** contiene
`origin/fix/compatible-hardening` (`git merge-base --is-ancestor` → falso),
quindi la base è `origin/fix/compatible-hardening` @ `38ecb07`. La PR va
verso `claude/elfo-dss-v2` e **dipende dalla PR #4**.

**Porting dello Sniper** (`git cherry-pick`, autore originale conservato):

| Originale | Nuovo | Titolo |
|---|---|---|
| `e6ff9fd` | `16bfe5f` | Intraday Sniper Phase 0: design document |
| `d77fff2` | `f4f7fd0` | Intraday Sniper Phase 1: data, features and payload |
| `934a012` | `638adf2` | Intraday Sniper Phase 2: books S0/S/BH, prompt, sniper governor and CLI |
| `9d1cbd1` | `40777f5` | Intraday Sniper Phase 3: frozen protocol v1, replay report, docs |
| `2f94c84` | — | escluso (churn di `backend/journal/metric_ranges.json`) |

Unico conflitto: `.gitignore` (la base ignora già `metric_ranges.json`);
risolto tenendo entrambe le sezioni. `CLAUDE.md` e `backend/agent/daemon.py`
si sono applicati senza conflitti.

**Baseline.**

| | comando | esito |
|---|---|---|
| backend, base `38ecb07` | `pytest tests/ -q -p no:cacheprovider` | 888 passed, 4 skipped, 2 xfailed, 2 xpassed (640 s) |
| backend, dopo il porting | `pytest tests/ -q -k sniper` | 86 passed, 1 skipped (skip preesistente) |
| frontend, base | `CI=true yarn test --watchAll=false` | 18 suite, 115 test passati |

**Hash del ledger Elfo v2** (procedura della PR #4, plugin
`backend/tests/plugins/ledger_dump_plugin.py`: dump di tutte le 16 tabelle
in ordine di nome, una riga d'intestazione per tabella più ogni riga
`ORDER BY` tutte le colonne, 260 righe):

| | sha256 |
|---|---|
| base `38ecb07` (2 esecuzioni) | `c04e0219f3c5c48fa7475cd01c85a0e296efdcb8c8c5e5cb1267b64d5f227859` |
| branch dopo il porting | `c04e0219f3c5c48fa7475cd01c85a0e296efdcb8c8c5e5cb1267b64d5f227859` |

Il formato esatto del dump della PR #4 non è documentato (stesso numero di
righe, 260, ma il suo hash `46f1d7c0…` non si riproduce con i formati
ovvi): conta il confronto base/branch con la **stessa** procedura, che qui
è versionata e rieseguibile.

**Ambiente.**
- Yahoo Finance è bloccato dal proxy di rete di questa sessione (403 sul
  CONNECT): niente dati reali, quindi il replay della Fase 6 sarà il comando
  da lanciare in locale.
- `yarn install --frozen-lockfile` fallisce solo su
  `@emergentbase/visual-edits` (host `assets.emergent.sh` bloccato). Le altre
  dipendenze sono installate dal lockfile con un `package.json` temporaneo
  senza quella voce, poi ripristinato; `craco.config.js` tratta già il
  pacchetto come opzionale. Nessuna dipendenza aggiunta.

## Decisioni (con motivazione)

1. **Branch.** Il prompt chiede `feature/sniper-ui`; la sessione può
   pubblicare solo sul branch designato `claude/sweet-feynman-ewftgv`. Si
   lavora lì (stessa base, stessa storia); la PR in bozza parte da quel
   branch.
2. **Parametri dei segnali in un file proprio.** Il protocollo congelato
   `sniper_protocol_v1.json` registra lo sha256 del file
   `sniper_config.json` e il demone live rifiuta qualsiasi differenza
   (`require_protocol`). Aggiungere `direction_rule` e gli altri parametri
   lì dentro invaliderebbe il protocollo v1 dei book BH/S0/S, che questo
   lavoro non tocca. I parametri dello strato segnali stanno quindi in
   `backend/agent/sniper_signals_config.json` (modello strict come
   `sniper_config.json`), con il proprio hash registrato su ogni segnale:
   le statistiche si raggruppano per hash, come le epoche.
3. **`--interval` è l'intervallo Δ dello strato segnali.** I book BH, S0 e
   S restano sull'intervallo di `sniper_config.json` (15m, protocollo v1) e
   sulla stessa griglia di passi: il job gira ogni Δ, ma il passo dei book
   parte solo agli istanti della loro griglia originale e **prima** dei
   segnali. Cambiare l'intervallo dei book cambierebbe il protocollo
   pre-registrato e romperebbe la neutralità richiesta.
4. **Barre dei segnali in una tabella propria (`signal_bars`, con la
   colonna `source`).** Se le barre IBKR finissero nella tabella `bars` letta
   dai book, BH e S0 dipenderebbero dalla sorgente dei segnali. Con una
   tabella separata la neutralità vale per costruzione. Anche la taratura
   congelata dello strato segnali (spread per ticker e Δ) ha una tabella
   propria, `signal_calibration`, come `s0_calibration`.
5. **Σ̂ con il profilo della seduta t.** Ogni RV^w_s della finestra EWMA usa
   il profilo v^{(t)} stimato sulle 20 sedute complete prima di t: lo stato
   (v, Σ̂) è funzione dei soli dati prima di t (causale) e coerente con lo
   z della seduta. La finestra EWMA è fissa: al massimo le ultime 40 sedute
   complete (inizializzazione sulle prime 10, ricorsione sulle altre), così
   live e replay coincidono appena lo storico ha 40 sedute. In alternativa
   (profilo "storico" di ogni s) servirebbero 30 sedute in più prima del
   primo Σ̂, e su 60 sedute Yahoo si perderebbero 5 sedute di valutazione.
6. **Mezze giornate fuori anche dalla EWMA.** Il prompt le esclude dal
   profilo; usarle nella EWMA richiederebbe di applicare a 3,5 ore un profilo
   stimato su 6,5 ore (l'ultima mezz'ora di una mezza giornata ha la
   varianza della chiusura, non quella delle 12:30). Le si esclude anche lì.
7. **Valore atteso sotto H₀ e rendimento netto.** Il mid è una martingala
   da O_{k+1}; l'ingresso paga metà spread (E = O(1 ± s/2)), l'uscita
   l'altra metà, più due commissioni. Valore atteso netto sotto H₀:
   LONG (1 − s/2)/(1 + s/2) − 1 − 2c/N, SHORT 1 − (1 + s/2)/(1 − s/2) − 2c/N,
   cioè −(s + 2c/N) al primo ordine. ρ = ln(1 + R_netto); il teorema
   E[P_τ/E − 1] = 0 è testato sul rendimento lordo con spread nullo.
8. **Test sul TP unilaterale.** H1: più TP del nullo (p = P(X ≥ x)
   Poisson-binomiale esatta). Per il test di uniformità sotto H₀ si usa il
   p-value randomizzato P(X > x) + U·P(X = x), che è esattamente uniforme;
   il p-value esatto, discreto, è conservativo (verificato).
9. **Finestra di risoluzione.** Le barre 1m si usano quando la loro
   copertura contigua della finestra arriva almeno fin dove arrivano le
   barre Δ; altrimenti si usano le barre Δ. Una finestra con un buco si
   ferma al buco: un tocco nel prefisso contiguo è definitivo, altrimenti il
   segnale resta aperto.
10. **IBKR: connessione per richiesta, in un thread dedicato.** Il processo
    Sniper è sincrono (APScheduler); ogni richiesta storica apre la propria
    connessione (clientId 53), scarica e chiude, dentro un event loop privato
    su un thread separato, così lo stato asyncio del chiamante non cambia
    (un `asyncio.run` nel thread principale lascerebbe il loop a `None` e
    romperebbe gli import successivi di `ib_insync`). Pacing: al massimo una
    richiesta per (ticker, intervallo) per barra, anche dopo un errore.
    Profondità per richiesta: 1m 5 giorni, 5m 30, 15m 60 (limiti di IBKR
    per bar size); `import ib_insync` è pigro (solo con IBKR attivo).
11. **`MarketDataRouter.intraday_bars`** è l'unica aggiunta a
    `services/market_data.py`: metodo `async` che delega a
    `FallbackBarSource.bars` con `asyncio.to_thread`; `__init__`, `last_price`
    e gli stream non cambiano (la sorgente è creata alla prima chiamata).
12. **Griglia del loop esteso.** Con `--interval 5m` il job gira ogni 5
    minuti (+ grace); il passo dei book parte solo se l'istante pianificato
    cade sulla loro griglia (minuti 3, 18, 33, 48), cioè esattamente come il
    cron originale, e sempre prima del passo dei segnali. `--once --at`
    esegue anche il passo dei segnali solo con `--interval` esplicito (resta
    lo strumento di debug dei book). `--backend none` equivale a `--no-llm`.
13. **Stato di volatilità congelato, non i fallimenti.** (v, Σ̂) di una
    seduta si calcolano dalle sedute precedenti e restano in cache per la
    seduta; un fallimento (storico corto) non si mette in cache, perché un
    backfill delle sedute passate può arrivare più tardi senza violare la
    causalità.
14. **Idoneità aggiuntiva `no_fx`.** Senza il cambio EURUSD della sera
    prima la commissione non è definita: niente segnale (il cambio lo
    scarica il passo dei book; lo strato segnali lo legge soltanto).
15. **Segnali non risolvibili.** Un segnale senza barre sufficienti diventa
    `void` 30 minuti dopo la chiusura (`void_after_close_minutes`) ed è
    escluso dalle statistiche: nessun esito inventato e nessun segnale
    portato alla seduta dopo.
16. **Confronto di neutralità.** Oltre allo `state_hash` del ledger si
    confrontano tutte le tabelle dei book e dello Sniper (righe ordinate),
    escluse solo due colonne a orologio del codice esistente
    (`payloads.compute_ms`, `s0_calibration.created_utc`), che differiscono
    fra due esecuzioni qualsiasi dello stesso replay.
17. **Servizio di sola lettura separato (`services/sniper_query.py`).** Le
    route restano sottili (CLAUDE.md): composizione dello stato, viste dei
    segnali, statistiche, barre e coda del log stanno in un servizio a sé,
    distinto dal supervisore che controlla il processo. Tutte le letture
    usano SQLite `mode=ro`; ogni risposta passa da `envelope()` (campo
    `disclaimer` e sanificazione NaN/inf → `null`).
18. **Validazione nelle route, non in FastAPI.** Perché anche le risposte
    422 portino il `disclaimer`, i parametri sono stringhe validate a mano
    (`normalize_symbol`, intervallo, regola, limite). Un ticker mancante o
    vuoto è un 422: `normalize_symbol` di per sé userebbe `SPY` come
    default, e un'attivazione senza ticker avrebbe avviato SPY (difetto
    trovato dal test e corretto).
19. **501 solo per il controllo del processo.** Fuori da Linux `activate` e
    `deactivate` rispondono 501; le letture (stato, segnali, statistiche,
    barre) restano disponibili, con `process.supported = false`.
20. **Stesso ticker, altro intervallo.** Senza `replace` è ammesso: il
    runner viene riavviato con il nuovo intervallo (il 409 riguarda solo un
    ticker diverso, come da specifica).
21. **Arresto e adozione.** SIGTERM al gruppo di processi del runner (ha la
    propria sessione), attesa fino a 30 s, poi SIGKILL; un PID il cui
    `/proc/<pid>/cmdline` non contiene `agent.daemon` e `--sniper` (o che è
    uno zombie) non è il runner e non viene mai segnalato. Allo startup del
    backend `adopt()` adotta un runner vivo o registra `crashed` e pulisce
    il pidfile orfano; il backend non avvia né ferma il runner da solo.
22. **Taratura S0 non bloccante nel runner.** Prima, se all'avvio mancavano
    i dati (Yahoo irraggiungibile), `serve()` usciva subito con un errore.
    Ora l'errore è registrato nel log, il processo resta vivo (stato e
    segnali disponibili) e la taratura si ritenta al passo dei book
    successivo, che nel frattempo resta un no-op `no_calibration`, come già
    previsto da `run_step`. Le decisioni dei book non cambiano.
23. **Frontend: stato iniziale del pannello.** Il ticker del pannello parte
    da quello attivo (se il runner è acceso), altrimenti dal ticker globale
    della sessione; una volta modificato dall'utente non viene più
    sovrascritto dal polling. Con un ticker diverso da quello attivo compare
    «Passa a T» (`replace = true`): il 409 non arriva mai all'utente per un
    cambio voluto.
24. **Polling come catena di `setTimeout`.** Ogni giro ricalcola il periodo
    dallo stato appena letto (15 s acceso, 60 s spento o interrotto); con la
    scheda nascosta la catena si ferma e riparte con un caricamento immediato
    al ritorno. Attivazione e disattivazione riavviano la catena, così il
    nuovo periodo vale subito.
25. **ESLint.** `yarn eslint src/` non parte nel repository (ESLint 9 senza
    `eslint.config.js`, preesistente); il controllo effettivo è quello di
    `craco build` (react-app + react-hooks), che compila senza warning.
26. **Supervisor: attesa dell'`execve` all'avvio.** `Popen` ritorna quando la
    pipe close-on-exec si chiude, ma prima che il kernel pubblichi il nuovo
    argv: subito dopo, `/proc/<pid>/cmdline` è spesso vuota (misurato: 628
    avvii su 1500 a macchina scarica, 1185 su 1500 sotto carico). `start()`
    poteva quindi rispondere «crashed» per un runner sano, e uno `stop()`
    immediato non avrebbe inviato il segnale (`_signal` rifiuta un PID che
    non è riconosciuto come runner). È emerso come fallimento intermittente
    di `test_orphan_pidfile_is_cleaned_and_recorded_as_crashed` nella suite
    completa sotto carico. Ora `start()` attende, al massimo
    `EXEC_GRACE_S = 2 s`, che il figlio sia riconoscibile oppure sia uscito.
    Il test di regressione simula tre letture vuote di `cmdline`: senza la
    correzione fallisce con «crashed».
