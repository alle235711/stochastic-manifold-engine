# Livello dati IBKR — registro delle decisioni

Branch `feature/ibkr-data` da `claude/elfo-dss-v2` (`0ee1ddb`). PR verso `claude/elfo-dss-v2`,
senza merge. Configurazione e uso: `docs/ibkr/IBKR_SETUP.md`.

Nel cloud non sono raggiungibili né TWS né Yahoo: tutto è verificato con oggetti IB finti e nessun
accesso alla rete (i socket sono bloccati nei test).

## Commit

| Commit | Contenuto |
|---|---|
| `acf9865` | connessione unica in sola lettura, registro dei clientId, contratti, outcome tracker e script |
| `5eea8cc` | probe delle capacità e `services/ibkr_capabilities.py` |
| `6be0f84` | dati in ritardo: barre intraday (`delayed`) e quotazioni del `MarketDataRouter` |
| `fd45334` | archivio storico IBKR, fetcher compatibile con `yf.download`, `--data-source` nel replay |
| `dc7b744` | test strutturali: nessun ordine, sola lettura, clientId |

## Decisioni

Per ogni scelta ambigua ho preso l'opzione più conservativa.

1. **Override di tutti i clientId.** La tabella del prompt elenca una variabile d'ambiente solo per
   app, Sniper e outcome tracker, ma chiede anche che ogni id sia sovrascrivibile. Gli altri
   quattro usano `IBKR_<NOME>_CLIENT_ID`. Due consumatori con lo stesso id vengono rifiutati con
   `ValueError` anziché connettersi e scollegarsi a vicenda (errore 326).
2. **`connect_ibkr` resta un context manager.** È sincrono come richiesto e garantisce la
   disconnessione anche in caso di eccezione: la nota storica di `connection.py` ricorda che un
   socket lasciato aperto può bloccare TWS. Il timeout di default resta 10 s, come prima.
   `connect_ibkr_async` restituisce un IB connesso che il chiamante deve chiudere.
3. **Fallback su `backend/.env`.** Le impostazioni si leggono a ogni chiamata dall'ambiente. Per gli
   script lanciati senza `load_dotenv` si ripiega su `backend/.env`, ma solo per le tre chiavi
   `IBKR_HOST`, `IBKR_PORT` e `IBKR_CONNECT_TIMEOUT`: nessun'altra riga del file viene conservata.
4. **Nessun file di capacità ⇒ `delayed`.** Vale anche per la modalità `unknown` (per esempio un
   probe fatto a mercato chiuso). Il costo è usare Yahoo per l'ultima quotazione o barra, mai
   scambiare un prezzo di 15 minuti prima per uno attuale.
5. **Un 10089 a runtime vince anche su `IBKR_REALTIME=true`.** Il conto ha appena dimostrato di non
   avere l'abbonamento. Il passaggio a «in ritardo» vale solo in memoria, per la vita del processo.
6. **Codici «senza tempo reale»:** 10089 e 354 come richiesto, più 10090 e 10168, che hanno lo
   stesso significato. 10167 («Displaying delayed market data») è informativo, come 2104, 2106,
   2158, 2107, 2108 e 2119.
7. **`IBKR_MARKET_DATA_TYPE` di default diventa `auto`.** Prima era 1. Senza abbonamento il tipo 1
   produce solo errori 10089: `auto` usa 3 finché il probe non dice `realtime`.
8. **Lo stream live non si abbona a IBKR senza tempo reale.** I tick in ritardo non vengono mai
   mostrati come «live»: lo stream usa Yahoo, come per il prezzo istantaneo. Ogni tick porta
   `delayed`.
9. **Prezzo statico etichettato.** Quando non risponde nessuna fonte, il prezzo segnaposto ha ora
   `source: "static-fallback"` (prima era `"yahoo-delayed"`). Il frontend legge `source` e
   `delayed` senza dipendere da un'etichetta precisa.
10. **Finestra del controllo sulle barre in ritardo.** Il prompt dice «durante la seduta». Il
    controllo vale dalla prima barra chiusa fino alla chiusura **+ 30 minuti**: subito dopo la
    chiusura lo storico IBKR in ritardo non contiene ancora le ultime barre, e accettarlo darebbe
    una seduta incompleta. Fuori da questa finestra (sera, weekend, festivi) IBKR è accettato
    così com'è.
