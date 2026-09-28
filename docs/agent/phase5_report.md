# Fase 5 — report (replay storico e report del protocollo)

## Decisione del GATE 4 applicata

- **NAV iniziale invariato: 50.000 USD.**
- **Trade minimo = commissione / 100 bps**, pari a circa 335 USD (0,67% del NAV) con EURUSD 1,137.
  - `costs.min_trade_bps` passa da 20 a 100. La decisione è registrata in `features.gate4_decisions`, che `config.py` ora richiede.
  - **Nuovo hash della config: `929563c0bb2f962a4592ce398560d90fd24879c2c5b07661d7dfbdc6914b5187`**. Ogni ledger aprirà quindi una nuova epoca.
- **Default dei moduli puri allineati a 100:** `costs.MIN_TRADE_BPS` e `GateLimits.min_trade_bps`. Gli unici test toccati sono le due aspettative che dipendono dal valore:
  - `test_minimum_trade_rule`: comm/0,01;
  - `test_approved_config…`: 100.
- **Effetto con la config approvata** (smoke di 60 sessioni, sotto): C e A arrivano a 16/16 posizioni con gross 0,46, B a 16/16 con gross 0,34. Nella Fase 4 i fill erano 0. Il deadlock fra trade minimo e turnover è risolto.

## Componenti

| File | Contenuto |
|---|---|
| `backend/agent/replay.py` | Replay in due passate separabili e ripristinabili, rough vol una volta per ticker (D8), smoke CI e CLI. Dettagli sotto. |
| `backend/agent/report.py` | Endpoint del protocollo per epoca (vedi "Report del protocollo"). CLI `python -m agent.report --ledger PATH [--out DIR]` → `report.md`, `report.json`, `nav.csv`. |
| `backend/agent/providers.py` | `HistoricalProvider`: snapshot congelato, indirizzato per contenuto. Dettagli sotto. |
| `backend/agent/feature_store.py` | Nuova tabella `compiled`: l'output completo del Compiler per sessione, chiave (as_of, compiler_version, key). Contiene le feature e gli input del Risk Gate (Σ₁, spread, ADV, chiusure: dati di mercato, non payload dei modelli). |
| `backend/agent/fast_loop.py` | Cache dei record compilati. Dettagli sotto. |
| `backend/agent/cycle.py` | `CycleDeps.feature_namespace` e `features_cache_only`, passati al Fast Loop. |
| `backend/agent/sim.py` | `FakeModels.rough` produce ora serie giornaliere **causali**, come il modello reale; l'ultimo valore resta identico. Senza questa modifica la troncatura D8 non avrebbe senso sui modelli finti. |

**`replay.py`.**
- **Passata 1 (feature):** esegue modelli e Compiler per ogni sessione e scrive nel feature store sotto il namespace `replay:<snapshot>`. Le sessioni già presenti vengono saltate.
- **Passata 2 (book):** chiama `run_cycle` per ogni sessione su un ledger dedicato (`data/replay/<run_id>.db`).
  - È **solo cache**: un record mancante solleva `FeaturesMissing` e i modelli sono sostituiti da `NoModels`, che fallisce se chiamato.
  - Riprende dal primo ciclo non finito.
- **Finestra:** dal 2023-01-04 all'ultima sessione dello snapshot; sessione = data con una barra per ogni simbolo.
- **Run id di default:** `<snapshot>-<hash config[:8]>-<backend>`, con un manifesto JSON accanto al ledger.
- **SIGTERM e SIGINT** fanno finire la sessione in corso; gli handler precedenti vengono ripristinati all'uscita.

**`HistoricalProvider`.**
- Lo snapshot è una cartella `bars.csv` + `eurusd.csv` + `meta.json`, il cui nome è lo SHA-256 dei due CSV; lo hash è verificato al caricamento.
- I float sono scritti a 17 cifre, quindi il round-trip è esatto.
- `fetch_history` usa yfinance con `auto_adjust` e start/end espliciti.
- Serve le barre troncate ad as_of, con assert.

