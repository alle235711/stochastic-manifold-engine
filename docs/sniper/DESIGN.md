# Intraday Sniper (book ombra S) — Design, Fase 0

Stato: **bozza da approvare** (STOP di Fase 0). Nessun codice scritto oltre a
questo documento. Branch `feature/intraday-sniper` (da `claude/elfo-dss-v2`
@ `4a7403a`), nessun push.

Sistema di supporto alle decisioni su portafogli **simulati**: nessun ordine
reale, nessun import di `ib_insync` o `execution.PaperBroker`.

---

## 0. Sintesi

Un processo separato (`python -m agent.daemon --sniper TICKER`) che, a ogni
barra chiusa da 15 minuti di una seduta NYSE, calcola un payload anonimo di
feature non stazionarie (CWT di Morlet sul target, quantum dynamics sul
basket target + peers) e fa decidere tre book simulati da 10.000 USD:

| Book | Chi decide | Quando gira |
|---|---|---|
| `BH:<T>` | nessuno: long all'Open delle 09:30, flat a `flat_at` | sempre |
| `S0:<T>` | regola deterministica sul payload (§6) | sempre |
| `S:<T>`  | `elfo-qwen2.5-14b` sul payload (§7) | solo in modalità piena, con il tunnel attivo |

L'EOD v2 resta intatto: configurazione, protocollo, database e moduli v2 non
vengono toccati (§15).

Numeri misurati in Fase 0 su questo portatile (i5-1035G1, 7,7 GB):

- **Storico yfinance 15m:** `period="60d"` restituisce **60 sedute**
  (2026-07-08 → 2026-09-30, 1.560 barre AAPL, 26 barre per seduta). Con
  `start`/`end` il limite è invece di 60 giorni di calendario (§13).
- **Calcolo per barra:** CWT 87 ms (mediana; p95 121 ms) più quantum
  dynamics 29 ms (p95 43 ms), cioè circa 0,15 s su 900 s di barra (§12).
- **Soglia di pareggio (AAPL, NAV 10.000 USD, EURUSD 1,1334):** un'andata e
  ritorno costa da 7,7 a 15,3 bps secondo l'ipotesi sullo spread. È circa
  0,5 σ di una barra da 15m (σ = 23 bps, |r| mediano = 11,6 bps) (§11).
- **Costo GPU:** circa 1,69 $ per seduta, cioè 1,7 bps del NAV al giorno.
  L'LLM deve battere S0 almeno di tanto solo per ripagare il pod (§11).

---

## 1. Ricognizione: cosa si riusa e cosa no

| File | Cosa ci serve | Uso |
|---|---|---|
| `agent/ledger.py` | `Ledger` multi-book: ordini idempotenti, fill all'Open con il cost model, rifiuto dello short, `mark_to_market`, `llm_calls`, `decisions`, `risk_events` | **riuso diretto** puntato su `agent_sniper.db` (verifica al §8) |
| `models/allocation/costs.py` | `fill_price` (Open × (1 ± spread/2 + impatto)), `commission_usd` | riuso; impatto nullo (σ_d = 0) |
| `agent/data/market_cache.py` | `fetch_with_retry`, `yf_fetcher`, `yahoo_symbol`, la regola della barra chiusa, le asserzioni di `CacheProvider.intraday` | riuso delle funzioni pubbliche per import; **mai** apertura di `market_cache.db` |
| `agent/nyse.py` | `is_session`, `session_close`, `is_early_close` | riuso |
| `agent/report.py` | `hac_mean_test`, `hac_lag` (lag ⌊4 (T/100)^(2/9)⌋, α = 0,05) | riuso per import |
| `agent/schema.py` | `schema_errors` (jsonschema Draft 2020-12) | riuso |
| `services/local_llm.py` | `default_backend()`, `LLMError`, `prompt_hash`, `generate_structured(..., timeout_s=)` | riuso; import **solo** in modalità piena |
| `agent/governor.py` | schema della validazione (fingerprint → call → schema → regole semantiche → fallback) | **non modificato**; il governor sniper è un modulo nuovo |
| `agent/pulse.py` | pattern dello store intraday (WAL, run idempotenti per `bar_end`) | solo modello di stile |
| `utils/geometry_guard.resolve_peers_safe`, `utils/align.align_closes` | basket dei peers, regola di copertura al 90% | riuso |
| `models/wavelet_transform.run_wavelet_analysis` | CWT, COI, AR(1), ridge, shock index, bande | riuso, **matematica invariata** |
| `models/quantum_dynamics.run_quantum_dynamics` | gap istantaneo, fidelity, populations | riuso, **matematica invariata** |
| `services/wavelet_service.py`, `services/quantum_dynamics_service.py` | scaricano dati giornalieri | **non riusati** (solo riferimento) |

---

## 2. Architettura

```
backend/agent/sniper/                     (tutto nuovo)
  __init__.py
  config.py        SniperConfig (pydantic strict) + load/hash di sniper_config.json
  store.py         SniperStore: tabelle proprie in agent_sniper.db (bars, fx,
                   sessions, payloads, steps, events, s0_calibration);
                   rifiuta i path v2 e PaperBroker
  data.py          download yfinance in batch, normalizzazione UTC, bar_end,
                   regola della barra chiusa, LiveBarProvider / ReplayBarProvider
                   (stessa interfaccia, asserzioni anti look-ahead)
  features.py      adattatori intraday → run_wavelet_analysis / run_quantum_dynamics
                   → payload piatto (chiavi fisse, 4 decimali, *_status)
  rules.py         regola S0 (pura) + calibrazione delle soglie (quantili)
  governor.py      governor sniper: prompt, schema strict, validazione, fallback
  books.py         il passo per barra: settlement, mark, limiti, decisioni BH/S0/S, ordini
  daemon.py        BlockingScheduler, filelock, logging, --once --at
  replay.py        replay causale (stesso step() del live, provider congelato)
  report.py        report per seduta, contrasti HAC, costi, soglia di pareggio
  calibrate.py     CLI della calibrazione S0
backend/agent/sniper_config.json          (nuovo)
backend/agent/prompts/sniper_prompt.md    (nuovo)
backend/tests/test_sniper_*.py            (nuovi)
docs/sniper/DESIGN.md, REPORT_REPLAY.md   (nuovi)
```

Modifiche a file esistenti, elenco completo:

1. `backend/agent/daemon.py`: tre argomenti nuovi (`--sniper TICKER`,
   `--no-llm`, `--at`) e un dispatch **prima** dei rami v1 e v2
   (`if args.sniper: return sniper_main(args)`, import lazy). Rami v1 e v2
   identici.
2. `.gitignore`: `backend/data/agent_sniper.db*`, `backend/data/sniper_replay/`.
3. `CLAUDE.md`: una sezione breve "Intraday Sniper" in Fase 3 (comandi, env,
   database).

Flusso di un passo:

```
 cron (barra chiusa + grace)
   │
   ▼
 BarProvider.closed_bars(now)  ── assert max(bar_end) ≤ now − grace
   │  (target + peers congelati per la seduta)
   ├─► settlement degli ordini in sospeso all'Open della barra appena chiusa (Ledger)
   ├─► mark-to-market alla Close(t) di S, S0, BH (Ledger.nav_snapshots)
   ├─► limiti duri: daily stop, budget di ordini
   ├─► features.payload(window ≤ t)  ── assert ultima barra della finestra == t
   │       ├─ run_wavelet_analysis(r_target, dt=1, params)
   │       └─ run_quantum_dynamics(R, H, L, C, labels, params)
   ├─► S0 = rules.decide(payload, stato)                       (sempre)
   ├─► S  = sniper_governor(payload anonimo, stato) → fallback  (solo modalità piena)
   └─► Ledger.place_orders(valid_for = barra t+1)  → fill al passo successivo
```

---

## 3. Decisioni S1–S10

### S1. Isolamento della configurazione
**Scelta.** `backend/agent/sniper_config.json` con il modello
`agent/sniper/config.py::SniperConfig`, strict come `agent/config.py`
(`extra="forbid"`, `frozen`, nessun default silenzioso). Il suo hash
(`sniper_config_hash`) viene registrato in ogni seduta; il report raggruppa
per hash, come le epoche v2.
**Scartate.**
- Una sezione in `agent_config_v2.json`: cambierebbe `epoch_config_hash`.
- Variabili d'ambiente: non versionate.
- La classe dentro `agent/config.py`: non cambierebbe l'hash, ma
  allargherebbe un modulo del protocollo senza motivo.

### S2. Dati intraday propri
**Scelta.** Tabella `bars` in `agent_sniper.db`.
- All'avvio della seduta, backfill con `period="60d"` se mancano le
  `lookback_sessions` necessarie.
- A ogni passo, `period="1d"` in un'unica chiamata batch (target + peers)
  tramite `fetch_with_retry` (backoff 1, 2, 4 s).
- Normalizzazione in UTC; `bar_end = min(bar_start + interval,
  session_close)`; si conservano solo le barre con
  `bar_end ≤ now − grace` (la barra in corso viene scartata).
- Le barre salvate restano. Lo storico locale cresce oltre i 60 giorni di
  Yahoo anche in `--no-llm`, e il replay potrà usarlo.

**Scartate.**
- `market_cache.db`: è dell'EOD v2, ha solo barre da 60m e non va scritto.
- Un database dati separato: un file in più senza vantaggi.

### S3. Costruzione dei rendimenti
**Scelta.** Log-rendimenti dentro la seduta, `log(C_t / C_{t−1})`. Per la
prima barra di ogni seduta si usa `log(C / O)` della barra stessa, così il
gap overnight è escluso e la griglia resta regolare (dt = 1 barra).
**Scartate.**
- Includere il gap overnight: un solo rendimento enorme ogni mattina
  domina la varianza della CWT e lo shock index, e misura un fenomeno che
  non è intraday.
- Eliminare la prima barra: rompe la regolarità della griglia.

### S4. Il cono di influenza al bordo destro (conseguenza importante)
La CWT è una trasformata **bilaterale**: al tempo t la cella (s, n) è valida
solo se `N−1−n ≥ √2·s`. Misurato su AAPL con N = 260:

| Statistica | Ultimo indice valido | Ritardo |
|---|---|---|
| `shock_index` (scale minime) | 256 / 259 | **3 barre** (45 min a 15m) |
| banda 2–8 barre | 248 | **11 barre** |
| banda 8–26 barre (1 seduta) | 225 | **34 barre** |
| ridge, punto finale | forzato alle scale minime (periodo 2,0) | il bordo non è informativo |

**Scelta.** Il payload riporta **l'ultimo valore valido fuori dal COI** di
ogni statistica locale nel tempo, con il ritardo documentato (costante, è
geometria: in barre vale uguale a 5m e a 15m). Le statistiche di finestra
(AR(1), quote di varianza mediate nel tempo, percentili) non hanno ritardo.
**Ridge "dominante a scale ≤ 1 seduta".** Si chiamano `n_ridges = 3` (param
ammesso). Si sceglie il primo ridge la cui mediana di `period_grid`
sull'ultima seduta di punti definiti sia ≤ `bars_per_session`; se nessuno
qualifica, il valore è `null`.
**Scartate.**
- Leggere i valori del bordo dentro il COI dalla matrice `power`: sono
  distorti dallo zero-padding e il modello stesso li esclude da ogni
  statistica.
- Accorciare la finestra: non elimina il bordo.

### S5. Quantum dynamics su finestra mobile
**Scelta.** A ogni barra, `run_quantum_dynamics` gira sulle ultime W = 260
righe (10 sedute) di target + peers, con questi parametri:

| Parametro | Valore | Significato |
|---|---|---|
| `calib_days` | 130 | prima metà della finestra |
| `cs_window` | 26 | 1 seduta |
| `T_gap` | 26 | scala temporale di 1 seduta |
| `horizons` | [4, 26] | 1 ora, 1 seduta |
| `n_track` | 4 | default |
| `h0_mode`, `normalization` | `calibration` | causali |

Lo stato riparte dal ground state all'inizio della dinamica a ogni barra.
Il risultato è deterministico e funzione pura della finestra, quindi live e
replay coincidono, ma dipende dal percorso (documentato).
**Allineamento.**
1. Il target deve avere la barra t, altrimenti `stale_bar`.
2. `align_closes(min_coverage=0.90)` sulla finestra.
3. I peers senza la barra t vengono tolti prima del `dropna`, così l'ultima
   riga resta t.
4. Con meno di 5 asset il payload riporta `qd_status = degraded`.

**Peers.** `resolve_peers_safe(target, n_peers=max_peers)`, congelati
all'avvio della seduta in `sessions.peers`. Per AAPL c'è la tabella statica
`TICKER_PEERS`: MSFT, GOOGL, AMZN, META, NVDA, TSM, AVGO, QCOM, MU, SOXX
(11 asset; copertura del 100% nei 60 giorni).
**Scartate.**
- Propagare lo stato da una barra all'altra: è più veloce, ma lo stato
  dipenderebbe dalla data di avvio, e live e replay divergerebbero.
- H0 calibrato su un giorno fisso precedente: diventa vecchio.

