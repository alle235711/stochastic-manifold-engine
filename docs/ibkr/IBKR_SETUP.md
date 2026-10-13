# IBKR — configurazione del livello dati (piano gratuito, sola lettura)

Questo backend usa Interactive Brokers **solo per leggere dati**. Nessun modulo importa o chiama
un'API d'ordine: lo verifica `tests/test_ibkr_no_orders.py`. Ogni connessione è aperta con
`readonly=True`: lo verifica `tests/test_ibkr_readonly.py`.

## 1. Impostazioni di TWS

In TWS, *File → Impostazioni globali → API → Impostazioni*:

| Voce | Valore |
|---|---|
| Abilita ActiveX e Socket | **attivo** |
| API solo lettura | **attivo** (resta attivo: il backend non ha bisogno di scrivere) |
| Porta socket | **7496** per il conto reale, **7497** per il conto paper |
| Consenti connessioni solo da localhost | **attivo** |
| Messaggi API in inglese | **attivo**: i messaggi d'errore vengono riconosciuti anche dal testo («pacing», «no data») |
| Identificativo cliente principale | **vuoto** |
| Sezione «Precauzioni» | non toccarla: non serve, perché nessun ordine viene mai inviato |

TWS deve restare aperto mentre il backend legge i dati.

### Windows

Se il backend gira in WSL2 e TWS su Windows, conviene usare la rete **mirrored** di WSL2. Così
`127.0.0.1` dentro WSL raggiunge TWS e l'opzione «solo localhost» può restare attiva. In
`%UserProfile%\.wslconfig`:

```ini
[wsl2]
networkingMode=mirrored
```

Poi esegui `wsl --shutdown` e riapri il terminale.

## 2. Variabili d'ambiente (`backend/.env`)

| Variabile | Default | Significato |
|---|---|---|
| `IBKR_ENABLED` | `true` per l'app, `false` per le barre dello Sniper | abilita IBKR |
| `IBKR_HOST` | `127.0.0.1` | indirizzo di TWS |
| `IBKR_PORT` | `7497` (paper) | **7496** per il conto reale |
| `IBKR_CONNECT_TIMEOUT` | `4` | secondi di attesa della connessione |
| `IBKR_REALTIME` | `auto` | `auto` legge l'esito del probe; `true` / `false` lo forzano |
| `IBKR_MARKET_DATA_TYPE` | `auto` | `auto` usa 1 (tempo reale) se disponibile, altrimenti 3 (in ritardo); oppure 1..4 |
| `IBKR_CAPABILITIES_FILE` | `backend/data/ibkr_capabilities.json` | esito del probe (non versionato) |
| `IBKR_ARCHIVE_DB` | `backend/data/ibkr_bars.db` | archivio delle barre storiche (non versionato) |
| `IBKR_CLIENT_ID` | `17` | clientId dell'app |
| `IBKR_SNIPER_CLIENT_ID` | `53` | clientId delle barre dello Sniper |
| `IBKR_OUTCOME_CLIENT_ID` | `54` | clientId dell'outcome tracker |

`integrations/ibkr/connection.py` è l'unico punto che legge host, porta e timeout. Le altre
variabili sono lette dai rispettivi moduli.

### Registro dei clientId (`integrations/ibkr/client_ids.py`)

TWS accetta una sola connessione per clientId. Due consumatori con lo stesso id si scollegano a
vicenda (errore 326), quindi ogni consumatore ha il suo id:

| Consumatore | clientId | Override |
|---|---|---|
| App (`MarketDataRouter`) | 17 | `IBKR_CLIENT_ID` |
| chain_recorder | 51 | `IBKR_CHAIN_RECORDER_CLIENT_ID` |
| iv_history | 52 | `IBKR_IV_HISTORY_CLIENT_ID` |
| Sniper (barre intraday) | 53 | `IBKR_SNIPER_CLIENT_ID` |
| outcome_tracker | **54** (prima era 53, in collisione con lo Sniper) | `IBKR_OUTCOME_CLIENT_ID` |
| archivio storico | 55 | `IBKR_ARCHIVE_CLIENT_ID` |
| probe | 59 | `IBKR_PROBE_CLIENT_ID` |

