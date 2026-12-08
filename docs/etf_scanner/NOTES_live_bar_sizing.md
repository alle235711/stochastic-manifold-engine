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

### Correzione a 1.f (verifica finale)

`yarn eslint src/` citato in CLAUDE.md **non funziona nel repo**: non esiste nessun `eslint.config.*` (né
`.eslintrc`, né blocco `eslintConfig` in `package.json`; `git ls-files | grep -i eslint` è vuoto), ESLint 9 esce con
«couldn't find an eslint.config». Nessun type-check (niente TypeScript). I controlli statici effettivi sono
`craco build` (regole `react-app` di CRA, «Compiled successfully») e la suite Jest completa.

---

## 2. Convenzioni adottate

### 2.1 Barra live in Stadio 1 (`live_bar.py`, `prefilter.refresh_live`, `twostage.py`)

- **`closed_bars`** = barre giornaliere datate prima della seduta target della venue (+ quella di «oggi» solo a seduta
  finita, perché `target_session` punta già alla seduta successiva). Trend, `P_peak` (k = 3, corretto per i dividendi)
  e soglia 2,5 % usano **solo** `closed_bars`: identico alle convenzioni degli studi.
- **`P_live`** entra solo in `drawdown_live = (P_peak − P_live) / P_peak`; mai nel trend, mai in `P_peak`. Una sola
  osservazione per data: la riga di oggi del feed è fuori da `closed_bars` per costruzione (`index < target`).
- **Candidatura = insieme più largo.** Un listino è candidato se il calo sulle barre chiuse **o** quello live raggiunge
  il 2,5 %. La barra live non toglie mai un candidato che la convenzione chiusa terrebbe (`candidate_basis` ∈
  `closed | live | both`). È un'interpretazione deliberata della formula del brief (`drawdown = (P_peak − P_live)/P_peak`
  quando la seduta è aperta), coerente con la regola di progetto «non trattenere mai un segnale»; il valore
  `drawdown` esposto è quello live, `drawdown_closed` conserva il valore delle chiusure.
- **Scarto di `P_live`**, e solo questo: NaN / non finito / ≤ 0 (`absent`); riga non datata come la seduta in corso
  (`absent`, `row_date_mismatch`); glitch 100× pence/sterline rispetto all'ultima chiusura (`absent`, mai riparato);
  timestamp **reale** più vecchio di `live_stale_minutes` (60) o precedente all'apertura (`stale`). Un feed giornaliero
  con indice a sola data non ha un orario: **non** si calcola l'età rispetto a mezzanotte; si controllano data = seduta
  in corso e prezzo finito > 0. `Volume` 0/NaN non scarta nulla: `live_volume_missing = True`.
- **Stati** per riga: `used | stale | absent | session_closed | disabled`, più `live_price`, `live_price_ts`
  (None se solo data), `live_volume_missing`, `live_bar_note`. `include_live_bar = False` ⇒ `disabled`, output
  **identico** alla baseline (oracolo `tests/fixtures/etf_scanner/stage1_base_oracle.json`, generato dal BASE prima di
  toccare il codice, confrontato chiave per chiave in `test_live_off_stage1_equals_the_base_oracle`).
- **Perché un percorso separato** (`YahooLiveBarSource`): `bars.normalize_daily` (congelato) azzera le righe a volume 0 o
  piatte, giusto per una barra chiusa e sbagliato per una live. La richiesta è una sola per blocco di 175 listino,
  `end = seduta + 1`, solo per i listino eleggibili (trend regolare e unico motivo di esclusione = calo
  insufficiente).
- **Quando serve davvero.** Lo Stadio 1 gira una volta al giorno (prima/aperta la seduta); una barra live di quel
  momento sarebbe inutile. `TwoStageScanner` conserva in memoria le righe a barre chiuse (`_base`) e a ogni scansione
  nella finestra T−25…T−5 le **rinfresca** con la barra live (`refresh_live_candidates`: nessun nuovo download di 430
  giorni; ogni rinfresco è salvato come nuova esecuzione dello Stadio 1). Senza cache (un `scan` one-shot in un nuovo
  processo) lo Stadio 1 è ricalcolato al volo **con** la barra live, mai letto dal DB (una riga salvata non si
  rinfresca).
- **Default.** `params.INCLUDE_LIVE_BAR = False` (libreria e studi); il runner lo accende per `scan` e `loop`
  (`RUNNER_LIVE_COMMANDS_INCLUDE_LIVE_BAR`), spegnibile con `--no-include-live-bar`; `stage1` resta chiuso salvo
  `--include-live-bar`. Il codice degli studi non legge il flag.
