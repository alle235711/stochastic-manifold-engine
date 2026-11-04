---
name: sme-frozen-protocol
description: Elenca file, parametri e tabelle SQLite congelati dal protocollo pre-registrato del Dislocation Hunter (esperimento di paper trading STRICT/RELAXED, ~/dislocation_paper/) e dagli altri protocolli congelati del repo (epoca Elfo v2, Sniper v1, nogp). Usala PRIMA di modificare backend/automation/, services/dislocation_hunter.py, models/holomorphic.py, services/support_matrix.py, soglie, universo o schedule dello screener, PRIMA di eseguire o interrogare paper_trading.db, e ogni volta che una richiesta tocca un protocollo, un'epoca o un file "frozen". Regola: non modificarli mai; fermati e chiedi se aprire una nuova epoca.
---

# Protocollo congelato: Dislocation Hunter

## Regola
Non modificare mai quello che è elencato qui, nemmeno per "sistemarlo". Se una richiesta lo tocca, direttamente o come effetto collaterale (refactor, rinomina, cambio di default, riformattazione, aggiornamento di una dipendenza che cambia i numeri):
1. fermati prima di scrivere;
2. indica quale elemento congelato verrebbe toccato e in che modo;
3. chiedi all'utente se vuole aprire una **nuova epoca**, cioè una nuova versione del protocollo. Senza un sì esplicito non procedere.

Leggere è sempre consentito.

## Fonte di verità
La fonte di verità è `~/dislocation_paper/protocol.json`:
- sta fuori dal repo e non va mai scritto;
- ha `_meta.frozen: true` ed è stato creato il 2026-06-24;
- secondo il suo `_meta.warning`, una soglia può cambiare solo così: si archivia il file con un timestamp e si scrive una nuova versione del protocollo.

## Parametri congelati (presenti in protocol.json)
| Parametro | Valore | Dove è implementato (sotto `backend/`) |
|---|---|---|
| Drawdown | ≤ −15% rispetto al massimo degli ultimi 21 giorni | `services/dislocation_hunter.py` (`PRICE_DROP_THRESHOLD_PCT`, `PRICE_DROP_LOOKBACK_DAYS`); `automation/benchmark_generator.py` (`DRAWDOWN_THRESHOLD_PCT`, `_drawdown_pct_series(lookback=21)`) |
| Veto olomorfo | passa solo `REGULAR` | stage 2 di `dislocation_hunter.py`; `paper_logger._classify_branches` (una structural break esclude da entrambi i branch) |
| STRICT | z ≥ 3.0 e KM > 0.80 | `automation/paper_logger.py`: `STRICT_Z`, `STRICT_KM` |
| RELAXED | z ≥ 2.0 e KM > 0.65 | `automation/paper_logger.py`: `RELAXED_Z`, `RELAXED_KM` |
| Orizzonti | 10 e 21 giorni di borsa | `automation/outcome_tracker.py` (`_trading_days_after`); `automation/reporter.py` (`HORIZONS`) |
| Benchmark | K = 50 titoli in crash nella stessa data, presi dallo stesso universo | `automation/benchmark_generator.py`: `BENCHMARK_K` |
| Criterio di successo | mediana E bounce rate battono il benchmark, sia a 10d sia a 21d | `automation/reporter.py`: `_branch_report` |
| Stopping rule | N = 40 per branch oppure 12 mesi; a N = 20 solo un health check tecnico | `automation/reporter.py`: `MIN_N_FOR_CONCLUSION` |

## Codice accoppiato (trattalo come congelato)
Questi elementi non compaiono in `protocol.json`, ma determinano i valori che finiscono nel log.
- **`services/dislocation_hunter.py`:**
  - `OUTLIER_ZSCORE_THRESHOLD = 1.0`: è il gate di stage 1, e alzarlo sopra 2.0 troncherebbe RELAXED;
  - `_outlier_scores`, `_drawdown_pct`;
  - `KM_HORIZON_DAYS = 10`, `SUPPORT_TESTING_BAND_PCT = 3.0`, `KM_SUPPORT_THRESHOLD = 0.80`;
  - `SUPPORT_T_HORIZONS`, `SINGLE_TICKER_LOOKBACK_DAYS = 500`;
  - i campi di `hunt()["stage2_rows"]` letti dal logger.
