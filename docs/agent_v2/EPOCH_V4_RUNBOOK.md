# Elfo DSS v2 — runbook dell'epoca v4 (procedura locale, NON automatica)

Questa procedura è **documentata, non eseguita**: nulla del repository la lancia.
Si esegue sulla macchina dove gira il demone (quella con Ollama e Yahoo
raggiungibili), a mano, comando per comando. Simulazione di portafogli
(paper trading): nessun ordine reale, nessun segreto da leggere o stampare
(non aprire `backend/.env`).

Tutti i comandi partono da `backend/` salvo diversa indicazione; `../venv` è il
venv creato da `start_app.sh`. Date in ora di New York dove indicato.

Calendario dell'epoca (da `backend/agent/nyse.py`, vedi `PROTOCOL_V4_DESIGN.md`):
`as_of` **2026-11-16 → 2026-12-17**, **23 sessioni** (chiusura intera il
2026-11-26; mezza giornata il 2026-11-27, chiusura 13:00). Se l'avvio slitta, la
data di inizio e il numero di sessioni cambiano: annotalo in
`docs/agent_v2/PROGRESS.md` e nel report (la finestra del report parte da
`epochs.opened_as_of`).

---

## 1. Verifica dello stato del ledger v2 attuale (sola lettura)

Il repository non traccia lo stato di esecuzione: non si sa se il demone v3 abbia
mai girato. Si verifica così, senza scrivere nulla.

```bash
ls -la data/agent_ledger_v2.db data/agent_features_v2.db data/agent_intraday.db data/agent_review.db 2>&1
```

Se `data/agent_ledger_v2.db` non esiste: **non c'è nulla da archiviare**, salta al
passo 3 (annotalo). Se esiste:

```bash
sqlite3 -readonly data/agent_ledger_v2.db "SELECT epoch_id, opened_as_of, model_fingerprint, substr(config_hash,1,12) FROM epochs;"
```
```bash
sqlite3 -readonly data/agent_ledger_v2.db "SELECT status, COUNT(*), MIN(as_of), MAX(as_of) FROM cycles GROUP BY status;"
```
```bash
sqlite3 -readonly data/agent_ledger_v2.db "SELECT ts, pid, as_of, note FROM heartbeat;"
```

Il demone è vivo se `heartbeat.ts` ha meno di ~2 minuti (battito ogni 60 s) o se
`ps -eo pid,etime,args | grep "agent.daemon --v2"` mostra il processo (o
`systemctl --user status quantdesk-agent-v2`). Ultimo as_of completato:
`MAX(as_of)` con status `done`.

## 2. Archiviare (mai cancellare) l'epoca v3

**2a. Report dell'epoca v3 con il codice v3** (prima di cambiare checkout):
si fa con il checkout attuale di `main`, che conosce solo il protocollo v3.

```bash
../venv/bin/python -m agent.report_v2 --ledger data/agent_ledger_v2.db --out data/archive_report_epoch_v3
```

**2b. Ferma il demone** (SIGTERM: termina il passo corrente, poi esce).

```bash
systemctl --user stop quantdesk-agent-v2
```

(oppure `kill -TERM <pid>`). Attendi `heartbeat.note = 'stopped'`:

```bash
sqlite3 -readonly data/agent_ledger_v2.db "SELECT ts, note FROM heartbeat;"
```

**2c. Archivia** (sposta, non cancella; WAL svuotato prima; manifest SHA-256):

```bash
ARCH=data/archive/epoch_v3_$(date +%Y%m%d); mkdir -p "$ARCH"
```
```bash
for db in agent_ledger_v2 agent_features_v2 agent_intraday agent_review; do [ -f data/$db.db ] && sqlite3 data/$db.db "PRAGMA wal_checkpoint(TRUNCATE);"; done
```
```bash
for f in agent_ledger_v2 agent_features_v2 agent_intraday agent_review; do [ -f data/$f.db ] && mv data/$f.db* "$ARCH"/; done; mv data/archive_report_epoch_v3 "$ARCH"/ 2>/dev/null; mv data/agent_ledger_v2.incidents.jsonl "$ARCH"/ 2>/dev/null; true
```
```bash
(cd "$ARCH" && sha256sum * > MANIFEST.sha256 && chmod a-w * && ls -la)
```

Non spostare `market_cache.db` (dati di mercato condivisi) né
`agent_compute_cache.db` (cache content-addressed): non appartengono all'epoca.
Non cancellare nulla dell'archivio; non è un backup, è la prova dell'epoca v3.
Per ricontrollare l'integrità: `(cd "$ARCH" && sha256sum -c MANIFEST.sha256)`.

## 3. Portare il codice v4 e verificarlo

Dopo la revisione e il merge della PR "protocollo v4" (o dal suo branch):

