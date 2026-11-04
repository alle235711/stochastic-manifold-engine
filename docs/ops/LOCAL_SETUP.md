# Guida all'installazione locale (Ubuntu)

Scopo: far girare l'app sul tuo PC con dati reali (Yahoo Finance, Gemini e, per la parte IBKR,
Trader Workstation) e verificare le stanze una per una. Tutto è **simulazione e ricerca**: nessun
ordine reale, nessuna consulenza finanziaria.

Percorsi: ogni comando parte dalla radice del repository, salvo dove è scritto `cd backend`.

## 0. Prerequisiti

```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip curl
python3 --version        # serve Python 3.11 o più recente
```

Node e yarn (per il frontend):

```bash
node --version           # Node 18 o più recente (consigliato 20/22)
yarn --version           # yarn 1.x (classic)
```

Se mancano, installa Node con il metodo che preferisci (nvm, NodeSource) e poi `npm install -g yarn`.
Il progetto usa **yarn**, non npm: non lanciare `npm install` nella cartella `frontend`.

Il Python di sistema (`/usr/bin/python3`) ha il modulo `sqlite3`, richiesto dalla cache di yfinance e dal
PaperBroker. `start_app.sh` lo preferisce apposta.

## 1. Codice: clone o aggiornamento

Prima installazione:

```bash
git clone https://github.com/alle235711/stochastic-manifold-engine.git
cd stochastic-manifold-engine
git checkout claude/elfo-dss-v2
```

Cartella già esistente:

```bash
cd stochastic-manifold-engine
git status                      # deve essere pulito; se non lo è, salva o scarta le modifiche
git fetch origin
git checkout claude/elfo-dss-v2
git pull origin claude/elfo-dss-v2
```

Quale branch: finché la pull request `claude/elfo-dss-v2 → main` non è unita, il lavoro più recente
(livello dati IBKR incluso) è su `claude/elfo-dss-v2`. Dopo il merge basta `main`. Se la pulizia del
2026-11 (`chore/align-cleanup-2026-11`) non è ancora unita, usa quel branch:
`git checkout chore/align-cleanup-2026-11 && git pull origin chore/align-cleanup-2026-11`.

## 2. Il file `backend/.env`

Il file **non è nel repository** e **non va mai committato** (`.gitignore` lo esclude; non copiare i
valori in chat, issue, commit o log). Se non esiste, `start_app.sh` ne crea uno con valori di
default. Per i dati reali apri `backend/.env` con un editor e imposta le chiavi:

| Chiave | A cosa serve |
|---|---|
| `GEMINI_API_KEY` | chiave Google Generative AI: Advisor, Oraculum, Stage 3 del Dislocation Hunter. Senza, quelle funzioni sono disattivate (la risposta è `503`, non un crash) |
| `GEMINI_MODEL` | opzionale; default `gemini-2.5-flash` (piano gratuito: non passare a modelli Pro) |
| `IBKR_ENABLED` | `true`/`false`. Con `false` nessuna connessione a TWS: tutto passa da Yahoo |
| `IBKR_HOST`, `IBKR_PORT` | indirizzo di TWS: `127.0.0.1`, porta `7497` (paper) o `7496` (conto reale) |
| `IBKR_CLIENT_ID` | id della connessione dell'app (17). Gli altri consumatori hanno id propri (51–55, 59) in `backend/integrations/ibkr/client_ids.py` |
| `IBKR_MARKET_DATA_TYPE`, `IBKR_REALTIME` | tipo di dati di mercato: `auto` lascia decidere al probe (senza abbonamento in tempo reale i dati sono ritardati) |
| `MONGO_URL`, `DB_NAME` | MongoDB per watchlist e chiavi broker; può restare vuoto (le due funzioni sono disattivate) |
| `CORS_ORIGINS` | origini ammesse dal browser; per l'uso locale `http://localhost:3000` |
| `EMAIL_SENDER`, `EMAIL_PASSWORD`, `EMAIL_RECIPIENT` | email degli alert (SMTP Gmail: usa una *App Password*, non la password dell'account) |
| `LOCAL_LLM_BASE_URL`, `LOCAL_LLM_MODEL` | solo per Elfo e per il libro S dello Sniper: Ollama su `127.0.0.1:11434` |

Per le variabili dell'agente (`AGENT_*`) e le altre opzioni IBKR vedi `CLAUDE.md`, sezione Environment.

Se `start_app.sh` ha creato il file con `IBKR_ENABLED=true` ma **non hai TWS aperto**, l'app prova la
connessione, fallisce e usa Yahoo in silenzio: nel log compare un errore `ConnectionRefused` su
`7497`, che è normale. Per evitarlo metti `IBKR_ENABLED=false`.

## 3. Avvio: `start_app.sh`

```bash
./start_app.sh
```

Cosa fa, nell'ordine:

1. controlla che le porte 8000 (backend) e 3000 (frontend) siano libere;
2. crea `backend/.env` se manca;
3. crea il virtualenv `venv/` nella radice con il Python di sistema e installa
   `backend/requirements.txt` (la prima volta richiede qualche minuto; un file `venv/.installed_stamp`
   evita di ripetere l'installazione finché `requirements.txt` non cambia);
4. avvia il backend (uvicorn, porta 8000), poi il frontend (porta 3000), e apre il browser;
5. scrive i log in `.logs/` (`backend.log`, `frontend.log`).

Si ferma con `Ctrl+C`. Se il venv si rompe: `rm -rf venv` e rilancia lo script.
`./start_app.sh --with-agent` avvia anche il daemon di Elfo **v1**; il daemon v2 e lo Sniper non si
avviano da qui (vedi `CLAUDE.md`) e per questa verifica **non servono**.

### 3.1 `yarn install` e `@emergentbase/visual-edits`

Alla prima esecuzione lo script lancia `yarn install` nella cartella `frontend`. Il lockfile risolve il
pacchetto `@emergentbase/visual-edits` da un host esterno (`assets.emergent.sh`): se quell'host non
risponde, l'installazione fallisce (`403`, `ECONNRESET`). Il pacchetto è un residuo della piattaforma
Emergent e `craco.config.js` lo tratta come **opzionale** (se manca stampa un avviso e prosegue).

Soluzione senza toccare il progetto: installa in una copia.

```bash
cp -r frontend /tmp/frontend-copy
cd /tmp/frontend-copy
sed -i '/@emergentbase\/visual-edits/d' package.json
rm -rf node_modules
# togli dal lockfile il blocco del pacchetto (inizia con "@emergentbase/visual-edits@")
yarn install --ignore-engines
yarn start        # usa la porta 3000; il backend deve già girare (passo 4)
```

Se invece l'host risponde, non serve nulla. Se vuoi rimuovere il pacchetto dal progetto, è una
modifica a `package.json` e `yarn.lock` e va decisa a parte.

## 4. Avviare solo il backend (alternativa per il solo smoke)

Per lo smoke test basta il backend:

```bash
cd backend
../venv/bin/uvicorn server:app --app-dir . --port 8000
```

(il venv esiste già dopo il primo `./start_app.sh`; altrimenti crealo:
`python3 -m venv ../venv && ../venv/bin/pip install -r requirements.txt`).

All'avvio partono tre scheduler interni (alert, verifica Advisor, auto-screener). L'auto-screener è
spento per default; gli alert e la verifica Advisor sono innocui senza regole né voci recenti.

## 5. Smoke test delle stanze: `smoke_rooms.py`

Con il backend acceso, in un secondo terminale:

```bash
cd backend
../venv/bin/python scripts/smoke_rooms.py                 # ticker SPY, timeout 180 s per endpoint
../venv/bin/python scripts/smoke_rooms.py --ticker AAPL --timeout 240
../venv/bin/python scripts/smoke_rooms.py --with-gemini   # include l'Oraculum (consuma quota Gemini)
../venv/bin/python scripts/smoke_rooms.py --heavy         # include backtest walk-forward, M-SSA, metric graph…
../venv/bin/python scripts/smoke_rooms.py --only wavelet,mssa,regime --heavy
```

Cosa fa: chiama in **sola lettura** gli endpoint che il frontend usa (stanza per stanza) e scrive
`backend/data/smoke_report_<data>.md` (il file è ignorato da git), stampando a video la sintesi.
Non esegue mai ordini, scritture del journal, azioni di coda, `halt`, attivazione dello Sniper né
stream LLM. Il GET `/api/convergence` è escluso per default perché, se rileva un estremo, **aggiunge
una voce a `journal/entries.json`**; per provarlo: `--with-journal-writes`.

### Come leggere il report

In cima c'è la sintesi (conteggi per classe) poi una riga per stanza e il dettaglio per endpoint.

| Esito | Significato | Che cosa fare |
|---|---|---|
| `OK` | HTTP 200, payload valido, nessun `degraded` | niente |
| `DEGRADED` | l'endpoint risponde ma dichiara `degraded`/`not_implemented`; la **ragione** è nella colonna *Motivo* | leggi il motivo: spesso è un limite del modello (serie troppo corta, modulo non implementato) |
| `LENTO` | risposta corretta ma oltre 30 s | informativo; abbassa `--ticker`/finestre se è eccessivo |
| `SOLO-LOCALE` | dati o rete non disponibili: Yahoo non risponde, dati di ripiego sintetici, TWS/Ollama/Gemini/torch assenti | **sul tuo PC è un problema da guardare**: Yahoo bloccato o senza rete, chiave mancante, extra ML non installato |
| `ERRORE` | HTTP 4xx/5xx non dovuto a dati mancanti, timeout, JSON non valido (NaN/Infinity), `status: error` | è un bug o un parametro: incollalo nella segnalazione |

Note:
- Nel cloud di sviluppo Yahoo non è raggiungibile: lì quasi tutto risulta `SOLO-LOCALE`. È il risultato
  atteso; sul tuo PC con rete libera devono comparire `OK`.
- `/api/neural-operator-gp/analysis` resta `SOLO-LOCALE` finché non installi l'extra ML e addestri un
  checkpoint (vedi sotto).
- Un `OK` con ticker diversi non è garantito: se una stanza dà `DEGRADED` per «serie troppo corta»,
  riprova con `--ticker AAPL`.

Codice di uscita: `0` se non ci sono `ERRORE`, `1` altrimenti, `2` se il backend non è raggiungibile.

### Dopo lo smoke

Incolla il contenuto di `backend/data/smoke_report_<data>.md` (puoi omettere la colonna *Chiavi*) nella
conversazione. Non contiene segreti.

## 6. Extra opzionale: `requirements-ml.txt` (solo per nogp)

La stanza `/neural-operators` (Operatori Neurali · GP non stazionari) richiede torch e gpytorch.
Senza di essi risponde sempre `degraded` e non scarica nulla: l'app funziona comunque.

```bash
cd backend
../venv/bin/pip install -r requirements-ml.txt     # wheel CPU con versioni esatte; qualche GB
```

Anche con l'extra la stanza resta `degraded` finché non esiste un checkpoint, addestrato a mano
(`train`, poi `evaluate`, che è **una tantum**): vedi `CLAUDE.md`, sezione HG-GFNO. È un'attività di
ricerca, non serve per la verifica delle altre stanze.

## 7. IBKR (solo dati, nessun ordine)

Tutto il codice IBKR è in **sola lettura**: nessuna API d'ordine (lo verificano test statici).

1. Apri **Trader Workstation** (o IB Gateway) e accedi.
2. *File → Impostazioni globali → API → Impostazioni*:
   - **Abilita ActiveX e client socket**: attivo;
   - **API solo lettura**: **attivo** (non serve scrivere e deve restare così);
   - **Porta socket**: `7496` per il conto reale, `7497` per il conto paper;
   - indirizzo consentito: `127.0.0.1`.
3. In `backend/.env`: `IBKR_ENABLED=true`, `IBKR_PORT=7496` o `7497` in base al conto.
4. Senza abbonamento ai dati in tempo reale TWS risponde `10089` per il tipo 1: i dati sono
   **ritardati (~15 minuti)**. L'app lo gestisce (`IBKR_REALTIME=auto`).
5. Verifica con il probe (da `backend/`):

```bash
cd backend
../venv/bin/python -m integrations.ibkr.probe --json
```

Il probe usa il clientId 59, scrive `backend/data/ibkr_capabilities.json` (non versionato) e termina con
codice `2` se TWS non è raggiungibile. Se non sei sicuro, conserva l'output.

Altri comandi (archivio storico, replay dello Sniper su barre IBKR) e i fatti misurati: `docs/ibkr/IBKR_SETUP.md`.

## 8. Test (opzionale)

```bash
cd backend && ../venv/bin/pytest tests/ -q          # circa 12 minuti
cd frontend && yarn test --watchAll=false           # richiede yarn install riuscito
```

I test non usano rete né TWS.
