# Elfo DSS v2 — report della Fase 6 (AgentMonitorPage v2)

## Interfaccia (§3.5)

`frontend/src/pages/quant/AgentMonitorPage.jsx` è stata riscritta: la pagina v1 leggeva il ledger v1, che resta consultabile via API. La rotta resta `/agent` e la voce di navigazione è aggiornata. La struttura segue il §3.5:

1. **Disclaimer fisso**, in testa, nella chat dell'Advisor, nell'explainer e a piè di pagina: "Sistema di ricerca e supporto decisionale su portafogli simulati. Non esegue ordini reali e non fornisce raccomandazioni personalizzate."
2. **`StatusBar`:**
   - heartbeat del daemon, epoca con hash di protocollo e config;
   - ultimo EOD con lo stato per book, ultimo pulse, freschezza dei dati (daily, 60m, ticker mancanti);
   - halt per book;
   - pulsante "Come funziona".
3. **Riga di sintesi:**
   - `GlobalRegimeCard`: regime, moltiplicatore, summary, fallback, MODE_STRESS e GAP_Z;
   - `BooksPanel`: NAV e drawdown dei sei book e grafico del NAV normalizzato. Ogni book ha il suo halt con HALT digitato a mano, sulla route esistente con `"epoch": "v2"`; il riarmo avviene solo da CLI;
   - `PulsePanel`: conteggi per tipo, z*/B* della calibrazione, ultimi eventi.
4. **`ReviewQueue`:**
   - voci ordinate per priorità, con badge di tipo, priorità (tooltip con formula e termini), asset, motivo in una riga;
   - azioni: apri, presa visione, accetta, rifiuta, nota. L'azione aggiorna la voce sul posto e mostra un toast che dice se è entrata nella finestra di H.
5. **`UniverseTable`:**
   - filtri Tutti, Detenuti, Focus (Attention Router) e Allerte;
   - 14 colonne ordinabili, ciascuna con il tooltip (?);
   - ordinamento deterministico (a parità, per ticker) e pagine da 25 righe, senza virtualizzazione.
6. **`AssetDrawer`** (`vaul`), con cinque schede:
   - *Decisione:* `DecisionWaterfall` con barre flottanti in recharts, tabella dei passi con Δ e causa per book, verifica F1, stance con testo e icona, reason code ed evidenze;
   - *Feature:* valori, etichette, tag, SE e motivo dei null;
   - *Uscite:* `ExitLevelsChart` con prezzo, livello protettivo e obiettivo, provenienza, cricchetto e diagnostica di primo passaggio etichettata come approssimazione browniana;
   - *Pulse:* timeline degli eventi;
   - *Advisor:* `AdvisorChatPanel` precompilato con "Perché l'Elfo propone {stance} su {ticker} oggi?".
7. **Sezione avanzata** (`<details>`, collassata): telemetria LLM dell'ultimo ciclo, dettagli dell'epoca, configurazione.
8. **`ExplainerDrawer`:** "Come funziona l'Elfo", con le otto sezioni in `content/agentExplainer.js`.

**Glossario come fonte unica:** i dati stanno in `lib/agentGlossary.json` (93 voci, in italiano) e il modulo `lib/agentGlossary.js` li espone all'interfaccia. Lo stesso file è letto dal Context Provider del backend per l'estratto dell'Advisor.
- Campi di ogni voce: `label`, `what`, `howToRead`, `unit`, `thresholdsKey`, `source`, `limits`.
- Le soglie non sono mai scritte nel frontend: `thresholdText()` le compone da `/api/agent/meta`.
- `MetricLabel` mostra il tooltip Radix, che si apre al passaggio del mouse e al focus da tastiera.