**Cache del Fast Loop (`fast_loop.py`).**
- `feature_key(cfg, namespace)` è lo hash di opzioni dei modelli, parametri del Compiler, versione del compiler e namespace dei dati. Replay e live non condividono mai righe.
- `compiled_record` e `compiled_from_record` serializzano in JSON senza perdite.
- **Ogni ciclo, anche il primo, ricostruisce il risultato dal record.** Un ciclo calcolato ora e uno riletto dopo sono quindi identici bit per bit.
- Allocazione e gate sui dati si ricalcolano dal record: costano poco e seguono la config.
- `compiler_params` e `allocator_params` sono stati estratti in funzioni proprie.

## Rough vol una sola volta per ticker (D8)

**Perché la troncatura è esatta.** Le serie lette dal Compiler sono causali:
- H_ret e SE trailing;
- SNR e identificabilità di H_vol trailing;
- stati dei regimi.

Le finestre sono trailing; il riferimento di H_vol è la mediana dei primi 252 punti disponibili, ancorati all'inizio della storia (2021-01-04); l'isteresi è sequenziale (`detect_regimes` scorre t = 0…n−1); σ_ε è una costante del proxy.

**Come funziona.** `ReplayModels` esegue il modello **una volta** sulla storia completa di ogni ticker. Il payload di una sessione è il taglio delle serie ai primi n giorni (`truncate_rough`). Se la storia troncata non passerebbe il controllo di sufficienza dei dati dell'entry point, il modello viene eseguito direttamente, come in live, e restituisce un payload degradato. Questo accade:
- per 252 + W giorni validi;
- per i giorni invalidi del proxy.

`rough_ready` replica il controllo usando le funzioni del pacchetto stesso (`log_vol_proxy`, `proxy_increments`).

**Verifica sul modello reale** (`run_rough_volatility`, W = 63, due giorni invalidi):
- degradato a n* − 1, ok a n* = 319;
- per n ∈ {n*−1, n*, n*+1, 350, 400}: `extract_rough` e le serie troncate sono **identici bit per bit** al run diretto.

**Costo.** Nello smoke: 16 run completi invece di 960. Sul replay reale si passa da circa 16 × 935 run × 8,8 s a 16 run (Fase 0: circa 2,4 min più circa 2,1 h per gli altri modelli).

**Nota.** `rough_ready` legge `_DEFAULTS` e `MIN_EXTRA_DAYS` di `models.rough_volatility`, cioè default privati del pacchetto. Se il controllo dell'entry point cambia, il test al confine fallisce.

## Look-ahead

- `FrameProvider`/`HistoricalProvider` non servono mai una barra dopo as_of (assert, e test su più date e sul cambio EURUSD).
- **Feature invarianti al futuro:** perturbando tutti i dati dopo d (prezzi ×1,7, volumi ×3, EURUSD ×0,8), il record compilato a d è identico. La cache D8, che vede la storia completa, è inclusa nel test.
- **Ledger invariante al futuro:** dopo 10 sessioni, passata 1 più passata 2, l'hash di tutte le tabelle di stato è identico con il futuro perturbato.

## Passate separabili e ripristinabili

| Proprietà | Verifica |
|---|---|
| Passata 1 ripristinabile | 5 sessioni, poi 12: calcolate 7, saltate 5; record identici a un'esecuzione unica |
| Passata 2 solo cache | Senza feature: `FeaturesMissing`. Dopo la passata 1 lo stesso ledger si completa con uno stato identico a un run pulito. |
| Interruzione dentro un ciclo | Stop durante la 5ª chiamata LLM (passo 5): ciclo non registrato. La ripresa dà `already_done` 4 e `done` 8, e hash identico a un run senza interruzioni. |
| Idempotenza | Rieseguire un replay completo dà solo `already_done` e lascia lo hash invariato |
| Separabilità | Passata 1 più passata 2 danno lo stesso hash di stato di un'unica passata con feature calcolate al volo |

## Report del protocollo (`report.py`)

**Endpoint** (le stesse definizioni del protocollo congelato):
- **Rendimenti:** r_t = NAV_t/NAV_{t−1} − 1 per book.
- **Endpoint primario:** media di d = r_B − r_A sulle sessioni **> cutoff 2024-09-19**, test unilaterale al 5%.
  - Errore standard HAC di Newey–West: statsmodels OLS su una costante, `cov_type="HAC"`, kernel di Bartlett, nessuna correzione per campioni piccoli (default di statsmodels), lag ⌊4(T/100)^{2/9}⌋.
  - Distribuzione di riferimento normale (default di statsmodels per HAC).
