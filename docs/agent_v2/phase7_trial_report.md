# Elfo v2 — report del protocollo

- Ledger: `~/quantitative_research/stochastic-manifold-engine/backend/data/replay_v2/trial-5d00d41f2b65-60/ledger.db`
- Generato: 2026-09-29T04:17:36.972416+00:00
- Protocollo v2 (congelato: True), hash `ffc74339adbf0e161296a32b0d9440a6012c5c1db13c21cb00c5d266867bb061`; lag HAC `floor(4 * (T / 100) ** (2 / 9))`; α unilaterale 0.05
- Cutoff dell'LLM: 2024-09-19 (endpoint primario: sedute successive)
- Epoche: 1 (statistiche mai aggregate fra epoche)

## Epoca `d0fa196e7c14ebd2`

- Sedute ['2026-07-07', '2026-09-28']: 0 prima e 59 dopo il cutoff; hash del protocollo coincide
- Fingerprint del modello `None`

| Test | T | media | SE HAC | lag | t | p (unilaterale) | rifiuto H0 | stato |
|---|---|---|---|---|---|---|---|---|
| **Primario** d = r_B − r_A (dopo il cutoff) | 59 | -4.170e-05 | 1.634e-04 | 3 | -0.2552 | 0.6007 | no | ok |
| d = r_B − r_A prima del cutoff — CONTAMINABILE | 0 | — | — | — | — | — | — | insufficient |
| r_A − r_C dopo il cutoff | 59 | -9.804e-05 | 1.458e-04 | 3 | -0.6726 | 0.7494 | no | ok |
| r_A − r_A0 (uscite) dopo il cutoff | 59 | -3.790e-05 | 1.242e-04 | 3 | -0.3053 | 0.6199 | no | ok |
| r_X − r_B (esecuzione intraday) dopo il cutoff | 59 | -4.341e-05 | 2.041e-05 | 3 | -2.127 | 0.9833 | no | ok |
| r_H − r_B (analista) dopo il cutoff | 59 | 0.000e+00 | 0.000e+00 | 3 | — | — | — | degenerate |

| Book | periodo | T | rendimento | Sharpe | max DD | turnover (ann.) |
|---|---|---|---|---|---|---|
| C | all | 59 | -1.61% | -1.07 | 3.72% | 12.91 |
| C | post | 59 | -1.61% | -1.07 | 3.72% | 12.91 |
| A | all | 59 | -2.16% | -1.74 | 3.31% | 19.74 |
| A | post | 59 | -2.16% | -1.74 | 3.31% | 19.74 |
| B | all | 59 | -2.38% | -2.95 | 2.47% | 18.69 |
| B | post | 59 | -2.38% | -2.95 | 2.47% | 18.69 |
| A0 | all | 59 | -1.95% | -1.37 | 3.90% | 16.17 |
| A0 | post | 59 | -1.95% | -1.37 | 3.90% | 16.17 |
| X | all | 59 | -2.63% | -3.32 | 2.63% | 19.38 |
| X | post | 59 | -2.63% | -3.32 | 2.63% | 19.38 |
| H | all | 59 | -2.38% | -2.95 | 2.47% | 18.69 |
| H | post | 59 | -2.38% | -2.95 | 2.47% | 18.69 |

Uscite eseguite: A:open ×96 (slippage medio -1.03%), B:open ×94 (slippage medio -1.08%), H:open ×94 (slippage medio -1.08%), X:intraday ×93 (slippage medio -1.42%), X:open ×26 (slippage medio -0.37%)
