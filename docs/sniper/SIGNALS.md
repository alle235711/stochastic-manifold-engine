# Intraday Sniper — segnali simulati (Entry / TP / SL) e pannello di controllo

Strato aggiunto al loop dello Sniper: a ogni barra chiusa di ampiezza Δ
(`5m` di default, oppure `15m`) valuta una regola di direzione dichiarata,
genera un segnale **simulato** con livelli di ingresso, take profit e stop
loss, lo risolve sulle barre successive e lo confronta con le probabilità
sotto l'ipotesi nulla di martingala. **Nessun ordine viene mai inviato**:
IBKR serve solo per i dati storici, e un test AST vieta le API d'ordine di
`ib_insync` in tutto il codice coinvolto.

Registro delle fasi e delle decisioni: [`PROGRESS_UI.md`](PROGRESS_UI.md).
Replay: [`REPORT_SIGNALS.md`](REPORT_SIGNALS.md).

---

## 1. Architettura

```
backend/agent/sniper_signals_config.json   parametri (file proprio, vedi §6)
backend/agent/sniper/signal_config.py      modello strict + hash
backend/agent/sniper/levels.py             PURO: profilo, Σ̂, z, regole, livelli, probabilità nulle
backend/agent/sniper/outcomes.py           PURO: first-touch, metriche, statistiche forward
backend/agent/sniper/signal_store.py       tabelle proprie in agent_sniper.db
backend/agent/sniper/signals.py            SignalEngine: refresh, fill, risoluzione, valutazione, stato
backend/agent/sniper/daemon.py             --interval, --backend; griglia Δ, passo dei book invariato
backend/agent/sniper/replay.py             --signals, --signal-config, report markdown
backend/services/intraday_bars.py          BarSource: IBKR (clientId 53) → Yahoo, solo dati
backend/services/market_data.py            + MarketDataRouter.intraday_bars (solo aggiunta)
backend/services/sniper_supervisor.py      avvio / arresto / adozione del processo
backend/services/sniper_query.py           letture mode=ro, stato composto, disclaimer
backend/routes/sniper.py                   /api/sniper/*
frontend/src/pages/quant/IntradaySniperPage.jsx, components/sniper/*, lib/sniper.js
```

Il processo è quello dello Sniper esistente:

```bash
cd backend && ../venv/bin/python -m agent.daemon --sniper AAPL --interval 5m --backend none
```

Non gira nel processo FastAPI né nel demone di Elfo v2: il backend lo
avvia, lo ferma e lo adotta (supervisore), e ne legge lo stato.

**Neutralità.** Il job gira sulla griglia Δ (minuti `3, 8, …, 58` a 5m);
il passo dei book BH/S0/S parte solo agli istanti della propria griglia
(minuti `3, 18, 33, 48`, cioè il cron originale) e sempre prima dei segnali.
Lo strato segnali scrive solo le proprie tabelle (`signal_bars`,
`signal_calibration`, `signals`, `signal_outcomes`, `runner_state`) e legge
in sola lettura `fx` (EURUSD per la commissione) e `decisions` (stato di S0
per la regola `s0_filter`). Il test di neutralità confronta, con segnali
accesi e spenti, lo `state_hash` del ledger e tutte le tabelle dei book e
dello Sniper.

---

## 2. Specifica matematica (implementata in `levels.py`)

Barre di ampiezza Δ, solo orario regolare NYSE; seduta t, slot k = 1..n_b
(n_b = 78 a 5m, 26 a 15m).

**Rendimenti.** r_{t,1} = ln(C_{t,1}/O_{t,1}), r_{t,k} = ln(C_{t,k}/C_{t,k−1}):
il gap overnight è escluso.

**Profilo** sulle ultime W_p = 20 sedute complete (tutti gli slot presenti,
mezze giornate escluse) strettamente precedenti t:

  v_k = Σ_s r²_{s,k} / Σ_s Σ_j r²_{s,j},  Σ_k v_k = 1,  V_k = Σ_{j≤k} v_j.

**Varianza di seduta.** RV^w_s = (1/n_b) Σ_k r²_{s,k}/v_k, quindi
E[RV^w_s] = Σ se E[r²_{s,k}] = Σ v_k. Σ̂_t = EWMA (λ = 0,94) di RV^w sulle
ultime (al più 40) sedute complete prima di t, inizializzata con la media
delle prime 10; ogni RV^w usa il profilo della seduta t. Lo stato (v, Σ̂) è
funzione dei soli dati prima di t ed è congelato per la seduta.

