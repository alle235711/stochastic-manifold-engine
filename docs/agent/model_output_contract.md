# Contratto di output dei modelli (Fase 0.2)

Snapshot dei dati: 2026-09-25 (`agent/diagnostics/_data.py::AS_OF`). Alberi
completi delle chiavi in `docs/agent/phase0/<modello>_keys.json`; verifiche
numeriche in `docs/agent/phase0/contract_checks.json`
(`python -m agent.diagnostics.dump_contract`).

Stati: **FOUND** = presente nel payload; **DERIVABLE** = calcolabile nel
Compiler dal payload o da una funzione pura esistente (indicata); **MISSING**
= serve un'estensione additiva del modello (proposta, non implementata).

## Entry point e opzioni usate dal daemon

| Modello | Entry point | Opzioni | Runtime misurato |
|---|---|---|---|
| Rough vol (per ticker) | `models.rough_volatility.run_rough_volatility(o, h, l, c, params)` | `{"window": 252}`, lookback 1260 sedute | mediana 6,4 s, p95 9,4 s per ticker (110 s sul basket) |
| Wavelet | `models.wavelet_transform.run_wavelet_analysis(x, params)` e la funzione pura `models.wavelet_transform.cwt.cwt(x, dt, dj)` | `series_mode` `"returns"` / `"abs_returns"`, N = 504 | 0,13 s per serie |
| Dinamica quantistica | `models.quantum_dynamics.run_quantum_dynamics(returns, high, low, close, labels, params)` | `{"sensitivity": False}` (solo ZOH), 756 righe = 252 calibrazione + 504 dinamica | 0,16 s (0,73 s con Magnus-4) |
| Grafo metrico | `models.metric_graph.run_metric_graph_spectrum(returns, high, low, close, labels, params)` | default del servizio + `{"n_sample_modes": 6}`, 252 sedute | 1,7 s |
| Dati | `utils.market_fetch.fetch_ohlcv(sym, lookback_days, as_of_date=...)`; `EURUSD=X` via yfinance | `auto_adjust=True` | — |

## Rough volatility (per ticker) → ŝ_H, σ_h, haircut ν, RV_ALARM

| Grandezza | Percorso reale | Stato | Note |
|---|---|---|---|
| Ĥ_ret trailing più recente (W = 252) | `H_ret.trailing.H[-1]` | FOUND | Serie allineata ai giorni di input (`None` prima di W). |
| SE già gonfiato (×2,19) | `H_ret.trailing.se[-1]` | FOUND | Il fattore √(δj₀/δj) = 2,19 è già dentro l'SE. |
| Flag di identificabilità H_ret | `H_ret.global.identifiable` c'è solo per la stima globale | DERIVABLE | `se ≤ 0.10` (stessa regola di `estimators.SE_MAX` con noise `"none"`). Con W = 252 l'SE mediano è circa 0,054, quindi di fatto sempre identificabile. |
| SNR̂ di H_ret | — | DERIVABLE (non applicabile) | H_ret si stima senza modello di rumore (`noise="none"`): SNR = +∞ → `None`. |
| Ĥ_vol e storia trailing | `H_vol.trailing.H`, `H_vol.trailing.identifiable`, `H_vol.trailing.snr` | FOUND | Rumore `"theoretical"`, σ_ε in `diagnostics.sigma_eps`. |
| ν̂ (vol-of-vol) e storia trailing | globale: `metrics.vol_of_vol.nu` (`null` se non identificabile) | DERIVABLE per la storia | ν̂(t) = `H_vol.trailing.snr[t]` · `diagnostics.sigma_eps` (perché SNR = √Â/σ_ε). |
| Stato dell'allarme a isteresi | `regimes.H_vol.state[-1]`, `regimes.H_ret.state[-1]` (valori −1/0/+1) | FOUND | Vedi domanda aperta D1 (quale allarme è RV_ALARM) e D2 (soglie calibrate per W = 126, non per W = 252). |

## Wavelet → ŝ_C, haircut HF

