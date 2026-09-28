# Fase 2 — report di completamento

La Fase 2 (Feature Compiler, Allocatore, Risk Gate) è completa. Applica le decisioni prese allo stop della Fase 2:

| Decisione | Applicazione |
|---|---|
| **Fase CWT** | Resta la definizione della specifica (t* = N−1−L_{j*}); tolleranza di fase del test portata a 0,035 rad. |
| **Cluster** | k = argmax log(E_k/E_{k−1}); soglia del test ≥ 18/20. |
| **FPR CWT** | Resta la tabella p*(N) a una dimensione. Nel test i casi con α > 0 sono `xfail` non stretto: la soglia di 0,07 resta invariata e l'eccezione accettata è esplicita. |

## Moduli (`backend/models/allocation/`, tutti puri)

| Modulo | § | Contenuto |
|---|---|---|
| `features.py` | 2.1 | `Feature` (float o `None`, unità, SE o flag di affidabilità, etichetta, stato del `None`: not_identifiable / not_significant / failed / disabled / unavailable); etichette deterministiche |
| `rough.py` | 2.2 | ρ_H e metodo delta; EB `eb_shrink_rho` (spazio di ρ) ed `eb_shrinkage` (spazio di H); σ_h = σ̂₁·h^{H̃}; ŝ_H con tag persist / revert / neutral; RV_ALARM (D1 = allarme su H_vol); decile di ν̂ |
| `cwt_signal.py` | 2.3 | Test per scala sul segmento finale, gate p*(N) (`cwt_gate_table.json`), banda complessa di ±8 voci, estrapolazione smorzata, z-score dell'energia 2–8 su \|r\| |
| `qd_features.py` | 2.4 | S_QD = max P̂ sugli attraversamenti delle ultime 21 sedute, su tutte le coppie (D5); e_i = N·π_i con media 1; flag `non_isolated` solo riportato |
| `graph_features.py` | 2.5 | GAP_Z (riferimento di 36 punti); cluster sul grafo con Λ = 0 (D3), k log-ratio, `kmeans2` `++` con 20 restart e seed, etichette canoniche; φ₀ ≤ 0 → `None`; Σ₁ = D₁C_clipD₁; CS e ILLIQ |
| `allocator.py` | 2.6 | Core inverse-vol (book C), segnale κ, tilt, g, haircut, w^A; gate sui dati (> 1/3 di `None` fra le attese oppure sessione non corrente → no-op) |
| `risk_gate.py` | 2.7 | K, proiezione sequenziale (identità su K), turnover, trade minimo, partecipazione ≤ 1% ADV, azioni intere, ciclo di arrotondamento con assert, kill switch, perdita giornaliera, `binding` per asset |
| `compiler.py` | 2.1–2.5 | Payload dei modelli e barre di mercato → feature scalari per ticker e globali, più gli input del gate (Σ₁, spread, ADV, chiusure) tenuti separati dalle feature |

**Estensione additiva `near_crossings_by_pair` (D5)** in `models/quantum_dynamics`: v, P_LZ, P̂ misurato e vettori ai vertici opzionali. La coppia (0,1) riproduce esattamente `near_crossings`.

## Tolleranze della §2.8

