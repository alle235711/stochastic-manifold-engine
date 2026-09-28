# Profilazione (Fase 0.4)

Macchina: 8 CPU logiche, 7.5 GiB di RAM, nessuna GPU. Tempi in secondi, suite di test NON in esecuzione.

## Modelli per-ticker (T1), 20 ticker

| Modello | Mediana | p95 | Max |
|---|---|---|---|
| rough | 8.192 | 9.759 | 9.761 |
| cwt | 0.011 | 0.018 | 0.019 |
| total | 8.207 | 9.769 | 9.774 |

## Modelli trasversali (T2)

| N | QD | Grafo (servizio) | Grafo cluster (Λ=0) | Ticker sintetici |
|---|---|---|---|---|
| 16 | 0.18 | 2.12 | 1.86 | 0 |
| 50 | 0.95 | 1.87 | 2.02 | 0 |
| 100 | 3.90 | 2.08 | 1.96 | 0 |
| 120 | 4.33 | 2.20 | 2.02 | 13 |

Risk Gate con N = 120: mediana 0.001 s, p95 0.001 s.
Compiler con N = 107 (payload reali): 1.16 s; rough vol seriale su tutti i ticker 825.1 s.
Feature nulle per nome (N = 107): `{"S_H": 0, "VOL_H": 0, "RV_ALARM": 0, "S_C": 98, "HF_Z": 0, "NU_TOP": 28, "LZ_EXP": 0, "ILLIQ": 0}`; S_C non nulli 9; k dei cluster 2 (None).

## Memoria per worker (spawn)

Picco RSS dopo un task: 500 MiB (avvio 500 MiB).

## Proiezione di T_EOD (N = 107)

| P | T1 (s) | T_EOD (s) |
|---|---|---|
| 1 | 1074.6 | 1088.7 |
| 2 | 537.3 | 551.4 |
| 4 | 293.1 | 307.2 |
| 6 | 195.4 | 209.5 |

Ricostruzione una tantum del riferimento GAP_Z (36 grafi): ≈ 75 s.

**Decisione (ADR-02): calcolo completo sull'universo (T_EOD ≤ 30 min anche con P = 1)**
