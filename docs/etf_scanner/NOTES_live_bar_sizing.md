# ETF scanner — barra live nello Stadio 1, sizing e livelli netti (note di esplorazione e convenzioni)

Ramo `claude/gracious-mccarthy-luybfy`, base `fb94f87`. Questo file ha due parti: **§1 esplorazione** (scritta prima di
qualunque modifica al codice; ogni riferimento di riga è riferito a `fb94f87`) e **§2 convenzioni adottate** (aggiornata
a fine lavoro). Nessuna modifica ai file congelati (`bars.py`, `hitting.py`, `signals.py`, `venues.py`), a
`services/dislocation_hunter.py`, `automation/*`, `agent/universe_v2.csv`, `models/holomorphic.py`,
`services/support_matrix.py`, `research/holdout_guard.py`.

---

## 1. Esplorazione

### 1.a Come lo Stadio 1 scarica e taglia le barre giornaliere

- Punto di ingresso: `prefilter.run_stage1` (`prefilter.py:217`) → per venue `source.daily(tickers, start, tgt,
  adjusted=False)` (`prefilter.py:240`), con `start = tgt − lookback_days` (430 giorni di calendario) e **`end = tgt`**
  (la seduta target, estremo *esclusivo*).
- `source` è una `bars.MultiVenueYahooSource` costruita da `batch_fetch.backoff_source` / `runner.make_source`:
  `daily()` (`bars.py:524`) spezza in chunk di `STAGE1_CHUNK = 175` simboli e chiama
  `agent.data.market_cache.fetch_with_retry(fetcher, chunk, start=…, end=…, interval="1d")`; il fetcher è un
  `batch_fetch.BackoffFetcher` che esegue `yf.download(symbols, start, end, interval="1d", threads=True,
  group_by="ticker", auto_adjust=False, actions=True)` e ritenta per-simbolo sui 429. **`period` non è usato**: la
  finestra è `start`/`end`. Lo Stadio 1 usa solo la richiesta grezza (`auto_adjust=False`); `Adj Close` arriva dagli
  `extras` e serve per il trend.
- **Granularità dell'indice.** Misurato oggi (2026-12-08, 12:38 UTC, richiesta di esplorazione fuori dai test) con
  yfinance 1.8.0: per `interval="1d"` `yf.download` ha `ignore_tz` attivo e restituisce un indice **`datetime64[s]`
  senza fuso, a mezzanotte: solo data**. Nessun timestamp intraday sulla riga di oggi. `normalize_daily`
  (`bars.py:336`) lo porta comunque a «data locale naive della venue» (`_naive_local_dates`), riallinea sulle sedute
  di `exchange_calendars` e applica: scala GBX→GBP, riparazione dei glitch 50×–200×, *guard di qualità*
  (`quality_guard=True`, default della source: barre piatte O=H=L=C e barre a volume 0 diventano NaN).
- **Taglio.** `evaluate_stage1` (`prefilter.py:139`): `hist = raw.loc[raw.index < target]` (`prefilter.py:149`) e
  richiede `hist.index[-1] == seduta precedente al target`, altrimenti `daily_history_stale`.

### 1.b La barra parziale di oggi è già nel feed, nel trend o in `P_peak`?

**No: nessun bug preesistente.** Due barriere indipendenti, entrambe verificate:

1. la richiesta ha `end = target` esclusivo (`prefilter.py:240`; `bars.py:524` documenta «end exclusive, as
   yf.download»). Misura reale del 2026-12-08 (seduta UE in corso): con `end=2026-12-08` l'ultima riga di EUNL.DE /
   SWDA.MI / CSPX.L è 2026-12-07; con `end=2026-12-09` compare la riga 2026-12-08 (parziale, indice solo-data);
2. anche se la riga di oggi fosse presente, `raw.index < target` (`prefilter.py:149`) la scarta prima di ogni calcolo;
   trend (`S.trend_metrics(adj.iloc[:upto])`, `prefilter.py:171-172`, `upto = len − k + 1`) e `P_peak`
   (`S.provisional_drawdown(last_close, closes, k)`, `prefilter.py:162`) vedono solo sedute chiuse.

Dopo la chiusura della venue `target_session` (`prefilter.py:74`) passa alla seduta successiva: `end` avanza, la barra
di oggi è nel feed ed è una barra *chiusa* (intera). Conseguenza di progetto (dichiarata nel docstring di
`prefilter.py`): un crollo avvenuto *solo nella seduta in corso* è invisibile allo Stadio 1 — è la lacuna che il
Deliverable 1 chiude. Il Deliverable 1 non corregge quindi un comportamento sbagliato del live: **con
`include_live_bar=False` il comportamento resta quello di `fb94f87`, bit per bit** (oracolo di regressione, §2.1).

Due fatti che condizionano il progetto:
- il *guard di qualità* di `normalize_daily` azzera le barre a volume 0 o piatte (`bars.py:98-120`). Una barra live di
  un ETF UCITS UE con `Volume = 0` (frequente su Yahoo) o appena aperta (O=H=L=C) verrebbe quindi trasformata in NaN
  se passasse da `source.daily`: la barra live **non** può passare da quel percorso, e `bars.py` è congelato;