### S6. Tempistica d'esecuzione (onestà sul fill)
**Scelta (spec).** Decisione a `bar_end(t) + grace`, fill all'**Open della
barra t+1** ± metà spread.
L'Open di t+1 è il prezzo all'istante `bar_end(t)`, cioè *grace* minuti
**prima** che la decisione esista. Non è look-ahead informativo (la decisione
non usa quel prezzo), ma la simulazione assume latenza zero. Su AAPL a 15m
l'AR(1) dei rendimenti è +0,13, quindi l'ipotesi favorisce le regole
momentum.
**Mitigazione (solo report).** Il replay calcola una sensibilità alla
latenza: ri-prezza i fill decisionali di S e S0 all'Open della prima barra
**da 5m** che inizia dopo l'istante della decisione. È un solo download in
più per il target e non tocca i book.
**Ordini a tempo** (ingresso BH alle 09:30, flat a `flat_at`): non dipendono
da dati, quindi il fill all'Open è realistico.
**Scartate.**
- Fill all'Open di t+2: 15 minuti di ritardo, troppo pessimista.
- Barre da 1m: lo storico Yahoo è troppo corto (circa 7–30 giorni).

### S7. Contabilità: riuso del `Ledger` (verificato, compatibile)
**Verifica sul codice di `agent/ledger.py`.**

| Esigenza | Come la copre il Ledger |
|---|---|
| Ordini infragiornalieri multipli | chiave `book:as_of:ticker`, con `as_of = bar_end(t)` UTC: unica per passo |
| Validità di un ordine | `valid_for_session = bar_start(t+1)` (stringa UTC `YYYY-MM-DD HH:MM:SS`, ordine lessicografico = cronologico; la logica `valid_for_session < session` di `settle_session` / `expire_orders` funziona invariata) |
| Fill | `settle_session(book, bar_start(t+1), {T: CostInputs(open=Open(t+1), spread=s)}, eurusd, commission_eur)` al passo t+1; `fill_price` = Open × (1 ± s/2); impatto 0 (σ_d = 0; 10.000 USD contro un ADV di miliardi) |
| Cassa insufficiente | scaling intero delle buy già incluso (`_fill_buys`) |
| Long-only | la sell oltre la posizione è `REJECTED` |
| NAV per barra | `mark_to_market(book, bar_end, {T: Close})` → `nav_snapshots` (PK `book, as_of`) |
| Telemetria | `llm_calls`, `decisions`, `risk_events`, `cycles` riusati con `as_of = bar_end` |
| Invariante NAV = cassa + posizioni, costi addebitati | `_apply` scala cassa e commissione; `state_hash` per il determinismo |

Book per ticker (`S:AAPL`, `S0:AAPL`, `BH:AAPL`), quindi più ticker
convivono nello stesso database.
**Limite accettato.** `allow_short` è validato come `Literal[False]` in
questa versione: il Ledger non fa short, e con `false` SELL equivale a
chiudere a FLAT, come da spec.
**Scartata.** Uno store dedicato: duplicherebbe la contabilità già testata.
Resta l'opzione se in futuro servirà lo short.

### S8. Modello dei costi
- **Commissione.** `commission_eur` (2,95) × EURUSD. Il cambio è l'ultima
  chiusura giornaliera **strettamente precedente** alla seduta, nella tabella
  `fx` (causale; la v2 usa la chiusura del giorno del fill, che a metà seduta
  non è nota). Senza cambio, gli ordini della seduta sono `REJECTED`
  (regola del Ledger).
- **Spread.** Se `spread_bps` è valorizzato, si usa quello. Se è `null`, si
  usa lo **Corwin–Schultz mediano** delle barre intraday del target nella
  finestra di lookback, congelato all'avvio della seduta, con pavimento
  `spread_floor_bps` (1 bp).
- **Misure su AAPL 15m:** CS mediano 5,4 bps, medio 8,6 bps. Per una
  mega-cap è probabilmente una **sovrastima**: lo spread quotato è circa
  1 bp, mentre CS su barre corte cattura anche la volatilità. Il default
  resta quindi conservativo, e il report mostra il pareggio anche a 1 e
  2 bps (§11). **Da approvare.**

### S9. Il book S con l'LLM
- **Chiamate.** Una per barra decisionale (24 per seduta a 15m), con
  temperatura 0, `seed` 20260928, `max_tokens` 150, `timeout_s` 120.
  `num_ctx` resta quello di `default_backend()` (8192): fingerprint invariato.
- **Fingerprint e preload.** `preload()` una volta per seduta. Il
  fingerprint viene letto a ogni passo (due GET locali) e registrato nella
  telemetria della chiamata. Con `pinned_fingerprint: null` è solo
  registrato e il report separa i risultati per fingerprint; se valorizzato,
  una differenza produce il fallback `fingerprint_mismatch`.
- **Nessun tentativo di riparazione.** Un output non valido produce subito
  il fallback (§7). Scartato: una riparazione come in `run_governor_v2`, che
  raddoppia la latenza peggiore; con 24 chiamate per seduta un fallback
  costa poco.
- **Semantica di `action`: posizione obiettivo.**

  | action | allow_short = false | allow_short = true (non supportato) |
  |---|---|---|
  | BUY | LONG | LONG |
  | SELL | FLAT | — |
  | FLAT | FLAT | FLAT |

  Mantenere la posizione equivale a ripetere l'obiettivo corrente: non serve
  una HOLD, e ogni risposta è idempotente.
- **Scartate.**
  - Mostrare all'LLM la decisione di S0: contaminerebbe il contrasto S − S0.
  - Chiamare l'LLM solo sugli eventi: il pod si paga a ore, quindi non c'è
    risparmio.

### S10. Processo e scheduling
- **Processo.** `python -m agent.daemon --sniper TICKER [--no-llm]`
  inoltra a `agent.sniper.daemon.main` prima di qualsiasi codice v1/v2.
  Esiste anche l'entry point diretto `python -m agent.sniper.daemon`.
- **Scheduler.** Un `BlockingScheduler` proprio (`timezone` NY) con
  `CronTrigger(day_of_week="mon-fri", hour="9-16",
  minute="3,18,33,48")` per 15m (per 5m: `"3-58/5"`), con
  `max_instances=1`, `coalesce=True` e `misfire_grace_time = 60 s`. Il job
  ricava `bar_end` da `now − grace`, controlla `is_session` e lavora solo
  nella finestra della seduta.
- **Isolamento.** Filelock `agent_sniper.db.<TICKER>.lock`; log
  `.logs/agent_sniper.log` (cartella già ignorata da git).
- **Nessun LLM dopo le 16:00 NY.** Guardia esplicita: dopo `session_close`
  il passo non chiama l'LLM.
- **Garanzia `--no-llm`.** `services.local_llm` e `openai` non vengono mai
  importati; test con `sys.modules`.
- **Scartate.**
  - Un job dentro il daemon `--v2`: condividerebbe processo e thread con
    l'EOD, violando la neutralità.
  - Un quinto scheduler in `server.py`: va contro l'architettura del
    progetto.

---

## 4. Timeline di una seduta (15m, seduta regolare)

Barra k = [09:30 + 15k, 09:45 + 15k] NY, con k = 0…25. Il passo k gira a
`bar_end(k) + 3 min`.

