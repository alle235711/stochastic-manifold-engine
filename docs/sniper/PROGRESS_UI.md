# Intraday Sniper — pannello di controllo e segnali simulati: avanzamento

Registro delle fasi e delle decisioni prese in autonomia (una riga per fase,
poi le decisioni con la motivazione). Portafogli e segnali **simulati**:
nessun ordine reale.

## Fasi

| Fase | Stato | Commit | Nota |
|---|---|---|---|
| 0 — Ricognizione e porting | fatta | `feat(sniper-ui): phase 0` | base `origin/fix/compatible-hardening` @ `38ecb07`; 4 commit Sniper portati, `2f94c84` escluso; 86 test sniper verdi; hash del ledger v2 identici |

## Fase 0 — dettagli

**Base.** `origin/claude/elfo-dss-v2` (`4a7403a`) **non** contiene
`origin/fix/compatible-hardening` (`git merge-base --is-ancestor` → falso),
quindi la base è `origin/fix/compatible-hardening` @ `38ecb07`. La PR va
verso `claude/elfo-dss-v2` e **dipende dalla PR #4**.

**Porting dello Sniper** (`git cherry-pick`, autore originale conservato):

| Originale | Nuovo | Titolo |
|---|---|---|
| `e6ff9fd` | `16bfe5f` | Intraday Sniper Phase 0: design document |
| `d77fff2` | `f4f7fd0` | Intraday Sniper Phase 1: data, features and payload |
| `934a012` | `638adf2` | Intraday Sniper Phase 2: books S0/S/BH, prompt, sniper governor and CLI |
| `9d1cbd1` | `40777f5` | Intraday Sniper Phase 3: frozen protocol v1, replay report, docs |
| `2f94c84` | — | escluso (churn di `backend/journal/metric_ranges.json`) |

Unico conflitto: `.gitignore` (la base ignora già `metric_ranges.json`);
risolto tenendo entrambe le sezioni. `CLAUDE.md` e `backend/agent/daemon.py`
si sono applicati senza conflitti.

**Baseline.**

| | comando | esito |
|---|---|---|
| backend, base `38ecb07` | `pytest tests/ -q -p no:cacheprovider` | 888 passed, 4 skipped, 2 xfailed, 2 xpassed (640 s) |
| backend, dopo il porting | `pytest tests/ -q -k sniper` | 86 passed, 1 skipped (skip preesistente) |
| frontend, base | `CI=true yarn test --watchAll=false` | 18 suite, 115 test passati |

**Hash del ledger Elfo v2** (procedura della PR #4, plugin
`backend/tests/plugins/ledger_dump_plugin.py`: dump di tutte le 16 tabelle
in ordine di nome, una riga d'intestazione per tabella più ogni riga
`ORDER BY` tutte le colonne, 260 righe):

| | sha256 |
|---|---|
| base `38ecb07` (2 esecuzioni) | `c04e0219f3c5c48fa7475cd01c85a0e296efdcb8c8c5e5cb1267b64d5f227859` |
| branch dopo il porting | `c04e0219f3c5c48fa7475cd01c85a0e296efdcb8c8c5e5cb1267b64d5f227859` |

Il formato esatto del dump della PR #4 non è documentato (stesso numero di
righe, 260, ma il suo hash `46f1d7c0…` non si riproduce con i formati
ovvi): conta il confronto base/branch con la **stessa** procedura, che qui
è versionata e rieseguibile.

**Ambiente.**
- Yahoo Finance è bloccato dal proxy di rete di questa sessione (403 sul
  CONNECT): niente dati reali, quindi il replay della Fase 6 sarà il comando
  da lanciare in locale.
- `yarn install --frozen-lockfile` fallisce solo su
  `@emergentbase/visual-edits` (host `assets.emergent.sh` bloccato). Le altre
  dipendenze sono installate dal lockfile con un `package.json` temporaneo
  senza quella voce, poi ripristinato; `craco.config.js` tratta già il
  pacchetto come opzionale. Nessuna dipendenza aggiunta.

## Decisioni (con motivazione)

1. **Branch.** Il prompt chiede `feature/sniper-ui`; la sessione può
   pubblicare solo sul branch designato `claude/sweet-feynman-ewftgv`. Si
   lavora lì (stessa base, stessa storia); la PR in bozza parte da quel
   branch.
2. **Parametri dei segnali in un file proprio.** Il protocollo congelato
   `sniper_protocol_v1.json` registra lo sha256 del file
   `sniper_config.json` e il demone live rifiuta qualsiasi differenza
   (`require_protocol`). Aggiungere `direction_rule` e gli altri parametri
   lì dentro invaliderebbe il protocollo v1 dei book BH/S0/S, che questo
   lavoro non tocca. I parametri dello strato segnali stanno quindi in
   `backend/agent/sniper_signals_config.json` (modello strict come
   `sniper_config.json`), con il proprio hash registrato su ogni segnale:
   le statistiche si raggruppano per hash, come le epoche.
3. **`--interval` è l'intervallo Δ dello strato segnali.** I book BH, S0 e
   S restano sull'intervallo di `sniper_config.json` (15m, protocollo v1) e
   sulla stessa griglia di passi: il job gira ogni Δ, ma il passo dei book
   parte solo agli istanti della loro griglia originale e **prima** dei
   segnali. Cambiare l'intervallo dei book cambierebbe il protocollo
   pre-registrato e romperebbe la neutralità richiesta.
4. **Barre dei segnali in una tabella propria (`signal_bars`, con la
   colonna `source`).** Se le barre IBKR finissero nella tabella `bars` letta
   dai book, BH e S0 dipenderebbero dalla sorgente dei segnali. Con una
   tabella separata la neutralità vale per costruzione. Anche la taratura
   congelata dello strato segnali (spread per ticker e Δ) ha una tabella
   propria, `signal_calibration`, come `s0_calibration`.
