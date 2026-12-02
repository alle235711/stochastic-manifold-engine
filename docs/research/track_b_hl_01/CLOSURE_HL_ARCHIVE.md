# Chiusura del Prompt B: archivio HL e forchetta del mark

Data: 2026-12-02. Stato: **chiuso, nessun artefatto da produrre.** Non verranno creati `tools/hl_archive/` né
`quantdesk-data/hl_mark_bracket_v1/`. Fonte di tutti i numeri: `docs/research/track_b_hl_01/AUDIT.md` (PR #53, unita a `main`).

1. **La forchetta del mark è già derivata.** L'audit l'ha ricavata da dati pubblici (§3.2–§3.3): `data.binance.vision`
   (ultimo scambio, indice e mark di Binance a 1 minuto, 5 giorni × 35 monete, 756 000 righe, 0 file mancanti) e le candele HL
   a 4h e giornaliere. Risultato per C1, margine cross: **esclusa** fino a L = 1,459, **indecidibile** in (1,459 ; 1,504], **certa** oltre
   (1,547 con l'estremo favorevole max(O, C3)).
2. **La griglia HL al minuto non esiste in forma pubblica.** `candleSnapshot` a `1m` e `1h` per la finestra di stress
   (2025-10-09 → 13) restituisce 0 barre (verificato); il `4h` parte dal 2024-08-17. Il prezzo HL entro la barra resta
   sconosciuto: nessuno strumento di archivio costruito sull'API pubblica può cambiarlo.
3. **Gli archivi S3 sono esclusi.** `hyperliquid-archive` e `hydromancer-reservoir` non sono stati usati (AccessDenied
   per l'utente); `hl-mainnet-node-data` è *requester pays*, richiede un account AWS e non è stato sondato (AUDIT.md §3.5).
4. **La banda residua non è rilevante per la decisione.** (1,459 ; 1,504] non contiene la leva scelta dalla regola con margine
   (L_pess = 1,432, buffer k = 1,5), né quella che copre un crollo 20 % più profondo del 2025-10-10 (L ≤ 1,34): per decidere
   la leva operativa non serve alcun dato aggiuntivo; chiuderla servirebbe solo a spingere L da 1,43 a ~1,5 (+3,5 %), che non
   è consigliato (AUDIT.md §3.5 e «Risposte finali» (3), (4).5).

Di conseguenza le voci dell'audit che rimandano a questi due artefatti («da spingere», «confronto impossibile: file
assenti») sono chiuse da questo documento; la riga A0 del registro dell'audit (`inputs_not_found`) è immutabile e resta
com'è. Nessun dato di mercato è stato letto per scrivere questa nota.
