# hyperliquid_archive — ricostruzione deterministica della forchetta del Mark Price (Track B, H5)

Pacchetto di **sola ricerca**: nessun ordine, nessuna chiave, nessun endpoint di conto. Serve a rispondere, con soli dati pubblici anteriori
all'inizio della convalida (2026-01-01, riga 1 di `docs/research/track_b_hl_01/registry.jsonl`), a una domanda: *quanto in basso può essere
stato il prezzo mark di Hyperliquid per le posizioni del libro H5 il 2025-10-09 → 13, e per quanto tempo?* Non esprime alcun verdetto su H5
(leva, liquidazione, rendimenti): quello è dell'audit.

> **Percorso del pacchetto.** Il lettore canonico del datakit è `backend/research/datakit/loader.py` (non `backend/datakit/loader.py`, che non
> esiste) e `backend/` non è un pacchetto Python: i moduli si lanciano **da `backend/`** come
> `python -m research.datakit.hyperliquid_archive.<modulo>` (non `python -m backend.datakit...`).

## Che cosa contiene

| Modulo | Funzione |
|---|---|
| `guard.py` | `assert_pre_validation_timestamp(ts_ms)`: limite letto dalla riga 1 del registro (atteso 2026-01-01T00:00:00Z; altrimenti `ValidationStartMismatch` e stop). Nessun flag, nessuna variabile d'ambiente lo sposta |
| `hl_client.py` | client `info` di Hyperliquid in sola lettura: pesi documentati (budget 1000/1200 al minuto, ≥ 1,15 s fra richieste), HTTP 429 con backoff esponenziale + jitter deterministico, `endTime` obbligatorio e guardato |
| `fetch.py` | acquisizione ripristinabile: `meta`, candele HL `1d`/`4h`, `fundingHistory`, file CEX 1m, `symbol_map.json` |
| `cex.py`, `symbols.py` | Binance Vision (klines, indice, mark), OKX `history-candles`, Bybit (file MT4 mensili, UTC+3 convertiti); regole `k`/`1000` |
| `h5_days.py`, `h5_days.csv` | l'elenco esatto delle 2724 coppie `(moneta, giorno)` con una posizione H5 aperta (tabelle dei trade registrate di `quantdesk-data/track_b_hl_01_v1`) |
| `ingest.py` | `ingest` e `verify` dei dati già presenti in locale |
| `markmath.py`, `grid.py` | matematica pura e griglia sincrona al minuto (nessun I/O) |
| `universe.py` | universo point-in-time e terzili di liquidità H5 (verificati contro i 2663 trade registrati: 0 differenze) |
| `derive.py` | uscite A–E, diagnostica oraria del premio, report di qualità, `MANIFEST` |

Le letture di parquet passano **solo** da `research.datakit.loader` (`load_hl_archive`, `load_registered_table`); il test del lettore unico
(`tests/test_datakit.py`) non è stato toccato.

## Passo per passo (da `backend/`)

```bash
cd backend
pip install -r requirements.txt -r requirements-datakit.txt      # httpx, pandas, pyarrow
export HL_ARCHIVE_ROOT=$PWD/data/crypto/hyperliquid_archive       # opzionale: sposta solo la cartella dei grezzi (git-ignored)
```

### 1. Ingest e verifica dei dati locali (opzionale)

```bash
python -m research.datakit.hyperliquid_archive.ingest ingest      # legge data/crypto/hyperliquid/oct2025_stress e data/crypto/bulk_cache/.../monthly
python -m research.datakit.hyperliquid_archive.ingest verify --sample 12
```

* Cartelle assenti → stato `absent`, codice di uscita 0, niente viene creato.
* I file mensili di Binance con mese ≥ 2026-01 **non vengono nemmeno aperti**; una riga ≥ 2026-01-01 dentro un file aperto ferma l'ingest con `PreValidationViolation`.
* I duplicati identici sono collassati, due righe con la stessa chiave e contenuto diverso sono un errore (`ConflictingDuplicates`).
* Esito: copie normalizzate in `$HL_ARCHIVE_ROOT/raw/local_ingest/` e `MANIFEST.csv` con lo sha256 di ogni ingresso e uscita.
* `verify` riscarica da API pubblica un campione stratificato (BTC, ETH, SOL e un sorteggio con seme) e conta le discrepanze riga per riga; se la rete non risponde segnala `unreachable` e non blocca nulla.

### 2. Acquisizione pubblica (ripristinabile: un file già presente non viene richiesto di nuovo)

