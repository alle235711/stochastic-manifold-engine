# Elfo DSS v2 — report della Fase 4 (Elfo v2, eval v2, GATE 2)

## 4.1 Prompt v2

`agent/prompts/elfo_global_v2.md` (SHA-256 `a8b9f456…7112`) e `agent/prompts/elfo_assets_v2.md` (`5051587b…2f9c`) sono derivati dal v1 alla lettera. Un test lo verifica: tutte le righe che non vengono dal v1 appartengono a un insieme dichiarato.

**Diff completi** rispetto a `elfo_system_v1.md`: `docs/agent_v2/prompt_diff_global_v2.txt` e `prompt_diff_assets_v2.txt`.

**Contenuto del prompt globale:**
- dal v1: identità con la riga long-only, definizione di GROSS_MULTIPLIER, dizionario "Global" con la definizione di global warning, regola sui null, P1 e P5, OUTPUT;
- nuovi: il TASK sostitutivo e il blocco "Cross-sectional summary" del §4.1.

**Contenuto del prompt degli asset:**
- dal v1: identità, STANCES, dizionari "Directional" e "Risk", regola sui null, P2–P5, OUTPUT;
- nuovi: il TASK sostitutivo e la riga `GLOBAL DECISION (fixed): REGIME={{REGIME}} GROSS_MULTIPLIER={{GM}}` prima della tabella.

**Scostamenti oltre le righe indicate dalla specifica**, proposti qui come diff e approvati con il GATE 2:

| Prompt | Scostamento | Motivo |
|---|---|---|
| entrambi | intestazione `[STATIC … · elfo_global v2]` / `· elfo_assets v2` al posto di `· elfo_system v1` | l'intestazione v1 dichiarerebbe una versione sbagliata |
| globale | OUTPUT: "For the global block, write evidence first…" (era "For the global block and for each asset…") | OUTPUT limitato al blocco globale e al summary, come chiede il §4.1 |
| asset | OUTPUT: "For each asset, write evidence first…" senza la riga del summary | OUTPUT limitato ad `assets` |
| globale | riga dinamica nuova `CROSS_SECTION: N_ASSETS=… N_EXCLUDED=… S_H=strong+:… … null:… S_C_NONNULL=… RV_ALARM_FRAC=… LZ_EXP_HIGH_FRAC=…` | la specifica definisce il blocco del dizionario ma non il formato della riga |
| asset | righe dinamiche BOOK e GLOBAL del v1 rimosse | il prompt degli asset non contiene più i dizionari globali; restano la decisione globale fissa e la tabella |

Il prompt non è stato modificato in autonomia dopo la valutazione.

## 4.2 Governor v2 (`agent/governor.py`, aggiunte)

`run_governor_v2(request, backend, …)` lavora sugli id anonimi `A001…`:
1. **Chiamata globale:** input BOOK, GLOBAL e riassunto trasversale sugli eleggibili; output regime, `gross_multiplier` e summary.
2. **Chiamate a chunk:** ⌈N_eleggibili/20⌉ chiamate, con chunk formati per id anonimo ordinato e la decisione globale come fatto fisso.
3. **Override deterministici:** gli asset in uscita protettiva o in cooldown sono esclusi e registrati come `OVERRIDE`.

Dettagli:
- Uno schema per chiamata, con l'enum degli id della chiamata e un solo tentativo di riparazione.
- **Fallback:**
  - chiamata globale fallita o fingerprint diverso: NEUTRAL, gross = 1, tutto B in HOLD;
  - chunk fallito: HOLD solo per quel chunk.
- Ogni chiamata finisce nel ledger (`llm_calls`, book `B:global`, `B:c01`, …) con prompt hash e telemetria.
- **Ordine dei gate:** tutti i book girano nell'ordine dei ticker (vedi report della Fase 2).

## 4.3 Eval v2 (`agent/eval/generator_v2.py`, `runner_v2.py`)

- **Scenari:** 100 globali (60 sviluppo / 40 test) e 250 a chunk da 20 asset (150 / 100), con seed fisso e split fisso.
- **Soglie v1** più l'**invarianza per assegnazione ai chunk**: lo stesso asset (stesse feature, stessa decisione globale) presentato con compagni diversi, cioè metà chunk scambiata, deve cambiare stance in ≤ 2% dei casi.
- **Latenza:** p95 per chiamata ≤ 60 s; ciclo completo con 100 asset (1 globale + 5 chunk, tramite `run_governor_v2`) ≤ 10 min.