- **Cambio di comportamento / bug preesistente:** nessun bug di barra parziale preesistente (verificato sul feed reale e
  nel codice: 1.b). L'unico cambio di comportamento rispetto a prima è quello voluto: `scan`/`loop` ora allargano i
  candidati con la barra live.
- **Stadio 2 e logica multigiorno invariati:** `P_tp = P_peak·(1 − 0,005)`, stop 3 % sulla chiusura.
- Colonne additive in `stage1_candidates` (`live_bar_status`, `live_price`, `live_price_ts`, `live_volume_missing`,
  `live_bar_note`, `drawdown_closed`, `candidate_basis`): `ALTER TABLE` idempotente a ogni `connect()`, **senza**
  alzare `SCHEMA_VERSION` (`query.open_ro` rifiuta `user_version < 3`; una versione 4 spezzerebbe i lettori).

### 2.2 Dimensionamento e livelli netti (`sizing.py`, `fx.py`, `sizing_service.py`)

- **Formule** (K capitale, c commissione per ordine, s spread a/r in pb sul controvalore):
  `P_c = P_raw·scale·fx`; `N = floor(K/P_c·(1+1e-12))` (0 se P_raw NaN/≤0 o `P_c > K`); `I = N·P_c`;
  `C = 2c + I·s/1e4`; `b = C/I`; `price_net_x = P_raw·(1 + x + b)` per x ∈ {0,5 %, 1 %} nella **stessa unità** di
  `P_entry`/`P_tp`; `net_tp = N·(P_tp − P_raw)·scale·fx − C` (e `net_sl` con `P_sl`). Identità
  `N·(price_net_x − P_raw)·scale·fx − C = x·I` verificata a 1e-9 (EUR, USD, GBX).
- **Unità dei prezzi dello scanner.** Sono già in unità principale ISO (GBX×0,01 → GBP): l'integrazione passa la valuta
  ISO (scala 1). `sizing.size_position` accetta comunque `GBX`/`GBp` con scala 0,01 (test: GBX 5000 ≡ GBP 50,
  `price_net` ×100). **La scala dipende solo dal codice valuta, mai dalla grandezza del prezzo.**
- **Gerarchia della valuta** (`fx.CurrencyResolver`): (1) metadato esplicito (`currency` del CSV / della riga salvata);
  (2) mappa deterministica solo per venue verificate monovaluta (`params.VENUE_SINGLE_CURRENCY`: NYSE, NASDAQ → USD;
  MIL, EPA, EAM → EUR; **XETRA no**: 2 listino USD su 374, **LSE no**: EUR/GBP/GBX/USD); (3) altrimenti lookup esplicito
  pigro (`fast_info["currency"]`), cache JSON persistente, cache negativa 1 h, al massimo 5 lookup per chiamata (3 in
  API), mai su tutto l'universo. Nessuna risposta ⇒ campi `None` e `sizing_note = "currency_unknown"`.
- **FX** (`fx.FxRates`, iniettabile): solo coppie EUR-base (`EURUSD=X`, `EURGBP=X`, …; le altre per incrocio via EUR);
  TTL in memoria 30 min, ultimo valore valido su file (`backend/data/etf_scanner/fx_cache.json`, git-ignored), cache
  negativa 5 min dopo un fetch fallito, timeout 5 s. Fetch fallito con cache ⇒ tasso della cache e
  `sizing_note = "fx_cached_fallback"` con `fx_rate_ts`. Nessun tasso ⇒ `None`, `"fx_unavailable"`: **mai 1:1 fra valute
  diverse**. Il percorso API non blocca mai su Yahoo se esiste un valore in cache (rinfresco in un thread di sfondo,
  single-flight); blocca una sola volta, limitato dal timeout, quando non c'è nulla e nessun fallimento recente.
  Con `fx ≠ 1` ogni riga espone `fx_exposure_note` (variazione del cambio durante la detenzione non inclusa).
- **Semantica di `is_affordable`:** `True` (N ≥ 1), `False` (prezzo > capitale, o prezzo non valido), `None` (valuta o
  cambio mancanti: non è «troppo caro»). `--affordable-only` / `affordable_only` tiene solo `True`; il default non
  filtra nulla. Il DB registra sempre ogni trigger: il filtro vale per notifiche, API e UI.
- **Per i candidati dello Stadio 1** (nessun ingresso) il prezzo di riferimento è il prezzo live se `used`, altrimenti
  l'ultima chiusura; `P_tp = P_peak·(1 − 0,005)`, `P_sl = ref·(1 − 0,03)` (`hitting.barrier_levels`, default di
  `params.py`): indicativi, i livelli veri si fissano al trigger pre-chiusura.

### 2.3 API e frontend