11. **Copertura dell'archivio e ripresa.** Ogni richiesta registra l'intervallo di inizi-barra
    coperto: `[prima barra, min(fine, ora della richiesta − max(30 min, durata della barra)))`.
    Il margine tiene fuori la barra in corso e il ritardo di circa 15 minuti, quindi i blocchi
    recenti vengono riletti alla volta successiva. Il blocco seguente finisce alla prima barra del
    precedente. Così la ripresa funziona anche con un `--to` diverso.
12. **Ctrl-C.** Barre e riga di `pulls` di un blocco sono scritte in una sola transazione.
    L'interruzione lascia solo blocchi completi e il comando esce con codice 130.
13. **Errore 162.** Il testo «no data» / «returned no data» chiude il blocco come vuoto. Gli altri
    162 (pacing) e i 420 fanno un backoff di 60 s, poi raddoppiato fino a 10 minuti, con al
    massimo 5 tentativi. Gli altri errori fermano il `pull` di quel simbolo; i blocchi già scritti
    restano.
14. **Simboli non mappati.** Mappo solo azioni ed ETF USA (`AAPL`; `BRK-B`/`BRK.B` → `BRK B`) e
    forex (`EURUSD=X`). I simboli con un suffisso di borsa o di valuta (`SWDA.MI`, `BTC-USD`,
    `^GSPC`) sono rifiutati: indovinare borsa o valuta scaricherebbe in silenzio lo strumento
    sbagliato. Il fetcher li salta, come `yf.download` salta i ticker che non trova.
15. **Barre giornaliere.** L'inizio è la data della seduta alle 00:00 UTC. Una barra è «chiusa»
    quando è passata la chiusura della seduta, calcolata con `day_close` di `market_cache`, letto
    e non modificato. Nel frame del fetcher l'indice giornaliero è fatto di date naive, come in
    `yf.download`.
16. **Volume MIDPOINT.** Per il forex IBKR restituisce −1: salvo `NULL`, e nel fetcher il valore è 0.
17. **Replay con `--data-source ibkr`.** Ogni richiesta arriva fino a `--from − 30 giorni`. Il
    `history_period` della config Sniper (60 sedute, congelato nel protocollo v1) farebbe partire
    un replay dal 2026-07-01 solo da metà agosto. I 30 giorni in più servono alle feature che
    guardano indietro. Il default `yahoo` non passa nessun fetcher: è lo stesso identico percorso
    di prima (test 9). Le barre dei segnali copiate nel database del replay portano la sorgente
    effettiva (`ibkr` o `yahoo`); prima erano sempre etichettate `yahoo`.
18. **Elfo v2 non usa IBKR.** `agent/data/market_cache.py` non è stato toccato. **Nota per il
    protocollo v4:** per alimentare la cache di Elfo con IBKR servono:
    - una nuova epoca (cambia la provenienza dei dati);
    - la regola «mai mescolare le fonti in una serie»: le barre IBKR sono rettificate per gli split
      ma non per i dividendi, quindi i rendimenti non sono confrontabili con quelli Yahoo nei
      giorni di stacco;
    - il ritardo di circa 15 minuti sulle barre recenti, irrilevante per l'EOD delle 17:30 ma non
      per il pulse intraday.
19. **Lint.** Nei file toccati ho corretto anche gli errori flake8 che c'erano già:
    - `chain_recorder.py` e `iv_history.py`: import inutili e indentazione;
    - `market_data.py`: `random` inutilizzato e una riga troppo lunga.

## Verifiche

| Controllo | Esito |
|---|---|
| Test nuovi (9 gruppi) | tutti verdi, zero rete |
| `test_intraday_bars.py` esistente | verde: il finto `connectAsync` accetta `readonly`, la fonte iniettata dichiara `realtime` |
| Suite completa `pytest tests/ -q --continue-on-collection-errors` | 0 failed · 1341 passed · 19 skipped · 2 xfailed · 2 xpassed, nessun errore di raccolta (`test_quant_api` saltato senza `REACT_APP_BACKEND_URL`); prima di questo branch: 1239 passed |
| flake8 su file nuovi e toccati | pulito |
| `git diff --stat origin/claude/elfo-dss-v2 --` file congelati | vuoto |

## Cosa resta da verificare in locale (con TWS aperto)

Il cloud non raggiunge TWS né Yahoo. In locale restano da verificare:
- l'esito reale del probe (10089, latenza di circa 900 s ⇒ `delayed`);
- la paginazione e il pacing reali dell'archivio;
- il replay con `--data-source ibkr`;
- il comportamento dell'app con `IBKR_MARKET_DATA_TYPE=auto`.

La checklist è nella descrizione della PR.