| Passo | Ora NY | Azioni |
|---|---|---|
| 0 | 09:48 | Congela peers, spread e cambio. **BH**: ordine a tempo eseguito all'Open(barra 0) = 09:30. Mark alla Close(0). **S0/S**: prima decisione → ordine per l'Open(barra 1) |
| 1…23 | 10:03…15:33 | Settlement degli ordini del passo k−1 all'Open(k), mark alla Close(k), limiti, decisione k → ordine per l'Open(k+1). Ultima decisione al passo 23 (`bar_end` 15:30 = fine di `decision_window`) |
| 24 | 15:48 | Settlement della decisione 23 all'Open(15:30), mark. **Nessuna decisione.** Ordini FLAT a tempo per tutti i book, validi per la barra 25 (Open 15:45 = `flat_at`) |
| 25 | 16:03 | Settlement dei FLAT all'Open(15:45), mark (NAV = cassa), `assert` posizioni nulle, riepilogo della seduta. Nessuna chiamata LLM |

- **Chiusure anticipate** (13:00): gli orari sono **offset dalla chiusura
  della seduta**, quindi `decision_end = close − 30 min` e
  `flat_at = close − 15 min`. Nella configurazione restano scritti come
  09:45 / 15:30 / 15:45 per le sedute regolari.
- **Barra mancante o in ritardo.** Se al passo k la barra k del target non
  c'è, si registra l'evento `stale_bar` e non si decide. Gli ordini in
  sospeso si regolano al primo passo in cui la loro barra è disponibile, con
  l'Open corretto: la simulazione può regolare in ritardo. Se la barra non
  arriva mai entro fine seduta, l'ordine scade (`no_bar`).
- **Passo in ritardo.** Se `now − bar_end > grace + max_decision_delay_s`
  (default 300 s), si registra `late_step` e non si decide.
- **Posizione residua a fine seduta** (crash del processo): al riavvio, o al
  passo 25 se manca l'Open(25), il flat viene regolato **a posteriori** con
  il prezzo storico della barra `flat_at` (evento `late_flat`). La regola
  "nessun overnight" vale quindi anche dopo un crash.

**Limiti duri** (S e S0; **non** BH, che resta un benchmark puro):

- **`daily_stop_pct`.** Se il NAV marcato alla Close(t) scende sotto
  NAV(inizio seduta) × (1 − 2%), parte un FLAT forzato per la barra t+1 e il
  book resta bloccato fino a fine seduta (`daily_stop`).
- **`max_trades_per_session = 6`** (ordini). Un ingresso è accettato solo se
  `ordini_eseguiti + 2 ≤ 6`, perché ogni ingresso **riserva la sua uscita**.
  Le uscite non sono mai bloccate. Quindi gli ordini per seduta sono
  ≤ 6, flat finale compreso (`limit_trades` quando un ingresso viene
  rifiutato).

**Dimensionamento.** `qty = ⌊position_frac × NAV_t / Close_t⌋` azioni
intere. Se all'Open la cassa non basta, la buy viene ridotta dal Ledger.

---

## 5. Payload (schema fisso)

- Dizionario piatto con **chiavi in ordine fisso**, valori arrotondati a 4
  decimali e `null` se non definiti.
- Se un modello è degradato, `*_status = "degraded"` e **tutte** le sue
  chiavi sono `null`: mai valori inventati.
- Hash SHA-256 del JSON canonico salvato in `payloads`.
- Tutto è normalizzato: z-score, rapporti, percentili, frazioni. Nessun
  prezzo, ticker o data.

| Chiave | Unità / definizione | Ritardo |
|---|---|---|
| `st_position` | `FLAT` / `LONG` (stato del book che riceve il payload) | — |
| `st_session_frac` | frazione trascorsa della finestra decisionale, [0, 1] | — |
| `st_orders_left` | ordini discrezionali ancora disponibili | — |
| `st_pnl_vs_stop` | rendimento della seduta del book / `daily_stop_pct` (−1 = stop) | — |
| `px_ret_z1` | ultimo rendimento di barra / σ_bar | 0 |
| `px_ret_z4` | rendimento delle ultime 4 barre / (2 σ_bar) | 0 |
| `px_sess_z` | log(Close_t / Open_09:30) / (σ_bar √(k+1)) | 0 |
| `px_cost_sigma` | costo di andata e ritorno / σ_bar | — |
| `wv_status` | `ok` / `degraded` | — |
| `wv_ar1` | α AR(1) dei rendimenti di barra (diagnostica CWT) | finestra |
| `wv_ridge_period_rel` | periodo del ridge dominante ≤ 1 seduta / barre per seduta | ≈ 1 seduta (mediana) |
| `wv_ridge_power_rel` | mediana di P / soglia95 AR(1) sui punti del ridge dell'ultima seduta | idem |
| `wv_ridge_sig95_frac` | frazione di quei punti significativa al 95% contro AR(1) | idem |
| `wv_shock_pctile` | percentile dell'ultima intensità di shock valida nella finestra | 3 barre |
| `wv_shock_frac` | frazione di scale valide significative al 95% in quell'istante | 3 barre |
| `wv_b28_z` | z robusto (mediana/MAD) della varianza della banda 2–8 barre | 11 barre |
| `wv_short_share` | varianza media banda 2–8 / (banda 2–8 + banda 8–`bps`) sui tempi validi comuni | finestra |
| `qd_status` | `ok` / `degraded` | — |
| `qd_n_assets` | numero di asset allineati (conteggio, non nomi) | — |
| `qd_gap_rel` | gap istantaneo E1 − E0 ora / mediana sulla finestra di dinamica | 0 |
| `qd_gap_min_rel` | gap minimo della finestra / mediana | finestra |
| `qd_gap_pctile` | percentile del gap corrente nella finestra di dinamica | 0 |
| `qd_fidelity` | fidelity con il ground state istantaneo, [0, 1] | 0 |
| `qd_fidelity_d4` | variazione della fidelity in 4 barre | 0 |
| `qd_pop_rel` | popolazione del vertice del target × N_v (1 = quota uniforme) | 0 |
| `qd_pop_d4` | variazione di `qd_pop_rel` in 4 barre | 0 |
| `qd_pr_rel` | participation ratio / N_v | 0 |

Note sul payload:
- σ_bar è la deviazione standard dei rendimenti di barra della finestra
  (S3).
- La CWT usa `bands = [(2, 8), (8, bps)]` in barre, con `bps` = barre per
  seduta: 26 a 15m, 78 a 5m. La banda `2-8` è obbligatoria perché lo shock
  index la usa.
- Se il target è fuso con un altro asset (contrazione δ), `qd_pop_rel` è
  quella del vertice che lo contiene (documentato).
- Diagnostica salvata ma **non** inviata all'LLM: i ritardi COI, i warning
  dei modelli, `compute_ms`, `n_bars`, σ_bar in bps e lo spread.

---

## 6. Regola S0 (proposta, da approvare)

### 6.1 Regola A (raccomandata): filtro di regime long-only

