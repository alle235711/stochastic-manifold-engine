# Integrazione dei branch di ricerca + UI Operatori Neurali — registro di avanzamento

Branch: `integration/research-ui`, creato da `origin/claude/elfo-dss-v2` (`4a7403a`).
Destinazione della PR: `claude/elfo-dss-v2`, da unire con **"Create a merge commit"** (non squash),
così le PR #2, #3, #4 e #5 risultano incluse con la loro storia.

Regole seguite: il backend cambia solo attraverso i merge (nessuna riga di backend scritta a mano);
il frontend non ricalcola statistiche; nessuna nuova dipendenza npm; nessun file vietato modificato
(vedi §4 per l'unica voce che compare nel diff di controllo).

---

## 1. Fase A — merge (`git merge --no-ff`, nell'ordine richiesto)

| # | Commit di merge | Branch unito | PR | Conflitti e risoluzione |
|---|---|---|---|---|
| m1 | `2b83429` | `origin/fix/compatible-hardening` (`38ecb07`) | #4 | nessuno |
| m2 | `ce8c6b5` | `origin/claude/sweet-feynman-ewftgv` (`1aceeca`) | #5 | nessuno |
| m3 | `95fe67f` | `origin/feature/mssa` (`dbbdbc6`) | — (base di #2) | `backend/server.py`: unione degli import (`routes.sniper` + `routes.mssa`) e delle due `include_router`; `CLAUDE.md` unito automaticamente |
| m4 | `e88c555` | `origin/feature/mssa-ui` (`89107c8`) | #2 | `frontend/src/config/navigation.js`: unione dell'import lucide (`Crosshair` della #5 + `Combine` della #2) |
| m5 | `6950920` | `origin/feature/neural-operator-gp` (`6c25bae`) | #3 | `backend/server.py`: unione di tre router (sniper, mssa, neural_operator_gp) e delle tre `include_router`, con `adopt_sniper_runner()` invariato; `CLAUDE.md`: unione della riga M-SSA, della riga nogp e della sezione HG-GFNO; `.gitignore` unito automaticamente |
| m6 | `40bf7ac` | `origin/claude/sweet-feynman-ewftgv` (`d147a43`) | #5 | nessuno: porta la correzione del supervisor Sniper (§1.1) |

Tutti i conflitti sono stati **unioni di righe**: nessun merge ha richiesto di scegliere tra due
logiche di backend diverse, quindi la condizione di arresto non si è verificata.
`App.js` e `api.js` non hanno avuto conflitti testuali (le aggiunte erano in punti diversi).
`tests/test_server_env_order.py` resta verde alla head (`load_dotenv` prima di ogni import di progetto).

Cancellazioni grandi nel diff del backend: `backend/journal/metric_ranges.json` (cache di runtime di
`models/convergence.py`) e `backend/journal/entries.json.bak-20260621T144348Z` escono dal tracking
con la PR #4 (commit `38ecb07`, «untrack journal cache») e sono ora in `.gitignore`.
`entries.json` resta tracciato.

### Conteggi dei test dopo ogni merge

Ogni commit è stato misurato su una copia isolata del proprio albero: un `git worktree` dedicato per il
backend e un `git archive` di `frontend/` con `node_modules` collegato per il frontend. In questo modo
i merge successivi non modificano i file sotto i test in corso.

| Punto | Backend `pytest tests/ -q` | Frontend `CI=true yarn test --watchAll=false` |
|---|---|---|
| base `4a7403a` | **5 failed** · 865 passed · 3 skipped · 2 xfailed · 2 xpassed · **1 errore di collezione** (eseguita con `--continue-on-collection-errors`) | 18 suite · 115 test, tutti verdi |
| m1 `2b83429` (#4) | 0 failed · 888 passed · 4 skipped · 2 xfailed · 2 xpassed | 18 suite · 115 test |
| m2 `ce8c6b5` (#5) | 0 failed · 1163 passed · 4 skipped · 2 xfailed · 2 xpassed | 20 suite · 140 test |
| m3 `95fe67f` (mssa) | 0 failed · 1220 passed · 7 skipped · 2 xfailed · 2 xpassed | 20 suite · 140 test |
| m4 `e88c555` (#2) | 0 failed · 1226 passed · 7 skipped · 2 xfailed · 2 xpassed | 22 suite · 167 test |
| m5 `6950920` (#3) | **3 failed** · 1235 passed · 19 skipped · 2 xfailed · 2 xpassed (vedi §1.1) | 22 suite · 167 test |
| head `40bf7ac` (Fasi B–D + m6) | **2 failed** (i due test nogp di §1.1) · 1237 passed · 19 skipped · 2 xfailed · 2 xpassed, eseguita da sola | 24 suite · 197 test; `yarn build` compilato senza warning (m6 non tocca il frontend) |
| `b2f33c6` (test nogp corretti, §1.2) | **0 failed** · 1239 passed · 19 skipped · 2 xfailed · 2 xpassed | invariato (197) |

Rossi del base, tutti preesistenti e tutti chiusi dal primo merge (PR #4):
- `test_dislocation_hunter.py`: 4 test;
- `test_markov_backtest.py::test_regime_aware_strategy_reduces_drawdown_vs_static_on_regime_switch`;
- l'errore di collezione di `test_quant_api.py`, un test d'integrazione che ora viene saltato senza
  `REACT_APP_BACKEND_URL`.

La PR #4 modifica proprio quei due file di test e `test_quant_api.py`. Da m1 a m4 la suite gira
senza `--continue-on-collection-errors` e senza fallimenti. Gli incrementi sono i test portati da
ciascun branch:
- +18 (#4);
- +275 (#5);
- +57 passati e +3 saltati (mssa: benchmark lenti senza `RUN_SLOW=1`);
- +6 (#2: `meta.dates` e ricostruzione opzionale);
- +12 eseguiti, cioè 10 passati più i 2 falliti nogp, e +12 saltati (#3: i test che richiedono torch/gpytorch vengono saltati).

m4 e m5 sono stati eseguiti in parallelo, quindi la macchina era sotto carico.

### 1.1 I tre fallimenti di m5

| Test | Origine | Causa | Esito |
|---|---|---|---|
| `test_sniper_supervisor.py::test_orphan_pidfile_is_cleaned_and_recorded_as_crashed` | PR #5 | Corsa critica reale in `SniperSupervisor.start()`, emersa sotto carico (vedi sotto). | **Corretto** sul branch della PR #5 (`d147a43`) e riportato con il merge m6 |
| `test_neural_operator_gp_service.py::test_30_route_degraded_without_checkpoint` | PR #3 | Il test presuppone l'extra ML (`requirements-ml.txt`): senza torch il servizio risponde, correttamente, `ML_MISSING_REASON`. Fallisce identico sul solo branch della PR #3 in questo ambiente: i file nogp sono byte per byte quelli della PR. | **Corretto** su richiesta (§1.2) |
| `test_neural_operator_gp_service.py::test_32_forbidden_paths_are_unchanged` | PR #3 | Controllo di perimetro della sola PR #3: vieta *qualunque* modifica a `frontend/`, a tutto `backend/agent/` e a `backend/requirements.txt` rispetto al base. L'integrazione li modifica per costruzione: hardening e dipendenze fissate (#4), `agent/sniper` e UI (#5), UI (#2) e Fasi B–D. | **Riscritto** su richiesta come `test_32_frozen_elfo_v2_files_are_unchanged` (§1.2) |

**Supervisor Sniper.** `Popen` ritorna quando la pipe close-on-exec si chiude, ma il kernel pubblica il
nuovo argv (`mm->arg_end`) solo più avanti, in `load_elf_binary`. Subito dopo lo spawn,
`/proc/<pid>/cmdline` è vuota in 628 avvii su 1500 a macchina scarica e in 1185 su 1500 sotto carico
(misura diretta). Di conseguenza `start()` poteva rispondere «crashed» per un runner sano, e uno `stop()`
immediato non avrebbe inviato il segnale. Correzione: in `start()`, un'attesa limitata
(`EXEC_GRACE_S = 2 s`) finché il figlio è riconoscibile come runner oppure è uscito. Il test di
regressione simula tre letture vuote e fallisce con «crashed» senza la correzione. La correzione è
stata fatta sul branch della PR #5, che è mio, ed è entrata nell'integrazione **con un merge**, come
prevedono le regole sul backend.

**I due test nogp.** In un primo momento non li avevo corretti: le regole dell'integrazione vietano
codice di backend nuovo e il branch della PR #3 non è mio. Avevo quindi proposto una patch. Le
correzioni sono state poi applicate su richiesta esplicita dell'utente (§1.2).

### 1.2 Correzione dei test nogp (su richiesta)

Unico file toccato: `backend/tests/test_neural_operator_gp_service.py`. Nessun codice di produzione
cambia.

- **`test_30_route_degraded_without_checkpoint`**: il motivo atteso dipende da
  `svc_mod.ml_available()`.
  - Con torch e gpytorch installati: «no trained checkpoint» più il comando CLI, come prima.
  - Senza l'extra ML: esattamente `ML_MISSING_REASON`.

  Le altre asserzioni sono comuni ai due ambienti: nessun download, 422 sui simboli non validi.
- **`test_30_app_starts_and_route_degrades_without_torch`**: il comportamento dipende dall'ambiente.
  - Senza torch, il sottoprocesso esegue direttamente `import server` e chiama la route, cioè
    l'ambiente reale senza l'extra.
  - Con torch installato, il sottoprocesso usa l'import hook che blocca torch, gpytorch e
    linear_operator, come prima.

  Le asserzioni sono identiche nei due casi: `degraded` con `ML_MISSING_REASON`, import pigro che
  solleva `NOGPDependencyError` e nessun modulo torch in `sys.modules`.
- **`test_32_forbidden_paths_are_unchanged` → `test_32_frozen_elfo_v2_files_are_unchanged`**:
  ora è un invariante del repository e non più un controllo del perimetro della PR.
  - Confronta con `origin/claude/elfo-dss-v2`, albero di lavoro e file non tracciati inclusi, solo
    i file congelati dell'epoca Elfo v2 (`FROZEN_V2`): `agent/agent_config_v2.json`,
    `agent/protocol/elfo_protocol_v3.json`, `agent/prompts/elfo_global_v2.md`,
    `agent/prompts/elfo_assets_v2.md`, `models/allocation/**` e `models/pulse/**`.
  - Non controlla più `frontend/`, il resto di `backend/agent/` né `requirements.txt`.
  - Se manca il ref di origin (clone superficiale), il riferimento di ripiego è `4a7403a`.

**Controprova.** Ho aggiunto uno spazio a `agent_config_v2.json` nell'albero di lavoro: il test
fallisce indicando quel file. Dopo il ripristino passa.

**Limite della verifica.** In questo ambiente torch non è installato: è stato eseguito il ramo
«senza extra ML» di entrambi i `test_30`. Il ramo «con torch» conserva le asserzioni originali del
test della PR #3, ma qui non è stato eseguito.

`test_neural_operator_gp_service.py` da solo: 12 passed, 8 skipped. flake8 pulito.
Suite completa dopo la correzione: 0 failed, 1239 passed, 19 skipped, 2 xfailed, 2 xpassed.

### Hash del ledger Elfo v2

Procedura della PR #4, con il plugin versionato `backend/tests/plugins/ledger_dump_plugin.py`:
dump ordinato di tutte le tabelle del ledger v2 dopo `test_eod_end_to_end_and_filelock`.

```
cd backend && PYTHONPATH=tests/plugins ../venv/bin/pytest \
    "tests/test_agent_v2_daemon.py::test_eod_end_to_end_and_filelock" \
    -q -s -p no:cacheprovider -p ledger_dump_plugin
```

| Albero | Righe | SHA-256 |
|---|---|---|
| `origin/claude/elfo-dss-v2` (`4a7403a`) | 260 | `c04e0219f3c5c48fa7475cd01c85a0e296efdcb8c8c5e5cb1267b64d5f227859` |
| `integration/research-ui` dopo m5 + Fasi B–D (`0b36a9b`) | 260 | `c04e0219f3c5c48fa7475cd01c85a0e296efdcb8c8c5e5cb1267b64d5f227859` |
| `integration/research-ui` dopo m6 (`40bf7ac`) | 260 | `c04e0219f3c5c48fa7475cd01c85a0e296efdcb8c8c5e5cb1267b64d5f227859` |

I due dump sono identici byte per byte (`cmp`). Il base non contiene il plugin, che arriva con la
PR #5: su entrambi gli alberi è stato usato lo stesso file, preso dalla head tramite `PYTHONPATH`.

---

## 2. Fase B — navigazione

| id | Path | Etichetta | Badge | Vista Domini | Vista Pipeline | Icona |
|---|---|---|---|---|---|---|
| `mssa` | `/mssa` | M-SSA | BETA | `nonstationary` | `phase-2` | `Combine` |
| `neural-operators` | `/neural-operators` | Operatori Neurali · GP non stazionari | RICERCA | `spectral` | `phase-2` | `BrainCircuit` |
| `sniper` | `/sniper` | Intraday Sniper | PAPER | `synthesis` | `phase-4` | `Crosshair` |

**Decisione: `neural-operators` va in `spectral`, non in una nuova sezione `learning`.**
- `navigation.test.js` contiene l'asserzione esatta «academic view has the six domains (plus account)».
  Una settima sezione `learning` richiederebbe di **modificare** quell'asserzione, mentre il test può
  essere solo esteso.
- Nel merito, l'oggetto centrale della stanza è lo spettro del Laplaciano ibrido del grafo
  (λ_k, gap spettrale λ₂, energie GFT per banda). Per questo la stanza sta con gli altri metodi su
  grafi e spettri (`spectrum`, `metric-graph`, `predict-heat`). La didascalia della sezione diventa
  «RMT, grafi metrici, Laplaciano ibrido, nucleo del calore».

`navigation.test.js` è stato solo esteso: un `it.each` sulle tre stanze controlla id, path,
etichetta, badge, l'unica sezione in ciascuna vista e la rotta in `App.js`. Le invarianti esistenti
restano e passano: ogni stanza compare una sola volta in ciascuna vista e ogni path è instradato.
Le tre icone esistono in `lucide-react@0.507.0` (verificato con `require`).

---

## 3. Fase C — M-SSA (`MssaPage.jsx`)

- **Scree plot e pannello dei break**: verificati. Lo scree mostra λ_k, la quota η_k e il quantile
  nullo Monte Carlo quando esiste; con `monte_carlo: null` c'è l'etichetta euristica. Il pannello dei
  break mostra S, z, le bande di allarme e la sintesi «N intervalli»; con `breaks: null` o
  `meta.breaks_error` compare l'avviso con il motivo. I test esistenti coprono tutto e non c'era
  nulla da correggere.
- **Badge Structural Break** nella riga di stato, accanto a StatusBadge. Helper puro
  `breakBadge(res)` in `lib/mssa.js`:
  - `meta.breaks_error` presente → **N/D** con il messaggio d'errore;
  - `breaks` assente → **N/D**, «serie dei break assente nel payload»;
  - ultimo `alarm_state = 1`, oppure `features.labels.break = "alarm"` → **ALLARME** (rosso);
  - ultimo `z ≥ break_params.z_in`, oppure etichetta `elevated` → **ELEVATO** (ambra);
  - z non definito all'ultima data e nessuna etichetta → **N/D**;
  - altrimenti → **NORMALE**.

  Il badge riporta sempre «soglie non calibrate». Se `breaks.z` / `alarm_state` mancano, i valori
  ripiegano sulle feature globali `mssa_break_z` / `mssa_break_alarm`.
- **Pannello «Rango del segnale ↔ energia spiegata»** al posto del pannello «Holding Time / MSE»,
  che non è stato creato:
  - curva cumulativa Σ_{j≤k} η_k da `spectrum.energy_share`, cioè la `cumShare` già prodotta da
    `screeRows`, nessun nuovo calcolo;
  - marcatori su k\* (`k_signal`) e sul confine di S (`max(signal_set) + 1`); quando coincidono
    c'è una sola linea;
  - testo sui controlli esistenti come leve del compromesso liscezza ↔ fedeltà: surrogati (0 ⇒
    euristica dell'energia), α del test a sequenza fissa, L (risoluzione dei periodi contro
    K = N − L + 1 colonne).
- **α come controllo** (`mssa-alpha-select`): default, 0.01, 0.05, 0.1. Con «default» la richiesta
  non contiene `alpha` (`definedParams` lo scarta), quindi il backend usa il proprio default e la
  chiamata iniziale resta identica a prima, come verifica il test esistente con `toEqual` esatto.
- **Nota visibile** (`mssa-wildi-note`): «L'Holding Time e il dilemma accuratezza-liscezza
  appartengono alla M-SSA di Wildi (Smooth Sign Accuracy, arXiv 2602.13722), un metodo diverso non
  implementato in questo backend.»
- Test aggiunti:
  - `MssaPage.test.jsx`: badge nei quattro stati, ELEVATO anche dall'etichetta del backend, N/D sia
    da `breaks: null` sia da `breaks_error`; pannello rango/energia; α; assenza di qualunque
    controllo o `data-testid` che contenga «holding» o «MSE», con la nota di Wildi come unica menzione.
  - `mssa.test.js`: `breakBadge` (incluso il bordo z = z_in) e `rankMarkers`.

---

## 4. Fase D — Operatori Neurali (`NeuralOperatorsPage.jsx`)

Letti prima di scrivere la pagina: `routes/neural_operator_gp.py`,
`services/neural_operator_gp_service.py` (`analyze_checkpoint`, `degraded`, `CAVEATS`,
`HISTORY_DAYS = 63`), `models/neural_operator_gp/features.py` (schema `nogp.v1`),
`models/neural_operator_gp/directions.py` (`export_edges`) e `docs/neural_operator_gp/NOTES.md`.

**Endpoint**: `GET /api/neural-operator-gp/analysis?ticker&symbols&lookback_days[504,1260]&as_of_date`.
Envelope `{status, module, ticker, result}`.

### Campi realmente presenti in `result` (gli unici mostrati)

| Campo | Uso nella pagina |
|---|---|
| `status`, `reason`, `warnings`, `caveats`, `symbols` (degradato senza checkpoint) | banner degradato con il motivo, comando CLI estratto dal motivo (`` `python -m services.neural_operator_gp_service train …` ``), lista dei simboli, CaveatList |
| `meta{version, checkpoint, params_hash, trained_as_of, n_seeds, n_assets, first_date, last_date, params_per_observation, calibration_status, evaluated, in_sample}` | riquadri e intestazione |
| `spectrum.lambda` | barre λ_k del Laplaciano ibrido all'ultima data |
| `spectrum.spectral_gap` | riquadro λ₂ |
| `spectrum.history{dates, spectral_gap, low_freq_share}` (63 sedute) | linea λ₂(t); slider di data locale, senza nuova richiesta; area impilata «banda bassa» + «resto» |
| `spectrum.band_shares{low, mid, high}` | barra a tre bande all'ultima data |
| `covariance{effective_rank, effective_rank_ratio, mean_implied_corr}` | riquadri |
| `assets[{ticker, sigma, idio_share, mode1_contrib, centrality, granger_out_share}]` | tabella Paciorek–Schervish ordinabile, solo con le colonne presenti |
| `directions{edges[{source, target, lag, max_lag, q_value, effect_size, attribution}], label, note}` | tabella «direzioni predittive, non causali» |
| `features{global, statuses, units}` | tabella `nogp.v1` |

`sigma` è la volatilità EWMA dell'asset, cioè la scala S del modello. È etichettata «σ̂ (scala EWMA)»
perché non va confusa con il campo σ(z) del kernel.

### Campi richiesti ma assenti dal payload (mostrati come «non presente nel payload»)

| Visualizzazione richiesta | Cosa manca | Possibile estensione del backend |
|---|---|---|
| Heatmap dell'adiacenza ibrida con slider di data | la matrice di adiacenza (N×N, per data) non viene esportata | esportare `adjacency` all'ultima data (e, opzionalmente, nelle 63 date della history) in `analyze_checkpoint` |
| Energie GFT per banda nel tempo (tre aree) | nella history c'è solo `low_freq_share`; `mid` e `high` esistono solo all'ultima data | aggiungere `mid_freq_share` e `high_freq_share` a `spectrum.history` |
| Colonne σ(z), log det Σ(z), anisotropia λ_max/λ_min di Σ(z) | i campi del kernel non stazionario non sono esportati per asset | esportare per asset σ(z_i), log det Σ(z_i) e il rapporto degli autovalori di Σ(z_i) |
| `eval_report` | non esportato; c'è solo `meta.evaluated` (bool) | includere il report out-of-sample (metriche per seed, controllo negativo, t del test di regime) |

Con i dati disponibili, l'area impilata usa «banda bassa» e il suo complemento «resto (media + alta)».
Le tre bande partizionano [0, 2], quindi il complemento 1 − low è una riformattazione, non una
statistica nuova; il valore viene limitato a [0, 1] contro gli arrotondamenti. Le tre bande separate
compaiono solo all'ultima data.

### Testi fissi

- Disclaimer non chiudibile (`nogp-disclaimer`), sempre presente, anche durante il caricamento,
  in errore o con payload degradato.
- Banner ambra del controllo negativo (`nogp-negative-control`), sempre presente.
- Nota fissa su λ₂ (`nogp-lambda2-note`): «λ₂ non è un rilevatore di rotture: il test di cambio di
  regime non è stato superato (t = 2,78 < 4)».
- Etichetta della tabella Granger: «direzioni predittive, non causali».

### File

- `lib/api.js`: `fetchNeuralOperatorGP(ticker, {symbols, lookbackDays, asOfDate})`, con
  `definedParams` e `NONSTATIONARY_TIMEOUT`.
- `lib/neuralOperators.js`: helper puri che riformattano, ordinano e sotto-campionano; ogni valore
  non finito diventa `null`.
- `lib/__fixtures__/nogpPayload.js`: payload sintetici con le chiavi esatte del servizio (ok, sparso,
  degradato senza checkpoint, degradato senza extra ML).
- `pages/quant/NeuralOperatorsPage.jsx`.
- Test in `lib/neuralOperators.test.js` e `pages/quant/NeuralOperatorsPage.test.jsx`. Casi coperti:
  payload completo, degradato (×2), errore di rete, caricamento, campi opzionali assenti, nessun
  NaN/undefined/Infinity nel DOM, banner sempre presenti, slider senza nuova richiesta, ordinamento
  locale senza nuova richiesta.

---

## 5. Fase E — Intraday Sniper

`IntradaySniperPage.jsx`, `components/sniper/*` e `lib/sniper.js(.test.js)` sono **identici** alla
head della PR #5 (`git diff origin/claude/sweet-feynman-ewftgv HEAD` vuoto su questi path).
`IntradaySniperPage.test.jsx` e `sniper.test.js` passano in ogni punto da m2 in poi.
Il merge non ha rotto nulla nella pagina e non c'era niente da correggere nel frontend.
Lato backend, la corsa critica del supervisor emersa in m5 è descritta e corretta in §1.1 (merge m6).

---

## 6. Controllo dei file vietati

```
git diff --name-only origin/claude/elfo-dss-v2 -- backend/agent/agent_config_v2.json backend/agent/protocol \
    backend/agent/prompts/elfo_global_v2.md backend/agent/prompts/elfo_assets_v2.md \
    backend/models/allocation backend/models/pulse
```

Output: una sola riga, `backend/agent/protocol/sniper_protocol_v1.json`.

Si tratta di un **file nuovo** (`--name-status`: `A`) introdotto dalla PR #5 (merge m2). È il
protocollo congelato dell'Intraday Sniper, che sta fuori dall'epoca Elfo v2 ed è verificato da
`python -m agent.sniper.protocol --check`. Nessun file esistente sotto i path vietati è stato
modificato, cancellato o rinominato:

```
git diff --name-only --diff-filter=MDRT origin/claude/elfo-dss-v2 -- <stessi path>   # vuoto
```

Toglierlo vorrebbe dire scrivere codice di backend fuori dai merge, cosa vietata, e il processo
Sniper rifiuterebbe di partire. La scelta più rigorosa è tenerlo e documentarlo qui. L'hash del
ledger Elfo v2 identico (§1) conferma che l'epoca Elfo v2 non cambia.

---

## 7. Decisioni annotate

1. **Test per merge su alberi isolati** (worktree o `git archive`). Un primo tentativo eseguiva la
   suite nell'albero di lavoro principale, che sarebbe cambiato sotto i test ai merge successivi;
   è stato interrotto e rifatto in isolamento.
2. **`neural-operators` in `spectral`**: vedi §2.
3. **α di default non inviato**: vedi §3. Preserva la richiesta iniziale esistente e lascia il
   default al backend.
4. **Slider di data sulla history** (63 sedute di λ₂ e quota di banda bassa) anziché sull'adiacenza,
   che non è nel payload. Lo slider è solo stato locale e non fa nuove richieste (test).
5. **Area impilata «bassa + resto»** anziché tre bande nel tempo: vedi §4.
6. **`sigma` etichettata «σ̂ (scala EWMA)»**: vedi §4.
7. **Lint**: `npx eslint` diretto (eslint 9) non trova un `eslint.config.js`, ed è così anche sul
   base. Il controllo effettivo è quello integrato in `yarn build` (react-scripts), che compila
   senza warning.
8. **Il ramo designato dall'harness** (`claude/sweet-feynman-ewftgv`) è la head della PR #5 e non
   riceve l'integrazione. Il lavoro va su `integration/research-ui`, come richiesto.
9. **Correzione del supervisor attraverso la PR #5 (merge m6)** anziché nell'integrazione: così il
   backend di `integration/research-ui` cambia soltanto con merge di branch esistenti. La PR #5 è
   mia e il bug è suo; il merge m6 non ha avuto conflitti.
10. **I due test nogp sono stati corretti su richiesta esplicita** (§1.2), come unica eccezione
    alla regola «nessun codice di backend nuovo», e riguardano solo il file di test. Non ho
    installato l'extra ML per farli passare: il test deve valere anche senza, come prevede
    `CLAUDE.md`.

---

## 8. Decisioni aperte

1. **M-SSA di Wildi** (Smooth Sign Accuracy, Holding Time, compromesso accuratezza ↔ liscezza):
   è un metodo diverso dalla M-SSA di Broomhead–King implementata qui. Va deciso se aggiungerlo
   come modulo separato (`models/mssa_wildi/`), con un proprio protocollo e una propria pagina,
   senza mescolarlo con `mssa.v1`.
2. **Addestramento locale nogp**: la stanza Operatori Neurali resta degradata finché non si installa
   `backend/requirements-ml.txt` e si esegue in locale:
   `python -m services.neural_operator_gp_service train --symbols-file agent/universe_v2.csv --as-of YYYY-MM-DD`,
   seguito da `evaluate`. Con l'occasione conviene esportare i campi mancanti (§4).
3. **Test nogp**: corretti in questa PR (§1.2). Sul branch della PR #3 restano le versioni
   originali. Questa PR li sostituisce al merge; la PR #3 resta da chiudere con il merge commit.
4. **Chiusura delle PR #2–#5**. Con «Create a merge commit», GitHub segna come unite le PR la cui
   head entra nella base, cioè #3, #4 e #5 (base `claude/elfo-dss-v2`). La PR #2 ha come base
   `feature/mssa`, che non riceve il merge: va chiusa a mano, con un rimando alla PR #6.
