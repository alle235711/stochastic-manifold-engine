## Backend mock basato su regole (verifica della macchina)

Backend: `mock-rules-v2|mock` · scenari di test: 40 globali, 100 a chunk · 2.9 s

| Metrica | Valore | Soglia |
|---|---|---|
| Validità dello schema, chiamata globale | 1.0000 | 100% |
| Validità dello schema, chunk | 1.0000 | 100% |
| Regole rigide, globale (per scenario) | 1.0000 | ≥ 99% |
| Regole rigide, chunk (per decisione) | 1.0000 | ≥ 99% |
| Stance cambiate da permutazione | 0.0000 | ≤ 2% |
| Monotonia, chunk (S_H crescente) | 1.0000 | ≥ 95% |
| Monotonia, globale (MODE_STRESS crescente) | 1.0000 | ≥ 95% |
| Determinismo, chunk (20 × 10) | 1.0000 | 100% |
| Determinismo, globale (20 × 10) | 1.0000 | 100% |
| Invarianza per assegnazione ai chunk | 0.0000 | ≤ 2% |
| Latenza p95 per chiamata (s) | 0.0000 | ≤ 60 |
| Ciclo LLM completo, 100 asset (s) | 0.0081 | ≤ 600 |
| Ordine delle chiavi = schema | 1.0000 | riportato |

Esiti: `{"schema_validity": true, "rule_compliance": true, "permutation": true, "monotonicity": true, "determinism": true, "chunk_invariance": true, "latency": true, "cycle": true}`
Violazioni per regola: `{}`
Stance: `{"ACCEPT": 1786, "ADD": 65, "EXIT": 11, "REDUCE": 99, "HOLD": 39}`
Regimi: `{"RISK_ON": 14, "NEUTRAL": 14, "RISK_OFF": 8, "HALT_REQUEST": 4}`
