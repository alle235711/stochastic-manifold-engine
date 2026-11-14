# Seconda direzione di ricerca: dare immediatezza al flusso forzato, non al flusso informato

Data: 2026-11-14. Ramo `research/direction-2`. Sessione di sola scelta: nessun ordine, nessuna chiave, nessuna
modifica a `backend/agent/`, a `backend/crypto/thinbook/`, ai protocolli congelati o a `quantdesk-data`.

> **Stato del documento: prima versione pubblicata presto (v0).** La scelta è provvisoria fino alla verifica rapida
> V1 (§4), in corso; le sezioni 4–7 verranno completate nella stessa sessione.

## 0. Decisione in breve (provvisoria)

1. **Lezione delle tre direzioni chiuse.** In F1, C1 e nei libri sottili di Kraken un reddito lordo dell'ordine giusto
   si è rivelato **il prezzo di un costo** che la strategia sopportava: il rischio di prezzo (F1: il carry è prezzato
   con pendenza ≈ −1), la selezione avversa (C1 e `THINBOOK.md`: −0,50 % per giro contro +0,59 % di funding).
   Fornire un servizio a un mercato competitivo rende, in media, il costo del servizio.
2. **Che cosa cercare, di conseguenza.** Una controparte che per costruzione **non è informata**, e uno strumento
   causale e pubblico per riconoscerla. Il caso di scuola è il **flusso forzato**: liquidazioni e chiusure per
   margine, che vendono (o comprano) perché devono, non perché sanno. La teoria (Grossman–Miller 1988; Campbell,
   Grossman, Wang 1993; Llorente, Michaely, Saar, Wang 2002) prevede che l'impatto di prezzo del flusso non
   informato sia **transitorio** e quello del flusso informato **permanente**.
3. **Scelta provvisoria.** Sui perpetual crypto liquidi, una variazione di prezzo accompagnata da un **calo
   dell'open interest** (posizioni chiuse: deleveraging, liquidazioni) dovrebbe rientrare; una variazione
   accompagnata da un **aumento** (posizioni nuove: speculazione, informazione) dovrebbe proseguire. L'open interest
   a 5 minuti di Binance è pubblico dal 2021 (`data.binance.vision`, `metrics`), le stampe di Kraken Futures portano
   l'etichetta `Liquidation` sul taker. L'esecuzione è da *taker* sui perpetual regolamentati di Kraken (commissione
   0,05 %), sui simboli liquidi: nessun libro sottile, nessun funding come reddito, nessuna quotazione passiva.
4. **Perché può arrivare all'ordine dell'1 %.** Gli eventi sono rari ma grandi (movimenti di diversi punti
   percentuali in minuti, contro un costo di giro di 0,1–0,3 %), su decine di simboli con capacità di migliaia di
   dollari per evento: è il caso dei *segnali concentrati* di `CEILING_THEORY.md` Cor. 5.5, l'unico in cui il tetto
   con costi non esclude l'obiettivo a leva retail. L'aritmetica è nel §3.

## 1. Vincoli e accessi (fatti, con fonte)

*(da completare: vedi §1 della versione finale)*

## 2. Direzioni considerate

*(tabella in completamento)*

## 3. Aritmetica del bersaglio per una strategia a eventi

*(in completamento)*

## 4. Verifica rapida V1 su dati reali

*(in corso: Binance USDⓈ-M, periodo discovery 2022–2024, celle dichiarate prima nel registro
`docs/research/direction_2/registry_direction2.jsonl`)*

## 5. Piano per la sessione successiva

*(in completamento)*

## 6. Prompt per la sessione successiva

*(in completamento)*

## 7. Che cosa non è verificato

*(in completamento)*
