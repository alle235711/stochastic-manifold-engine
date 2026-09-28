# Fase 2 — STOP automatico: tolleranze numeriche non raggiungibili

Lo stop scatta per la regola B.1: tolleranza numerica non rispettata dopo aver escluso bug evidenti. Due tolleranze della §2.8 non si raggiungono con le definizioni approvate; una terza è al limite. Non ho fatto modifiche speculative: le varianti sono state misurate solo negli script diagnostici, e i moduli implementano la specifica alla lettera.

Numeri riproducibili con `cd backend && ../venv/bin/python -m agent.diagnostics.phase2_tolerance_probes` (seed fissi, 186 s), in `docs/agent/phase2/tolerance_probes.json`.

## Fatto e verde (commit di questa fase)

- **Parametri consolidati (GATE 1).** Niente più `pending_approval` in `agent_config.json`. D9: hardware di riferimento Linux headless con NVIDIA da 16 GB.
- **D2 — soglie d'allarme per W = 252**, calibrate una volta con `agent/diagnostics/calibrate_alarm_w252.py`:

  | Parametro | Valore |
  |---|---|
  | Calibrazione | seed 20260928, 20 serie × 2520 giorni, nullo fGn H = 0,5 |
  | Soglie selezionate | z_in = 2,0, m = 10, z_out = 1,0 |
  | ARL₀ | **1059,7 giorni** (38 allarmi su 40.269 giorni in controllo) |
  | SE mediano | 0,0543 |
  | MDD | 0,109 |

  Le soglie sono scritte in config (`features.alarm_thresholds`) e arriveranno a `run_rough_volatility` via `params`, senza toccare `models/`.
- **Nuovo hash della config: `e95a99696a44f55e430e0d9e4e7a28e0d028096d526325d859ba74e31c32cab0`.**
- **D5 — estensione additiva `near_crossings_by_pair`** in `models/quantum_dynamics/adiabatic.py`, collegata a `run_quantum_dynamics` come `adiabatic.near_crossings_by_pair`, più il parametro `return_crossing_vectors` (default `False`).
  - Per ogni coppia tracciata (k, k+1) riporta: indice, Δ_min, A_max, v, P_LZ, P̂ (ripropagazione ZOH da φ_k(t_{n−1}) e popolazione di φ_{k+1}(t_{n+1})), popolazioni prima e dopo e, opzionalmente, u_k e u_{k+1} ai vertici.
  - 7 test nuovi:
    - la coppia (0,1) riproduce esattamente `near_crossings`;
    - su un gap iperbolico v è esatto a 10⁻⁹ e P_LZ coincide con la formula chiusa;
    - uno sweep brusco dà un P̂ maggiore di uno lento;
    - JSON stretto, vettori normalizzati;
    - chiavi esistenti invariate.
  - Tutti i 73 test della dinamica quantistica sono verdi.
- **Moduli puri in `models/allocation/`:**
  - `features.py`: contratto delle feature (§2.1) ed etichette.
  - `rough.py` (§2.2): ρ_H, metodo delta, empirical-Bayes, σ_h, ŝ_H, estrazione dal payload, decile di ν̂.
  - `cwt_signal.py` (§2.3): test per scala, gate p*(N), banda complessa, estrapolazione smorzata, z-score HF su |r|. Implementato alla lettera.
  - `cwt_gate_table.json`: calibrato con `agent/diagnostics/calibrate_cwt_gate.py`, 4000 serie di rumore bianco per N e seed 20260928 + N.

    | N | 252 | 378 | 504 | 756 |
    |---|---|---|---|---|
    | p* | 4,31·10⁻³ | 3,50·10⁻³ | 3,28·10⁻³ | 2,46·10⁻³ |

    Il prototipo indicava 2,6·10⁻³ e 2,1·10⁻³, cioè valori circa 1,6 volte più bassi. Con la soglia nominale 0,05 l'FPR sul rumore bianco è 0,46–0,59 (prototipo circa 0,6).

## Tolleranze della §2.2: tutte rispettate

| Test | Misurato | Soglia |
|---|---|---|
| ρ_H su fGn (50 × 2¹⁴, h = 21), H = 0,3 / 0,5 / 0,55 / 0,7 | \|ρ̂ − ρ\|/SE_MC = 0,06 / 0,52 / 0,38 / 0,42 | ≤ 3 |
| Pendenza OLS di S_next su S_past | 0,11 / 0,52 / 0,40 / 0,36 SE | ≤ 3 SE |
| Metodo delta, analitico contro numerico | 8·10⁻¹¹ | ≤ 10⁻⁶ |
| EB con τ = 0: fattore medio | 0,105 | ≤ 0,15 |
| EB con τ = 5·SE: fattore medio | 0,955 | ≥ 0,93 |
| MSE(EB) contro MSE(grezzo), τ/SE = 0 / 0,5 / 1 / 2 / 5 | 0,00024 / 0,00121 / 0,00276 / 0,00409 / 0,00493 contro circa 0,0050 | EB ≤ grezzo sempre |

## STOP 1 — CWT: errore di fase ≤ 0,02 rad non raggiungibile con t* = N−1−L_{j*}

**Misura.** Toni puri con P ∈ {25, 40, 63} e N ∈ {252, 504, 756}, 12 fasi iniziali ciascuno:

| Grandezza | Misurato | Soglia |
|---|---|---|
| Errore di fase massimo | **0,030–0,034 rad**, uniforme in N e P | ≤ 0,02 |
| Errore di fase medio | 0,021–0,025 rad | — |
| Errore di ampiezza | ≤ 0,6% (1,9% a N = 252, P = 63) | ≤ 2% |

