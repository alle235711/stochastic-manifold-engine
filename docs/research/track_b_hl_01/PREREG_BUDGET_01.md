# PREREG_BUDGET_01 — TB_HL_02_BUDGET: H5 / C1 con budget ex ante di posizioni

**Stato: DRAFT.** Non è nel registro, non è congelata, non è eseguita. Data della bozza: 2026-12-02, da `main` @ `b4d56b7`
(PR #53 unita). Dati: solo la finestra di scoperta (≤ 2025-12-31); nessun dato dal 2026-01-01 (inizio della convalida) e a
maggior ragione dal 2026-08-01 è richiesto, letto o usato; la convalida non è eseguita né congelata. Nessun ordine, nessuna
chiave. Il dry-run della riga di registro è `prereg_budget_01_dryrun.py` (scrive solo su una copia temporanea).

## 1. Oggetto

- **Strategia**: H5 come definita in `TRACK_B_HL_01.md` — H1 su barre giornaliere, ordini di acquisto passivi (buy limit) a
  −2,5σ, terzile liquido, stessa regola di uscita.
- **Cella**: C1 (`7c4c23cf9923`: k = 2,5; terzile grande; h = 0; delta = 0), riprodotta identica dall'audit (`AUDIT.md` §1.1).
- **Modello di mark e liquidazione**: quello dell'audit (`AUDIT.md` §3.1–§3.3, `audit/liq_model.py`), premessa «C1 ≈ oracolo»
  (qui «C1» è il componente del mark, non la cella). Margine **cross**.
- **Finestra**: scoperta, 2023-03-14 → 2025-12-31 (1024 giorni), la stessa di H5.

## 2. Variante di budget

K posizioni **totali** = ordini a riposo + posizioni aperte, ciascuna con notional `L·E_t/K`.

- `E_t` = equity a mark sincrona al momento del piazzamento (chiusura della barra di decisione *b*, dopo il regolamento della
  sessione precedente; con h = 0 nessuna posizione è aperta a quell'istante). Il collaterale è impegnato al piazzamento. Nessun
  lookahead: ogni scelta usa solo informazione ≤ *b*.
- **Priorità** se i segnali superano gli slot: rank di liquidità trailing decrescente — la stessa misura del tercile di H5
  (`adv`, mediana mobile a 30 barre di v·c, `audit/h5_engine.py::features`) alla chiusura *b* —; pareggio in ordine alfabetico
  del nome della moneta. Nessun uso di rendimenti.
- Gli ordini non eseguiti a fine giornata sono **cancellati** e gli slot liberati; il giorno dopo si riparte dai nuovi segnali.
- Resta com'è in H5: regola di segnale (σ, idoneità, terzile, limite `L_ord = floor_tick(C_b·e^{−kσ_b})`), regola di fill (solo
  strettamente sotto il limite, barre n = 0 escluse), uscita alla chiusura con costi e slittamento dello studio, funding.
  Cambia solo l'ammissione: dall'ammissione casuale fra i *fill* dello stesso giorno (`audit/h5_engine.py::admission`, K = 20,
  tetto 1, seme 20261128) alla selezione *ex ante* fra gli *ordini*.
- **K primario = 10.** Valore ereditato dall'audit (tetto di 10 posizioni, `AUDIT.md` §4 R1: L\* da 1,46 a 3,07, t HAC 4,08),
  **scelto dopo aver visto quel risultato**: non è un valore scelto da una procedura dichiarata prima.
- **Sensibilità non vincolanti**, contate come prove: K = 5 e K = 20.

## 3. Leva

`L = min(f·Kelly, L_safe^pess,stress)`.

- `L_safe^pess` è la definizione di `AUDIT.md` §3 (buffer k = 1,5 sul mantenimento, estremo pessimistico registrato `i_d`,
  forma chiusa `L* = 1/max_t(k·B(t) − A(t))`, mmr = 1/(2·maxLeverage) con la `meta` di oggi, uscita con backstop a 2/3 del
  mantenimento), **ricalcolata per la variante di budget** con il codice di `audit/` (`liq_model.py`, `day_level.py`,
  `final_analysis.py`), senza riscriverlo: le posizioni sono quelle ammesse dal budget, il peso di ogni slot è 1/K.
- **Stress** = profondità del crollo del 2025-10-10 moltiplicata per 1,25 (margine di modello su un solo evento nel
  campione). Operativamente (punto 1 della sezione 8): per ogni posizione aperta in quella finestra il cammino del prezzo di
  mark `M_i(t)` è sostituito da `max(0, E_i·[1 + 1,25·(M_i(t)/E_i − 1)])`, prima del calcolo di A e B; gli altri giorni sono
  trattati come nell'audit. `L_safe^pess,stress` = il minimo su tutti i giorni della scoperta.
- `f` e Kelly come in `AUDIT.md` §4–§5: Kelly sulle chiusure (argmax del log-rendimento medio, senza liquidazione), ricalcolato
  sulla serie della variante. `f` non è fissato dall'utente: **f = 0,5**, dichiarato.

## 4. Metriche (2025-10-10 incluso, stesso codice dell'audit)

Per ogni K e per il riferimento **C1 senza budget** (cella già registrata, K = 20, ammissione dell'audit):

1. **t netto** (HAC di Newey–West, lag ⌊4(T/100)^{2/9}⌋, come `audit/dsr_audit.py`) della media giornaliera netta a esposizione unitaria.
2. **Sharpe netto con IC**: annuo (√365); IC bootstrap a blocchi circolari (blocco 10 giorni, 10 000 ricampionamenti, seme
   20261202, lo stesso ricampionatore di `audit/power.py::boot_sharpe_lb`), percentili 2,5 % e 97,5 %, più il limite inferiore
   unilaterale al 5 %.
3. **`L_safe^pess,stress` e `L_safe^ref`** (`L_safe^ref` come in `AUDIT.md` §3.4: estremo di riferimento min(O, C3), senza stress).
4. **P(×2 in 12 mesi)** con il bootstrap dell'audit (`audit/growth.py`: blocchi di 10 giorni, 365 giorni per cammino, 10 000
   cammini, seme 20261202, liquidazione assorbente, mercato = estremo pessimistico), alla leva `L` data dalla regola:
   **grezza** (in campione) e **con shrinkage da winner's curse** (`AUDIT.md` §5 (iii): `SR_c = max(0, SR − SR₀)` con
   N_eff = 7,7, `V = 1/(T−1)`, volatilità invariata).
