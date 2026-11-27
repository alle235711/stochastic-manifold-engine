# Registro della pulizia — 2026-11 (`chore/align-cleanup-2026-11`)

Base: `claude/elfo-dss-v2` @ `4def0f4`. Riferimento: `docs/review/AUDIT_2026-11-03.md` (branch `review/audit-2026-11-03`).
Regola seguita: si cancella solo con prova (grep degli import, riferimenti in docs, script, `package.json`,
`start_app.sh`, systemd); se la prova è dubbia si lascia e si riporta.

## 1. File tracciati

| Percorso | Azione | Prova | Esito |
|---|---|---|---|
| `backend.env.bak`, `frontend.env.bak` | `git rm --cached` + `*.env.bak` in `.gitignore` | copie `.env` tracciate. Chiavi e *forma* dei valori controllate senza stampare valori: `MONGO_URL` (localhost, senza credenziali nell'URL), `DB_NAME`, `CORS_ORIGINS`, `IBKR_ENABLED`; `REACT_APP_BACKEND_URL`, `WDS_SOCKET_PORT`, `ENABLE_HEALTH_CHECK` | **nessun segreto reale** (solo configurazione); i file restano comunque nella cronologia git |
| `.claude/scheduled_tasks.lock` | `git rm --cached` + regola `.claude/*.lock` | lock di strumento | fatto |
| `package.json` di radice | rimosso | solo `react-force-graph`, `react-force-graph-2d`; il frontend importa `react-force-graph-2d` dal proprio `package.json` (`MapperGraph.jsx`, poi rimosso); nessuno script usa npm (grep su `start_app.sh`, `deploy`, `docs`, `CLAUDE.md`) | fatto |
| `frontend/package-lock.json` | rimosso | il progetto usa yarn (`yarn.lock`, `start_app.sh`); nessun riferimento | fatto (19.006 righe). `yarn.lock` non toccato |
| `plan.md`, `spec_predictive_math.md`, `memory/PRD.md`, `test_result.md`, `test_reports/`, `design_guidelines.json` | spostati in `docs/archive/emergent-era/` (+ `README.md`) | grep sull'intero repo: zero riferimenti; `design_guidelines.json` non letto dal frontend | fatto (rinominati, storia conservata) |
| `.emergent/` | **lasciato** | non richiesto; 5 file di metadati della piattaforma | da decidere (poi rimossa nel ramo `chore/remove-emergent`: nulla la leggeva) |
| `backend/integrations/ibkr/data/iv_history.csv` | **non toccato** | dati reali dell'utente | 1.805.060 byte (≈ 1,7 MB) |
| `backend/journal/entries.json` | **non toccato** | dati reali dell'utente | 772.147 byte (≈ 0,75 MB) |

## 2. Codice morto frontend

Prova: grafo degli import (script che risolve `./` e `@/`, anche `import()` e `export … from`) a partire da
`src/index.js`; rimossi i file non raggiungibili, iterando fino al punto fisso (secondo giro: nessun nuovo file),
più verifica che nessun test li importasse.

Rimossi 61 file (7.270 righe con i ritocchi a `api.js` e a un test):
- pagine: `pages/Dashboard.jsx`, `pages/TopologicalAnalysisPage.jsx`;
- catena che serviva solo a loro: `AssetTabs`, `AnalysisView`, `TopologicalAnalysisView`, `DashboardHero`, `TickerSearch`, `PeriodSelector`, `MetricCard`, `OrderTicket`, `PriceChart`, `SupportMatrixPanel`, `tda/{EnsembleSdeRiskPanel,FnnCharts,GbmFanChart,HeroMapperGraph,InterpretationCard,MapperGraph,TopologicalSkeleton}`, `lib/tdaMock.js`;
- `lib/sdeBacktest.js`, `dev/mock/index.js`, `dev/mock/geometryMock.js` (solo via `index.js`);
- 37 file `components/ui/*` senza importatori (accordion … toggle-group, incluse le dipendenze interne `dialog`, `label`, `toast`, `toaster`, `toggle`) e `hooks/use-toast.js` (serviva solo a `toaster`);
- 14 wrapper di `lib/api.js`: `fetchMarketData`, `fetchTdaFnn`, `fetchTdaMapper`, `fetchTdaFull`, `getPaperOrders`, `fetchScreenerBasket`, `fetchScreenerM3`, `postQuantAgentAnalyze`, `fetchAgentExits`, `fetchAgentStatus`, `fetchAgentBooks`, `fetchAgentNav`, `fetchAgentDecisions`, `fetchAgentLlmCalls` (questi ultimi cinque erano chiamati solo da un test, `agentMonitor.test.js`, ridotto al solo test del POST di halt).

Non rimosso: nessun pacchetto da `package.json`; `src/constants/testIds/*` (zero importatori ma non nell'elenco: 3 file minuscoli, da decidere).

Rotte backend rimaste senza chiamante (restano): `GET /api/tda/fnn`, `/tda/mapper`, `/tda/full`, `/market/data`,
`/screener/m0`, `/screener/m1`, `/screener/m2`, `POST /sandbox/regimes`; più, già senza wrapper: `/screener/basket`, `/screener/m3`,
`/quant-agent/analyze`, `/paper/orders`, `/agent/{status,books,books/{b}/nav,decisions,llm-calls,exits}`.

## 3. Dipendenze Python (`backend/requirements.txt`)

- aggiunto `scikit-learn==1.9.1` (usato da `models/tda_mapper.py`, versione installata);
- rimossi 30 pin: `litellm`, `boto3`, `botocore`, `s3transfer`, `s5cmd`, `stripe`, `jq` più le dipendenze transitive che servivano solo a loro (`aiohappyeyeballs`, `aiohttp`, `aiosignal`, `annotated-doc`, `fastuuid`, `frozenlist`, `fsspec`, `hf-xet`, `huggingface-hub`, `importlib-metadata`, `jinja2`, `jmespath`, `markupsafe`, `multidict`, `propcache`, `pyyaml`, `regex`, `shellingham`, `tiktoken`, `tokenizers`, `typer`, `yarl`, `zipp`);
- prova: zero import in `backend/` (AST su tutti i `.py`) e nessun dipendente rimasto (grafo `importlib.metadata`); `openai`, `click`, `httpx`, `jsonschema`, `pydantic`… restano perché usati o richiesti;
- tenuti per regola: `watchfiles`, `python-multipart`, `email-validator`, `pyjwt`, `bcrypt`, `passlib`, `python-jose`, `google-genai`, `google-generativeai`, `flake8`; tenuti anche `uvicorn`, `tzdata`, `black`, `isort`, `mypy`, `gudhi`, `rsa`/`ecdsa`, `oauthlib` (fuori elenco);
- verifica in un venv nuovo: `pip install -r requirements.txt`, `pip check` (nessun conflitto), `python -c "import server"` OK, suite completa (vedi PR);
- nota: `requirements-ml.txt` installa torch, che tira `jinja2`/`fsspec` per conto suo.

## 4. Coerenza

- Badge: `clique`, `scheme`, `hodge`, `spectrum` chiamano endpoint reali (`/tda/clique`, `/algebra/scheme`, `/hodge/decompose`, `/spectral/quantum-graph`) → `live`. Restano `mock`: `master` (dati di `dev/mock/quantMock`) e `neighborhoods`. Segnalato, non cambiato: `alerts` è `beta` ma la pagina non chiama alcuna API (stato locale).
- `CLAUDE.md`: stato di Elfo v2, sezione `convergence`/`sandbox` (con l'effetto collaterale di `GET /api/convergence`), variabili IBKR, paragrafo su smoke e guida locale. Registro clientId (17, 51–55, 59) e variabili `IBKR_*` verificati su `integrations/ibkr/client_ids.py`: già allineati.
- `README.md` riscritto; `docs/ops/LOCAL_SETUP.md` nuovo.
- `backend/test_predict_degenerato.py`: ripristinate le fixture `field_full`/`field_degraded` (5 passed; i check ora fanno fallire il test). Gli altri `*_degenerato.py` non toccati.
- Bug trovato dallo smoke e corretto: `GET /api/agent/v2/overview` e `/v2/nav` rispondevano 500 se il ledger v2 non esiste ancora (installazione nuova); ora dati vuoti (`agent/readonly_v2.py`, con test). Docstring di `routes/sandbox.py` corretta (POST).
- **Lasciati:** `automation/reporter.py` e `automation/benchmark_generator.py`: nessun importatore, ma sono CLI documentate (`python -m automation.reporter`) dell'esperimento pre-registrato del Dislocation Hunter e leggono/scrivono `~/dislocation_paper/paper_trading.db`; la prova di inutilità è dubbia, quindi non cancellati. `backend/agent/diagnostics/**` non toccato.

## 5. Branch remoti

Cancellazione dei 12 branch con `ahead_by == 0` rispetto a `main` **non riuscita**: il push di cancellazione è stato rifiutato (HTTP 403) dall'ambiente cloud. Elenco e SHA nella descrizione della PR.
