# Elfo DSS v2 — report della Fase 1 (transizione di epoca, dati, motore di calcolo)

## 1.1 Chiusura formale dell'epoca v1

Report in sola lettura: `docs/agent_v2/v1_closure.{md,json}`, prodotto da `agent/diagnostics/v2/close_v1.py`.

- Nessun ledger v1 esiste su questa macchina: 0 epoche, 0 sessioni, 0 cicli live, nessun replay. La v1 è rimasta `"enabled": false` e il fingerprint del modello non è mai stato fissato.
- **Statistiche per book (C, A, B):** non disponibili.
- **Endpoint primario v1:** non calcolabile (T = 0).
- **Hash degli artefatti v1 congelati:**

| Artefatto | SHA-256 |
|---|---|
| config (canonico) | `929563c0…5187` |
| protocollo | `51e32ab0…95023` |
| prompt | `ccc2d07e…ba72` |
| Modelfile | `f66d5d04…c7a5` |

- Nessun record v1 è stato modificato. La config v1 resta caricabile e il suo hash è verificato da un test.

## 1.2 Configurazione v2

- `backend/agent/agent_config_v2.json` è validato da `AgentConfigV2` in `agent/config.py`, un'aggiunta in coda: le classi v1 sono intatte e riusate dove il gruppo non cambia.
  - Validazione pydantic strict: `extra="forbid"`, modello frozen, URL LLM solo loopback.
  - Hash canonico SHA-256 come in v1.
- **Universo congelato:** `backend/agent/universe_v2.csv` contiene 107 ticker ordinati, con nome, settore, fonte (sp100 / basket), prima barra e valori dei filtri alla data di congelamento (2026-09-28).
  - SHA-256 `310cc841711dfc05cbb0f5b3e289bdeeb8cb29e7e12eb7cf6dba6afbc90686bf`, registrato nella config.
  - `load_config_v2()` rifiuta un file con hash o dimensione diversi.
- **Id anonimi:** `A001…A107`, da una permutazione con seed per epoca (`id_mapping(..., width=3)`; `anonymization.id_width = 3`, validato ≥ 3).
- **Gruppi ancora `pending_approval: true`:** `exits`, `pulse`, `review`. Si consolidano al congelamento del protocollo (GATE 2).
- **Worker:** P = min(cpu − 2, `max_workers` = 8, RAM disponibile / `worker_mem_mib`), almeno 1.
  - `worker_mem_mib` = 300 MiB: il picco misurato di un worker del motore è 207 MiB, sotto la stima di 500 MiB della Fase 0, che includeva la reimportazione dello script.
  - Il limite di memoria protegge l'host; per N4 i risultati non dipendono da P.

## 1.3 Cache di mercato (`agent/data/market_cache.py`)

- **Storage:** SQLite WAL con `busy_timeout`. Tabelle `daily`, `h60` (tempi UTC, `bar_end` = min(inizio + 60 min, chiusura della seduta)), `status` (flag `data_missing` per ticker e intervallo) e `fetch_log`.
- **Aggiornamento:**
  - batch da 50 ticker, 3 tentativi con backoff 1–2–4 s, riprovando solo i simboli mancanti;
  - incrementale dall'ultima data meno 10 giorni di sovrapposizione;
  - se la sovrapposizione non coincide (rettifica di Yahoo dopo un dividendo o uno split), la storia del ticker viene riscaricata e sostituita.
- **Regola della barra chiusa:**
  - daily: la barra del giorno d entra solo dopo la chiusura della seduta più 3 min;
  - 60m: solo se `bar_end` ≤ ora − 3 min, quindi la barra in corso viene scartata;
  - il ritardo osservato fra fine barra e disponibilità si registra nel `fetch_log`.
- **Chiusure anticipate:** alle 13:00, aggiunte ad `agent/nyse.py` (giorno dopo il Ringraziamento, 3 luglio, 24 dicembre, quando sono sedute), coerenti con le mezze sedute osservate nella Fase 0.
- **Provider:**
  - `CacheProvider` (interfaccia `FrameProvider` più `intraday()`);
  - `HistoricalCacheProvider` per il replay: orizzonte esplicito, `AssertionError` su qualsiasi richiesta oltre l'orizzonte o su barre successive all'istante richiesto;
  - `read_daily()` in sola lettura per i worker, con asserzione anti look-ahead;
  - `frozen_copy()` crea copie indicizzate per contenuto per i replay.
- **CLI:** `python -m agent.data.market_cache refresh [--h60] | status`.

**Stato della cache reale** (`backend/data/market_cache.db`, git-ignored), popolata il 2026-09-28 dopo la chiusura:

| Tabella | Righe | Serie | Dal | Al |
|---|---|---|---|---|
| daily | 209.094 | 108 (107 + EURUSD=X) | 2019-01-02 | 2026-09-28 |
| h60 | 543.101 | 107 | 2023-10-30 13:30 UTC | 2026-09-28 20:00 UTC |