```bash
git fetch origin && git checkout main && git pull --ff-only
```

**Macchina del demone, prima di `agent.epoch_v2`** (il clone è `main` + un commit locale che imposta solo `llm.pinned_fingerprint`): il file di protocollo entra nell'identità d'epoca (`protocol_hash` → `epoch_id`), quindi l'emendamento S-TIMING (2026-11-05) va portato **prima** di aprire l'epoca, mai dopo:

```bash
cd ~/stochastic-manifold-engine && git status --short && git pull --no-rebase origin main && git log --oneline -3 && grep pinned_fingerprint backend/agent/agent_config_v2.json
```

Il pin deve essere invariato (`579258e8…|ollama-0.40.14`); se il merge segnala un conflitto su `agent_config_v2.json` qualcosa non va: fermarsi. Il pull non tocca quel file (la PR modifica solo il protocollo, `measure_timing_v4.py`, `report_v2.py`, test e documenti).
```bash
../venv/bin/pytest tests/test_agent_v2_protocol_v4.py tests/test_measure_v4.py tests/test_agent_v2_elfo.py -q
```
```bash
../venv/bin/python -c "from agent.config import load_config_v2, epoch_config_hash; c = load_config_v2(); print(c.protocol.file, epoch_config_hash(c), c.llm.pinned_fingerprint)"
```

Atteso: `agent/protocol/elfo_protocol_v4.json`, hash
`10991274f144e85a1891cfeebed1d477f3db2baf64bd46cf73213969e7c05bb2`, pin `None`.

## 4. Fissare il fingerprint del modello (`--repin-model`)

Prerequisito: Ollama in ascolto su `127.0.0.1:11434` e il modello derivato.

```bash
../venv/bin/python -m agent.llm.setup --create
```
```bash
../venv/bin/python -m agent.daemon --v2 --repin-model
```

Il secondo comando **non avvia il demone**: legge `digest` del modello derivato +
versione di Ollama (`agent.llm.setup`), scrive `llm.pinned_fingerprint` in
`agent/agent_config_v2.json` e rivalida la configurazione. Codici di uscita: 0
fatto; 3 Ollama non raggiungibile; 2 modello assente; 1 `Modelfile` diverso dalla
configurazione (in tutti i casi diversi da 0 non si scrive nulla).

Il pin cambia `epoch_config_hash` e quindi l'**id dell'epoca**: è voluto, va fatto
**prima del primo ciclo** e mai a epoca avviata (un nuovo pin = nuova epoca). Il
protocollo registra l'hash con pin nullo (`hashes.config_pre_pin`); l'hash
effettivo finisce in `epochs.config_hash` e il report lo controlla.
Commit del pin, da solo:

```bash
git add agent/agent_config_v2.json && git commit -m "chore(agent): pin the model fingerprint for the v4 epoch"
```

Da qui in poi `python -m agent.daemon --v2` si rifiuta di partire senza pin
(`hardening.require_pinned_fingerprint`).

## 5. Avviare l'epoca v4

1. Cache di mercato aggiornata (Yahoo):

```bash
../venv/bin/python -m agent.data.market_cache refresh --h60
```

2. (Raccomandato, mai fatto sul modello reale) valutazione del modello su CPU/GPU:

```bash
../venv/bin/python -m agent.eval.runner_v2 --backend ollama
```

Le soglie di latenza `eval_v2` non sono raggiungibili su CPU (annotato nel
protocollo); il modello reale resta non valutato finché non si esegue questo.

3. Apri l'epoca con la data dell'ultima sessione chiusa **prima** dell'inizio.
Usa sempre `--as-of` esplicito: senza, `opened_as_of` sarebbe la data odierna e
il calendario del report ne risulterebbe falsato.

```bash
../venv/bin/python -m agent.epoch_v2 --as-of 2026-11-13
```

Stampa `epoch_id`, `created: true`, `opened_as_of: 2026-11-16` e i sei libri
(1.000.000 USD ciascuno). Annota l'`epoch_id` in `docs/agent_v2/PROGRESS.md`.

4. Calibrazione del pulse (nessun pulse è valutato senza calibrazione attiva):

```bash
../venv/bin/python -m agent.daemon --v2 --calibrate 2026-11-16
```

5. Avvia il demone (unità systemd utente `deploy/systemd/quantdesk-agent-v2.service`,
installata come descritto in `docs/agent/operations.md`; non far girare insieme
il demone v1), **entro le 17:30 New York del 2026-11-16**. Prima volta:

```bash
mkdir -p ~/.config/systemd/user && cp ../deploy/systemd/quantdesk-agent-v2.service ~/.config/systemd/user/ && systemctl --user daemon-reload
```
```bash
systemctl --user start quantdesk-agent-v2
```

