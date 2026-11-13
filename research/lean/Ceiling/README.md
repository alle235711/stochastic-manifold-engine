# Ceiling — formalizzazione Lean 4 del caso base discreto

Formalizzazione in Lean 4 + Mathlib del §2 di `docs/research/CEILING_THEORY.md`: corsa dei cavalli ripetuta con
informazione laterale e costo proporzionale `c` per unità di turnover di ribilanciamento, alfabeti finiti.

**Stato: compila senza errori; nessun `sorry` (né nel teorema principale né nei lemmi).** Ogni teorema elencato
sotto dipende solo dagli assiomi standard di Lean/Mathlib (`propext`, `Classical.choice`, `Quot.sound`): lo stampa
`Ceiling/Audit.lean` a ogni build.

- Lean `leanprover/lean4:v4.35.0` (file `lean-toolchain`), Mathlib `v4.35.0` (commit fissato in
  `lake-manifest.json`: `56a005855ea17e0b0958f73ec801ae140b0a1679`).
- 9 file, ≈ 2200 righe. La disuguaglianza di Pinsker **non è in Mathlib v4.35.0**: è dimostrata qui da zero
  (così come quella di Bretagnolle–Huber in `Discovery.lean`).

## Compilare

Serve `elan` (https://github.com/leanprover/elan); la toolchain giusta viene scaricata da sola.

```bash
cd research/lean/Ceiling
```

```bash
lake exe cache get
```

```bash
lake build
```

`lake exe cache get` scarica i file già compilati di Mathlib (alcuni GB su disco, qualche minuto con una buona
connessione); poi `lake build` compila solo questa libreria (≈ 30 s) e stampa 26 righe
`'…' depends on axioms: [propext, Classical.choice, Quot.sound]`. Controllo rapido dell'assenza di `sorry`:

```bash
grep -rn "sorry" Ceiling/ Ceiling.lean
```

(l'unica riga trovata è il commento di `Audit.lean` che nomina `sorryAx`).

**Senza cache** (è quello che è successo nel sandbox in cui il lavoro è stato fatto: gli host della cache di Mathlib
erano rifiutati dal proxy, mentre GitHub era raggiungibile) basta saltare `lake exe cache get`: `lake build`
compila dai sorgenti i 2215 moduli di Mathlib che servono. Misurato nel sandbox: ≈ 37 minuti su 4 core, 3,0 GB in
`.lake/` (RAM di picco non misurata). `.lake/` è in `.gitignore`.

Gli avvisi `imports … which is designed for use with the module system; consider adding 'module'` sono innocui
(Mathlib v4.35 usa il nuovo sistema di moduli; questi file no).

## Struttura

| File | Contenuto |
|---|---|
| `Ceiling/Basic.lean` | leggi su un tipo finito (`IsLaw`), `kl`, `tv`; Gibbs (`kl_nonneg`) con il caso di uguaglianza (`kl_eq_zero_iff`); disuguaglianza log-sum; concavità a due punti del logaritmo |
| `Ceiling/Pinsker.lean` | Pinsker binario (monotonia di una funzione ausiliaria tramite la derivata) e Pinsker generale `2 · tv p q ^ 2 ≤ kl p q` (riduzione con la log-sum sulla partizione `{q ≤ p}`, `{p < q}`) |
| `Ceiling/HorseRace.lean` | il modello (`Market`, `IsStrategy`), le grandezze (`growth`, `baseline`, `info`, `turnover`, `infoMax`, `kellyTurnover`, `residual`, `mutualInfo`), decomposizione, Kelly, limite lineare, limite di Pinsker–Huber, non-scambio "⇐" |
| `Ceiling/InfoTurnover.lean` | funzione informazione–turnover `minTurnover` (monotona, convessa, limiti inferiori), tetto `gamma` (limiti, monotonia e convessità nel costo), dualità |
| `Ceiling/NoTrade.lean` | il non-scambio è stretto: strategia inclinata `tilt`, `gamma_eq_zero_iff`; complementi `minTurnover_pos`, `minTurnover_infoMax` |
| `Ceiling/Dynamic.lean` | puntate trascinate: disuguaglianza di Pinsker–Huber lungo una traiettoria arbitraria |
| `Ceiling/Main.lean` | i tre teoremi riassuntivi: `ceiling_theorem`, `ceiling_sharp`, `no_trade_iff` |
| `Ceiling/Discovery.lean` | la frontiera di scopribilità (`docs/research/DISCOVERY_FRONTIER.md` §2–§4, nucleo finito): crescita $\le$ evidenza, identità di compensazione, limiti di Le Cam / Pinsker / Bretagnolle–Huber e divergenza binaria per i test, un edge fra $K$ candidati (limite inferiore, passo di Jensen condizionato), algebra della regola di chi impara con un costo per scommessa |
| `Ceiling/Audit.lean` | `#print axioms` dei teoremi principali |

## Enunciati formalizzati

Notazione del documento → nome Lean (`M : Market X Y`, `b` strategia, `c ≥ 0`).

| Documento | Enunciato | Teorema Lean |
|---|---|---|
| Lemma 2.1 | `g_c(b) = g_0(β) + J(b) − c T(b)` | `Market.growth_eq` |
| Lemma 2.1 | `J(b) = I_β − Σ p_X(x) D(p(·|x) ‖ b_x)` | `Market.info_eq` |
| Lemma 2.1 | `I_β = I(X;Y) + D(p_Y ‖ β)` | `Market.infoMax_eq` |
| Cor. 2.2 (Kelly; Cover–Thomas) | `J(b) ≤ I_β`, con uguaglianza sse `b_x = p(·|x)` | `Market.info_le_infoMax`, `Market.info_eq_infoMax_iff` |
| Cor. 2.2 | Kelly guadagna `g_0 + I_β − c T_K` | `Market.growth_kelly` |
| Def. 2.3 | `𝒯(J) = inf {T(b) : J(b) ≥ J}` | `Market.minTurnover` |
| Prop. 2.4 (a) | `𝒯` non decrescente, convessa, `𝒯(J) = 0` per `J ≤ 0`, `𝒯(I_β) = T_K` | `Market.minTurnover_mono`, `Market.minTurnover_convex`, `Market.minTurnover_of_nonpos`, `Market.minTurnover_infoMax` |
| Prop. 2.4 (b) | `𝒯(J) > 0` per `J > 0` | `Market.minTurnover_pos` |
| Prop. 2.4 (c) | `J(b) ≤ ρ T(b)`, `𝒯(J) ≥ J/ρ` | `Market.info_state_le_osc`, `Market.info_le_osc_mul_turnover`, `Market.minTurnover_ge_linear` |
| Prop. 2.4 (d) | `𝒯(J) ≥ T_K − √((I_β − J)/2)` (forma quadratica e parametrica) | `Market.minTurnover_ge_pinsker_sq`, `Market.minTurnover_ge_pinsker` |
| Teo. 2.5 (i) | ogni strategia: `g_c(b) ≤ g_0 + J(b) − c 𝒯(J(b)) ≤ g_0 + Γ(c)`; dualità `Γ(c) = sup_J [J − c 𝒯(J)]`; `g_0 + Γ(c)` è l'estremo superiore | `ceiling_theorem`, `Market.gamma_eq_sSup_dual`, `Market.growth_le_baseline_add_gamma`, `Market.baseline_add_gamma_le` |
| Teo. 2.5 (ii) | `Γ` convessa e non crescente, `0 ≤ Γ ≤ I_β`, `Γ(0) = I_β` | `Market.gamma_convex`, `Market.gamma_antitone`, `Market.gamma_nonneg`, `Market.gamma_le_infoMax`, `Market.gamma_zero` |
| Teo. 2.5 (ii) | **non-scambio**: `Γ(c) = 0` sse `c ≥` oscillazione di ogni rapporto di verosimiglianza (entrambe le direzioni) | `Market.gamma_eq_zero_iff`, `no_trade_iff` |
| Teo. 2.5 (iii) | `I_β − c T_K ≤ Γ(c) ≤ I_β − Σ p_X h_c(TV(p_x, β)) ≤ I_β − c T_K + c²/8` | `ceiling_sharp`, `Market.gamma_le_huber`, `Market.gamma_le_pinsker`, `Market.huber_sum_ge` |
| Teo. 2.5 (iv) | `Γ(c) ≤ I_β (1 − c/ρ)⁺` | `Market.gamma_le_linear` |
| Teo. 2.9 (d) | lungo ogni traiettoria: `Σ [D(π_{t+1} ‖ b_{t+1}) + c TV(b_{t+1}, b_t)] ≥ n H_c(T̄)` | `path_pinsker_huber`, `path_pinsker_huber_avg` |
| (strumento) | Pinsker: `2 TV(p,q)² ≤ D(p ‖ q)` | `pinsker`, `binary_pinsker` |

**Non formalizzato** (dimostrato solo sulla carta nel documento): Teo. 2.5 (v) (inviluppo `Γ'(c) = −T(b*_c)`),
Cor. 2.7 (soglia d'informazione), Teo. 2.8 (regola ottima a rapporto di verosimiglianza tagliato), Teo. 2.9 (a)–(c)
(tetto dinamico con `Λ(c)`), Lemma 2.11 (commissioni su entrambe le gambe), e tutti i §3–§5. Nel Teo. 2.9 (d) è
formalizzata la disuguaglianza deterministica lungo la traiettoria; il passaggio al valore atteso (proprietà della
torre) è nel documento.

## Scelte di modellazione (differenze dal documento)

1. **Strategie strettamente positive** (`IsStrategy.pos`). Nel documento una puntata nulla su un esito possibile dà
   crescita `−∞`; in Lean `Real.log 0 = 0` la trasformerebbe in `0`, quindi è esclusa per ipotesi. Di conseguenza
   `minTurnover` e `gamma` sono un **estremo inferiore/superiore** (`sInf`/`sSup`), non un minimo/massimo, e gli
   enunciati che usano le puntate di Kelly (`growth_kelly`, `kelly_le_gamma`, `gamma_zero`, `minTurnover_infoMax`,
   `ceiling_sharp`) assumono `p(y|x) > 0` per ogni `x, y`.
2. **Legge congiunta** data come `pX x * cond x y` con `cond x` legge per ogni `x`: evita le divisioni per `p_X(x)`.
   Dove serve `p_X(x) > 0` è un'ipotesi esplicita (`info_eq_infoMax_iff`, `gamma_eq_zero_iff`, `no_trade_iff`).
3. **Oscillazione del rapporto di verosimiglianza** come ipotesi: `ρ` è un qualunque numero con
   `cond x y / beta y − cond x y' / beta y' ≤ ρ` per ogni `x, y, y'` (evita di definire max e min su un tipo finito).
   Un `ρ` esplicito che va sempre bene è `Market.oscBound = Σ_y 1/β(y)`.
4. **Convessità** enunciata per coppie di punti (`θ j₁ + (1 − θ) j₂`) sui livelli raggiunti da qualche strategia
   (`(M.feasible j).Nonempty`), non con la struttura `ConvexOn`.

## Frontiera di scopribilità (`Ceiling/Discovery.lean`)

Enunciati di `docs/research/DISCOVERY_FRONTIER.md` formalizzati (stesse convenzioni: alfabeti finiti, `IsLaw`, `kl`,
`tv`; la nulla `q` è strettamente positiva; il rapporto di ricchezza `R` è strettamente positivo con `∑ q R ≤ 1`).
Nessun `sorry`; assiomi `propext`, `Classical.choice`, `Quot.sound` (stampati da `Audit.lean`).

| Documento | Enunciato | Teorema Lean |
|---|---|---|
| Teo. 2.1(a) | `E_p log R ≤ D(p ‖ q)` per ogni rapporto di ricchezza con `E_q R ≤ 1` | `growth_le_kl` |
| Teo. 2.1(b) | `∑ w_k D(P_k ‖ q) = D(M ‖ q) + ∑ w_k D(P_k ‖ M)`; crescita media `≤ D(M ‖ q)` | `kl_mix_identity`, `learner_growth_le_kl_mix`, `learner_growth_le` |
| Teo. 2.3(a),(b) | errore di I specie + errore di II specie `≥ 1 − TV`, `≥ 1 − √(D/2)`, `≥ ½ exp(−D)` | `test_error_ge_one_sub_tv`, `test_error_ge_pinsker`, `bretagnolle_huber`, `test_error_ge_exp` |
| Teo. 2.3(c) | `D(p ‖ q) ≥ d(p(A) ‖ q(A))` per ogni regione di rifiuto | `kl_ge_binary_test` |
| Cor. 2.4 | i tre enunciati con la stessa `D` | `discovery_frontier` |
| Teo. 3.1(i), Oss. 3.6 | `D ≥ ∑ w_k G_k − H(w)`; a priori uniforme: `D ≥ Ḡ − log K` | `learnable_ge`, `learnable_ge_uniform`, `kl_le_log_inv_weight` |
| Teo. 3.1(ii) | passo di Jensen condizionato sugli altri candidati (struttura prodotto) | `needle_upper_core`, `sum_mul_log_le_log_sum` |
| Teo. 4.2 | soglia morbida ottima, zona morta, tassi se vero / se falso, coerenza di Bayes | `soft_threshold_bound`, `soft_threshold_attained`, `no_trade_in_dead_zone`, `learner_rate_real`, `learner_rate_null`, `learner_rate_real_eq`, `bayes_consistency` |
| Teo. 4.4(a) | probabilità nulla di `{rapporto di verosimiglianza ≥ a}` `≤ 1/a` (forma a un colpo) | `null_prob_le_of_lr_ge` |
| Teo. 4.5(ii) | nessun candidato scambiato prima di `L ≥ K·(κ/(1−κ))·((1−p0)/p0)` | `needle_threshold` |

Non formalizzati: Cor. 3.2–3.3 (stime gaussiane), Teo. 3.1(iii), gli integrali del Teo. 4.3, il Teo. 4.4(b),(c) (arresto
opzionale, primo passaggio), il Teo. 4.5(iii),(iv), i §5–§7.

Nota sulla compilazione (sessione del 2026-11-13): `lake exe cache get` ha funzionato (9031 file), poi `lake build` ha
compilato l'intera libreria in pochi minuti (2293 lavori). La toolchain è stata presa dall'archivio ufficiale
`lean-4.35.0-linux.tar.zst` delle release GitHub di Lean (senza `elan`).
