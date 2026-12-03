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