(il `WorkingDirectory` dell'unità punta a `~/quantitative_research/stochastic-manifold-engine/backend`: adattalo se il clone è altrove).

Non lanciare `--once --as-of` sul ledger reale come "prova": scrive un ciclo vero.
Per una prova usa un ledger scratch (variabili `AGENT_V2_LEDGER_DB`,
`AGENT_V2_FEATURES_DB`, `AGENT_V2_INTRADAY_DB`, `AGENT_V2_REVIEW_DB` verso una
directory temporanea) e l'ultima sessione chiusa.

## 6. Controllare che il demone sia vivo

```bash
sqlite3 -readonly data/agent_ledger_v2.db "SELECT ts, pid, note FROM heartbeat;"
```
`ts` entro ~2 minuti. Poi:

```bash
systemctl --user status quantdesk-agent-v2 --no-pager | head -5
```
```bash
journalctl --user -u quantdesk-agent-v2 -n 40 --no-pager
```
```bash
sqlite3 -readonly data/agent_ledger_v2.db "SELECT as_of, status, COUNT(*) FROM cycles GROUP BY as_of, status ORDER BY as_of DESC LIMIT 5;"
```

Dopo il primo EOD (17:30 NY): 6 record `done` per la sessione. Giornata persa:
`noop_stale` (ritenta alle 19:00 NY, solo la stessa sera) o `noop_data_gate`.
Incidenti dei job (incl. `LookAheadError`): `data/agent_ledger_v2.incidents.jsonl`
(una riga JSON per errore).

## 7. Generare il report

```bash
../venv/bin/python -m agent.report_v2 --ledger data/agent_ledger_v2.db --intraday data/agent_intraday.db --market-cache data/market_cache.db
```

Scrive `data/agent_ledger_v2_report/{report.md,report.json,nav.csv,timing_assets.csv}`.
La sezione «S-TIMING» (timing contro buy-and-hold equal-weight; `report.json`:
`timing_v4`) richiede `--market-cache`; vedi `PROTOCOL_V4_DESIGN.md`. Il livello
di misura è in `report.md` (sezione «Livello di misura») e in `report.json`
(`measure_v4`). Si legge così:

- **Ogni numero ha il suo intervallo, T e MDE.** `edge = 0 ± X` è un risultato
  valido. Non esiste una soglia di successo.
- **T < 60 ⇒ descrittivo** (sempre, in tutta la finestra di 23 sessioni): nessun
  flag di scoperta. Non fermare né modificare l'epoca in base a risultati
  intermedi. L'epoca si chiude sul calendario (ultima sessione 2026-12-17).
- Gli endpoint secondari condividono una sola famiglia Benjamini–Hochberg
  (q = 0,10, p a due code); l'unico primario è `P1`.
- Gli IC a orizzonte 21 sessioni resteranno «insufficiente» quasi ovunque nella
  finestra (servono 21 sessioni di rendimento in avanti): è atteso.

**Riproducibilità** (a parità di input → stesso ledger): su uno snapshot
congelato della cache, due repliche identiche e il confronto dei digest
deterministici.

```bash
../venv/bin/python -m agent.replay_v2 snapshot
```
```bash
../venv/bin/python -m agent.replay_v2 run --snapshot <SHA> --backend mock --run-id r1 --from 2026-10-01 --to 2026-10-14 --intraday
```
```bash
../venv/bin/python -m agent.replay_v2 run --snapshot <SHA> --backend mock --run-id r2 --from 2026-10-01 --to 2026-10-14 --intraday
```
```bash
../venv/bin/python -m agent.measure_v4 reproduce --a data/replay_v2/r1/ledger.db --b data/replay_v2/r2/ledger.db
```

Exit 0 se identici (digest SHA-256 delle tabelle senza colonne di orologio), 1
altrimenti con l'elenco delle tabelle diverse. Per includerlo nel report:
`--repro-ledger <secondo ledger>`.

## 8. Fine epoca e cose da non fare

- Dopo l'EOD del 2026-12-17: nessuna decisione automatica. Cosa fare dopo è una
  decisione sul calendario, non sui numeri.
- Non modificare `agent_config_v2.json` (se non il pin, prima dell'avvio), i
  prompt, `models/allocation`, `models/pulse` o il protocollo a epoca avviata:
  qualsiasi cambiamento = nuova versione (v5) e nuova epoca.
- Non cablare gli adattatori M-SSA e del GP non stazionario: fuori ambito.
- Non usare IBKR per la cache di Elfo.
- Rollback del solo codice: `git checkout` del commit precedente non riapre
  l'epoca v3 (il ledger archiviato è dell'epoca v3, con un altro hash); per
  riprendere l'archivio si copia di nuovo (mai si sovrascrive) e si ripristina
  il file di protocollo/config della v3 dal tag `elfo-dss-v2.0` più l'emendamento
  v3 del 2026-09-30.