**Diagnosi (non è un bug).**
- All'interno della serie la fase della banda è esatta (errore < 10⁻⁴), quindi CWT, banda e costante di ricostruzione sono corrette.
- L'errore nasce solo in t* = N−1−L_{j*}. Lì la scala j* è appena fuori dal COI, ma le voci superiori della banda di ±8 (da j*+1 a j*+3 pesano 0,86 / 0,52 / 0,20 sul tono) hanno un COI più largo, circa √2·s·2^{k/8}. Sono quindi contaminate dal padding a zero, e la fase si sposta di circa 0,03 rad.
- Scegliere j* esattamente sul tono non cambia nulla.

**Opzioni (servono una scelta e un'approvazione):**

| Opzione | Errore di fase | Ampiezza | Rilevazione (P = 40, SNR 0,25, N = 504) | Concordanza di segno |
|---|---|---|---|---|
| **S — come da specifica** | 0,034 ✗ | ≤ 0,6% ✓ (1,9% a N = 252, P = 63) | 0,903 ✓ | **0,808 ✓** |
| **V — ancoraggio fuori dal COI della banda** (t* = N−1−L_{j*+8}, con il vincolo L_{j*+8}+M+1 ≤ N) | ≤ 0,010 ✓ | 3,3% ✗ a N = 252, P = 63, altrove ≤ 0,4% | 0,903 ✓ | **0,712 ✗** |

- La variante V porta l'anticipo dell'estrapolazione da L_{j*} a circa 2·L_{j*}: guadagna la fase ma perde la concordanza di segno.
- **Raccomandazione: opzione S**, cioè il codice attuale. Uno spostamento di 0,034 rad cambia ŝ_C al massimo di circa il 3%, mentre V costa 10 punti di concordanza di segno. Servirebbe però una di queste modifiche alla tolleranza di fase, da approvare:
  - (a) misurare la fase nell'interno della serie, dove è esatta, e all'ancoraggio con una soglia di 0,035 rad;
  - (b) portare la soglia a 0,035 rad.

## STOP 2 — Cluster: partizione esatta ≥ 19/20 non raggiungibile con la regola dell'eigengap assoluto

**Misura.** 3 blocchi da 5 asset (ρ interna 0,7, esterna 0,1), T = 252, grafo con Λ = 0 (D3), `kmeans2` con `++` e 20 restart:

| Regola per k | Partizione esatta | k scelti |
|---|---|---|
| **Specifica: argmax(E_k − E_{k−1})** | **10/20** | 3 solo in 10 casi; altrimenti 4 o 5 |
| argmax(√E_k − √E_{k−1}) | 18/20 | due casi errati (k = 4 e k = 5) |
| argmax log(E_k/E_{k−1}) | 18/20 | due casi errati (k = 2) |
| argmax (E_k − E_{k−1})/E_k | 18/20 | due casi errati (k = 2) |

**Diagnosi.**
- Ogni volta che k = 3 viene scelto la partizione è esatta: l'embedding con la trasformata dello stato fondamentale funziona (con Λ = 0, φ₀ è costante e positivo).
- Il problema è il criterio su k. Sul grafo metrico gli autovalori crescono come n² (legge di Weyl), quindi il gap assoluto premia i k grandi. Esempio: E = [0; 0,15; 0,23; 1,34; 2,81; 3,10] dà gap 0,08 / 1,11 / 1,47 / 0,29 e quindi k = 4.
- Le tre varianti indipendenti dalla scala arrivano a 18/20, ma nessuna raggiunge 19/20.

**Opzioni (serve una scelta):**
- (a) Adottare la regola log(E_k/E_{k−1}) (o √E) e fissare la soglia del test a ≥ 18/20.
- (b) Tenere la regola della specifica: 10/20 non soddisfa il criterio.
- (c) Un'altra regola a tua scelta.

**Raccomandazione: (a) con log-ratio**, invariante di scala; negli errori sottostima k, quindi applica budget per cluster più larghi, cioè più prudenti sulla diversificazione.

## Da notare (non è uno stop): FPR del gate CWT al limite con α > 0

FPR su 3 × 600 repliche con seed diversi:

| α | N = 252 | N = 504 |
|---|---|---|
| −0,1 | 0,043 / 0,030 / 0,058 | 0,032 / 0,040 / 0,037 |
| 0 | 0,045 / 0,057 / 0,030 | 0,058 / 0,042 / 0,050 |
| +0,1 | 0,048 / 0,052 / 0,055 | 0,067 / 0,057 / **0,082** |
| +0,2 | **0,073** / 0,053 / **0,077** | **0,072** / 0,063 / **0,075** |

- Le medie stanno tutte in [0,036; 0,070], ma con α > 0 l'FPR vero è circa 0,068–0,070. Una singola corsa a seed fisso da 600 repliche supera 0,07 in 5 casi su 24.
- La causa è il rumore di stima di α̂ nello spettro di fondo; il p* è calibrato sul rumore bianco.
- Opzioni:
  - (a) accettare, perché le medie rispettano la tolleranza;
  - (b) una tabella p*(N, α̂) a due dimensioni, calibrata anche su AR(1), che riporterebbe l'FPR a circa 0,05 per ogni α.
- Raccomandazione: (b) se vuoi margine; il costo è una calibrazione in più, circa 10 minuti.

## Cosa resta della Fase 2 dopo le decisioni

Moduli non ancora implementati, perché dipendono in parte dalle decisioni sopra:
- `qd_features.py` (S_QD, e_i, flag `non_isolated`);
- `graph_features.py` (GAP_Z, cluster, Σ₁, ILLIQ);
- `allocator.py`;
- `risk_gate.py`;
- `compiler.py`;
- i test della §2.8 per queste parti e per la CWT.

Le parti rimanenti non dipendono dalle opzioni per ŝ_C, a parte la regola per k.
