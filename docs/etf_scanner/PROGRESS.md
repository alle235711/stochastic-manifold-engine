# etf_scanner — progress log

## 2026-12-02 — Step 1 (pacchetto multi-venue + calibrazione giornaliera pre-registrata)

Fatto (ramo `claude/etf-scanner-multi-venue-ngux49`):

- `backend/etf_scanner/` (nuovo; nessun file esistente modificato, i file congelati del protocollo SME intatti):
  - `venues.py`: XETRA `.DE`, Borsa Italiana `.MI`, LSE `.L` (GBX/GBP/USD dal catalogo), Euronext `.PA`/`.AS`,
    NYSE/NASDAQ senza suffisso, con tz IANA, calendario exchange_calendars, valuta, orari, chiusure anticipate,
    `minutes_to_close`, `last_closed_session`, `offset_session`;
  - `bars.py`: `MultiVenueYahooSource` (sottoclasse di `services.intraday_bars.BarSource`, riusa
    `agent.data.market_cache.fetch_with_retry`; suffisso conservato, nessun passaggio da `yahoo_symbol`), giornaliero
    aggiustato / grezzo con dividendi, intraday 5m/15m filtrato sulla seduta della borsa con minuti alla chiusura;
  - `universe.py` + `data/etf_catalogue.csv` (66 listing): filtro leva/inversi, tipo di quotazione via
    `services.ticker_lookup` con fallback sui meta-dati del grafico e cache locale, de-dup per ISIN (EUR, liquidità,
    primario) e per esposizione;
  - `signals.py`: trend (pendenza annualizzata del log-prezzo, R², % mesi positivi, max drawdown, 6/12 mesi) e calo
    brusco (≥ 4 % dal massimo dividend-corretto delle ultime k ∈ {2,3,5} sedute; versione σ̂-EWMA di
    `agent.sniper.levels`), `provisional_drawdown` per l'intraday;
  - `study_rules.py` / `study_daily.py`: studio pre-registrato (`prereg | amend | freeze | run`).
- `backend/requirements-etf.txt` (`exchange_calendars==4.13.4`); `requirements.txt` invariato.
- Test `backend/tests/test_etf_scanner_*.py` (80) + `test_sniper_neutrality.py` verde.
- Studio: `docs/research/ETF_REBOUND_CALIBRATION.md` — esito nullo (rimbalzo 0 ± 0,15 % a una seduta); pannelli
  in `quantdesk-data/etf_rebound_v1/`.

Decisioni:

- Calendari: XETRA e Borsa Italiana sono chiuse il 24 e il 31 dicembre (non mezza giornata); mezze giornate LSE
  12:30, Euronext 14:05, NYSE 13:00. I test fissano i fatti di exchange_calendars 4.13.4.
- `screener/basket.py` non usato.
- Cutoff 2026-08-01 via `research.holdout_guard` con finestre esplicite (non il file di protocollo del Reader).

Aperto per lo Step 2:

- `bars.normalize_daily`: `open_ok` accetta le barre degeneri (O=H=L=C) di Yahoo sui listing europei prima del
  2017; per un uso come prezzo d'esecuzione vanno escluse (oggi il file è hashato nello studio: una modifica è
  codice nuovo dello scanner, non dello studio congelato).
- Scanner live (intraday): `MultiVenueYahooSource.bars` + `signals.provisional_drawdown` sono pronti ma non sono
  ancora collegati a un processo, a una route o al frontend.

## 2026-12-03 — Step 2 (guard dei dati, studio first-passage, scanner pre-close, storage, runner)

Nota di ricostruzione: il codice dello Step 1 non era mai arrivato su GitHub (push negato nella sessione
precedente). È stato ricostruito dalla trascrizione di quella sessione e verificato contro gli sha256 della
pre-registrazione `etf_rebound` (7 file su 7 identici; riga 1 del registro identica per hash di catena). Le righe 2–5
del registro `etf_rebound` e la cartella `results/` esistono solo nel bundle dello Step 1 (commit cb0366d, 542d62b,
ee1a4c8, non pubblicati): lo Step 2 usa quindi un registro proprio (`docs/research/etf_hitting_time/registry.jsonl`),
ancorato all'hash della riga 1 di `etf_rebound` e agli sha256 dei pannelli.

Fatto (ramo `ccr-d9f6206b-mqohan`, entrambi i repo):