- **`models/holomorphic.py` e `services/support_matrix.py`:** producono `holomorphic_class` e `km_prob`.
- **`automation/auto_screener.py`:** le due chiamate a `paper_logger.log_run(...)` e la convenzione `log_date` = data UTC dell'esecuzione.
- **`automation/automation_config.json`:** `lookback_days`, `schedule_*`, `enabled`.
- **`automation/universe_global.csv`:** l'universo usato sia per lo screening sia per il benchmark.
- **`automation/outcome_tracker.py`:**
  - il rendimento si calcola come `(price − entry) / entry`;
  - i dati vengono da IBKR, con yfinance come fallback;
  - gli stati sono `pending`, `partial` e `ok`.
- **`automation/reporter.py`:** deve restare in sola lettura.

## Tabelle SQLite congelate
Il DB è `~/dislocation_paper/paper_trading.db`: sta fuori dal repo e `paper_logger` lo crea al primo log.
- `survivors`, con UNIQUE(`log_date`, `ticker`). Colonne:
  - di screening;
  - `branch_relaxed`, `branch_strict`;
  - `manually_reviewed` (= `branch_strict`);
  - `gemini_*`;
  - `forward_price_*` e `forward_return_*` per `10d` e `21d`;
  - `outcome_status`, `data_source_outcome`.
- `benchmark`, con UNIQUE(`survivor_date`, `ticker`) e le stesse colonne di esito.

È vietato:
- modificare lo schema;
- fare `INSERT`, `UPDATE` o `DELETE` a mano;
- ricalcolare i branch delle righe esistenti;
- spostare, svuotare o ricreare il DB.

Possono scrivere solo `paper_logger.log_run`, `benchmark_generator` e `outcome_tracker`, nel loro flusso normale.

## Da non fare di tua iniziativa
- **Lanciare `python -m automation.auto_screener` senza `--dry-run`:** scrive nel DB reale con l'universo e il lookback che gli passi, quindi `--universe AAPL MSFT` contaminerebbe l'esperimento. Con `--dry-run` non scrive niente.
- **Eseguire `automation.outcome_tracker` o `automation.benchmark_generator`:** scrivono nel DB reale.
- **Guardare rendimenti o bounce rate prima di N = 40 o dei 12 mesi:** vale per `automation.reporter` e per i `SELECT` su `forward_return_*`. Il protocollo vieta l'optional stopping.
  - Se è l'utente a chiederlo, ricordagli la regola e chiedi conferma.
  - Per un controllo tecnico usa solo conteggi, valori nulli e `outcome_status`.
- **Toccare `~/dislocation_paper/` dai test:** `tests/test_auto_screener.py` sostituisce `paper_logger.log_run` con monkeypatch. Fai lo stesso nei test nuovi.

## Aprire una nuova epoca (solo dopo un sì esplicito)
Il codice non definisce una procedura. `protocol.json` dice solo di archiviarlo con un timestamp e di scrivere una nuova versione. Non è specificato se la nuova epoca richieda un DB nuovo o una colonna di versione in quello esistente: chiedilo all'utente prima di scegliere.

## Altri artefatti congelati nel repo (stessa regola)
- **Epoca Elfo v2 (protocollo v3):**
  - file in `backend/`: `agent/agent_config_v2.json`, `agent/protocol/elfo_protocol_v3.json`, `agent/prompts/elfo_global_v2.md`, `agent/prompts/elfo_assets_v2.md`, `models/allocation/`, `models/pulse/`;
  - è la lista `FROZEN_V2` controllata da `test_32` in `tests/test_neural_operator_gp_service.py`;
  - è congelato anche `agent/universe_v2.csv`, verificato tramite hash;
  - storici: `agent/protocol/elfo_protocol_v1.json`, `agent/protocol/elfo_protocol_v2.json`, `agent/prompts/elfo_system_v1.md`.
- **Intraday Sniper v1:**
  - `agent/protocol/sniper_protocol_v1.json` fissa gli hash di `agent/sniper_config.json` e `agent/prompts/sniper_prompt.md` (verifica con `python -m agent.sniper.protocol --check`);
  - `agent/sniper_signals_config.json` invece non è congelato, ed è separato proprio per questo.
- **nogp:** `docs/neural_operator_gp/EVAL_PROTOCOL.json`. Il comando `evaluate` si esegue una volta sola e viene rifiutato se `eval_report.json` esiste già.
- **Adapter opt-in:** `models/mssa/features.py` e `models/neural_operator_gp/features.py` non vanno collegati a `backend/agent/`, perché servirebbero il protocollo v4 e una nuova epoca.