**Esiti con il backend mock a regole** (`phase4_eval_mock.{md,json}`). Il mock verifica la macchina di misura, non la qualità dell'Elfo.

| Metrica | Valore | Soglia |
|---|---|---|
| Validità dello schema (globale / chunk) | 100% / 100% | 100% |
| Regole rigide (globale per scenario / chunk per decisione) | 100% / 100% | ≥ 99% |
| Stance cambiate da permutazione | 0% | ≤ 2% |
| Monotonia (chunk con S_H crescente / globale con MODE_STRESS crescente) | 100% / 100% | ≥ 95% |
| Determinismo (20 × 10, entrambe le chiamate) | 100% | 100% |
| Invarianza per assegnazione ai chunk | 0% | ≤ 2% |
| Latenza p95 per chiamata | 0 s (mock) | ≤ 60 s |
| Ciclo LLM completo, 100 asset | 0,008 s (mock) | ≤ 600 s |

**Modello reale: NON valutato.** Su questa macchina non ci sono né GPU né Ollama (come in v1). Il test `ollama` e il comando `agent.eval.runner_v2 --backend ollama` sono pronti. Il protocollo impone la valutazione reale prima di dare significato al book B. Se il modello reale resta sotto soglia si applica lo stop da protocollo, e il prompt non si modifica in autonomia.

**Test** (`test_agent_v2_elfo.py`, 9 + 1 `ollama`):
- prompt alla lettera;
- schemi per chiamata;
- ordine globale → chunk per id, con al più 20 righe per chunk;
- esclusi come override;
- anonimato (nessun ticker nei prompt);
- fallback globale e di chunk;
- riparazione;
- eval mock sopra soglia;
- ciclo v2 con il governor che registra ogni chiamata e genera le voci di divergenza;
- coerenza del protocollo congelato con gli artefatti.

## 4.4 Bozza del protocollo

La bozza (`docs/agent_v2/elfo_protocol_v2_draft.json`, `"frozen": false`) conteneva:
- i book del §4;
- l'endpoint primario invariato (media di r_B − r_A dopo il cutoff 2024-09-19, HAC Newey–West, unilaterale al 5%) e gli endpoint secondari (A − C, A − A0, X − B, H − B, finestra contaminabile, Sharpe, drawdown massimo, turnover);
- le finestre;
- gli hash di universo, config, prompt e Modelfile;
- gli esiti dell'eval v2;
- il fingerprint del modello (`null`) e il cutoff.

## 4.5 GATE 2 (approvazione automatica)

1. **Config consolidata:** `exits`, `pulse` e `review` passano a `pending_approval: false` e la decisione è registrata in `v2_decisions.GATE2`. Nessun parametro resta in attesa.
   - L'hash d'epoca della config esclude soltanto l'interruttore operativo `enabled`, così accendere il daemon non apre una nuova epoca. Qualsiasi altra modifica la apre.
2. **Protocollo congelato:** `agent/protocol/elfo_protocol_v2.json`, `"frozen": true`.

| Oggetto | SHA-256 |
|---|---|
| Protocollo v2 | **`ffc74339adbf0e161296a32b0d9440a6012c5c1db13c21cb00c5d266867bb061`** |
| Config (hash d'epoca) | `4ee0f80b8598b3e12207ac3c950184a06c7add1e00c013a3d3c0e1a5cdde8b70` |
| Config (canonico completo) | `c28f62edb15941112ed1f63364a2bad0a601371cef2ff7ae782e1c7ad5e1d03a` |
| Universo | `310cc841711dfc05cbb0f5b3e289bdeeb8cb29e7e12eb7cf6dba6afbc90686bf` |
| Prompt globale / asset | `a8b9f456…7112` / `5051587b…2f9c` |
| Modelfile (invariato dalla v1) | `f66d5d04…c7a5` |
| Protocollo v1 sostituito | `51e32ab0…95023` |

3. **Epoca v2 aperta** (`python -m agent.epoch_v2 --as-of 2026-09-28`):
   - `epoch_id` **`d0fa196e7c14ebd2`**, nel ledger live `backend/data/agent_ledger_v2.db` (git-ignored), aperta dal 2026-09-29;
   - sei book C, A, B, A0, X e H da 1.000.000 USD di cassa, senza posizioni trasferite dalla v1;
   - mappa anonima A001…A107 con seed d'epoca;
   - costo stimato per il prompt: 60 bps.

   Il fingerprint del modello è `null`. Fissarlo sulla macchina con la GPU cambia la config e apre un'epoca successiva della v2, come per la regola v1. Finché il modello non c'è, il book B va in fallback HOLD.
