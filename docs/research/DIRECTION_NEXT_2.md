# Nuova direzione (seconda sessione "direction next"): la piccolezza protetta da una regola — offerte di riacquisto USA con priorità ai lotti dispari

Data: 2026-11-24. Ramo `research/direction-next` (ricreato da `main` @ `dc741e5`, dopo l'unione del lavoro della
prima sessione, `DIRECTION_NEXT.md`). Nessun ordine, nessuna chiave, nessun conto. Nessuna modifica a `CLAUDE.md`, a
`backend/agent/`, ai pacchetti esistenti o ai protocolli congelati.

*(Bozza: questa sezione è scritta e spinta prima di leggere qualunque prezzo. Il resto del documento segue le
verifiche.)*

## La scelta, in dieci righe (scritta prima delle verifiche)

1. **Mercato e strumento**: azioni USA (NYSE, Nasdaq) di società operative che lanciano un'**offerta pubblica di
   riacquisto di azioni proprie in contanti** (modulo SEC SC TO-I, "Dutch auction" o prezzo fisso).
2. **Metodo**: comprare **al più 99 azioni** qualche seduta prima della scadenza e aderire all'offerta. La regola SEC
   13e-4(f)(3) permette all'emittente di accettare **per primi, senza riparto**, i possessori di meno di 100 azioni che
   le offrono tutte; quasi ogni offerta usa questa facoltà.
3. **Perché questa**: è la forma più netta dell'ipotesi dell'utente. La Prop. A di `DIRECTION_NEXT.md` dice che la
   piccolezza rende solo se una **barriera** tiene fuori gli altri. Qui la barriera è una **regola**: chi ha 100 azioni o
   più viene ripartito e non può usarla, qualunque sia la sua velocità o il suo capitale.
4. **Perché la rendita non si azzera con molti piccoli** (argomento, da misurare): il prezzo di mercato lo fanno i grandi
   possessori ripartiti, $P\approx\pi T+(1-\pi)P_{\rm dopo}$; il lotto dispari incassa $T$ pieno; i piccoli arbitraggisti
   comprano dai grandi e restano una frazione minima dell'offerta.
5. **Non è una gara di velocità**: l'offerta dura almeno 20 giorni lavorativi (13e-4(f)(1)); si entra giorni prima.
6. **Chi perde a favore dell'utente**: nessuno in senso stretto; l'emittente paga un premio a chi aderisce e la regola
   dei lotti dispari ne assegna una parte senza riparto ai piccoli.
7. **Dati**: termini e esiti da EDGAR (pubblico, senza chiave); prezzi giornalieri da Yahoo (senza chiave; termini
   d'uso: vedi §8). Esplorazione 2016–2022; **2023-01 → 2026-07 resta intatto** per una conferma a colpo unico.
8. **Rischi noti prima**: accesso (IBKR oggi non usabile; Fineco: adesione a OPA USA non verificata), **ritenuta USA sul
   lordo** pagato ai non residenti, eventi pochi (≈ 30–40 l'anno), offerte ritirate, sopravvivenza dei ticker su Yahoo.
9. **Verifica rapida QO1** pre-registrata (riga del registro prima di ogni prezzo): netto per evento con entrata al
   **massimo** della seduta, uscita al prezzo minimo dell'intervallo, costi fissi da conto piccolo.
10. **Probabilità a priori** (registrate con la riga di pre-registrazione, quindi prima dei dati): QO1 passa 0,40;
    superare una conferma 0,25; arrivare a +0,5 % al giorno netto **0,01** (servirebbe ≈ 5 % netto medio per evento
    con tutto il capitale in ogni offerta; gli scarti plausibili sono 1–3 %).