**Punteggio.** z_{t,k} = ln(C_{t,k}/O_{t,1}) / √(Σ̂_t V_k).

**Regole** (ipotesi dichiarate, `uncalibrated`; z* = 2):

| Regola | LONG | SHORT |
|---|---|---|
| `breakout_z` | z ≥ z* | z ≤ −z* |
| `reversion_z` | z ≤ −z* | z ≥ z* |
| `s0_filter` | ultima decisione di S0 nella seduta = LONG | mai |

**Idoneità** (tutte insieme): nessun segnale vivo sul ticker; barra k chiusa
e fresca (`bar_end ≥ now − Δ − grace`); profilo, Σ̂ e spread calibrati;
H = min(H_max = 6, n_b − k) ≥ H_min = 2; non è una mezza giornata; EURUSD
noto (commissione).

**Livelli.** S = √(Σ̂_t Σ_{j=k+1}^{k+H} v_j); E_ref = C_{t,k};
E = O_{t,k+1}(1 ± spread/2) (+ LONG, − SHORT); a = k_tp S, b = k_sl S
(2 e 1); LONG TP = E e^a, SL = E e^{−b}; SHORT TP = E e^{−a}, SL = E e^b.
Prima del fill la UI mostra i livelli provvisori su E_ref. Uscita a tempo
alla chiusura della barra k+H (≤ n_b): mai overnight.

**Ipotesi nulla.** Il prezzo è una martingala sull'orizzonte; in tempo di
varianza x = ln(P/E) è un moto browniano con drift −½, funzione di scala
s(x) = e^x, orizzonte T = S².

  P^∞_{TP,LONG} = (1 − e^{−b}) / (e^a − e^{−b}),
  P^∞_{TP,SHORT} = (e^b − 1) / (e^b − e^{−a}).

Orizzonte finito (Cox–Miller): sull'intervallo (l, u) con barriere
assorbenti, partenza 0, L = u − l, y₀ = −l, λ_n = μ²/2 + n²π²/(2L²),

  P(uscita in u prima di T) = P^∞_u − e^{μu} (π/L²) Σ_n n (−1)^{n+1} sin(nπy₀/L) e^{−λ_n T}/λ_n,

e analogamente per l (senza il segno alternato): la parte a orizzonte
infinito è la forma chiusa, la coda converge come e^{−n²}.

**Teorema (optional stopping).** Con τ limitato, E_{H₀}[P_τ/E − 1] = 0 per
qualunque TP, SL e scadenza. Il valore atteso netto sotto H₀ è quindi
−costi: LONG (1 − s/2)/(1 + s/2) − 1 − 2c/N, SHORT
1 − (1 + s/2)/(1 − s/2) − 2c/N ≈ −(s + 2c/N), con s lo spread
Corwin–Schultz congelato, c la commissione in USD
(`models/allocation/costs.py`), N il nozionale (10.000 USD).

---

## 3. Esiti e statistiche (`outcomes.py`)

- **Barre**: 1m quando coprono la finestra almeno quanto le barre Δ
  (Yahoo le conserva 7 giorni), altrimenti Δ. Una finestra con un buco si
  ferma al buco.
- **LONG** (SHORT simmetrico): Open oltre una barriera ⇒ uscita all'Open
  (gap); High ≥ TP e Low ≤ SL nella stessa barra ⇒ `ambiguous`, risolto SL
  (conservativo) con la variante ottimistica salvata; altrimenti la prima
  barriera toccata, al suo prezzo; nessun tocco ⇒ Close della barra k+H.
- **Registrati**: ρ = ln(1 + R_netto), R = ρ/b, indicatore TP (ambiguo = 0),
  P^T_TP, flag `ambiguous`, barre usate e sorgente.
- **Segnale non risolvibile** (barre mancanti) 30 minuti dopo la chiusura:
  `void`, escluso dalle statistiche.
- **Statistiche** (per ticker, regola, intervallo; solo segnali risolti):
  - TP contro il nullo: Z = (ΣTP − Σp)/√(Σp(1−p)), p-value esatto
    Poisson-binomiale P(X ≥ x) per n ≤ 500 (normale oltre);
  - rendimento netto medio: SE HAC di Newey–West con il lag del protocollo
    ⌊4(T/100)^{2/9}⌋ (`agent.report.hac_mean_test`), H1: E[ρ] > 0;
  - n < 30: «campione insufficiente», nessuna statistica inferenziale.