- `bars.py`: guard di qualità — barre piatte O=H=L=C e a volume zero (quando il listing riporta volumi) azzerate sul
  giornaliero ed eliminate sull'intraday (sull'intraday una barra piatta con almeno uno scambio resta); coerenza del
  close tra listing con stesso ISIN e stessa valuta ISO (1 fratello: confronto a coppie, entrambi azzerati; ≥ 2:
  mediana del gruppo incluso sé stesso; tolleranza 1,5 %). Attivo di default in `MultiVenueYahooSource`, opzionale
  (`quality_guard=False`) in `normalize_daily` / `normalize_intraday`, così i pannelli congelati dello Step 1
  restano riproducibili.
- `hitting.py` (puro): first passage di `P_tp = E·(1+δ)` dalla seduta t0+1 — gap up con open valido ≥ P_tp → fill
  all'open; altrimenti High ≥ P_tp → fill a P_tp; prima barra non valida prima del fill → percorso censurato; MAE
  conservativo (sul fill a tocco conta il minimo della seduta del fill) e `mae_prior`; dividendi aggiunti; ritorno
  della policy "take profit, altrimenti vendo al Close[t0+H]".
- `study_rules.HT_*` + `study_hitting_time.py`: pre-registrazione (riga 1, entry
  `26d779a3a18d9170245b9f80c5da6d15f9abaf5457ab03940c878c92660de9aa`, push prima di leggere i pannelli; copia in
  `quantdesk-data/etf_hitting_time_v1/PREREG.json`) e run a colpo unico sui pannelli `etf_rebound_v1`
  (sha256 verificati prima del parsing, finestra via `research.holdout_guard`, ultima uscita ≤ 2026-07-31).
- `preclose_scanner.py`: finestra T−25…T−5 per borsa (exchange_calendars: mezze giornate, DST, fusi),
  `dd_k` provvisorio ≥ 4 % (k = 3), trend regolare a t−k, prezzo nel quarto basso del range della seduta, età del
  prezzo ≤ 30 min, coerenza con i listing fratelli; target = prezzo · 1,005.
- `storage.py`: `backend/data/etf_scanner.db` (git-ignored) con `monthly_history`, `intraday_bars_archive`,
  `scanner_signals` (PK `(isin, trigger_date)`, stati PRE_CLOSE_TRIGGERED → TP_FILLED | EXPIRED | CENSORED) e
  `signal_events` (append-only, trigger SQLite); export CSV/JSON.
- `runner.py`: `python -m backend.etf_scanner.runner scan|loop|track|record|monthly|export-monthly|signals|status`;
  notifiche stdout / JSONL / e-mail opzionale (variabili `EMAIL_*`, mai stampate), nessun import da `automation/`
  o `alerts/`.
- Test: `test_etf_scanner_{quality,hitting,preclose,storage,runner}.py` (+ i test dello Step 1).
- Studio (riga 2 del registro, entry `f8eeb813…`): **esito nullo**, nessuna configurazione proposta. Primaria UCITS
  k = 3, δ = 0,5 %: 310 eventi, fill 73,7 % a 1 seduta e 93,8 % a 20 (baseline 46,7 % e 90,8 %); policy a H = 20
  +0,10 % [−0,71; +0,75] lordo, −0,00 % netto 10 pb, −0,40 % netto 50 pb, contrasto −0,06 %; il 6,2 % non eseguito
  a 20 sedute vale −13,7 % in media. Report: `docs/research/ETF_HITTING_TIME_CALIBRATION.md`.

Decisioni:

- CENSORED è un quarto stato terminale aggiunto ai tre della richiesta: senza, un buco nei dati lascerebbe un
  segnale aperto per sempre. Un segnale con una barra non valida resta aperto (`data_issue`) e viene riletto da
  t0+1 a ogni `track`; diventa CENSORED solo se dopo h_max + 5 sedute il percorso non è ancora valutabile.
