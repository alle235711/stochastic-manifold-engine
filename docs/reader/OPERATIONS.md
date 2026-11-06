# Archiviatore live del Lettore (slice R1) — operazioni sul VPS

Data: 2026-11-06. Design: `docs/reader/READER_DESIGN.md`. Codice: `backend/reader/archiver/`.
L'archiviatore **legge soltanto** (stream e REST delle notizie, feed EDGAR): non invia ordini,
non chiama alcun endpoint di trading e non importa codice di `agent/`.
**Non va installato sul laptop di Elfo** (epoca v4 fino al 2026-12-17): solo sul VPS del Lettore.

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
cd ~/stochastic-manifold-engine && git checkout feat/reader-archiver
```

```bash
python3 -m venv venv && ./venv/bin/pip install pydantic==2.13.4 websockets==16.0 httpx==0.28.1
```

(Dopo il merge in `main`, `git checkout main` al posto del ramo.)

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