- **Endpoint secondari:**
  - lo stesso test sulle sessioni ≤ cutoff, marcato **CONTAMINABLE**;
  - A − C dopo il cutoff, prima del cutoff e sull'intera epoca;
  - per ogni book: Sharpe (√252·media/sd), max drawdown sulla ricchezza cumulata e turnover (nozionale scambiato / NAV precedente, ×252), su tutto il periodo, prima e dopo il cutoff;
  - conteggio dei `risk_event`;
  - serie del NAV in `nav.csv`.

**Stati del test:** `insufficient` con T < 3; `degenerate` con varianza nulla (ad esempio B identico ad A).

**Epoche.**
- Ogni rendimento va all'**epoca che ha deciso le posizioni** su cui è maturato: l'ultimo ciclo con un'epoca non successivo allo snapshot precedente.
- Le statistiche sono calcolate **solo per epoca**; il JSON non ha chiavi aggregate.

**Accesso al ledger:** solo lettura (URI `mode=ro`).

L'accuratezza di distillazione resta una misura della suite della Fase 3, non del ledger.

## Smoke replay in CI (60 sessioni, config approvata, LLM mock)

Mercato sintetico (`agent.sim`, 1000 giorni dal 2021-01-04), `FakeModels` dietro `ReplayModels` e LLM mock a regole.

**Finestra:** dal 2024-08-09 al 2024-10-31, a cavallo del cutoff: 29 rendimenti prima, 30 dopo. Durata circa 17 s (feature 13 s, book 1,7 s).

| Controllo | Esito |
|---|---|
| Passata 1 / passata 2 | 60/60 calcolate / 60 `done` |
| Rough vol | 16 run completi, 960 troncature |
| Invarianti della Fase 1 | ok su C, A e B |
| Fill | C 307, A 279, B 50 |
| Posizioni finali | C 16/16, A 16/16, B 16/16 |
| Gross finale | 0,46 / 0,46 / 0,34 |
| Epoche | 1: config `929563c0…`, hash del protocollo coincidente |
| Primario (dati sintetici, nessun significato) | T = 30, lag 3, p = 0,50 |

Il test `test_ci_smoke_replay_60_sessions` esegue proprio questo smoke. Lo stesso comando da CLI è `python -m agent.replay smoke`.

## Test

| File | Superati | Contenuto |
|---|---|---|
| `test_agent_replay.py` | 15 | Snapshot (round-trip e hash manomesso), provider senza futuro, finestra, round-trip del record compilato, invarianza al futuro (feature e ledger), D8 sul modello reale al confine, fallback D8, passata 1 ripristinabile e stop, passata 2 solo cache con recupero, interruzione dentro un ciclo più ripresa, due passate = una passata, CLI (feature, book, rifiuto di `--backend ollama` senza pin, snapshot ignoto, finestra vuota), smoke CI di 60 sessioni |
| `test_agent_report.py` | 6 | Formula del lag = protocollo; HAC = Newey–West scritto a mano (rel 1e-12) e p unilaterale; casi limite; statistiche dei book a mano; attribuzione all'epoca che decide (2 epoche: T = 10 e 9) e nessuna aggregazione; sola lettura e CLI |

**Suite backend completa** (8 min 54 s, `--continue-on-collection-errors`):
- **731 superati**: 708 più 21 nuovi, più 2 casi del test strutturale per `replay.py` e `report.py`;
- 1 saltato (`ollama`), 2 xfail e 2 xpass (FPR CWT);
- **5 falliti preesistenti**: 4 in `test_dislocation_hunter`, 1 in `test_markov_backtest`;
- 1 errore di raccolta preesistente (`test_quant_api`, D10).

Nessuna regressione. flake8 è pulito su `agent/`, `routes/agent.py`, `services/local_llm.py`, `models/allocation/` e sui test dell'agente.

## Replay completo: NON eseguito

Come da istruzioni, qui è stato eseguito soltanto lo smoke. I comandi per il run completo sono in `docs/agent/FINAL_REPORT.md`.