È "BH con interruttore di rischio". Usa i modelli come contesto di rischio,
che è il ruolo validato in questo repository (CLAUDE.md: le famiglie di
segnali validate sono "noise or non-alpha" e vanno usate come contesto).

```
SHOCK_t = wv_status == ok  and  wv_shock_pctile ≥ θ_shock
GAP_t   = qd_status == ok  and  qd_gap_pctile   ≤ θ_gap
RISK_t  = SHOCK_t or GAP_t

primo passo della seduta : LONG se not RISK_t, altrimenti FLAT
LONG  e RISK_t                         → FLAT   (uscita immediata)
FLAT  e not RISK_t e not RISK_{t−1}    → LONG   (conferma su 2 barre: isteresi contro il churn)
altrimenti                             → invariato
```

- Un modello degradato spegne il proprio flag. Con entrambi degradati, S0 si
  comporta come BH dalle 09:45.
- `reason_code` di S0 (nella tabella `decisions`): `RISK_SHOCK`,
  `RISK_GAP`, `RISK_CLEAR`, `NO_CHANGE`.
- S0 − BH misura **il valore del filtro di rischio** dei modelli non
  stazionari al netto dei costi.

### 6.2 Regola B (alternativa): momentum con lo stesso filtro

```
LONG se px_sess_z ≥ θ_in (q70) e not RISK_t;   FLAT se px_sess_z ≤ θ_out (q50) o RISK_t
```

Non la raccomando: introduce una scommessa direzionale che in questo
codebase non ha supporto a priori, e fa più operazioni, quindi paga più
costi.

### 6.3 Calibrazione delle soglie (mai sui dati di valutazione)

- **Solo quantili delle distribuzioni delle feature**, mai ottimizzazione sul
  P&L: θ_shock = q90 di `wv_shock_pctile` e θ_gap = q10 di `qd_gap_pctile`
  sulle barre decisionali della finestra di calibrazione.
- **Replay sull'intero storico disponibile:**

  | Sedute | Ruolo |
  |---|---|
  | 1–10 | riscaldamento (lookback) |
  | 11–25 | **calibrazione S0** (15 sedute × 24 barre = 360 osservazioni) |
  | 26–60 | **valutazione** (35 sedute) |

  BH, S0 e S girano anche nelle sedute di calibrazione, ma il report le
  esclude dalle statistiche e le etichetta come tali.
- **Live.** Al primo avvio per un ticker, `agent.sniper.calibrate` calibra
  sulle 15 sedute che precedono la prima seduta live (dati Yahoo a 60
  sedute), poi **congela** il risultato (`s0_calibration`, con versione).
  Una nuova calibrazione si fa solo da CLI e apre una nuova "versione S0",
  riportata separatamente.

---

## 7. Book S: prompt, schema, validazione, fallback

**Prompt** (`agent/prompts/sniper_prompt.md`), stile dei prompt v2 e in
inglese:
- Sezione statica: ruolo su portafoglio simulato, divieto di usare
  conoscenze su società o date, dizionario delle chiavi in una riga
  ciascuna, semantica delle azioni, costo espresso in σ.
- Sezione dinamica: il payload come righe `chiave: valore`.

| Parte | Token stimati |
|---|---|
| Testo statico | circa 450 |
| Payload (27 chiavi) | circa 280 |
| **Totale** | **circa 750** (< 1.000 richiesti) |

Il guard di `local_llm` (caratteri / 3 ≤ 0,6 × 8192) resta lontano.

**Schema strict** (passato a `generate_structured` con `strict: true`):

```json
{"type": "object", "additionalProperties": false,
 "required": ["action", "reason_code", "evidence"],
 "properties": {
   "action": {"enum": ["BUY", "SELL", "FLAT"]},
   "reason_code": {"enum": ["MOMENTUM_UP", "MOMENTUM_DOWN", "MEAN_REVERSION",
                            "SHOCK_RISK", "REGIME_TRANSITION", "COHERENT_CYCLE",
                            "COST_NOT_COVERED", "WEAK_EVIDENCE"]},
   "evidence": {"type": "array", "maxItems": 3, "uniqueItems": true,
                "items": {"enum": ["<le 27 chiavi del payload>"]}}}}
```

**Validazione**, come in `governor.py`:
1. JSON object.
2. `schema_errors`.
3. Regole semantiche:
   - nessuna chiave di `evidence` può avere valore `null` nel payload;
   - BUY non è ammesso quando gli ingressi sono bloccati (stop o budget);
     lo si registra come violazione, non come scelta.

**Fallback** (`llm_fallback`, motivo in `risk_events.subject`): `unavailable`
(fingerprint o preload falliti), `LLMUnavailable` (timeout o connessione),
`ContextTooLarge`, `LLMTruncated`, `invalid_output`, `fingerprint_mismatch`,
`after_close`.
- Effetto del fallback: S **mantiene la posizione corrente** (nessun
  ordine), e il flat di fine seduta resta garantito (§4).
- **Telemetria** (`llm_calls`): hash del file prompt e dei messaggi, testo
  grezzo, `parsed`, `valid`, `violations`, `latency_s`, `prompt_tokens`,
  `completion_tokens`, `finish_reason`, fingerprint osservato e `options`.

---

## 8. Database `backend/data/agent_sniper.db` (env `AGENT_SNIPER_DB`)

SQLite WAL, `busy_timeout` dalla configurazione. Lo store rifiuta
`paper_broker.db` (come il Ledger) **e** i path del v2: `agent_ledger_v2.db`,
`market_cache.db`, `agent_intraday.db`, `agent_features_v2.db`,
`agent_compute_cache.db`.

Tabelle del **Ledger** (schema invariato): `books`, `positions`, `orders`,
`fills`, `nav_snapshots`, `cycles`, `llm_calls`, `decisions`, `risk_events`,
`control`, `epochs`, `features`, `heartbeat` e le tabelle v2 vuote.

Tabelle **sniper** (nuove, nello stesso file):

```sql
bars (ticker, interval, bar_start, bar_end, open, high, low, close, volume,
      PRIMARY KEY (ticker, interval, bar_start))          -- UTC 'YYYY-MM-DD HH:MM:SS'
fx (date PRIMARY KEY, rate)                               -- EURUSD daily close
sessions (session, ticker, mode, interval, peers, peers_hash, spread,
          eurusd, config_hash, prompt_hash, s0_version, status, detail,
          PRIMARY KEY (session, ticker))                  -- mode: no_llm | full
payloads (ticker, bar_end, session, payload, payload_hash, diagnostics,
          compute_ms, PRIMARY KEY (ticker, bar_end))
steps (ticker, bar_end, session, run_utc, delay_s, status, detail,
       PRIMARY KEY (ticker, bar_end))                     -- idempotenza del passo
events (ticker, bar_end, book, kind, detail,
        PRIMARY KEY (ticker, bar_end, book, kind))        -- stale_bar, late_step, ...
s0_calibration (version PRIMARY KEY, ticker, interval, window_from,
                window_to, n_obs, rule, thresholds, created_utc)
```

