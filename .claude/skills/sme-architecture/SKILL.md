---
name: sme-architecture
description: Mappa di stochastic-manifold-engine (QuantDesk). Contiene il layout di backend/ e frontend/, lo stack, i comandi per avviare backend, frontend e daemon, come eseguire test e lint e le convenzioni di codice. Usala prima di aggiungere o modificare codice, quando devi decidere dove va una nuova funzionalità (route, service, model, pagina, stanza), come si lancia l'app o quali test eseguire. I dettagli dei singoli moduli sono in CLAUDE.md.
---

# Architettura SME (QuantDesk)

`CLAUDE.md` alla radice descrive ogni modulo nel dettaglio. Questa skill è la mappa rapida. Se le due divergono, fa fede il codice.

## Stack
- **Backend:** Python 3.12, FastAPI 0.110 + uvicorn, APScheduler 3.10, pandas 3, numpy 2.4, scipy, statsmodels, yfinance 1.3, ib_insync 0.9.86 e google-generativeai (Gemini 2.5 Flash). Elfo usa Ollama in locale. SQLite (WAL) per ledger e cache, un DB per sottosistema. MongoDB (`motor`) è opzionale e serve solo a watchlist e broker-keys. torch e gpytorch (CPU) sono un extra opzionale in `backend/requirements-ml.txt`.
- **Frontend:** React 19 + CRA tramite CRACO (non Vite, non Next), react-router 7, Tailwind 3 con componenti shadcn/Radix in `components/ui`, recharts e react-force-graph-2d. Package manager: Yarn 1.22.
- **CI:** nessuna (non c'è `.github/`). I test si eseguono a mano.

## Layout
```
start_app.sh        entrypoint full-stack: venv, dipendenze, backend :8000, frontend :3000
venv/               venv alla radice (gitignored)
backend/
  server.py         app FastAPI, wiring dei router, scheduler di startup/shutdown;
                    contiene ancora endpoint inline (PaperBroker: /api/execute, /api/paper/*)
  routes/           router sottili; helper comuni in routes/_common.py
  services/         logica e I/O esterno (yfinance, Gemini, IBKR, Ollama)
  models/           matematica pura: run_*(...) -> dict, senza I/O né stato
  agent/            Elfo v1/v2 e Intraday Sniper, ciascuno con un proprio daemon
  automation/       Dislocation Hunter + esperimento pre-registrato (vedi sme-frozen-protocol)
  alerts/ journal/ execution/ backtesting/ integrations/ibkr/ utils/
  tests/            suite pytest; i test_*_degenerato.py stanno di proposito in backend/
frontend/src/
  App.js            routing; config/navigation.js tiene il registro NAV_ITEMS con due viste
  pages/ components/ lib/ (helper puri + *.test.js) context/ hooks/
docs/<feature>/     note, report, PROGRESS.md e protocolli per feature
deploy/systemd/     unit utente per i daemon Elfo v1 e v2
```

## Avvio
I comandi Python si lanciano da `backend/` usando il venv della radice.
- **Tutto:** `./start_app.sh`. Con `--with-agent` avvia anche il daemon Elfo **v1**. Se `backend/.env` manca, lo crea con valori di default.
- **Backend:** `cd backend && ../venv/bin/uvicorn server:app --reload --app-dir . --port 8000`. Health check: `GET /api/health`.
- **Frontend:** `cd frontend && yarn start` (porta 3000); build con `yarn build`. L'URL del backend viene da `REACT_APP_BACKEND_URL` (default `http://localhost:8000`).
- **Daemon:** `../venv/bin/python -m agent.daemon [--v2 | --sniper TICKER]`. Sono processi separati, non scheduler di `server.py`; i flag sono in CLAUDE.md.

## Test e lint
- **Backend:** `cd backend && ../venv/bin/pytest tests/ -v` (`pytest.ini` imposta `pythonpath = .`).
  - Un singolo test: `../venv/bin/pytest tests/<file>.py::<test> -v`.
  - I test marcati `slow` richiedono `RUN_SLOW=1`, quelli marcati `ollama` richiedono `RUN_OLLAMA=1`.
  - `test_quant_api` gira solo con `REACT_APP_BACKEND_URL` impostato e un backend attivo.
- **Frontend:** `cd frontend && yarn test` (craco/jest, in modalità watch). Per una singola esecuzione: `CI=true yarn test --watchAll=false` (comando non provato).
- **Lint:**
  - `cd backend && ../venv/bin/flake8 .` (`.flake8`: max-line-length 120, ignora E203).
  - `cd frontend && yarn eslint src/` (le regole react-hooks sono in `craco.config.js`).
- **Worktree:** il venv è gitignored, quindi in un git worktree va usato quello del checkout principale.

## Convenzioni
- **Route sottili:** niente matematica né I/O nell'handler; la logica sta in `services/` o `models/`. I modelli CPU-bound si chiamano con `asyncio.to_thread()`.
- **Route di analisi** (wavelet, pde, regime, mssa…):
  - envelope `{status, module, ticker, result}`;
  - cache TTL e validazione del simbolo (errore 422) da `routes/_common.py`;
  - un servizio degradato restituisce `degraded` dentro `result`.
- **Client LLM unici:** `services/quant_agent.py` è l'unico servizio Gemini (`gemini-2.5-flash`, free tier: non passare ai modelli Pro). `services/local_llm.py` è l'unico client Ollama. Non crearne altri.
- **Python:**
  - `from __future__ import annotations` + type hints (circa 2/3 dei moduli);
  - docstring di modulo estese che spiegano il perché;
  - logger `logging.getLogger("quant.<area>")`, `agent.*` nei daemon;
  - i job cron non propagano eccezioni: loggano e saltano.
- **SQLite:** lato API le letture aprono in `mode=ro`; le scritture passano da `threading.Lock` o da un filelock.
- **ML opzionale:** torch si importa sempre in modo lazy e l'app deve partire anche senza l'extra ML.
- **Frontend:**
  - pagine `.jsx` in `pages/quant/`;
  - reshaping puro in `lib/<feature>.js`, con test colocati e fixture in `lib/__fixtures__/`;
  - alias `@/` → `src/`;
  - testi della UI in italiano.
- **Nuova stanza:** va aggiunta in `NAV_ITEMS`, in entrambe le viste e in `App.js`; `navigation.test.js` lo verifica.
- **Lingua:** commenti, docstring e docs in inglese. I commit sono in inglese, nello stile `feat(scope): …`, `fix(scope): …`, `docs(scope): …`.
- **Nuove feature:** di solito si documentano in `docs/<feature>/PROGRESS.md` e in una sezione di CLAUDE.md.

## Incertezze (non ricavabili con certezza dal codice)
- **Auto-screener:** CLAUDE.md lo dice "off by default". È vero per `DEFAULT_CONFIG` in `automation/config.py`, ma su main `automation/automation_config.json` ha `"enabled": true`. Quindi il backend avviato con Gemini configurato esegue lo screener alle 22:30, nei giorni lun–ven.
- **Formattazione:** `black` e `isort` compaiono in `requirements.txt`, ma non c'è nessuna configurazione e non risultano applicati. Non riformattare interi file.
- **Lock file:** sono tracciati sia `yarn.lock` sia `package-lock.json`. Poiché `packageManager` indica yarn, usa yarn.
- **Versioni:** la versione minima di Python non è dichiarata (il venv attuale usa 3.12.3), e nemmeno quella di Node.
- **File residui:** `README.md` è vuoto. `plan.md`, `test_result.md` e `memory/` sono residui della generazione iniziale, ora in `docs/archive/emergent-era/`; `.emergent/` è stata rimossa.