| Grandezza | Percorso reale | Stato | Note |
|---|---|---|---|
| Coefficienti complessi W(s_j, t) su tutte le scale | non nel payload (c'è solo `power` = \|W\|²/σ² arrotondata) | DERIVABLE | `cwt(x, dt=1.0, dj=0.125)` → `(W complex [J, N], scales, periods, meta)`. Sul basket: J = 53 per N = 504. |
| s_j, dj, ω₀ | `scales`; `meta["dj"]`; `meta["omega0"]` = 6 | FOUND | |
| C_δ | `diagnostics.C_delta` = 0,77844 (`morlet.c_delta()`) | FOUND | ψ₀(0) = `morlet.PSI0_ZERO` = π^{−1/4}. |
| COI | `valid_range`, `coi_period`; pure `coi.valid_mask`, `coi.valid_ranges` | FOUND | |
| α̂ AR(1) | `diagnostics.alpha` (`significance.estimate_ar1`) | FOUND | |
| Varianza per lo spettro di fondo | `meta["sigma2"]` di `cwt()` (ddof = 0 della serie demeaned) | DERIVABLE | Non esposta nel payload. Il fondo classico P_k(λ) = (1−α²)/(1+α²−2α cos(2π/λ)) è la funzione pura `significance.background_classic`. |
| \|r\|: potenza nella banda 2–8 sedute e sua storia | `run_wavelet_analysis(r, params={"series_mode": "abs_returns"})` → `band_variance["2-8"].series` | FOUND | `None` dentro il COI. |
| Quota di energia 2–8 su \|r\| | — | DERIVABLE | banda / varianza wavelet totale al tempo t, (δj/C_e)Σ_j\|W\|²/s_j, da `cwt()` su \|r\|. |

## Dinamica quantistica → S_QD, e_i

| Grandezza | Percorso reale | Stato | Note |
|---|---|---|---|
| Attraversamenti evitati (0,1): istante, Δ_min | `adiabatic.near_crossings[]` → `index` (giorno di dinamica; data = riga `t_start + index`, noto a `index + 1`), `gap_min`, `A_max`, `c0_before`, `c0_after` | FOUND | 8 attraversamenti in 504 giorni sul basket. |
| Attraversamenti per coppie (k, k+1) con k ≥ 1 | energie `adiabatic.energies` (T × 4) e popolazioni `adiabatic.c` (T × 4), ma nessun A_n per k ≥ 1 | MISSING (non bloccante) | Proposta di estensione additiva: `adiabatic.near_crossings_by_pair` con la stessa regola per le coppie tracciate (1,2) e (2,3). Alternativa: limitare S_QD a (0,1). Domanda D5. |
| v (velocità di attraversamento) | — | DERIVABLE | Da `adiabatic.gap` e `meta.nu`: Δ(τ)² = Δ_min² + v²(τ−τ_k)² sui giorni adiacenti (passo τ = ν). |
| P_LZ teorico | — | DERIVABLE | exp(−π Δ_min²/(2v)). |
| P̂ misurato in base adiabatica | `c0_before` / `c0_after` non sono un P̂ pulito | DERIVABLE | Lo stato è misto (fedeltà ≈ 0,73), quindi c₀ può anche salire attraverso un attraversamento. Definizione proposta: si parte da φ₀(t_{k−1}), si applicano i due passi ZOH del modello e P̂ è la popolazione del livello 1 tracciato a t_{k+1}. Funzioni pure: `hamiltonian.h0_from_returns`, `potential.build_potential_series`, `timegrid.time_scale` / `tau_grid` / `ZOHProvider`, `adiabatic.track_levels`. |
| Autovettori adiabatici u_k, u_{k+1} ai vertici all'attraversamento | non nel payload | DERIVABLE | Stessa ricostruzione pura (`track_levels(...)["vectors"][k]`, circa 0,05 s). Estensione opzionale proposta per non duplicare la pipeline: `params["return_crossing_vectors"]`. |
| Corrispondenza vertici ↔ ticker | `meta.labels`, `meta.vertex_members` (ordine per etichetta) | FOUND | Sul basket nessuna coppia fusa. |
| Fedeltà adiabatica corrente | `adiabatic.ground_fidelity[-1]` | FOUND | 0,730 al 2026-09-25. |
| Disattivazione della verifica Magnus-4 | `params["sensitivity"] = False` (default) | FOUND | |

## Grafo metrico → GAP_Z, cluster, Σ, ILLIQ

| Grandezza | Percorso reale | Stato | Note |
|---|---|---|---|
| E_0…E_5 | `spectrum.extrapolated[:6]` | FOUND | Tutte con molteplicità 1 sul basket. |
| Autofunzioni ai vertici | `eigenfunction_samples[j].arcs[e][0]` (vertice `graph.edges[e].u`) e `arcs[e][-1]` (vertice `v`) | DERIVABLE | Con `params={"n_sample_modes": 6}`; valori arrotondati a 8 decimali. Coerenza fra archi verificata (scarto 0). |
| Etichette | `graph.vertex_labels`, `graph.vertex_members` | FOUND | |
| Correlazione con clipping MP | non nel payload | DERIVABLE | `graph.build_metric_graph_topology(R, labels)["corr_clipped"]` (pura). |
| Lunghezze degli archi | `graph.edges[].length` | FOUND | |
| Spread di Corwin–Schultz giornaliero per ticker | `potential.D_asset` (media sulla finestra) | DERIVABLE (serie giornaliera) | `potential.corwin_schultz_daily(high, low, close)`: un valore per coppia di giorni consecutivi. Convenzione: coppia non valida → NaN; **S < 0 → 0** (clipping). Nelle ultime 21 coppie di sedute, dal 19% (META) al 62% (NVDA) dei valori è 0. |

**Verifica richiesta.** φ₀ è strettamente positivo su tutti i 16 vertici (minimo 3,5·10⁻⁵ su META). È però fortemente localizzato su MARA (1,14) e RIOT (0,76): altrove vale fra 10⁻⁴ e 10⁻². Vedi domanda D3.

## Dati → ledger, costi

| Grandezza | Percorso reale | Stato | Note |
|---|---|---|---|
| OHLCV giornaliero | `fetch_ohlcv` → colonne `Open, High, Low, Close, Volume` | FOUND | `auto_adjust=True`: anche l'Open storico è aggiustato per dividendi e split. Per il fill a Open_{t+1} in live è corretto; nel replay i prezzi sono quelli aggiustati. |
| `EURUSD=X` | yfinance `EURUSD=X` | FOUND | Dal 2003-12-01, Volume sempre 0. Le barre FX hanno anche la domenica e il giorno corrente: si usa l'ultima barra non successiva al giorno del fill. |

## Estensioni additive proposte (nessuna implementata)

1. **`quantum_dynamics`** — `near_crossings_by_pair` per le coppie tracciate (1,2) e (2,3), e opzionalmente `return_crossing_vectors`. Solo se al GATE 0 si decide che S_QD deve considerare anche k ≥ 1.

Tutte le altre grandezze sono FOUND o DERIVABLE con funzioni pure esistenti.