5. **Variante «fill conservativi»**: esclusi i fill il cui limite non è attraversato anche dal minimo giornaliero del perp
   Binance (stoppini presenti solo su HL; definizione di `audit/cex_confirm.py` / D3, soglia limite × 1,005, solo sottoinsieme
   senza riammissione, gli scambi senza perp Binance restano). Le metriche 1, 2 e 4 sono riportate anche su questa serie.
6. **DSR** riportato come statistica, con banda su N_eff (2, 7,7, 32, 157 nominale), formula corretta di `AUDIT.md` §2.
   **Non decide.**

## 5. Regola di decisione

Il budget entra nella strategia da convalidare **solo se valgono TUTTE**:

- (a) t netto a fill conservativi ≥ 2,5 (sopra il massimo atteso sotto nullo a N_eff = 46, ≈ 2,2);
- (b) `L_safe^pess,stress`(budget) ≥ 1,5 × `L_safe^pess,stress`(senza budget);
- (c) P(×2) con shrinkage (budget) > P(×2) con shrinkage (senza budget), ciascuna alla leva data dalla regola.

La regola si applica a K = 10 (primario); K = 5 e K = 20 sono riportate e non decidono. Altrimenti la strategia da convalidare
è **C1 senza budget a L = `L_safe^pess,stress`**.