**Altri dettagli di implementazione:**
- **Polling:** un solo intervallo di 60 s per mount, cancellato all'unmount; contatore di sequenza contro le risposte obsolete; ultimo snapshot mantenuto in caso di errore.
- **Toast `sonner`:** solo per le voci nuove con priorità ≥ 6, e mai al primo caricamento.
- **Accessibilità:**
  - tutti i controlli sono `<button>` raggiungibili da tastiera;
  - `aria-label` sui pulsanti (?) ("Spiegazione: …"), sulla chiusura dei drawer e su invio e interruzione della chat;
  - `aria-sort` sulle intestazioni ordinabili, `aria-pressed` sui filtri;
  - stance sempre come testo più icona (`StanceBadge`), mai solo colore.
- **Nessuna dipendenza nuova:** Radix (tooltip, dialog, tabs), `vaul`, `recharts`, `sonner`, `lucide-react` erano già presenti.

## Test (Jest 27, `react-dom/client` + `act`, senza testing-library)

I payload di fixture (`src/lib/__fixtures__/agentV2Payloads.json`) sono generati dalle route del backend su un ambiente sintetico, quindi il contratto JSON è quello reale.

| Test | Criterio | Esito |
|---|---|---|
| Copertura del glossario | nel DOM (pagina e drawer aperto) nessun `data-glossary-missing`, e ogni `data-glossary-key` renderizzata (> 40) ha una voce non vuota. Test statico su colonne, feature, stance, reason code, regimi, vincoli del Gate, passi della cascata, stati, book e chiavi presenti nei payload | superato |
| Soglie dei tooltip | lette da `meta`; cambiando `k_s` nella meta cambia il testo | superato |
| Tooltip | `<button>` con `aria-label`; al focus compare il contenuto con `aria-describedby` e la soglia | superato |
| Coda di revisione | accept con API mockata: POST con (id, "accept"), toast, la voce esce dalle aperte e compare "Accettata" senza più azioni | superato |
| Drawer | apertura dalla tabella, fetch del ticker, schede Decisione, Feature, Uscite, Pulse, chiusura | superato |
| Chat dell'Advisor | streaming mockato (context, delta, delta, grounding, done), domanda precompilata, numeri non verificati marcati con `<mark data-unverified>` | superato |
| Rendering | con il `Profiler`: ≤ 8 commit al caricamento, ≤ 4 per poll, 10 poll in 10 minuti, un solo intervallo, `clearInterval` all'unmount e nessuna fetch dopo | superato |
| Tabella | ordinamento per attenzione, per S_H discendente e ascendente (null in fondo, spareggio per ticker), paginazione 25 + 5, filtri | superato |
| Risposte obsolete e toast | una risposta vecchia arrivata dopo una nuova viene scartata; toast solo per una voce nuova ad alta priorità | superato |
| Errore | banner d'errore, snapshot mantenuto, ripresa al poll successivo | superato |
| Explainer | otto sezioni, disclaimer | superato |
| Helper puri (`agentMonitorV2.test.js`) | ordinamento, paginazione, filtri, barre della cascata con F1, serie dei livelli, marcatura, NAV, heartbeat | superato |

**Suite frontend: 68/68** (13 suite): i 56 test preesistenti meno i 9 della vecchia pagina v1, che è stata riscritta, più 21 nuovi. L'unico output in console viene da `MetricGraphPage.test.jsx` ed è preesistente.

**Build:** `CI=true yarn build` pulita, "Compiled successfully." senza warning; `main.js` pesa 427,9 kB gzip (+45 kB). I fixture non entrano nel bundle.

## Backend toccato in questa fase

- `POST /api/agent/halt` accetta `"epoch": "v2"` per i sei book del ledger v2. Le route mutanti restano due e i test v1 dell'halt sono invariati.
- La panoramica v2 include la telemetria LLM dell'ultimo ciclo.
- L'estratto del glossario per l'Advisor si limita alle voci citate (feature, stance, reason code, evidenze, uscite, passi con Δ ≠ 0, eventi), con etichetta e definizione.
  - Con un ticker il contesto resta sotto i 6000 token con 25 voci di glossario.
  - Con due o tre ticker il glossario è la prima parte sacrificata dopo le liste e i book facoltativi (registrato in `truncated`).