- lo Stadio 1 gira «una volta per giorno UTC» nel `loop` (`runner.cmd_loop`, `stage1_day`), cioè prima delle
  aperture: una barra live scaricata a quell'ora non esiste. Per essere utile la barra live va letta **dentro la
  finestra pre-chiusura** (vedi §2.3).

### 1.c Dove sono definiti trend, `P_peak` (k = 3) e la soglia del 2,5 %

| Elemento | Definizione | File congelato che lo calcola |
|---|---|---|
| `K = 3`, `STAGE1_MIN_DRAWDOWN = 0.025`, `THRESHOLD = 0.04`, `TP_GAP = 0.005`, `STOP_PCT = 0.03` | `params.py` | — |
| Trend regolare (252 sedute, slope > 0, R² ≥ 0.6, mesi positivi ≥ 0.6, max DD ≤ 0.20) | `params.TREND_*` → `Stage1Config` | `signals.trend_metrics`, `signals.is_regular_trend` |
| `P_peak = max(k ultime chiusure grezze, corrette dai dividendi)`; `dd = 1 − P/P_peak` | — | `signals.provisional_drawdown` (+ `_div`) |
| Livelli `P_tp = P_peak·(1−tp_gap)`, `P_sl = P_entry·(1−stop_pct)` | `preclose_scanner.evaluate` | `hitting.barrier_levels` |
| Sedute, early close, `session_at` | — | `venues.*` |

### 1.d Valute in `universe_1000.csv` e nei prezzi

- **La colonna `currency` esiste ed è valorizzata per tutte le 1.200 righe** (zero NaN). Distribuzione effettiva
  venue × valuta: EAM EUR 4; EPA EUR 24; **LSE EUR 2, GBP 19, GBX 8, USD 25**; MIL EUR 40; NASDAQ USD 127; NYSE USD
  577; **XETRA EUR 372, USD 2**.
- `MIL`, `EPA`, `EAM` sono strettamente EUR (68 listing); `NYSE`/`NASDAQ` strettamente USD (704). **`XETRA` non è
  strettamente EUR** (2 ticker in USD) e `LSE` è multivaluta (GBX/GBP/USD/EUR). Quindi il mapping deterministico per
  venue è ammissibile solo per `NYSE`, `NASDAQ`, `MIL`, `EPA`, `EAM`; `XETRA` e `LSE` richiedono sempre il metadato
  esplicito (che oggi c'è per tutte le righe).
- **Scala dei prezzi nello scanner.** `normalize_daily` / `normalize_intraday` moltiplicano per
  `V.price_scale(currency)`: un listing `GBX` arriva già **in GBP** (×0.01), e `PreCloseEvaluation.currency` /
  `Stage1Row.currency` sono la valuta ISO (`V.iso_currency`: GBX → GBP). Quindi `entry_price`, `peak_price`,
  `take_profit_price`, `stop_loss_price` salvati nel DB sono già in unità principale della valuta ISO. Il layer di
  sizing deve conoscere l'unità del numero che riceve: lo scanner passa la valuta ISO (scala 1), mentre `sizing.py`
  gestisce `GBX`/`GBp` quando riceve prezzi in pence. È vietato dedurre GBX/GBP dalla grandezza del prezzo.
- Verifica della valuta di catalogo: `venues.yahoo_currency_matches` (usata in `build_universe`) controlla
  catalogo vs Yahoo al momento della costruzione.
- `LSE` `.L`: l'unità è proprietà del listing (`bars.UnitUnknownError` se manca la valuta di catalogo).

### 1.e Stato della seduta per venue (sola lettura)

`venues.py` (congelato) espone, per ogni `Venue`: `session_at(venue, now)` (seduta in corso o `None`),
`minutes_to_close(venue, now)`, `session_bounds(venue, day)` (apertura/chiusura UTC con early close),
`is_early_close`, `is_session`, `last_closed_session(venue, now, grace)`, `offset_session`, `sessions`. Orari regolari,
fuso e calendario sono nel dataclass `Venue`. `prefilter.target_session(venue, now)` dà la seduta che lo Stadio 1
prepara. Basta questo per decidere `session_closed` / «seduta aperta»: nessun I/O e nessuna modifica.

### 1.f Build e check del frontend

`frontend/package.json`: `yarn build` (= `craco build`), `yarn test` (= `craco test`, Jest). **Non c'è TypeScript**
(solo `.jsx`/`.js` con `jsconfig.json`): non esiste un type-check; il controllo statico disponibile è `yarn eslint
src/` (ESLint 9, citato in CLAUDE.md). Test frontend esistenti: `lib/etfScanner.test.js`,
`pages/quant/EtfScannerPage.test.jsx`.

### Ambiente di questa sessione

Il venv di sistema non aveva le dipendenze: sono state installate in un venv *fuori dal repo*
(`fastapi==0.110.1`, `httpx`, `numpy`, `pandas`, `pytest`, `yfinance`, `exchange_calendars`, `ib_insync`, …).
Baseline di Fase 0 con quelle versioni: `pytest tests/test_etf_scanner_*.py` → **322 passed, 0 failed**.