- `GET /api/etf-scanner/{signals,candidates,outcomes}` accettano `capital`, `commission_per_order`, `spread_bps`,
  `affordable_only` (stessi default del CLI; 422 con disclaimer su valori non validi). Solo campi aggiunti: ogni riga
  conserva le chiavi esistenti; la risposta aggiunge `sizing` (parametri e conteggi **prima** del filtro). I candidati
  espongono anche `live_bar_status` e `live_volume_missing` (default `disabled` / `false` per righe antecedenti).
- UI: controlli con debounce 400 ms e `localStorage` in try/catch; l'esito storico non è mai filtrato dal toggle.

### 2.4 Ambiente di test

I test `test_etf_scanner_*` non toccano la rete: una fixture autouse in `tests/conftest.py` sostituisce i fetcher
predefiniti di `etf_scanner.fx` con una tabella fissa e sposta le cache persistenti in una cartella temporanea.

## 3. Copertura valute XETRA / LSE e `refresh-currencies` (2026-12-08)

Misura con il `CurrencyResolver` reale sull'universo `universe_1000.csv` (1.200 listino; XETRA 374, LSE 54), cache vuota,
nessun lookup (`fetch_currency` sempre `None`), da `backend/`; riproducibile con
`python -m etf_scanner.runner refresh-currencies --dry-run` (colonna «before»).

| Scenario | XETRA (374) | LSE (54) | 1.200 listino |
|---|---|---|---|
| Percorso live di oggi: la riga porta la valuta del catalogo (metadato esplicito) | 374 `metadata`, 0 `currency_unknown` | 54 `metadata`, 0 `currency_unknown` | 1.200 `metadata`, 0 `currency_unknown` |
| Riga **senza** valuta, cache vuota (controfattuale: riga legacy, ticker non nel catalogo, feed che non la porta) | 0 risolti, **374 `currency_unknown`** | 0 risolti, **54 `currency_unknown`** | 772 `venue_map`, **428 `currency_unknown`** (= XETRA + LSE) |
| Riga senza valuta, dopo `refresh-currencies` (cache da metadato esplicito) | **374 `cache`**, 0 `currency_unknown` | **54 `cache`**, 0 `currency_unknown` | 772 `venue_map` + 428 `cache`, 0 `currency_unknown` |

- **Cosa si può dire**: oggi nessun listino dell'universo è `currency_unknown` sul percorso live, perché `listings`
  porta sempre `currency` (zero righe vuote su 1.200; in `preclose_scanner` / `prefilter` il default è comunque la
  valuta della venue, `V.iso_currency(_get(listing, "currency", venue.currency))`). I 428 listino XETRA + LSE sono però
  gli unici che, privi del metadato di riga, **non** hanno mappa deterministica (XETRA ha 2 listino USD, LSE è
  EUR/GBP/GBX/USD): per tutti e 428 esiste il metadato esplicito del catalogo (0 righe vuote, quindi 428/428
  risolvibili). Non è misurabile in questo ambiente quante righe di un DB reale lo siano (nessun `etf_scanner.db`):
  il conteggio effettivo si legge con `python -m etf_scanner.runner status` / `signals --json` (`sizing_note`).
- **Aggiunta** (`etf_scanner/currency_refresh.py`, sottocomando `refresh-currencies` in `runner.py`): popola la cache
  persistente `data/etf_scanner/currency_cache.json` (livello 3 della gerarchia) **solo** dal metadato esplicito del
  catalogo per le venue scelte (default XETRA, LSE); non scrive mai valute dedotte dalla grandezza di un prezzo, non
  tocca una voce di cache già presente e diversa (la riporta come conflitto, salvo `--overwrite`), è idempotente,
  `--dry-run` non scrive. `--yahoo` (opzionale, rete) interroga il `fast_info["currency"]` esplicito **solo** per righe
  di catalogo con valuta vuota, al massimo `--max-fetch` (50). Non fa parte dello Stadio 1 né del loop dello scanner:
  Stadio 1 effettua esattamente le stesse chiamate di prima (zero aggiunte); il comando non apre il DB, non costruisce
  nessuna sorgente di prezzi e senza `--yahoo` non usa la rete.
- Esecuzione di oggi sul catalogo reale (verso una cache temporanea, non quella del repository): scritte 428 voci (374 XETRA + 54 LSE), 0 conflitti, 0 vuote nel catalogo, 0
  lookup Yahoo; seconda esecuzione: 428 invariate, 0 scritte. La cache del repository è git-ignored: va eseguito una
  volta in locale (`cd backend && python -m etf_scanner.runner refresh-currencies`).
- Test offline con metadato simulato: `tests/test_etf_scanner_progressive_exit.py` (sezione `currency_refresh`).