---

## 4. Dati e processo

- **Sorgenti** (`services/intraday_bars.py`): IBKR solo con
  `IBKR_ENABLED=true`, connessione propria con `IBKR_SNIPER_CLIENT_ID`
  (default 53), `reqHistoricalData(useRTH=True, whatToShow="TRADES",
  formatDate=2)`, al massimo una richiesta per (ticker, intervallo) per
  barra; poi Yahoo (5m/15m 60 giorni, 1m 7 giorni). Il motivo del fallback
  (`disabled`, `unreachable`, `no_permissions`, `error`) è registrato; mai
  eccezioni verso il loop. Solo barre chiuse (`bar_end ≤ now − grace`).
- **Taratura dello spread**: mediana Corwin–Schultz delle barre Δ delle
  sedute di taratura dello Sniper (le 15 che seguono le 10 di
  riscaldamento), congelata in `signal_calibration`; senza taratura lo stato
  è `uncalibrated` e non nasce alcun segnale.
- **Supervisore**: pidfile `backend/data/sniper/runner.json` sotto
  `filelock`, log `.logs/sniper_<T>.log`, SIGTERM al gruppo di processi
  (30 s) poi SIGKILL; un PID è il runner solo se `/proc/<pid>/cmdline`
  contiene `agent.daemon` e `--sniper`; allo startup del backend il runner
  vivo è adottato, un pidfile orfano diventa `crashed`. Un solo ticker
  attivo (`replace=true` per cambiarlo). Solo Linux (501 altrove).

---

## 5. API (`/api/sniper`) e interfaccia (`/sniper`)

| Metodo | Percorso | Note |
|---|---|---|
| GET | `/status` | `state`: off, starting, running, waiting_market, stale_data, crashed, uncalibrated; sorgente, motivo del fallback, ultima barra, età del dato, mercato aperto, prossima apertura, processo |
| POST | `/activate` | `{ticker, interval, replace?}`: 422 se il ticker manca o non è valido, 409 se è attivo un altro ticker senza `replace`, idempotente sullo stesso ticker |
| POST | `/deactivate` | idempotente |
| GET | `/signals` | `?ticker&limit&since`: segnale vivo (con mark e R non realizzato) e storico |
| GET | `/stats` | `?ticker&rule&interval` |
| GET | `/bars` | barre dell'ultima seduta e livelli del segnale vivo |
| GET | `/log` | ultime 50 righe del log, solo da 127.0.0.1 |

Ogni risposta, errori compresi, contiene il campo `disclaimer` e nessun
NaN. La stanza `/sniper` (FASE 4 e «Sintesi & Segnali») mostra il
disclaimer fisso in cima e sotto la tabella, il pannello di controllo, la
carta del segnale aperto, il grafico della seduta con i livelli, le
statistiche e lo storico; il polling è ogni 15 s con lo Sniper acceso, ogni
60 s da spento, e si ferma con la scheda nascosta.

---

## 6. Perché un file di configurazione separato

`sniper_protocol_v1.json` congela lo sha256 di `sniper_config.json` e il
demone live rifiuta qualsiasi differenza. Aggiungere lì i parametri dei
segnali avrebbe invalidato il protocollo pre-registrato dei book, che
questo lavoro non tocca. `sniper_signals_config.json` ha un modello strict
e il proprio hash, registrato su ogni segnale: cambiare regola, z*, k_tp,
k_sl o H produce un hash nuovo, e le statistiche si separano.

---

## 7. Limiti noti

1. **Ipotesi non calibrate.** Regole e z* sono dichiarate a priori: le
   statistiche forward sono l'unica evidenza ammessa, a campione
   sufficiente (n ≥ 30) e con il test unilaterale indicato.
2. **Fill a latenza nulla.** O_{k+1} è il prezzo all'istante `bar_end(k)`,
   `grace` minuti prima che la decisione esista (come i book `*_opt` dello
   Sniper): ottimistico per tutte le regole.
3. **Spread Corwin–Schultz** da barre intraday: probabilmente
   conservativo per le mega-cap.
4. **Ambiguità a 5m**: con barre 1m assenti (oltre 7 giorni su Yahoo) i
   casi ambigui si risolvono SL; la variante ottimistica è salvata.
5. **Barre IBKR e Yahoo** possono differire (prezzi consolidati e no): la
   sorgente di ogni barra e di ogni esito è registrata.