- **Replay.** Database per esecuzione in
  `backend/data/sniper_replay/<ticker>_<from>_<to>_<backend>.db`, con le
  barre congelate copiate dentro e l'hash del contenuto registrato.
- **Live.** Il database live non viene mai toccato dal replay.

---

## 9. CLI (da `backend/`)

```bash
../venv/bin/python -m agent.daemon --sniper AAPL --no-llm          # portatile, ogni giorno
../venv/bin/python -m agent.daemon --sniper AAPL                   # modalità piena (tunnel SSH su 127.0.0.1:11434)
../venv/bin/python -m agent.daemon --sniper AAPL --once --at "2026-09-30 11:03" [--no-llm]
../venv/bin/python -m agent.sniper.calibrate --ticker AAPL [--from D --to D]
../venv/bin/python -m agent.sniper.replay --ticker AAPL --from 2026-07-08 --to 2026-09-30 --backend none|ollama
../venv/bin/python -m agent.sniper.report --db data/sniper_replay/<run>.db [--out DIR]
```

- **Modalità piena.** All'avvio della seduta viene verificato il tunnel
  (`fingerprint()` con connect timeout 2 s). Se non risponde, la seduta è
  `mode = no_llm` per S: nessuna riga di S, evento `llm_unavailable`, e si
  riprova al passo successivo.
- **Tunnel che cade a metà seduta.** Fallback barra per barra.
- **`--once --at`.** Esegue il passo della barra con
  `bar_end ≤ at − grace`, con la stessa asserzione anti look-ahead del
  replay.

---

## 10. Report (`agent.sniper.report`)

- **Rendimento netto per seduta.** Per ogni book:
  NAV(fine seduta) / NAV(fine seduta precedente) − 1.
- **Contrasti con test HAC unilaterale.** H1: E[d] > 0, α = 0,05, lag
  ⌊4 (T/100)^(2/9)⌋; si riusa `agent.report.hac_mean_test`.

  | Contrasto | Cosa misura | Sedute incluse |
  |---|---|---|
  | **S − S0** | contributo dell'LLM | solo sedute di valutazione con S in modalità piena; le barre in fallback contano come decisioni di S |
  | **S0 − BH** | valore del filtro di rischio | sedute di valutazione |

- **Per ogni book:** turnover (Σ|nozionale eseguito| / NAV per seduta),
  costi totali (commissioni + `slippage_usd`), numero di operazioni, hit
  rate (andate e ritorno con P&L netto > 0), Sharpe e max drawdown sulla
  serie delle sedute.
- **Soglia di pareggio con i parametri correnti:**
  `(2·commissione_USD + spread·nozionale) / nozionale`, in bps, in unità di
  σ_bar e rispetto al |r| mediano di barra. Più la riga **GPU**:
  `usd_per_hour × ore_pod / NAV` per seduta.
- **Sensibilità alla latenza** (S6) e numero di sedute necessario a
  rilevare la differenza osservata (MDE a 80% di potenza).
- **Output:** markdown, json e csv dei NAV per barra.

---

## 11. Costi e soglia di pareggio (numeri di oggi)

AAPL, NAV 10.000 USD, `position_frac` 1, commissione 2,95 EUR × 1,1334 =
**3,34 USD per ordine** (3,34 bps del nozionale).

| Spread ipotizzato | Commissioni A/R | Spread A/R | **Pareggio per operazione** | in σ_bar (23,1 bps) |
|---|---|---|---|---|
| 1 bp (quotato tipico) | 6,69 | 1,0 | **7,7 bps** | 0,33 |
| 2 bps | 6,69 | 2,0 | **8,7 bps** | 0,38 |
| CS mediano 15m (default proposto) | 6,69 | 5,4 | **12,1 bps** | 0,52 |
| CS medio 15m | 6,69 | 8,6 | **15,3 bps** | 0,66 |

- Il |r| mediano di una barra da 15m è 11,6 bps. **Ogni andata e ritorno
  deve guadagnare circa una barra mediana intera solo per andare in pari.**
  Con 3 andate e ritorno per seduta, S paga 25–45 bps al giorno.
- **BH** paga 2 ordini per seduta, cioè circa 8–15 bps al giorno. Nelle 60
  sedute osservate, il rendimento medio da 09:30 a 15:45 è +25,8 bps
  (σ 121 bps).
- **GPU (pod a 0,25 $/h).** Finestra 09:15–16:00 NY = 6,75 h (riscaldamento
  del pod e del modello più la seduta):

  | Orizzonte | Costo | In bps di NAV |
  |---|---|---|
  | Per seduta | 1,69 $ | 1,7 |
  | Per mese (21 sedute) | circa 35 $ | — |
  | Per anno | circa 425 $ | 4,3% del NAV |

  Il calcolo effettivo è circa 24 chiamate × 1–3 s = 1 minuto per seduta:
  il pod resta inattivo per oltre il 99% del tempo, ma spegnerlo tra una
  barra e l'altra non è pratico (avvio a freddo del 14B). Un replay
  `--backend ollama` su 35 sedute vale circa 840 chiamate, cioè circa
  1 h di pod (circa 0,25 $).
- **Latenza LLM su GPU.** Stimata in 1–3 s per chiamata (circa 750 token di
  prompt, circa 40 di output). **Non misurata:** in questa sessione il pod
  non è raggiungibile. Il timeout di 120 s è comunque molto sotto la barra.

---

## 12. Tempi di calcolo per barra (misurati)

Dati reali AAPL + 10 peers, 15m, finestra N = 260, 40 barre consecutive, su
questo portatile (i5-1035G1, 8 thread, 7,7 GB):

| Passo | Mediana | p95 | Max |
|---|---|---|---|
| `run_wavelet_analysis` (J = 45 scale, 3 ridge) | 87 ms | 121 ms | 163 ms |
| `run_quantum_dynamics` (11 asset, T_dyn = 130) | 29 ms | 43 ms | 60 ms |
| Download batch yfinance `period="1d"`, 11 ticker | ≈ 1–3 s (rete, stima) | | |

Totale senza rete: circa 0,15 s su 900 s di barra (0,02%). A 5m
(N = 780): CWT 0,32 s su 300 s di barra. Il replay `--backend none` di 50
sedute × 24 passi costa circa 3 minuti di CPU. La memoria è trascurabile
(payload dei modelli di circa 180 kB + 100 kB per passo, non conservati).

---

## 13. Profondità dello storico yfinance (verificata il 2026-10-01)

| Richiesta | Risultato |
|---|---|
| `period="60d"`, 15m | 1.560 barre, **60 sedute** (2026-07-08 → 2026-09-30), 26 barre per seduta, prima barra 09:30, ultima 15:45 |
| `period="60d"`, 5m | 4.680 barre, stesse 60 sedute, 78 barre per seduta |
| `start=2026-07-08, end=2026-07-15`, 15m | **errore**: *"The requested range must be within the last 60 days"* |
| `start=2026-08-04, end=2026-08-08`, 15m | 104 barre (OK) |