Una configurazione con due id uguali viene rifiutata con `ValueError`, senza tentare la
connessione.

## 3. Fatti misurati (2026-10-12, conto dell'utente)

Conto reale IBKR Pro con saldo 0, TWS su `127.0.0.1:7496`, «API solo lettura» attiva.

- `reqMktData` con tipo 1 o 2 restituisce l'**errore 10089**: «requires additional subscription
  for API… Delayed market data is available».
- `reqMarketDataType(3/4)` funziona: quotazioni in ritardo di circa 15–20 minuti.
- `reqHistoricalData(TRADES, "5 mins", "2 D", useRTH=True)` restituisce 156 barre senza errori.
- `reqHistoricalData(TRADES, "1 min", useRTH=False)`: alle 16:46:28 di New York l'ultima barra è
  quella delle 16:31. **Anche lo storico recente è in ritardo di circa 15 minuti** senza
  abbonamento.
- I codici 2104, 2106 e 2158 sono avvisi informativi, non errori.

## 4. Cosa è gratis e come arrivare al tempo reale

**Gratis:**
- tutto lo storico, giornaliero e intraday, scaricabile con l'archivio (§5);
- i dati recenti in ritardo di circa 15 minuti, sia le quotazioni (tipo 3) sia le ultime barre.

**Tempo reale via API.** Servono:
- un patrimonio di almeno **USD 500** sul conto;
- gli abbonamenti **US Securities Snapshot and Futures Value Bundle** e **US Equity and Options
  Add-On Streaming Bundle**;
- lo stato di **utente non professionale** nella dichiarazione sui dati di mercato.

Non è nello scope di questo lavoro. Il codice non presume nulla: rileva cosa è disponibile.

| Situazione | Quotazioni istantanee | Ultime barre intraday in seduta | Storico |
|---|---|---|---|
| Senza abbonamento (oggi) | Yahoo; IBKR in ritardo solo come riserva | Yahoo, con motivo `delayed` | IBKR (archivio) |
| Con abbonamento, dopo il probe | IBKR in tempo reale | IBKR | IBKR |

Se a runtime arriva un 10089 o un 354, il processo passa in modalità «in ritardo» senza
interrompersi.

## 5. Comandi (da `backend/`)

```bash
# 1. probe delle capacità (scrive backend/data/ibkr_capabilities.json)
../venv/bin/python -m integrations.ibkr.probe --json

# 2. archivio storico: scarica, stato, esporta
../venv/bin/python -m agent.data.ibkr_archive pull --tickers AAPL MSFT --interval 5m --from 2026-07-01 --to 2026-10-09
../venv/bin/python -m agent.data.ibkr_archive status
../venv/bin/python -m agent.data.ibkr_archive export --ticker AAPL --interval 5m --csv /tmp/aapl_5m.csv

# 3. replay dello Sniper sulle barre IBKR (il default resta Yahoo)
../venv/bin/python -m agent.sniper.replay --ticker AAPL --from 2026-07-01 --to 2026-10-09 --backend none --signals 5m --data-source ibkr
```

Il probe esce con codice 2 se TWS non è raggiungibile; in quel caso il file delle capacità non
viene toccato.

L'archivio è riprendibile: se un `pull` viene interrotto (Ctrl-C), basta rilanciare lo stesso
comando. Il pacing è volutamente prudente: al massimo 50 richieste ogni 10 minuti, quindi un anno
di barre da 1 minuto (circa 250 richieste) richiede circa 50 minuti.

**Rettifiche.** Le barre TRADES di IBKR sono rettificate per gli split ma **non** per i dividendi;
Yahoo con `auto_adjust` rettifica entrambi. Le due fonti non vanno mai mescolate nella stessa
serie: ogni consumatore conserva la colonna o l'attributo `source`.

## 6. Cosa non cambia

- **Elfo v2** usa ancora Yahoo attraverso `agent/data/market_cache.py`; la provenienza dei dati
  dell'epoca è congelata. Usare IBKR nella cache di Elfo è materia del protocollo v4 (vedi
  `docs/ibkr/PROGRESS.md`).
- Gli scheduler di `server.py` e `services/quant_agent.py` non sono toccati.
