# hl_mark_bracket_v1

Derivati compatti della ricostruzione deterministica del Mark Price di Hyperliquid (forchetta pessimistica / centrale / ottimistica)
per la finestra del crash 2025-10-09 → 13 e per i giorni H5 della scoperta. Solo dati pubblici anteriori al 2026-01-01
(inizio della convalida, riga 1 di `docs/research/track_b_hl_01/registry.jsonl`). Nessun verdetto su H5.

Si legge **solo** con `research.datakit.loader.load_hl_archive(kind)` (stochastic-manifold-engine): il lettore verifica lo sha256
di ogni file e applica la guardia sulle date a tutta la colonna del tempo. Generato da `research.datakit.hyperliquid_archive.derive`
(insieme `{set_name}`); comando di rigenerazione completo in `MANIFEST.json`.

| kind | file | tempo | contenuto |
|---|---|---|---|
| `grid_1m_window` | `grid_1m_crash_2025-10-09_2025-10-13.parquet` | `ts_ms` | Uscita A: griglia sincrona al minuto (indice, perp CEX, C3, barre HL, premium, età dei campioni, soglie max_gap 0/1/3) |
| `universe_pit` | `universe_pit_part*.parquet` | `day_ms` | Uscita B: universo point-in-time (giorni con scambi reali, terzile H5, ritirata sì/no) |
| `daily_summary` | `daily_summary.parquet` | `day_ms` | Uscita C: minimi giornalieri HL / CEX / indice con minuto esatto, funding e statistiche del premio |
| `exec_pess` | `exec_pess_part*.parquet` | `ts_ms` | Uscita D: prezzo di esecuzione pessimistico di una liquidazione (barra / sincrono) con slittamento |
| `mark_bracket` | `mark_bracket_part*.parquet` | `ts_ms` | Uscita E: `mark_pess_bar <= mark_pess_sync <= mark_mid <= mark_opt` e flag di qualità |
| `premium_hourly_diag` | `premium_hourly_diag.parquet` | `hour_start_ms` | diagnostica integrale oraria del `premium` (rho, durata minima della dislocazione) |
| `candles_1d_n0` | `candles_1d_n0.parquet` | `day_ms` | barre giornaliere sintetiche (n = 0), marcate esplicitamente, con `pre_first_trade` |

Metadati: `symbol_map.json`, `unmapped_hl_native.json`, `h5_days.csv` (+ provenienza), `quality_report.md/.json`, `MANIFEST.json`, `MANIFEST.csv`
(sha256 di ogni input grezzo e di ogni derivato). I grezzi non sono nel repository.

## Legenda delle colonne principali

* `mid_status` (uscita E): 0 = deviazione ricostruita con la media oraria uguale al `premium`; 1 = solo il `premium` (nessuno stress CEX dello stesso segno);
  2 = nessuna riga di funding, si usa la base CEX (mai C1 = O); 3 = «pinned»: neppure il range della barra 4h raggiunge il `premium`, pavimento piatto al `premium`.
* `gap_class` / `valid_g0` / `valid_g1` / `valid_g3` / `age_*` (uscite A ed E): età in minuti dell'ultimo campione osservato di ogni serie richiesta (indice, perp Binance),
  al massimo 3 minuti di riporto; `valid_gN` = tutte le serie richieste hanno età ≤ N (insiemi annidati con valori identici); una riga con `gap_class` = 4 non ha prezzi.
* `c3_sources_used` (B = Binance, O = OKX, Y = Bybit) e `c3_total_weight` (somma dei pesi grezzi 3 / 2 / 2 delle fonti presenti): C3 è la mediana pesata rinormalizzata.
* `has_cex_reference` = falso per le monete native HL (o senza file CEX): vi sono popolate solo le colonne HL (`hl_4h_*`, `hl_1h_*`).
* `hl_4h_n0` = nessuno scambio nella barra 4h del minuto: barra con n = 0 oppure barra assente dentro la serie (l'endpoint omette le barre senza scambi; prima della prima barra
  il buffer non arriva e il valore è ignoto, non n = 0). Mai usata: `hl_4h_low`, `mark_pess_*` e `exec_pess_*` restano NaN.
* `cex_low_below_pess` = scarto relativo (0 = mai sotto) fra il minimo CEX del minuto e `mark_pess_sync`.
* `exec_ref_cex` = minimo fra i minimi del minuto dell'indice e dei perp CEX disponibili; `exec_pess_*` applicano lo slittamento registrato del terzile (5 / 15 / 30 bp, `slip_bp`).
* `premium_hourly_diag`: `hour_start_ms` è l'inizio dell'ora mediata e `premium_avg` la media oraria dei campioni a 5 s (riga di funding timbrata alla FINE dell'ora, verificato nel report; l'ultima ora del 2025-12-31 ha premium NaN: la sua riga è timbrata 2026-01-01T00:00 e non viene mai richiesta), `hl_low_dev` la dislocazione
  massima della barra 4h contro l'indice, `rho` = |premium| / dislocazione massima, `min_duration_s` = limite inferiore della durata della dislocazione (nessuna soglia applicata).