- Un tocco del target negli ultimi minuti di t0 (dopo l'entrata pre-close) non conta, né nello studio né nel
  tracker (conservativo).
- Il dividendo con data ex OGGI non è noto intraday: è preso come 0 (un calo pari al dividendo si somma a `dd_k`).
- Lo scanner, il tracker e il recorder live leggono dati dopo il 2026-08-01 per costruzione: sono strumenti
  operativi. Uno studio su ciò che archiviano richiede una pre-registrazione propria.

## 2026-12-03 — Step 3 (livelli peak-recovery, doppia barriera, mappa esplorativa, universo, API e pagina)

Fatto (ramo `ccr-d9f6206b-mqohan`):

- **Livelli** (`hitting.barrier_levels`): `P_peak` = massimo delle k sedute prima del calo (`P_entry / (1 − dd_k)`),
  `P_entry` = prezzo pre-close del trigger, `P_tp = P_peak·(1 − 0,005)`, `P_sl = P_entry·(1 − 0,01)`; esempio
  picco 100 / ingresso 96 → TP 99,50 (+3,65 %), SL 95,04. `first_passage` (studio chiuso) è invariato.
- **Doppia barriera** (`hitting.double_barrier`, `double_barrier_path`): il gap all'apertura decide la barra (uscita
  all'open); una barra che tocca entrambi i livelli è SL (conservativo) con l'esito ottimistico in colonna propria
  (`status_opt`, `ret_opt`); `stop_mode="close"` = stop su Close ≤ P_sl con uscita alla chiusura (il TP resta
  limite intraday, nessuna ambiguità); barra non valida prima dell'uscita → censurato; dividendi aggiunti; MAE.
- **Scanner e storage**: `PreCloseConfig(tp_gap, sl_pct, stop_mode)`; `scanner_signals` schema 2 (`PRAGMA
  user_version`; la tabella dello schema 0 è rinominata `scanner_signals_v1`, righe intatte) con `peak_price`,
  `entry_price`, `take_profit_price`, `stop_loss_price`, `expected_gain_pct`, `outcome_optimistic`,
  `ret_optimistic`, `both_touched_same_bar`; stati PRE_CLOSE_TRIGGERED → TP_FILLED | SL_HIT | EXPIRED | CENSORED.
  Valori validati in Python (INSERT OR IGNORE ingoierebbe anche un CHECK fallito).
- **Mappa esplorativa** `explore_rebound_drivers.py` (studio `etf_peak_recovery`, registro proprio, riga 1 piano
  pushata prima del calcolo, riga 2 mappa; 1728 righe, nessun passa/non passa, K cumulato 1835):
  `docs/research/ETF_PEAK_RECOVERY_EXPLORATION.md`. Regola base UCITS: TP 24,8 %, SL 73,7 %, lordo +0,19 %
  [−0,11; +0,51], netto 50 pb −0,31 %; stop più largo, stop sulla chiusura e filtro idiosincratico migliorano la
  maggior parte dei confronti in-sample (candidati, non risultati).
- **Universo**: catalogo da 66 a 98 listing (72 fondi dopo la dedup ISIN): difesa, small cap, mercati emergenti,
  cyber/robotica, biotech/healthcare innovation, clean energy / E&P, banche/finanziari USA, industriali S&P 500;
  benchmark USA ITA, XBI, KRE, XOP, IJR, VWO, FXI, IGV; XSPS.L (inverso) e TQQQ (3×) catalogati per essere esclusi
  dal filtro. Verifiche: OpenFIGI (ISIN → nome del fondo) e meta-dati Yahoo (tipo, valuta, borsa, nome, prima barra).
- **API** `routes/etf_scanner.py` → `etf_scanner/query.py` (SQLite `mode=ro`, mai creato né migrato dalla route):
  `GET /api/etf-scanner/{status,signals,outcomes,monthly,universe}`; `monthly?format=csv` è un allegato CSV; ogni
  risposta JSON porta il `disclaimer` fisso e nessun NaN. Smoke: stanza `etf-scanner` in `scripts/smoke_rooms.py`.
- **Frontend** `/etf-scanner` → `pages/quant/EtfScannerPage.jsx` (NAV_ITEMS `etf-scanner`, FASE 4 e "Sintesi &
  Segnali"), helper puri `lib/etfScanner.js`, client in `lib/api.js`, fixture `lib/__fixtures__/etfScannerPayload.js`,
  test id `constants/testIds/etfScanner.js`. Polling 60 s con segnali aperti, 5 min senza, fermo a scheda nascosta.
- Test: `test_etf_scanner_{barrier,explore,api}.py` nuovi, gli altri aggiornati; frontend `lib/etfScanner.test.js`,
  `pages/quant/EtfScannerPage.test.jsx`, `config/navigation.test.js`.

Decisioni:

- ZPRR.DE (Russell 2000) escluso: stesso `index_key` di IWM, che resta (è nei pannelli congelati e nei test).
  SXRG.DE (MSCI USA Small Cap ESG Enhanced CTB) è la riga UCITS small cap USA.
- ITA e IGV sono quotati su Cboe BZX: venue `NYSE` (stesso calendario XNYS).
- La mappa non include i listing nuovi (pannelli congelati prima dell'ampliamento). Qualunque studio sull'universo
  ampliato richiede nuovi pannelli e una nuova pre-registrazione.
- La route `universe` non verifica il tipo di quotazione (rete): lo fa il runner (`build_universe`).
