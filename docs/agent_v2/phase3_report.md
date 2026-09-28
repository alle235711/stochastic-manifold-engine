# Elfo DSS v2 — report della Fase 3 (Fast-Pulse)

## Moduli

**`models/pulse/`** (puro, §3.2):
- `profile.py`: rendimenti di barra (la barra 1 include il gap overnight da C_{t−1}) e profilo v_k su x = r/σ̂₁, con x² winsorizzato al 99,5% del pool. Nel profilo entrano solo le righe (ticker, seduta) complete. V_k è la somma cumulata.
- `detectors.py`:
  - z = ln(P/C_{t−1}) / (σ̂₁ √V_k);
  - eventi `shock_down` (z ≤ −z*) e `breakout_up` (z ≥ z*);
  - ampiezza B_k = frazione dell'universo con |z| ≥ 2;
  - prossimità alle uscite: `protective_breach_intraday` se ln P ≤ ℓˢ, `target_reached_intraday` se ln P ≥ ℓᵗ.
- `calibration.py`: calcola sulle sole sedute **precedenti** alla data di calibrazione, altrimenti `ValueError` (anti look-ahead).
  - z* = quantile 1 − α_td del massimo giornaliero M_{i,d} = max_k |z|;
  - B* = quantile 1 − α_sys di max_k B_{d,k};
  - versione = SHA-256 di parametri, date e array.

**`agent/pulse.py`** (job orario):
- **Archivio proprio** `agent_intraday.db`, con tabelle `pulse_runs`, `pulse_events` e `pulse_calibration`.
- **Riferimenti EOD congelati:** σ̂₁, C_{t−1} e spread dal record compilato dell'ultimo EOD, livelli di uscita e posizioni dei book A, B, X e H dal ledger. Il pulse non ricalcola alcuna grandezza giornaliera.
- **Elaborazione per barra:** ogni barra chiusa e non ancora elaborata della seduta, con recupero delle ore perse, produce:
  - eventi idempotenti, con chiave seduta|fine barra|ticker o GLOBAL|tipo;
  - voci di revisione, fuse per (ticker, tipo) con i book coinvolti;
  - una riga in `pulse_runs` con ritardo osservato, versione di calibrazione e as_of del riferimento.
- **Barra in corso:** mai elaborata. Senza una barra nuova il run è un no-op, e così festività e mezze sedute si gestiscono in base ai dati.
- **Base di prezzo:** le daily di yfinance sono rettificate retroattivamente (dividendi, split), le 60m no. Ogni prezzo intraday viene quindi portato sulla base del riferimento EOD con il fattore C_{t−1}(daily) / C_{t−1}(ultima barra 60m della seduta precedente): in live vale circa 1, nel replay elimina la rettifica accumulata. La calibrazione usa come C_{d−1} l'ultima barra 60m della seduta precedente.
- **Book X** (approvato al GATE 0): un `protective_breach_intraday` su una posizione di X viene venduto alla chiusura della barra con il fill `prezzo · (1 − (semi-spread + 10 bps))` e registrato in `exit_fills` (intraday = 1, slippage rispetto al livello). All'EOD successivo il ciclo mette la posizione in cooldown.
- **Email facoltativa** (`notify_items`): priorità ≥ 3, al più 10 al giorno, tramite `alerts/email_sender.send_alert_email` con model = `"pulse"`. **Disattivata** (GATE 0).
- **Calibrazione settimanale versionata:** `run_calibration(cfg, cache, store, data)`. Il daemon la pianifica al sabato alle 10:00 di New York (Fase 7).

**`agent/review.py`** (usato già qui, completato in Fase 5):
- archivio proprio `agent_review.db`;
- priorità deterministica del §3.4 con i termini registrati;
- id idempotente per (seduta, barra o EOD, ticker o GLOBAL, tipo);
- scadenze: le voci intraday scadono all'EOD della seduta, le voci EOD all'EOD successivo.

## Calibrazione reale

Data 2026-09-26 (sabato); finestra 250 sedute, dal 2025-09-29 al 2026-09-25; 107 ticker; 7,4 s. Output in `phase3_calibration.txt`.

| Grandezza | Valore |
|---|---|
| Profilo v (barre 09:30 … 15:30) | 0,645 · 0,112 · 0,070 · 0,040 · 0,037 · 0,053 · 0,044 |
| z* (α_td = 0,005) | **5,01** |
| B* (α_sys = 0,02) | **0,31** |
| Osservazioni (ticker-sedute / sedute) | 26.677 / 250 |
| Versione | `d4ad1f750281c36e` |

**Lettura.** La prima barra concentra davvero la maggior parte della varianza giornaliera: sui dati reali (un campione di 22 ticker, giugno–settembre 2026) il gap overnight vale il 43% della varianza, la prima ora il 35% e le altre 5,5 ore il 23%. Il 69% della prima barra si ritrova anche con le mediane, quindi non dipende dalle code.

z* = 5,01 è alto perché le code sono pesanti (i gap sulle trimestrali superano spesso 5σ). Per costruzione i falsi allarmi restano circa 0,5 al giorno sull'universo. Un primo tentativo dava z* = 8,1 perché mescolava daily rettificate e 60m non rettificate. L'errore è stato corretto con il fattore di base descritto sopra.

## Test

| Test | Criterio | Esito |
|---|---|---|
| GBM sintetico con profilo a U noto, 100 ticker × 500 giorni, soglia calibrata sulla prima metà | tasso di allarme nella seconda metà dentro l'IC binomiale al 99% di α_td | **142 allarmi su 25.000** (IC 97–155); z* = 3,38 |
| Profilo stimato contro vero (60 sedute × 100 ticker) | ‖v̂ − v‖∞ ≤ 0,01 | **0,0068** |
| N1: EOD con e senza pulse (11 sedute, due cali intraday del 35%) | C, A, B, A0 byte-identici (tutte le tabelle per book, cascata, feature store) | superato; X diverge come previsto (uscite intraday, poi cooldown) |
| Barra in corso esclusa | alle 12:32 solo le barre che finiscono alle 10:30 e alle 11:30; alle 12:34 anche quella delle 12:30 | superato |
| Anti look-ahead della calibrazione | solo sedute precedenti; `ValueError` altrimenti | superato |
| Idempotenza degli eventi | secondo run identico: nessun evento nuovo e hash invariati (intraday, revisione, book X) | superato |
| Calcolo del pulse su 120 ticker (download escluso) | < 5 s | superato: 2,9 ms per 7 barre × 120 ticker |

Durante lo sviluppo il test N1 ha segnalato una differenza. La causa era nel test: i due ambienti scrivevano l'universo sintetico in directory temporanee diverse, quindi l'hash della config e l'id d'epoca differivano. Il file dell'universo di test è ora indirizzato per contenuto, e l'invariante vale senza eccezioni.