| Test | Misurato | Soglia |
|---|---|---|
| ρ_H su fGn (50 × 2¹⁴, h = 21), H = 0,3 / 0,5 / 0,55 / 0,7 | 0,06 / 0,52 / 0,38 / 0,42 SE_MC | ≤ 3 |
| Pendenza OLS di S_next su S_past | 0,11 / 0,52 / 0,40 / 0,36 SE | ≤ 3 SE |
| Metodo delta | 8·10⁻¹¹ | ≤ 10⁻⁶ |
| EB, τ = 0: fattore medio | 0,105 | ≤ 0,15 |
| EB, τ = 5·SE: fattore medio | 0,955 | ≥ 0,93 |
| MSE(EB) ≤ MSE(grezzo), τ/SE ∈ {0; 0,5; 1; 2; 5} | sempre | sempre |
| FPR del gate CWT, α = −0,1 / 0 (N = 252) | 0,043 / 0,045 | [0,03; 0,07] |
| FPR del gate CWT, α = −0,1 / 0 (N = 504) | 0,032 / 0,058 | [0,03; 0,07] |
| FPR del gate CWT, α = +0,1 / +0,2 (N = 252) | 0,048 / 0,073 (xfail accettato) | [0,03; 0,07] |
| FPR del gate CWT, α = +0,1 / +0,2 (N = 504) | 0,067 / 0,072 (xfail accettato) | [0,03; 0,07] |
| Potenza CWT (P = 40, SNR 0,25, N = 504, 300 repliche): rilevazione | 0,903 | ≥ 0,85 |
| Idem: concordanza di segno | 0,808 | ≥ 0,80 |
| Toni puri P ∈ {25, 40, 63} (12 fasi): errore su Â | ≤ 0,61% | ≤ 2% |
| Idem: errore di fase | ≤ 0,0337 rad | ≤ 0,035 (decisione) |
| Smorzamento di fase exp(−σ²/2) contro Monte Carlo | entro 3 SE | 3 SE |
| Dinamica quantistica: media di e_i | 1 ± 10⁻¹⁵ | 10⁻¹² |
| Dinamica quantistica: S_QD senza attraversamenti; propagazione dei `None` | 0; `None` | — |
| Cluster, 3 blocchi da 5 asset (ρ 0,7 / 0,1, T = 252), 20 seed: partizione esatta | **18/20** (k = 3 in 18 casi, k = 2 in 2) | ≥ 18/20 (decisione) |
| Allocatore: w^A = w_core con ŝ = 0, r = 1, g = 1; Σŵ = 1; haircut solo riduttivi; equivarianza per permutazione | superati | — |
| Gate, 10.000 casi con seed (Σ anche con correlazioni negative): output in K | superato | tolleranza 10⁻¹⁰ |
| Gate: idempotenza; w ∈ K invariato; turnover se w_cur ∈ K; w_fin = w_K se w_cur ∉ K; arrotondamento termina in K | superati | — |
| Kill switch, perdita giornaliera, gate sui dati, trade minimo, partecipazione | superati | — |

## Correzioni fatte durante i test (non modifiche di progetto)

- **Idempotenza della proiezione.** Un w in K con la volatilità esattamente su σ* salvo 1 ulp veniva riscalato di circa 10⁻¹⁷. Ora la proiezione è esattamente l'identità su K (entro 10⁻¹⁰).
- **Vettori della dinamica quantistica.** Il payload li serializza a 10 cifre significative, quindi la media di e_i valeva 1 − 5·10⁻¹². Ora |u|² viene rinormalizzato a somma 1 prima dell'uso.
- **Stato dei `None` nella rough vol.** Un payload fallito ora dà stato `failed`, non `not_identifiable`, sia a S_H sia a RV_ALARM.
- **EB nello spazio di ρ.** Il DGP della specifica, con τ = 5·SE ≈ 0,35, produce ρ fuori dal dominio raggiungibile (−0,5; 1), quindi la conversione in H era impossibile. Il nucleo EB è ora `eb_shrink_rho`, e un test dedicato verifica che coincida con la versione in spazio H.
- **Rischio di non terminazione nell'arrotondamento.** Con correlazioni negative, abbassare un peso può alzare la volatilità, quindi il ciclo di arrotondamento non era garantito terminare. Il ciclo riproietta e, se l'arrotondamento non cambia nulla, toglie un'azione al peso maggiore; ha un assert sulle iterazioni.

## Test

File nuovi della Fase 2:

| File | Superati | Note |
|---|---|---|
| `test_allocation_rough.py` | 20 | |
| `test_allocation_cwt.py` | 15 | + 2 xfail e 2 xpass (FPR con α > 0) |
| `test_allocation_qd.py` | 6 | |
| `test_allocation_graph.py` | 9 | |
| `test_allocation_allocator.py` | 6 | |
| `test_allocation_risk_gate.py` | 8 | include i 10.000 casi |
| `test_allocation_compiler.py` | 6 | include il test di purezza del package |
| `test_qdyn_crossings_by_pair.py` | 6 | |
| `test_agent_config.py` | 31 | aggiornato |

**Suite backend completa** (`python -m pytest tests/`, 7 min 34 s): **603 superati**, 2 xfail e 2 xpass (i casi FPR con α > 0 accettati), 5 falliti preesistenti (4 in `test_dislocation_hunter`, 1 in `test_markov_backtest`, verificati uno per uno), 1 errore di raccolta preesistente (`test_quant_api`, D10). Nessun fallimento nuovo: 603 = 526 (fine Fase 1) + 1 (config) + 76 nuovi. flake8 è pulito su tutti i file toccati.
