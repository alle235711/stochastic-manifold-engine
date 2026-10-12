# Elfo DSS v2 — report della Fase 2 (uscite, Risk Gate v2, cascata decisionale)

## Moduli (puri)

**`models/allocation/exits.py`: formule del §3.1.** Macchina a stati immutabile per posizione (`flat` → `open` → `cooldown` → `flat`), con `step()` funzione pura di (stato precedente, input), quindi il ricalcolo è esattamente idempotente.
- **σ di orizzonte:** σ_τ = σ̂₁ · τ^H̃, con H̃ = ½ se manca.
- **Uscita protettiva:** livello a cricchetto ℓˢ = max(ℓˢ_prev, ln M − k_s σ_τs), con M = massimo delle chiusure dall'ingresso. Trigger se ln C ≤ ℓˢ: target 0, poi `cooldown` di 5 sedute con target 0.
- **Uscita su obiettivo:** ℓᵗ = p_entry + (1 + n) k_t σ_τt. Trigger se ln C ≥ ℓᵗ e il segnale direzionale è esaurito, cioè nessun S_H o S_C ≥ +0,05 (quindi none, weak o negativo), e al più una volta ogni 21 sedute. Effetto: target ≤ f_t · w_cur, poi il livello sale di un gradino.
- **Priorità:** la protettiva prevale sull'obiettivo.
- **Diagnostica di primo passaggio** (approssimazione browniana): P(protettiva prima) = d_t/(d_s + d_t), E[τ] = d_s d_t/σ̂₁², cuscinetto d_s/σ̂₁.
- **Slippage di un'uscita protettiva** rispetto al livello, a ogni fill.
- **Provenienza completa di ogni livello:** σ̂₁, H̃, σ_τ, k, prezzo di ingresso, massimo, livello precedente e candidato, storia del cricchetto (ultimi 64 passi).

**`models/allocation/risk_gate.py`** (esteso):
- `project` e `finalize` delegano a `project_steps` e `finalize_steps`, che registrano i pesi dopo ogni passo con la stessa aritmetica. I test v1 del gate sono invariati e verdi, e un test verifica che `run_gate_v2` senza uscite coincida con `run_gate` su 500 casi.
- `run_gate_v2`: uscite e cooldown come cap prioritari dopo il turnover (possono solo abbassare i pesi); il vettore dei pesi è registrato dopo ogni passo (`kill_switch, clip, cluster, gross, vol, turnover, exits, min_trade, participation, rounding`).

**`models/allocation/waterfall.py`:** record per (ciclo, book, asset):
- sequenza: w_core → tilt → haircut → g (w^A) → stance o override (input del gate) → kill switch → clip → cluster → gross → vol → turnover → uscite o cooldown → trade minimo → partecipazione → arrotondamento = w_final → azione;
- ogni passo ha delta, valore e causa;
- l'invariante F1 si verifica alla costruzione e con `check()` sui record letti dal ledger.

Rispetto alla lista del §3.3 ci sono due passi in più, già applicati dal gate v1: kill switch e tetto di partecipazione. Book C non ha passi di segnale; A e A0 non hanno la stance.

## Ciclo EOD v2 (`agent/cycle_v2.py`) e ledger

- **Stesso codice per live e replay**, con provider, motore, Elfo e coda di revisione iniettati. Book C, A, B, A0, X e H, tutti da 1.000.000 USD di cassa.
- **Uscite per book:** si calcolano sulle posizioni proprie di ciascun book (A, B, X; H nella sua finalizzazione). A0 e C non hanno uscite.
- **Elfo su B:** gli asset di B in uscita protettiva o in cooldown sono esclusi dall'Elfo e registrati come `OVERRIDE`, passando w^A al gate, dove il passo "uscite" li porta a 0.
- **Ordine dei gate:** tutti i gate girano nell'ordine dei ticker dell'universo, lo stesso per ogni book. È un cambiamento rispetto alla v1, dove il gate di B girava nell'ordine anonimo: così gli spareggi dell'arrotondamento non introducono differenze fra B e A.
- **Book H:** la decisione del ciclo t viene finalizzata al ciclo successivo, prima del regolamento, con le azioni dell'analista registrate entro le 09:00 di New York della seduta dopo t. Gli ordini sono validi per quella seduta e si eseguono alla sua apertura, come per gli altri book.
- **Ledger:** tabelle nuove (additive) `waterfall`, `exit_levels` (stato e provenienza per (as_of, book, ticker)) ed `exit_fills` (slippage rispetto al livello, EOD e intraday). `book_state_hash(books)` produce il digest per book usato dai test di neutralità.

## Test

| Test | Criterio | Esito |
|---|---|---|
| Cricchetto, 10.000 traiettorie casuali (σ e H̃ variabili ogni giorno) | ℓˢ non decrescente | superato |
| Trigger protettivo, cooldown di 5 sedute, rientro | casi unitari | superato |
| Un solo obiettivo ogni 21 sedute, gradino successivo, condizione di decadimento | casi unitari | superato (secondo trigger esattamente alla seduta 2 + 21) |
| Priorità delle uscite sulla stance ADD | target 0 | superato |
| Ammissibilità del Gate con uscite, 10.000 casi casuali (kill switch, perdita giornaliera, cluster, NAV 50k e 1M) | output ∈ K entro 1e-10 | superato |
| F1 sugli stessi 10.000 casi e sui record del ciclo sintetico | residuo ≤ 1e-12 | superato |
| Primo passaggio contro Monte Carlo browniano, 20.000 traiettorie, dt = 1/390 | P ed E[τ] entro 3 SE | superato (vedi sotto) |
| Gap all'apertura sotto il livello | fill all'Open, slippage registrato | superato |
| Idempotenza del ricalcolo dei livelli (anche dopo il round-trip JSON dello stato) | esatta | superato |
| Ciclo v2 sintetico, 29 sedute con crollo | cascata persistita, F1, uscite protettive e cooldown nel ledger, A0 senza uscite, C senza segnali, idempotenza | superato |

**Bias di discretizzazione (primo passaggio).** Il monitoraggio discreto (dt = 1/390 di seduta) rileva gli attraversamenti in ritardo: in media le barriere risultano spostate verso l'esterno di β σ √dt, con β = 0,5826 (Broadie–Glasserman–Kou).
- **Tempo atteso E[τ]:** con d_s = 1σ e d_t = 1,5σ la formula continua dà 1,50 sedute, mentre la formula corretta dà 1,575 sedute, cioè un bias di circa +5%. Il test confronta il Monte Carlo con la formula corretta (entro 3 SE) e verifica che il bias relativo della formula continua sia fra 3% e 8%.
- **Probabilità P:** varia di circa 0,002 ed è entro 3 SE anche rispetto alla formula continua.
- **Nell'interfaccia** la diagnostica è etichettata come approssimazione browniana con H = ½ e drift nullo.

Suite backend completa dopo le Fasi 1–2: 793 superati, soli fallimenti preesistenti.