Download: 22,6 s per le daily e 75,9 s per le 60m (730 giorni); nessun ticker `data_missing`, nessuna rettifica rilevata.

## 1.4 Motore di calcolo (`agent/compute/engine.py`, `cache.py`)

Stadi T0–T3 dell'ADR-01:
- **T0:** pannello allineato dei rendimenti, σ̂₁ e qualità dei dati per ticker.
- **T1:** rough volatility, parti CWT con σ_h unitario ed energia HF, per ticker, in un `ProcessPoolExecutor` con:
  - start method `spawn` e BLAS a un thread, impostato nell'ambiente del padre prima del pool;
  - chunk da 5 e al più P task in volo, ciascuno con la propria scadenza: un task scaduto dà feature `None` con motivo `timeout`, poi il pool viene ricostruito e i task innocenti ripartono;
  - su `BrokenProcessPool` ricostruzione del pool e riesecuzione dei chunk colpiti un ticker alla volta: chi abbatte il worker diventa `worker_crash`, gli altri vengono recuperati;
  - lettura degli OHLCV dalla cache per chiave di ticker, con verifica dello SHA-256 dell'input contro l'hash del padre (`input_changed`).
- **T2:** QD, grafo metrico GAP_Z e cluster, e riferimento GAP_Z nel padre.
- **T3:** il Compiler.

**Refactoring del Compiler, a comportamento invariato:** `compile_cycle` ora chiama `ticker_parts` (lavoro per ticker) e poi `compile_from_parts`.
- S_C si ricalcola con la stessa formula della v1 (`A / σ_h · Σ`) dal risultato a σ unitario, quindi con la stessa aritmetica.
- I test v1 di Compiler, ciclo e replay (74) passano senza modifiche, compreso il replay bit-identico D8.

**Cache content-addressed:**
- chiave (ticker, as_of, versione T1, SHA-256 degli array float64 letti più i parametri);
- gli errori dei modelli non si mettono in cache;
- i risultati passano sempre dallo stesso round-trip JSON, sia che vengano dai worker, dal percorso in-process o dalla cache.

**Fast Loop v2:** `run_fast_loop_v2` in `agent/fast_loop.py` usa lo stesso record compilato della v1, con una chiave v2 che include universo, versione T1 e namespace.

## 1.5 Test

| File | Test | Contenuto |
|---|---|---|
| `test_agent_v2_config.py` | 19 | config v2, universo con hash, id A001, formula dei worker, config v1 invariata |
| `test_agent_v2_market_cache.py` | 7 | batch da 50 e `data_missing`, retry e backoff, incrementale più rettifica, barra daily dopo la chiusura, barra 60m in corso esclusa e fine barra (16:00 e 13:00), anti look-ahead dei provider, copia congelata |
| `test_agent_v2_engine.py` | 5 + 1 `slow` | **N4** (P = 0, 1, 4: hash del feature store identico su 3 sessioni), timeout, crash isolato con pool ricostruito, hit e miss della cache, input cambiato, benchmark |

Il marker `slow` è registrato in `pytest.ini` e saltato di default (`RUN_SLOW=1` per eseguirlo), come `ollama`.

## GATE 1

**T_EOD misurato** (benchmark `slow` sull'universo reale, 107 ticker, as_of 2026-09-28, cache di calcolo vuota):

| P | T0 (s) | T1 (s) | T2 (s) | T3 (s) | T_EOD (s) | Picco RSS per worker |
|---|---|---|---|---|---|---|
| 2 | 0,13 | 567 | 84 | 0,15 | **651** (10,9 min) | 207 MiB |
| 4 | 0,14 | 472 | 85 | 0,06 | **557** (9,3 min) | 207 MiB |

- **T2 include la ricostruzione una tantum del riferimento GAP_Z** (36 grafi, circa 75 s). A regime, cioè con i gap già nel feature store, T2 vale circa 8 s.
- **La scalabilità da 2 a 4 worker è modesta.** La macchina è un portatile con Intel i5-1035G1, 4 core fisici e 8 thread, frequenza scalata al 60% (throttling). Inoltre la memoria disponibile era di circa 1,4 GiB con swap pieno.
- T_EOD resta comunque sotto la soglia di 30 minuti: il fallback a tier non serve e la decisione della Fase 0 è confermata (**calcolo completo**).
- Nessun timeout e nessun crash sui dati reali.

**Determinismo:** N4 verificato (hash del feature store identico con P = 0, 1 e 4). Le riduzioni trasversali avvengono nel padre, in ordine di ticker.

**Cache di calcolo:** nel test gli input identici danno solo hit con record identico, e un ticker con storia modificata dà un solo miss. Su un secondo ciclo con dati invariati T1 si riduce alla lettura degli input (0,6 s per 107 ticker) e al loro hash (0,09 s), misurati sulla cache reale.

**Report di chiusura della v1:** sopra, al punto 1.1.
