# ETF Peak-Recovery — uscite progressive: note di esplorazione (Fase 1, sola lettura)

Ramo `claude/gracious-mccarthy-luybfy`, `BASE = 55f0b24` (HEAD all'avvio; coincide con il commit indicato dalla
richiesta). Scritto **prima** di qualunque codice del Deliverable 1. Nessun file congelato è stato toccato.
Riferimenti di riga = `55f0b24`.

## Ambiente di esecuzione (Fase 0)

- Container Linux remoto, Python 3.13, senza `venv/` del repo. Le dipendenze mancanti sono state installate **nel
  Python di sistema, fuori dal repo** (`scipy`, `yfinance 1.8.0`, `fastapi==0.110.1`, `httpx`, `pyarrow`, `lifelines`,
  `exchange_calendars`, `google-generativeai`, `ripser`, `hmmlearn`, `PyWavelets`, `statsmodels`, `scikit-learn`,
  `ib_insync`). `autograd-gamma` (richiesto da `lifelines`) non compila con `pip` su Python 3.13: il suo unico
  pacchetto puro-Python è stato copiato a mano in `site-packages`. Nessun effetto sul repo.
- Baseline (comando della richiesta: `pytest backend/tests/test_etf_scanner_*.py backend/tests/test_research_holdout_guard.py
  backend/tests/test_auto_screener.py backend/tests/test_dislocation_hunter.py`, da `backend/`): **454 passed, 0 failed**
  (prima dell'installazione delle dipendenze, 98 failed + 31 errors per `ModuleNotFoundError`, non per il codice).
- sha256 dei file V1/V2 e di `holdout_guard.py` salvati prima di qualunque modifica (vedi il report finale, §2).
- Rete: Yahoo Finance raggiungibile dal container (richiesta di prova `SWDA.MI`, `EUNL.DE`, `SPY`: righe fino al
  2026-07-31 per `end = 2026-08-03`).

## 1.a Definizione del segnale Peak-Recovery negli studi (riusata, non riscritta)

| Elemento | Definizione | Dove |
|---|---|---|
| `k = 3` | sedute del massimo locale | `params.py:23` (`K`), `explore_rebound_drivers.GRID["ks"] = [2,3,5]`, base `k=3` (`:88`) |
| `P_peak` | `ref_k(t) = max_{s∈t−k..t−1}(C_s − D(s,t])`, NaN se le k chiusure non sono tutte valide (corretto per i dividendi) | `signals.reference_high` (`signals.py:137`) |
| `dd_k` | `1 − C_t0 / ref_k(t0) ≥ 0.04` | `explore_rebound_drivers.candidates` (`:199-206`), `params.THRESHOLD` (`:24`) |
| Ingresso | **chiusura grezza di `t0`** («proxy del prezzo pre-close dello scanner live», `GRID["entry"]`, `:90`); le uscite partono da `t0+1` | `explore_rebound_drivers.py:30,214` |
| Filtro «scanner» | trend regolare a `t0−k` (12 mesi, `signals.is_regular_trend(trend_metrics(adj ≤ t0−k, 252))`: slope>0, R²≥0.6, mesi positivi≥0.6, maxDD≤0.20) **e** posizione nel range giornaliero `(C−L)/(H−L) ≤ 0.25` a `t0` | `candidates` (`:211,218`); `params.TREND_*`, `RANGE_POS_MAX` |
| Filtro idiosincratico | negli studi: mediana di `dd_k` dei listino «broad equity» alla stessa data `< 2 %` (`GRID["systemic"]`, `:94`); nello scanner live: `dd_k` del benchmark di regione (`SWDA.MI` per XETRA/MIL/LSE/EPA/EAM, `SPY` per US) `< 2 %` (`twostage.py:229-235`, `params.BENCHMARK_DROP`) | `candidates(..., mkt=)` accetta una serie `dd` per data |
| Livelli | `P_tp = P_peak·(1−0.005)`, `P_sl = P_entry·(1−0.03)` sulla **chiusura** | `params.TP_GAP/STOP_PCT/STOP_MODE`, `hitting.barrier_levels` |

**Scelta per lo studio** (dichiarata, non una nuova definizione): `P_entry` = chiusura grezza di `t0`; segnale base =
la definizione «scanner» (trend regolare + vicino al minimo + `dd_k ≥ 4 %`, `k = 3`), cioè quella che lo scanner live
mostra all'utente; filtro idiosincratico = quello **del live** (benchmark di regione `< 2 %`), calcolato passando
`mkt = drawdown_k(benchmark)` a `explore_rebound_drivers.candidates` (nessuna riga di quella funzione riscritta). La
definizione «study-internal» (mediana del paniere) richiederebbe il paniere dei 63 listino delle vecchie tavole; non è
usata qui. Il prezzo pre-close live ≠ chiusura di `t0` (≈ T−25…T−5 min): differenza non misurabile con barre
giornaliere, dichiarata come limitazione.

## 1.b Timeout `H` di `P0` negli studi

`H = 20` sedute: `study_rules.HT_H_MAX = 20` (`study_rules.py:288`), riga base della mappa `h = 20`
(`explore_rebound_drivers.py:88`, orizzonti `[10, 20, 40]`), `storage.DEFAULT_H_MAX = 20` (`storage.py:98`: stato
`EXPIRED` dopo `h_max` sedute). `P0`, `P_scalp`, `P1` usano `H = 20`. Per la Parte 1 (richiesta) `h ∈ {1,2,3,5,10}`.

## 1.c Dati storici presenti nell'ambiente

- `backend/data/etf_scanner/` **non esiste** nel container (né `fx_cache.json`, né `currency_cache.json`, né
  `universe_cache/`, né `etf_rebound_v1/`). `backend/etf_scanner.db` **non esiste**.
- In `docs/research/`: `etf_peak_recovery/results/{grid,per_year,trades_base}.csv` e `summary.json` sono **risultati**
  della vecchia mappa (rendimenti per trade, 1728 righe di griglia), non barre OHLC: non permettono di simulare
  uscite diverse. `etf_rebound/`, `etf_hitting_time/` contengono registro e prereg, nessuna barra.
- I pannelli giornalieri congelati (63 listino, raw + adjusted, `quantdesk-data/etf_rebound_v1/`) **non sono nel
  checkout locale** di `quantdesk-data`; esistono solo nella storia del ramo remoto
  `origin/claude/etf-scanner-multi-venue-ngux49` (commit `e7e9fd0`). Coprono 63 listino, non i 1.200 dell'universo
  live: non sono usati come fonte dello studio.
- **Conseguenza**: la cache storica va costruita. La rete è disponibile, quindi lo studio usa `--fetch-missing`
  (default del driver = solo cache): scarica una sola volta barre giornaliere grezze (`auto_adjust=False`,
  `actions=True`) e corrette (`auto_adjust=True`) dell'universo `universe_1000.csv` (1.200 listino) + benchmark
  (`SWDA.MI`, `SPY`) + FX, **tagliate subito a `≤ 2026-07-31`** da `MultiVenueYahooSource(cutoff=2026-08-01,
  window_guard=study_daily.window_guard)` e riverificate con `research.holdout_guard` (vedi §V3 nel report), e le
  salva in `backend/data/etf_scanner/progressive_exit/` (git-ignored) con manifest sha256.
- **Convenzione OHLC** (`bars.py:16-33`): serie grezza `auto_adjust=False` = corretta per gli split ma **non** per i
  dividendi (i dividendi in contanti stanno in colonna `dividend`, ex-date); serie corretta `auto_adjust=True` solo per
  il trend (slope, R²). I prezzi dello scanner sono già in **unità principale ISO** (`normalize_daily` moltiplica i GBX
  per 0,01): per i listino GBX il motore riceve valuta `GBP` e `scale_factor = 1`; l'equivalenza con prezzi nativi in
  pence (`scale_factor = 0.01`) è verificata dai test. Dividendi: la formula `r(X_raw)` della richiesta non li include
  (conservativo: un'ex-date durante la detenzione abbassa il prezzo grezzo); li riporto come sensibilità separata.
- Copertura temporale per ticker: costruita al fetch e riportata nel report (`coverage` in
  `docs/research/etf_peak_recovery/progressive_exit/coverage.csv`).

## 1.d FX storico

Nessuna serie FX in cache (`fx_cache.json` assente; comunque `FxRates` conserva solo l'**ultimo** valore, non una
storia). Gestione adottata (rete disponibile → ramo 2): `--fetch-missing` scarica una volta `EURUSD=X` ed `EURGBP=X`
giornalieri `≤ 2026-07-31`, salvati in `backend/data/etf_scanner/progressive_exit/fx_history.csv`. Il tasso usato
per un segnale a `t0` è `capital_currency per 1 unità della valuta principale` = `1 / EURxxx` all'ultima chiusura FX
`≤ t0` (nessun look-ahead; la chiusura FX del giorno `t0` è nota a fine giornata, differenza di ore dal prezzo di
ingresso dichiarata). Ramo 3 (container offline) implementato comunque: sottoinsieme `EUR` esatto + sensibilità
`fx_constant_fallback` per USD/GBP (ultimo tasso di `fx_cache.json`, se esiste, altrimenti esclusi e contati).

## 1.e Colonne disponibili per i segmenti

`universe_1000.csv`: `venue`, `region`, `currency` (EUR 442, USD 731, GBP 19, GBX 8: tutte valorizzate), `ucits`,
`distribution`, `asset_class` (equity 943, bond 257), `sector` (22 valori), `category_group`, `category`, `family`,
`isin`, `index_key`. Calo `dd_k` da `candidates`. `R²` e slope annualizzata del trend pre-crollo = campi `r2` e
`slope_ann` di `signals.trend_metrics(adj ≤ t0−k, 252)` (`signals.py:57-70`); non sono salvati da nessuno studio
precedente: li ricalcolo con quella funzione. Quartili: full-sample (descrittivi) e a finestra espansiva (soglie dai
soli segnali con data `< t0`).

## 1.f Registro delle prove

Esistono due meccanismi: `backend/research/trial_log.py` (catena di hash per il trial E0 del Reader, file
`data/research/trials.jsonl`: non pertinente a questo studio) e `backend/research/registry.py` (catena di hash
generica) già usato dallo studio `etf_peak_recovery` in `docs/research/etf_peak_recovery/registry.jsonl`
(riga 1 `etf_peak_recovery.plan`, riga 2 `etf_peak_recovery.map`; K cumulativo dichiarato 1.835). Si aggiornano
coerentemente **quel** registro e quella catena con nuove righe di studio `etf_peak_recovery.progressive_exit.*`
(`plan` scritta e pushata prima di qualunque numero, `fetch`, `run`); `explore_rebound_drivers.check_plan` filtra per
nome di studio e non è toccato. Le righe vecchie non si modificano.

## Vincoli del perimetro

Nessun file di V1/V2 viene modificato; nessun riferimento tra `etf_scanner` e `auto_screener.py`; i quattro file
hash-frozen (`bars.py`, `hitting.py`, `signals.py`, `venues.py`) sono solo **importati**.