**Conseguenza.** Il backfill usa **`period="60d"`**, che restituisce 60
sedute di borsa: con `start`/`end` se ne otterrebbero solo circa 41, perché
il limite è in giorni di calendario. Il replay copre circa 60 sedute:
10 di riscaldamento, 15 di calibrazione e **35 di valutazione**. Lo storico
locale (S2) cresce poi di una seduta al giorno.

---

## 14. Piano dei test (pytest, senza rete e senza Ollama)

Dati sintetici deterministici: generatore di barre 15m a seed fisso per 11
ticker su sedute NYSE vere (compresa una chiusura anticipata), fetcher
iniettato, FX fisso.

| File | Test |
|---|---|
| `test_sniper_neutrality.py` | `epoch_config_hash(load_config_v2())` = `4a1ace25692e…` prima e dopo un replay sniper sintetico; SHA-256 invariati di `agent_config_v2.json`, `elfo_protocol_v3.json`, `cycle_v2.py`, `governor.py`, `prompts/elfo_*_v2.md`; per i database v2 la prova è la spia su `sqlite3.connect`: lo sniper apre solo path in `tmp_path` (il confronto degli hash dei file `.db` sarebbe fragile, perché il daemon v2 può scriverci in parallelo, per esempio con l'heartbeat); lo store rifiuta i path v2 e PaperBroker |
| `test_sniper_data.py` | regola della barra chiusa (barra in corso scartata), `bar_end` nelle chiusure anticipate, normalizzazione UTC, `stale_bar` con la barra mancante, `ReplayBarProvider` che solleva `AssertionError` se riceve una richiesta oltre `now − grace`, idempotenza dell'upsert |
| `test_sniper_features.py` | **nessun look-ahead**: payload(t) identico se si aggiungono barre successive a t; l'ultima barra della finestra è t; chiavi fisse e in ordine; arrotondamento a 4 decimali; `*_status = degraded` con chiavi `null` (N < 128, meno di 5 asset); determinismo (due run → stesso hash); ritardi COI attesi (3 / 11 / 34) |
| `test_sniper_books.py` | NAV = cassa + posizioni a ogni barra; commissione addebitata a ogni fill; fill = Open(t+1) × (1 ± s/2); flat all'Open di `flat_at` e posizioni nulle a fine seduta; budget di 6 ordini (ingresso rifiutato se non c'è posto per l'uscita); daily stop che forza il FLAT e blocca il book; BH long all'Open delle 09:30; settlement in ritardo; `late_flat` dopo un "crash"; determinismo di S0 (stesso `state_hash`) |
| `test_sniper_rules.py` | regola S0 su payload costruiti a mano (isteresi, flag degradati, primo passo); calibrazione = quantili e mai un input di P&L; finestra di calibrazione disgiunta dalla valutazione |
| `test_sniper_governor.py` | backend mock: timeout, errore di connessione, JSON non valido, schema violato (azione fuori enum, più di 3 evidenze, chiave inesistente), evidenza `null`, `fingerprint_mismatch`, chiamata dopo le 16:00. In tutti i casi: posizione mantenuta, `llm_fallback` registrato, flat a fine seduta; caso valido: ordine coerente con l'azione; telemetria completa |
| `test_sniper_prompt.py` | **anonimato**: il prompt renderizzato non contiene il ticker, i peers, date (`20\d\d-`), orari (`\d\d:\d\d`) né alcun prezzo OHLC delle barre di input (formattato a 2–4 decimali); token stimati < 1.000; hash del prompt stabile |
| `test_sniper_cli.py` | `--no-llm`: dopo un passo `--once --at`, `services.local_llm` e `openai` non sono in `sys.modules` e il costruttore del backend (patchato) non è chiamato; `agent.daemon --v2` non è influenzato dal parsing dei nuovi argomenti; replay `--backend none` su dati sintetici con report generato |

In Fase 3: suite backend completa con
`--continue-on-collection-errors`, ammessi solo i 6 problemi noti (5 failed
più 1 errore di collection: `test_dislocation_hunter` ×4, `test_markov_backtest`
×1, `test_quant_api`), più `test_frozen_protocol_matches_the_artefacts`.
Un baseline sul branch di partenza è in corso in background.

---

## 15. Neutralità EOD: come è garantita

1. **Nessun file v2 toccato.** Non vengono modificati
   `agent_config_v2.json`, `elfo_protocol_v3.json`, `cycle_v2.py`,
   `governor.py` (nemmeno in aggiunta), `prompts/elfo_*_v2.md`, né i
   database v2.
2. **Unico file `agent/` modificato:** `daemon.py`, solo in `main()`, con un
   dispatch anticipato.
3. **Configurazione propria** (S1), quindi `epoch_config_hash` è invariato
   per costruzione. È verificato in test e in Fase 3.
4. **Processo, scheduler, filelock e database separati.** Lo store rifiuta
   i path v2.
5. **Nessuna risorsa condivisa a runtime.** Le import da moduli v2
   (`ledger`, `costs`, `nyse`, `report`, `schema`, `market_cache`) sono
   in sola lettura di funzioni pure o classi istanziate su path propri.
   L'unica risorsa comune è il server Ollama, che il daemon v2 usa alle
   17:30 NY, dopo la chiusura, mentre lo sniper non chiama dopo le 16:00.

---

## 16. Rischi e limiti noti

- **Potenza statistica bassa.** 35 sedute di valutazione con σ della
  differenza giornaliera stimata a 50–60 bps danno un errore standard di
  circa 10 bps per seduta. L'effetto minimo rilevabile (80%, unilaterale
  5%) è di circa 25 bps per seduta. **Il replay è descrittivo, non
  confermativo.** Il test vero è il forward live, che accumula sedute.
- **Fill a latenza zero** (S6): ottimista. Quantificato con la sensibilità
  a 5m.
- **Ritardi COI** (S4): le feature wavelet "correnti" hanno 3–11 barre di
  età; è un limite strutturale della CWT bilaterale.
- **Peers dinamici.** Per ticker fuori da `TICKER_PEERS`, la risoluzione
  usa i suggerimenti Yahoo di oggi anche nel replay: è un look-ahead lieve
  di selezione, documentato. Per AAPL la tabella è statica.
- **Basi di prezzo.** Le barre intraday non sono riaggiustate a posteriori;
  usando solo rendimenti dentro la seduta, i dividendi overnight non
  entrano.
- **Spread CS** probabilmente sovrastimato per le mega-cap (S8).
- **Fingerprint sul pod.** La versione di Ollama sul pod può differire da
  quella locale; per questo il fingerprint è registrato e non vincolante di
  default.

---

## 17. Punti da approvare prima della Fase 1