```bash
python -m research.datakit.hyperliquid_archive.fetch plan         # quante richieste, quanti file
python -m research.datakit.hyperliquid_archive.fetch all          # HL: funding crash, 4h, 1d, funding h5-days (≈ 70 minuti per i limiti di peso)
python -m research.datakit.hyperliquid_archive.fetch cex --source binance --set crash
python -m research.datakit.hyperliquid_archive.fetch cex --source okx    --set crash
python -m research.datakit.hyperliquid_archive.fetch cex --source bybit  --set crash
python -m research.datakit.hyperliquid_archive.fetch cex --source binance --set h5-days
python -m research.datakit.hyperliquid_archive.fetch map          # symbol_map.json / unmapped_hl_native.json
```

Il registro di scaricamento è in `$HL_ARCHIVE_ROOT/fetch_log.jsonl`. Un 429 viene ritentato con attesa 5 s · 2^k (+ jitter fino al 25 %); dopo 8 tentativi
si ferma con `HLRateLimitError`. Per ricostruire `h5_days.csv` da zero servono le tre tabelle dei trade registrate (`quantdesk-data`, ramo `research/track-b-hl-01`):

```bash
python -m research.datakit.hyperliquid_archive.h5_days --trades-dir /percorso/a/track_b_hl_01_v1
```

### 3. Derivazione completa

```bash
python -m research.datakit.hyperliquid_archive.derive run --set all \
    --out ../../quantdesk-data/hl_mark_bracket_v1 \
    --local-dir $HL_ARCHIVE_ROOT/derived_local \
    --trades-dir /percorso/a/track_b_hl_01_v1            # facoltativo: verifica i terzili contro i trade registrati
python -m research.datakit.hyperliquid_archive.derive check --out ../../quantdesk-data/hl_mark_bracket_v1
```

* Memoria: una moneta per volta (picco ≪ 2 GB); l'Uscita A completa dei giorni h5-days va in `--local-dir` (≈ 150 MB), non nella cartella pubblicata.
* `MANIFEST.json` contiene lo sha256 di ogni file derivato, i confini temporali e il comando di rigenerazione; `MANIFEST.csv` anche lo sha256 di ogni input grezzo.
* Lettura dei derivati: `from research.datakit.loader import load_hl_archive; load_hl_archive("mark_bracket", root=...)`.

### 4. Test

```bash
python -m pytest tests/test_hl_archive_*.py -q
python -m pytest tests/test_datakit.py::test_loader_is_the_only_reader_of_the_dataset_in_the_backend   # fallisce già su main (9 file preesistenti): vedi il report
```

## Come è costruita la forchetta (sintesi; formule in `markmath.py`)

Il mark è la mediana di C1 = O + EMA₁₅₀ₛ(mid_HL − O), C2 = med(bid, ask, ultimo scambio HL), C3 = mediana pesata dei perp CEX (Binance 3, OKX 2, Bybit 2;
Gate e MEXC assenti). Il mid, il bid, l'ask e l'ultimo scambio di HL al minuto **non sono osservabili** prima della convalida: C1 e C2 sono scenari.

* `mark_opt` = max(O, C3) (C1 = O, C2 libero: limite superiore per ogni C2); `mark_mid`: C1 = O(1 + p̃), C2 = O(1 + d̂) con d̂ la deviazione ricostruita (forma della base CEX,
  scalata finché la media oraria raggiunge il `premium`, limitata dal range della barra 4h) e p̃ = EMA₁₅₀ₛ(d̂) con α(Δt) = 1 − e^{−Δt/150} su passo irregolare; senza riga di `fundingHistory` d̂ = base CEX (λ = 1, stato 2) e **mai** C1 = O, che è lo scenario `mark_opt` e basta; se il `premium` supera quanto la barra 4h consente (stato 3, «pinned») sotto lo stress CEX si pone un pavimento piatto al `premium`.
* `mark_pess_bar` = minimo della barra 4h su tutti i 240 minuti; `mark_pess_sync` = quel minimo nell'intorno ±2 minuti del minuto di panico CEX e rilassamento esponenziale τ = 150 s.
  Ordine garantito: `pess_bar ≤ pess_sync ≤ mid ≤ opt`. Orientata per posizioni **lunghe**.
* Il `premium` di `fundingHistory` (media oraria di campioni a 5 s) **non** è mai trasformato in un prezzo puntuale: è un vincolo integrale (|P̄| ≤ media di |mid − O|/O) e una
  diagnostica della durata (`premium_hourly_diag`: ρ = |P̄|/D e durata minima della dislocazione).
* Griglia a tre soglie: ogni serie è riportata al massimo 3 minuti, l'età è salvata (`age_*`) e `valid_g0 ⊆ valid_g1 ⊆ valid_g3` (max_gap 0/1/3 minuti, insiemi annidati con valori identici).

Limiti dichiarati: elenco completo in `quality_report.md` del dataset.