## 6. Vincoli

- Nessun'altra cella o variante. Nessuna scelta di K dopo aver visto i risultati. La regola di decisione non si modifica dopo
  l'esecuzione.
- Il DSR si riporta come statistica (banda su N_eff) e non decide; il cancello è la convalida one-shot.
- La riga di registro non porta `"frozen": true`: non è un token di convalida del lettore di `crypto/hlb`.
- Filoni chiusi non riaperti (regola 3 di Track B); nessun argomento teorico asintotico (regola 1).

## 7. Conteggio delle prove

| Fonte | Prove |
|---|---|
| Studio (`registry.jsonl`, massimo di `cumulative_trials`) | 127 |
| Audit (`audit/registry_audit.jsonl` + `AUDIT.md`: 23 registrate + 4 diagnostiche dichiarate in D0) | 27 |
| Questa pre-registrazione (K = 10, K = 5, K = 20) | 3 |
| **Totale** | **157** |

La valutazione di C1 senza budget con lo stress ×1,25 non è contata (cella già registrata; lo stress è un parametro del
confronto). Il dry-run stampa la riga, il suo hash e questo totale senza scrivere.

## 8. Punti da confermare prima del congelamento

1. **Operazionalizzazione di «profondità × 1,25».** Scelta di chi ha scritto la bozza: scala la perdita di ogni posizione
   rispetto all'ingresso (formula in sezione 3). Alternativa scartata: il parametro `s` di `audit/extras.py` (prezzi × (1 − s)),
   che aggiunge una caduta e non moltiplica la profondità.
2. **Lordo a piena riempitura.** Con notional `L·E_t/K` il lordo massimo è `L` per ogni K (come senza budget). Il tetto R1
   dell'audit (peso 1/20 fisso, 10 posizioni) lo dimezzava (0,5): nella variante di budget il guadagno in (b) può venire solo
   dalla composizione per priorità di liquidità, non da una riduzione del lordo. Non cambia la bozza; cambia cosa aspettarsi da (b).
3. **«Modello di mark C1»**: interpretato come la premessa «C1 ≈ oracolo» del mark dell'audit (§3.3), applicata alla cella C1.
4. **Conteggio.** L'audit conta 3 prove per A1 (C1, C2, C3), la riga A0 del registro ne conta 1 (`counts_as_trials`); le 4
   diagnostiche di D0 hanno 0 nel campo. Si usa il conteggio più alto di `AUDIT.md` (27): con i soli campi del registro N = 151.
   Se la sensibilità alla profondità senza budget va contata come in D1, N = 158.
5. **N_eff dello shrinkage** fissato a 7,7 (`AUDIT.md` §2) per budget e senza budget, non ricalcolato con le nuove serie.
6. **IC del Sharpe**: percentili 2,5 % / 97,5 % del ricampionatore dell'audit (l'audit pubblica il solo limite inferiore).
7. **Effetto sul registro dello studio.** Una riga con `cumulative_trials = 157` porta a 157 il valore di
   `crypto.hlb.study.registered_trials()` (massimo dei campi) per ogni esecuzione futura del codice dello studio; l'audit non
   scrisse su quel registro proprio per non cambiare N (`AUDIT.md`, registro dell'audit).
8. Lo `spec_sha256` nella riga è quello di questo file: il passaggio da DRAFT al testo congelato ne cambia l'hash, quindi
   anche quello della riga (come quello di `ts` e `git_commit`): l'hash del dry-run verifica il meccanismo e il contenuto, non è un impegno.

## 9. Esecuzione

**Non in questo step.** L'esecuzione richiede, nell'ordine: revisione e conferma della sezione 8, congelamento del testo,
append della riga al registro dello studio, e solo poi il codice della selezione ex ante (una funzione nuova accanto a
`audit/h5_engine.py::admission`, specificata sopra) con il resto riusato dall'audit.
