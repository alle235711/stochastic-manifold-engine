/**
 * agentExplainer — content of the "Come funziona l'Elfo" drawer (Italian).
 * Sections: pipeline; what the Elfo can and cannot do; stances and reason
 * codes; exits; intraday sentinel; books, protocol and epochs; review queue
 * and the analyst; limits and disclaimer. Plain data, rendered by
 * components/agent/ExplainerDrawer.jsx.
 */

export const EXPLAINER_TITLE = "Come funziona l'Elfo";

export const EXPLAINER_SECTIONS = [
    {
        id: "pipeline",
        title: "1. La pipeline",
        body: [
            "Ogni sera, dopo la chiusura di New York, un processo separato (il daemon) calcola per "
            + "ogni titolo dell'universo le stesse feature: persistenza dei rendimenti (S_H), cicli "
            + "wavelet (S_C), volatilità prevista, allarmi di regime, esposizione alle riorganizzazioni "
            + "della rete di mercato, illiquidità.",
            "Il Compiler le trasforma in numeri con etichette; l'Allocatore costruisce la proposta "
            + "deterministica (book A) partendo dal core inverse-volatility (book C); l'Elfo, un "
            + "modello linguistico locale, la modula (book B); il Risk Gate applica tutti i limiti.",
            "Ogni passaggio è registrato nella cascata decisionale: dal peso core al peso finale, "
            + "con la variazione e la causa di ciascun passo. Le spiegazioni leggono questo record, "
            + "mai un ricalcolo.",
        ],
    },
    {
        id: "elfo",
        title: "2. Che cosa può e non può fare l'Elfo",
        body: [
            "L'Elfo sceglie un regime globale e un moltiplicatore lordo (mai sopra 1), poi una stance "
            + "per ogni asset: EXIT, REDUCE, HOLD, ACCEPT o ADD, a blocchi di 20 asset.",
            "Lavora dentro una regione di fiducia: ADD vale al massimo 1,5 volte la proposta, non "
            + "esiste leva, il portafoglio è solo lungo e il Risk Gate deterministico ha l'ultima "
            + "parola su ogni limite.",
            "Vede solo identificatori anonimi (A001…): non sa quali società sta valutando, né le "
            + "date o i prezzi. Gli asset in uscita protettiva o in cooldown sono esclusi e decisi "
            + "dalle regole.",
        ],
    },
    {
        id: "stances",
        title: "3. Come leggere stance e reason code",
        body: [
            "La stance è sempre mostrata come testo e icona. ACCEPT e HOLD indicano inerzia; REDUCE "
            + "ed EXIT riducono il peso; ADD lo aumenta solo con un segnale direzionale almeno "
            + "moderato e nessun flag di rischio.",
            "Il reason code (per esempio PERSISTENCE, RISK_ALARM, WEAK_EVIDENCE) è il motivo "
            + "dichiarato dall'Elfo, accompagnato dalle feature citate come evidenza. Una feature "
            + "nulla non è mai un'evidenza.",
            "Una divergenza dell'Elfo è una stance diversa da ACCEPT che sposta il peso di almeno β "
            + "rispetto al book A: finisce nella coda di revisione.",
        ],
    },
    {
        id: "exits",
        title: "4. Uscite protettive e su obiettivo",
        body: [
            "L'uscita protettiva è un livello che segue il massimo dall'ingresso a una distanza "
            + "proporzionale alla volatilità stimata e non si allarga mai (cricchetto). Se la "
            + "chiusura scende sotto il livello, il book simulato esce all'apertura successiva e per "
            + "alcune sedute non rientra (cooldown).",
            "L'uscita su obiettivo dimezza il peso quando il prezzo supera un livello sopra "
            + "l'ingresso e il segnale direzionale si è esaurito; al più una volta ogni 21 sedute.",
            "La diagnostica di primo passaggio stima, con un'approssimazione browniana, la "
            + "probabilità di toccare prima il livello protettivo e il tempo atteso: è indicativa, "
            + "non una previsione.",
        ],
    },
    {
        id: "pulse",
        title: "5. La sentinella intraday",
        body: [
            "Ogni ora di seduta la sentinella confronta i prezzi orari con la chiusura precedente, "
            + "standardizzati sulla volatilità giornaliera e sul profilo tipico della giornata.",
            "Segnala cali o rialzi anomali, movimenti diffusi e livelli di uscita superati in "
            + "giornata. La soglia è calibrata per circa mezzo falso allarme al giorno sull'intero "
            + "universo.",
            "Nei book del protocollo non esegue nulla: è un'allerta per l'analista. Solo il book "
            + "ombra X esegue le uscite protettive alla chiusura della barra oraria, per misurarne "
            + "l'effetto.",
        ],
    },
    {
        id: "books",
        title: "6. Book, protocollo ed epoche",
        body: [
            "C è il benchmark neutro; A aggiunge segnali, rischio e uscite; B è A modulato "
            + "dall'Elfo; A0 è A senza uscite; X è B con l'esecuzione intraday; H è B con le "
            + "scelte dell'analista. Tutti partono da 1.000.000 USD simulati.",
            "L'endpoint primario, pre-registrato nel protocollo v2, è la differenza media fra i "
            + "rendimenti di B e di A dopo la data di addestramento del modello, con errore standard "
            + "HAC.",
            "Un'epoca è l'identità di configurazione, prompt, protocollo, universo e modello: le "
            + "statistiche non si aggregano mai fra epoche diverse, né con la v1.",
        ],
    },
    {
        id: "review",
        title: "7. La coda di revisione e il ruolo dell'analista",
        body: [
            "Le voci sono ordinate con una priorità deterministica: tipo di evento, posizione "
            + "detenuta e magnitudine. La formula e i suoi termini sono nel tooltip della voce.",
            "L'analista può prendere visione, accettare, rifiutare o annotare. Le azioni sono "
            + "registrate con ora e nota e non modificano i book del protocollo.",
            "Solo il book H le usa: una divergenza dell'Elfo rifiutata entro le 09:00 di New York "
            + "della seduta successiva riporta il peso a quello del book A. H − B misura il "
            + "contributo dell'analista.",
        ],
    },
    {
        id: "limits",
        title: "8. Limiti e disclaimer",
        body: [
            "I dati di mercato provengono da una fonte non ufficiale e possono essere ritardati o "
            + "rettificati. I modelli sono strumenti di ricerca: segnali deboli e proprietà di "
            + "modello, non previsioni.",
            "Il modello linguistico dell'Elfo va valutato sulla macchina con GPU prima che il "
            + "book B abbia significato; senza modello il book B resta in HOLD.",
            "Sistema di ricerca e supporto decisionale su portafogli simulati. Non esegue ordini "
            + "reali e non fornisce raccomandazioni personalizzate.",
        ],
    },
];
