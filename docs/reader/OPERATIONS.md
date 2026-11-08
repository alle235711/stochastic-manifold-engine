# Archiviatore live del Lettore (slice R1) — operazioni sul VPS

Data: 2026-11-06 (sezione 10 aggiunta il 2026-11-07). Design: `docs/reader/READER_DESIGN.md`. Codice: `backend/reader/archiver/`.
L'archiviatore **legge soltanto** (stream e REST delle notizie, feed EDGAR): non invia ordini,
non chiama alcun endpoint di trading e non importa codice di `agent/`.
Obiettivo: il VPS del Lettore. **Finché il VPS non esiste** (decisione dell'utente, 2026-11-07) si può far girare sul laptop Linux dell'utente seguendo la sezione 10; il laptop è anche quello di Elfo (epoca v4 fino al 2026-12-17), quindi valgono le cautele lì elencate.

## 0. Che cosa fa

| Sorgente | Come | Quando è disabilitata |
|---|---|---|
| `alpaca_news` (Benzinga) | WebSocket in tempo reale + REST per recuperare i buchi a ogni (ri)connessione + REST di sicurezza ogni 5 minuti | `ALPACA_API_KEY_ID` o `ALPACA_API_SECRET_KEY` assenti |
| `sec_edgar_8k` | polling del feed Atom dei depositi correnti 8-K ogni 60 s, ≤ 4 richieste/s (limite SEC: 10/s) | `READER_EDGAR_USER_AGENT` assente (e `edgar.user_agent` è `null` nel repo) |

Una sorgente disabilitata scrive un evento `disabled` con il motivo; le altre continuano. Se sono
tutte disabilitate il processo resta in attesa (non esce, così systemd non entra in un ciclo di riavvii).

Dati: SQLite WAL in `READER_NEWS_DB` (default `backend/data/reader_news.db`, ignorato da git).
Tabelle append-only (trigger che abortiscono `UPDATE`/`DELETE`): `news_raw` (prima versione ricevuta,
chiave `(source, source_id)`), `news_revisions` (versioni successive con hash diverso),
`connection_events` (connessioni, backoff, backfill, `disabled`, `crashed`), `gaps` (una riga per ogni
finestra riesaminata; `new_items > 0` = notizie che lo stream **non** aveva consegnato e il REST ha
recuperato). Ogni riga di `news_raw` ha `source_timestamp` (orario della fonte, UTC),
`receive_timestamp` (orario in cui l'abbiamo ricevuta, UTC, letto subito alla ricezione) e `origin`
(`stream` | `rest_backfill` | `rest_poll` | `edgar_poll`). Per le righe recuperate dopo il fatto
`receive_timestamp` è l'orario del recupero, non quello della pubblicazione: lo Stadio 3 usa
`max(source, receive)` (design §A.3).

## 1. Installazione da zero (Ubuntu 22.04 o 24.04)

Come utente normale (non root), per esempio `reader`:

```bash
sudo adduser --disabled-password --gecos "" reader && sudo -iu reader
```

Pacchetti di sistema e orologio (il `receive_timestamp` dipende dall'orologio dell'host):

```bash
sudo apt-get update && sudo apt-get install -y git python3 python3-venv sqlite3 chrony
```

```bash
timedatectl status | grep -E "System clock synchronized|Time zone"
```

Deve dire `System clock synchronized: yes`; il fuso del server può restare UTC (tutto è salvato in UTC).

Codice e ambiente Python. Servono solo tre pacchetti (le stesse versioni di `backend/requirements.txt`),
non l'intero stack di Elfo:

```bash
git clone https://github.com/alle235711/stochastic-manifold-engine.git ~/stochastic-manifold-engine
```

```bash
cd ~/stochastic-manifold-engine && git checkout main
```

```bash
python3 -m venv venv && ./venv/bin/pip install pydantic==2.13.4 websockets==16.0 httpx==0.28.1
```

## 2. Segreti: solo variabili d'ambiente, file con permessi 600

```bash
mkdir -p ~/.config/quantdesk-reader && chmod 700 ~/.config/quantdesk-reader
```

```bash
cat > ~/.config/quantdesk-reader/env <<'EOF'
ALPACA_API_KEY_ID=INCOLLA_QUI
ALPACA_API_SECRET_KEY=INCOLLA_QUI
READER_EDGAR_USER_AGENT=Nome Cognome tuo.indirizzo@esempio.it
EOF
```

```bash
chmod 600 ~/.config/quantdesk-reader/env
```

Poi modificalo con un editor (`nano ~/.config/quantdesk-reader/env`) e sostituisci i segnaposto.
Lo User-Agent di EDGAR (nome + contatto) è richiesto dalla SEC; finché manca, EDGAR resta disabilitato.
Le chiavi non vanno mai nel repository, nei log o in un comando digitato in chiaro nella cronologia
della shell. Opzionale: `READER_NEWS_DB=/percorso/reader_news.db`.

## 3. Prova in primo piano

```bash
cd ~/stochastic-manifold-engine/backend && set -a && . ~/.config/quantdesk-reader/env && set +a
```

```bash
../venv/bin/python -m reader.archiver status
```

Deve elencare le due sorgenti; `DISABLED` con il motivo se manca una variabile. Poi, per qualche minuto:

```bash
../venv/bin/python -m reader.archiver run
```

Nei log devono comparire `source alpaca_news: enabled` e, in un secondo terminale, `status` deve mostrare
eventi `connect`, `authenticated`, `subscribed`. Ctrl-C ferma il processo in modo pulito.

## 4. Servizio sempre attivo (systemd utente)

```bash
mkdir -p ~/.config/systemd/user && cp ~/stochastic-manifold-engine/deploy/systemd/reader-archiver.service ~/.config/systemd/user/
```

```bash
sudo loginctl enable-linger reader
```

(`enable-linger` fa partire il servizio utente all'avvio del server e lo lascia vivo senza login.)

```bash
systemctl --user daemon-reload && systemctl --user enable --now reader-archiver.service
```

```bash
systemctl --user status reader-archiver.service
```

```bash
journalctl --user -u reader-archiver.service -f
```

L'unità ha `Restart=always`. La WorkingDirectory e il percorso del venv dentro l'unità assumono il
checkout in `~/stochastic-manifold-engine`: se è altrove, correggi i due percorsi nel file copiato.
Riavvio dopo un aggiornamento: `git pull && systemctl --user restart reader-archiver.service`.

## 5. Controllare lo stato e i buchi

```bash
cd ~/stochastic-manifold-engine/backend && ../venv/bin/python -m reader.archiver status
```

Mostra, per sorgente: numero di notizie, ultimo `source_timestamp` e `receive_timestamp` (anche in ora di New
York) con l'età, ultimi eventi, finestre di recupero e quelle con perdite. Variante JSON: `status --json`.

Buchi dello stream, direttamente da SQLite (sola lettura):

```bash
sqlite3 -readonly data/reader_news.db "SELECT gap_start_utc, gap_end_utc, reason, status, fetched, new_items FROM gaps WHERE new_items > 0 OR status <> 'filled' ORDER BY id DESC LIMIT 20;"
```

Lettura delle colonne: `reason` = `reconnect` (dopo una disconnessione), `first_run`, `safety_poll_found_missing`
(il REST di sicurezza ha trovato notizie mancanti mentre lo stream sembrava vivo), `manual_backfill`.
`status` = `filled` (finestra letta per intero), `partial`/`failed` (il REST è fallito: vedi `detail`),
`truncated` (disconnessione più lunga di 72 h: ripetere a mano un backfill). `new_items` è la misura
della perdita dello stream, utile per la quarantena (design §B.4).

Backfill a mano di un intervallo (giorni UTC, estremi inclusi; idempotente):

```bash
../venv/bin/python -m reader.archiver backfill --from 2026-11-09 --to 2026-11-10
```

## 6. Controllo di integrità giornaliero

```bash
cd ~/stochastic-manifold-engine/backend && set -a && . ~/.config/quantdesk-reader/env && set +a && ../venv/bin/python -m reader.archiver check --expect-configured
```

Sola lettura. Verifica: `PRAGMA integrity_check`; presenza degli 8 trigger append-only; per ogni riga che
`raw_json` sia leggibile e che `content_hash` coincida con l'hash ricalcolato (manomissioni o bug del parser);
righe con `ts_status` diverso da `ok`; timestamp della fonte in anticipo sulla ricezione (> 120 s: orologio);
notizie assenti da più di 12 h; assenza di segni di vita (eventi `alive`/`poll_ok`/notizie) da più di 20 minuti;
finestre `partial`/`failed`. Stampa anche le notizie per giorno di New York degli ultimi 7 giorni.
Codice di uscita: `0` ok, `2` almeno un ERROR; con `--strict` `1` se ci sono solo WARN.
`--json` per una lettura da macchina; `--max-age-hours N` per cambiare la soglia di assenza notizie.

Esecuzione automatica ogni giorno alle 06:30 UTC (timer utente):

```bash
cat > ~/.config/systemd/user/reader-archiver-check.service <<'EOF'
[Unit]
Description=Reader archiver daily integrity check
[Service]
Type=oneshot
EnvironmentFile=-%h/.config/quantdesk-reader/env
WorkingDirectory=%h/stochastic-manifold-engine/backend
ExecStart=%h/stochastic-manifold-engine/venv/bin/python -m reader.archiver check --expect-configured --strict
EOF
```

```bash
cat > ~/.config/systemd/user/reader-archiver-check.timer <<'EOF'
[Unit]
Description=Daily Reader archiver integrity check
[Timer]
OnCalendar=*-*-* 06:30:00 UTC
Persistent=true
[Install]
WantedBy=timers.target
EOF
```

```bash
systemctl --user daemon-reload && systemctl --user enable --now reader-archiver-check.timer
```

Esito dell'ultimo controllo: `systemctl --user status reader-archiver-check.service` e
`journalctl --user -u reader-archiver-check.service -n 50`. Un servizio `failed` significa ERROR (o WARN con `--strict`).

## 7. Copia di sicurezza

L'archivio non si ricostruisce per le parti già passate dello stream: va copiato fuori dal VPS. Usare il
backup di SQLite, **non** `cp` del file (il WAL):

```bash
sqlite3 -readonly ~/stochastic-manifold-engine/backend/data/reader_news.db ".backup '/home/reader/reader_news_$(date -u +%F).db'"
```

Poi copiare il file prodotto altrove (`scp`, storage a oggetti). Una volta al giorno basta.

## 8. Problemi tipici

| Sintomo (evento / log) | Causa probabile | Che fare |
|---|---|---|
| `auth_failed` (codice 402/401/403) | chiave o segreto errati | correggere `~/.config/quantdesk-reader/env`, `systemctl --user restart`; il servizio ritenta ogni 15 minuti e intanto continua col REST |
| `stream_error` 406 «connection limit exceeded» | una seconda connessione con lo stesso account (altro processo, SDK, riavvio troppo rapido) | fermare gli altri client; l'archiviatore riprova col backoff |
| `no_access` (409) | il piano non include lo stream notizie | resta attivo solo il REST ogni 60 s; da verificare il piano su Alpaca |
| `poll_failed` per EDGAR con 403/429 | User-Agent mancante/non valido o limite superato | controllare `READER_EDGAR_USER_AGENT`; il poller ritenta col backoff (fino a 15 minuti) |
| `disabled` | variabile d'ambiente mancante | vedere il motivo nell'evento (`status`) |
| `crashed` | errore inatteso in una sorgente | l'archiviatore la riavvia da solo; mandare l'evento (`status`) per la diagnosi |
| `check`: `process_silent` | servizio fermo o rete assente | `systemctl --user status reader-archiver.service` |

## 9. Che cosa non è stato verificato (stato al 2026-11-06)

- Endpoint, schema dei messaggi, limiti e disponibilità sul piano gratuito di Alpaca News sono quelli della
  documentazione nota, **non riletti sulle pagine ufficiali** (non raggiungibili dall'ambiente di sviluppo).
  Il parser è una sola funzione (`parse_alpaca_item`) con test su fixture.
- Il feed Atom EDGAR (`getcurrent`), il significato esatto del campo `updated` come ora di accettazione e il
  file `company_tickers.json` sono ugualmente da confermare con la prima esecuzione reale
  (`status` e `check` mostrano subito se i timestamp o i ticker non tornano).
- Nessun test è stato eseguito contro i server reali: tutti i test usano falsi in memoria.
- I termini d'uso dei dati Benzinga (J3′ nel design) riguardano le fasi successive, non questa raccolta in locale.

## 10. Run on the user's Linux laptop (no VPS yet)

Stato: provvisorio, fino all'arrivo del VPS (J5′). Tutti i comandi partono dalla **radice del repository** (la cartella che contiene `backend/`, `docs/`, `deploy/`) e sono stati controllati contro `--help` e il codice; quelli che richiedono la rete e le chiavi (stream, REST) **non** sono stati eseguiti contro Alpaca: la prima esecuzione reale li conferma.

**Cautele (laptop di Elfo, epoca v4).** L'archiviatore usa pochissima CPU/RAM, nessuna GPU, nessun Ollama, un proprio database (`backend/data/reader_news.db`, ignorato da git) e non importa codice di `agent/`; non tocca i database di Elfo. La guardia di host prevista dall'invariante I11 (`READER_HOST_ROLE`) **non è ancora implementata**: nessun controllo automatico, la responsabilità è dell'utente. Non avviarlo mentre una prova a intervalli lunghi di Elfo è in corso e non si può tollerare un processo in più.

**Quali simboli sottoscrive.** Nessuna lista: all'autenticazione l'archiviatore invia `{"action":"subscribe","news":["*"]}`, cioè il **carattere jolly**: tutte le notizie, per tutti i simboli (`STREAM_SUBSCRIBE` in `alpaca_news.py`). Anche il REST (backfill e polling di sicurezza) non passa il parametro `symbols`, quindi scarica tutto. L'archivio è grezzo e senza perdite per progetto: il filtro sull'universo (S&P 500 ∪ Nasdaq-100 ∪ S&P 400 ∪ S&P 600) si applica **in lettura** (R2) su `news_raw.symbols`, mai in archiviazione. La lista predefinita quindi **non è l'universo**, ed è voluto; non esiste una chiave di configurazione per restringerla (servirebbe una modifica al codice, sconsigliata). Che il server accetti il jolly è da documentazione, non verificato: dopo la prima connessione l'evento `subscribed` in `status` deve mostrare `{"news": ["*"]}`. Il volume e lo spazio su disco non sono misurati: guardare `items` in `status` dopo un giorno.

**1. Pacchetti e ambiente Python** (un venv separato, `.venv/`, ignorato da git; non toccare `venv/` di `start_app.sh`):

```bash
sudo apt-get update && sudo apt-get install -y git python3 python3-venv sqlite3 tmux
```

```bash
git checkout main && git pull origin main
```

```bash
python3 -m venv .venv && .venv/bin/pip install pydantic==2.13.4 websockets==16.0 httpx==0.28.1
```

Orologio (il `receive_timestamp` dipende da esso): `timedatectl status | grep "System clock synchronized"` deve dire `yes`.

**2. Avvio in tmux, con le chiavi digitate a mano.** Le chiavi vivono solo nella memoria di quella shell: nessun file, nessuna riga nella cronologia.

```bash
tmux new -s reader
```

Dentro tmux (bash; `read -rs` non mostra quanto digiti):

```bash
read -rs -p "ALPACA_API_KEY_ID: " ALPACA_API_KEY_ID; echo; read -rs -p "ALPACA_API_SECRET_KEY: " ALPACA_API_SECRET_KEY; echo; export ALPACA_API_KEY_ID ALPACA_API_SECRET_KEY
```

```bash
PYTHONPATH=backend .venv/bin/python -m reader.archiver run
```

Nei log: `source alpaca_news: enabled (...)`, `source sec_edgar_8k: DISABLED (...)` (normale: senza `READER_EDGAR_USER_AGENT` EDGAR resta spento; per attivarlo, esportarlo prima allo stesso modo con `read -r`). Staccarsi: `Ctrl-b` poi `d`; tornare: `tmux attach -t reader`; fermare in modo pulito: `Ctrl-c` nel pannello. Se il laptop si riavvia la sessione tmux sparisce: rifare i passi di questa sezione (le chiavi vanno digitate di nuovo).

**3. Vedere lo stato** (in un'altra finestra di tmux, `Ctrl-b c`, o in un altro terminale). Le nuove finestre **non** ereditano le chiavi esportate nel pannello di `run`: `status` e `check` leggono solo il database e funzionano ugualmente; la riga «DISABLED in this environment» che `status` stampa si riferisce solo alla shell in cui lo lanci, non al processo `run`.

```bash
PYTHONPATH=backend .venv/bin/python -m reader.archiver status
```

Per ogni sorgente stampa: `items` (righe in `news_raw`), `revisions`, `gap windows` (e quante `not filled`), ultimo `source_timestamp` e ultimo `receive_timestamp` con età in secondi (e ora di New York), poi gli ultimi 5 eventi (`connect`, `authenticated`, `subscribed`, `alive` ogni 5 minuti, `poll_ok`, `backfill_start`/`backfill_done`, `disconnect`, `backoff`). Se ci sono, elenca le finestre in cui lo stream aveva perso notizie. Su un database vuoto (verificato): `items: 0 ... last source timestamp : never`. Variante `status --json`. Sano = `alive` o `poll_ok` negli ultimi ~5 minuti e `last receive timestamp` recente nelle ore di mercato.

```bash
PYTHONPATH=backend .venv/bin/python -m reader.archiver check
```

Stampa `integrity check <ora>: N rows, E errors, W warnings`, una riga per ogni problema (`ERROR`/`WARN`, codice, messaggio) e le notizie per giorno di New York degli ultimi 7. Codice di uscita `0` ok, `2` almeno un ERROR (con `--strict`, `1` per i soli WARN). Su un database vuoto (verificato): `0 rows, 0 errors, 0 warnings`. Con il laptop spento a lungo compare `process_silent` o l'assenza di notizie da più di 12 h: è atteso e non è un errore dei dati. `check --expect-configured` ha senso solo nella shell con le chiavi esportate; altrimenti controlla zero sorgenti.

**4. Laptop spento o sospeso: come si recuperano le ore perse.** Mentre il processo non gira lo stream non arriva. Al riavvio (e a ogni riconnessione) l'archiviatore calcola la finestra dall'ultima attività registrata meno 5 minuti fino a ora e la scarica dal REST (idempotente: ciò che c'è già non si duplica). Limiti, dal codice (`gap_window`):
- recupero automatico fino a **72 ore** indietro (`max_backfill_lookback_hours`); oltre, la finestra è troncata e la riga in `gaps` ha `status = truncated`: ripetere a mano la parte mancante, per esempio dopo un weekend lungo o più giorni di spegnimento:

  ```bash
  read -rs -p "ALPACA_API_KEY_ID: " ALPACA_API_KEY_ID; echo; read -rs -p "ALPACA_API_SECRET_KEY: " ALPACA_API_SECRET_KEY; echo; export ALPACA_API_KEY_ID ALPACA_API_SECRET_KEY
  ```

  ```bash
  PYTHONPATH=backend .venv/bin/python -m reader.archiver backfill --from 2026-11-09 --to 2026-11-10
  ```

  (giorni UTC, estremi inclusi; stampa `fetched`, `new`, `revisions`, `pages`, `complete`; codice 0 se completo, 1 se no, 2 senza chiavi);
- **prima esecuzione in assoluto:** recupera solo gli ultimi 60 minuti (`first_run_lookback_minutes`); lo storico precedente non lo scarica `run`, è compito del loader di R2;
- le righe recuperate hanno `origin = rest_backfill` e `receive_timestamp` = momento del recupero, **non** quello della pubblicazione: servono per l'archivio, ma **non** per misurare la latenza in quarantena (§B.4 del design) né per decisioni live (design §A.3 usa `max(source, receive)`);
- sospensione del laptop = spegnimento (lo stream cade), con lo stesso recupero al risveglio.

Dopo un periodo di spegnimento controllare `status`: la finestra recuperata compare in «gap windows», e la query SQL della sezione 5 mostra `status` e `new_items`.

**5. Dati e copia di sicurezza.** Valgono le sezioni 5 e 7 (la query sui buchi usa `backend/data/reader_news.db`; il backup con `sqlite3 -readonly ... ".backup ..."`, non `cp`). Il valore di `source` di ogni voce (`benzinga`, `fiscal.ai`) sta dentro `raw_json`, non nella colonna `news_raw.source` (che vale `alpaca_news`): per contare per fonte, dalla radice del repository:

```bash
sqlite3 -readonly backend/data/reader_news.db "SELECT json_extract(raw_json,'$.source') AS src, count(*) FROM news_raw WHERE source='alpaca_news' GROUP BY 1;"
```
