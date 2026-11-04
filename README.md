# Stochastic Manifold Engine

Laboratorio di ricerca quantitativa: modelli matematici (geometria e topologia dei mercati, PDE,
dinamiche non stazionarie, regimi), un advisor basato su LLM e agenti che gestiscono **portafogli
simulati**. Backend FastAPI + frontend React, con dati storici da Yahoo Finance e, opzionalmente,
dati da Interactive Brokers (TWS).

> **Solo simulazione, nessuna consulenza finanziaria.** Il progetto non invia ordini reali (l'uso di
> IBKR è limitato ai dati, in sola lettura, e dei test statici lo verificano) e nessun output è una
> raccomandazione di investimento. Le famiglie di segnali sono state messe alla prova su backtest e
> trattate come contesto descrittivo: non è dimostrato alcun vantaggio operativo.

## Requisiti

- Linux (testato su Ubuntu); Python 3.11+ con `venv` e `sqlite3`; Node 18+ e **yarn** 1.x
- connessione a Yahoo Finance per i dati storici
- opzionali: chiave `GEMINI_API_KEY` (Advisor), TWS (dati IBKR), Ollama (Elfo), torch/gpytorch (stanza nogp)

## Avvio

```bash
./start_app.sh     # crea venv/ e backend/.env se mancano, installa le dipendenze,
                   # avvia backend (8000) e frontend (3000) e apre il browser
```

Installazione passo per passo, file `.env`, IBKR e verifica delle stanze:
[`docs/ops/LOCAL_SETUP.md`](docs/ops/LOCAL_SETUP.md).

## Test

```bash
cd backend && ../venv/bin/pytest tests/ -q          # suite backend (nessuna rete, circa 12 minuti)
cd frontend && yarn test --watchAll=false           # suite frontend
cd backend && ../venv/bin/python scripts/smoke_rooms.py   # a backend acceso: verifica le stanze (sola lettura)
```

## Mappa delle cartelle

| Percorso | Contenuto |
|---|---|
| `backend/server.py`, `backend/routes/` | app FastAPI e router HTTP sottili |
| `backend/services/` | logica di business e integrazioni (Yahoo, Gemini, IBKR, Ollama) |
| `backend/models/` | matematica pura, senza stato né I/O |
| `backend/agent/` | agente Elfo (portafogli simulati, decision support), Sniper intraday, calcolo, replay e report |
| `backend/automation/`, `alerts/`, `journal/`, `execution/`, `backtesting/` | Dislocation Hunter, alert di prezzo, journal, PaperBroker, backtest walk-forward |
| `backend/integrations/ibkr/` | livello dati IBKR (sola lettura) |
| `backend/scripts/` | strumenti operativi (`smoke_rooms.py`) |
| `backend/tests/` | suite pytest |
| `frontend/src/` | React 19 + CRACO: pagine (`pages/`), componenti, client API (`lib/api.js`), navigazione (`config/navigation.js`) |
| `deploy/systemd/` | unit systemd dei daemon |
| `docs/` | specifiche, report e registri di avanzamento per area (`agent`, `agent_v2`, `sniper`, `ibkr`, `mssa`, `neural_operator_gp`, `integration`, `review`, `ops`, `archive`) |

## Documentazione

- [`CLAUDE.md`](CLAUDE.md): architettura, comandi, variabili d'ambiente e convenzioni (il riferimento
  tecnico principale)
- [`docs/ops/LOCAL_SETUP.md`](docs/ops/LOCAL_SETUP.md): installazione e verifica in locale
- [`docs/review/`](docs/review/): audit del repository e registro delle pulizie
- [`docs/archive/emergent-era/`](docs/archive/emergent-era/): documenti storici della piattaforma di origine