1. **Regola S0:** A (filtro di regime, raccomandata) o B (momentum con
   filtro).
2. **Spread di default:** CS mediano intraday con pavimento di 1 bp
   (conservativo, raccomandato) oppure `spread_bps` fisso (per esempio 2).
3. **Split del replay:** 10 sedute di riscaldamento, 15 di calibrazione e
   35 di valutazione; quantili q90 (shock) e q10 (gap); conferma di
   rientro su 2 barre.
4. **Fill:** Open(t+1) come da spec, più la sensibilità alla latenza a 5m
   solo nel report (raccomandato).
5. **LLM:** nessun tentativo di riparazione; fingerprint solo registrato
   (`pinned_fingerprint: null`).
6. **Limiti:** BH escluso da daily stop e budget di ordini; il budget di 6
   ordini comprende il flat finale (ogni ingresso riserva la sua uscita).
7. **Payload:** le 27 chiavi del §5, comprese le 4 di prezzo normalizzato e
   le 4 di stato. Senza le chiavi `px_*` né S0 né l'LLM avrebbero
   un'informazione direzionale: le feature wavelet e QD non hanno segno.

---

## 18. Addendum post-approvazione (2026-10-01): cosa è cambiato

Le decisioni vincolanti dell'approvazione e le scelte d'implementazione
che modificano i paragrafi precedenti. Dove c'è conflitto, vale questo
addendum.

| Tema | Fase 0 (sopra) | Implementato |
|---|---|---|
| Regola S0 | A o B | **A** `regime_filter_v1` (§6.1) |
| Payload | 27 chiavi, con `px_ret_z1`, `px_ret_z4`, `px_sess_z`, `st_session_frac`, `st_orders_left`, `st_pnl_vs_stop` | **26 chiavi** (sotto): nessuna feature di prezzo con segno, nessun P&L; solo `px_cost_sigma` (senza segno), `st_bars_to_close` (barre fino al flat forzato) e `st_entry_allowed`. S vede le informazioni di S0 più il proprio stato |
| Età wavelet | solo documentata | **chiavi del payload** `wv_shock_age`, `wv_b28_age`, `wv_ridge_age`, spiegate nel prompt |
| Percentile dello shock | rango dell'intensità più recente fra tutte le intensità della finestra | rango fra le intensità della finestra **ricalcolate sulle stesse scale** valide nell'istante più recente. Il replay di prova ha mostrato il bias del rango ingenuo: al bordo valgono solo 2–3 scale, contro le decine sommate all'interno, e θ_shock (q90) risultava 0,37. Con il rango sulle stesse scale, θ_shock = 0,91. Stessa potenza e stesse soglie del modello; `models/` invariato |
| Pareggi a intensità nulla | — | SHOCK richiede anche `wv_shock_frac > 0` (almeno una scala significativa al 95%). Al bordo circa il 94% delle intensità è esattamente 0, quindi il q90 del percentile può cadere dentro quella massa: nel replay il 39% dei flag di taratura scattava senza alcuna scala significativa, solo per la quota di zeri della finestra. La soglia resta il q90 su tutte le barre (approvazione 3); il vincolo gestisce solo i pareggi |
| Fill | primario Open(t+1), sensibilità a 5m | **primario causale**: Open della prima barra da 5m che inizia dopo l'istante della decisione (passo + tempo di calcolo e LLM). **Sensibilità ottimistica** con i book seguaci `S0_opt` e `S_opt`, che replicano gli obiettivi di S0 e S con fill all'Open(t+1) a 15m |
| Spread | CS mediano della finestra di lookback | CS mediano (coppie di barre della stessa seduta) della **finestra di taratura**, pavimento 1 bp, **congelato** con le soglie nella riga `s0_calibration`, e riportato nel report |
| Taratura nel replay | le sedute di taratura girano ma sono escluse | i book **non operano** nelle sedute di riscaldamento e taratura (le soglie e lo spread non esistono ancora causalmente); operano solo in valutazione. Live: taratura automatica al primo avvio sulle 15 sedute precedenti, poi congelata |
| Codici di motivo dell'LLM | con `MOMENTUM_UP/DOWN` | `COHERENT_CYCLE, STABLE_REGIME, SHOCK_RISK, REGIME_TRANSITION, MEAN_REVERSION, COST_NOT_COVERED, SESSION_END, WEAK_EVIDENCE` (niente momentum: il payload non ha direzione) |
| Orizzonti QD | in barre | in minuti (`horizons_minutes` [60, 390]); variazioni `*_d1h` a un'ora, indipendenti dall'intervallo |
| `--no-llm` | "local_llm e openai mai importati" | correzione: `agent.daemon` importa già `services.local_llm` tramite `agent.cycle` → `agent.governor` (catena preesistente). Il **client** non viene mai istanziato e `openai` non viene mai importato; lo verificano un test con i costruttori patchati e un test in un interprete pulito |
| Protocollo | — | `agent/protocol/sniper_protocol_v1.json`, scritto dal replay e congelato. Il daemon live (servizio e `--once`) **rifiuta** una configurazione o un prompt diversi dagli hash congelati; ogni seduta registra versione e hash del protocollo |

**Le 26 chiavi del payload, in ordine.**
- Wavelet: `wv_status`, `wv_ar1`, `wv_ridge_period_rel`,
  `wv_ridge_power_rel`, `wv_ridge_sig95_frac`, `wv_ridge_age`,
  `wv_shock_pctile`, `wv_shock_frac`, `wv_shock_age`, `wv_b28_z`,
  `wv_b28_age`, `wv_short_share`.
- Quantum dynamics: `qd_status`, `qd_n_assets`, `qd_gap_rel`,
  `qd_gap_min_rel`, `qd_gap_pctile`, `qd_fidelity`, `qd_fidelity_d1h`,
  `qd_pop_rel`, `qd_pop_d1h`, `qd_pr_rel`.
- Stato e costo: `st_position`, `st_bars_to_close`, `st_entry_allowed`,
  `px_cost_sigma`.

Il prompt reale (statico più payload) stima al massimo **805 token** su
361 payload AAPL reali (circa 2.400 caratteri), con la regola conservativa
di `local_llm` (caratteri / 3); il test richiede `< 1000`.

---

## 19. Seguito (2026-10-09): segnali simulati e pannello di controllo

Lo strato dei segnali simulati (Entry / TP / SL con le probabilità sotto
l'ipotesi nulla), il supervisore del processo, l'API `/api/sniper/*` e la
stanza `/sniper` sono descritti in [`SIGNALS.md`](SIGNALS.md); decisioni e
avanzamento in [`PROGRESS_UI.md`](PROGRESS_UI.md); replay in
[`REPORT_SIGNALS.md`](REPORT_SIGNALS.md). I book BH, S0 e S, il loro
protocollo v1 e `sniper_config.json` non cambiano: i parametri dei segnali
stanno in `agent/sniper_signals_config.json`.
