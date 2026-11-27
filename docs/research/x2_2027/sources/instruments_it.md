# Strumenti a leva accessibili a un retail italiano (EEA), 2027 - fatti da fonte primaria

Data di accesso: 2026-11-27. Stati: VERIFICATO = pagina primaria letta oggi; NON VERIFICATO = snippet, fonte secondaria o pagina illeggibile; NON TROVATO.
Nessun prezzo, rendimento, funding o livello d'indice del 2026-08-01 o successivo e riportato. Note gia verificate NON rifatte: `docs/research/premia_x2/sources/venues_leverage_costs.md` (sez. 1, 2, 5, ETP Leverage Shares 5x), `advantages/sources/*.md`, `scenarios_probability/sources/ibkr_stocks_options_cfd.md`.
Metodo: WebFetch (riassunto da modello piccolo) + `pdftotext` locale sui PDF scaricati. Pagine non provate o non leggibili sono indicate.

## 1. Turbo / Mini Future / Turbo Unlimited su SeDeX

Fonte primaria letta: brochure BNP Paribas "Turbo Unlimited" (PDF, letto con pdftotext) https://investimenti.bnpparibas.it/globalassets/unlimited-turbos_generica.pdf . La brochure contiene esempi su FTSE MIB con date/tassi di illustrazione (Euribor 1M -0.50%, finanziamento 3.5%): sono esempi didattici, non condizioni attuali.

| Fatto | Valore | Citazione breve | Stato |
|---|---|---|---|
| Sede e tipo | Turbo Unlimited (open-end) negoziati su SeDeX-MTF di Borsa Italiana, "adatti a investimenti a leva giornaliera o multigiornaliera" | "negoziati sul mercato SeDeX-MTF di Borsa Italiana" | VERIFICATO |
| Meccanismo del costo di finanziamento | Lo strike e rivisto ogni giorno in base al costo di finanziamento (sale per i Long, scende per gli Short). Costo = Euribor 1M + spread definito dall'emittente (titoli europei); US Libor 1M + spread (titoli US); per coppie di valute differenza dei tassi + spread | "Il costo di finanziamento per i titoli europei e pari a Euribor 1 mese piu spread definito dall'emittente" | VERIFICATO |
| Valore numerico dello spread dell'emittente | non nella brochure ("si veda la documentazione di offerta") ne nelle schede Borsa Italiana viste; KID sul sito dell'emittente | n/a | NON TROVATO |
| Knock-out | Strike = livello di knock-out. Al tocco il certificato "scade anticipatamente e si azzera il suo valore, determinando la perdita del capitale investito"; "una sorta di stop loss automatico"; non si perde oltre il capitale | stessa | VERIFICATO: valore residuo zero per Turbo Unlimited BNP (altri emittenti/serie con barriera diversa dallo strike NON VERIFICATO) |
| Prezzo di mercato vs teorico | Prezzo di mercato = teorico + premio per il rischio gap chiusura-apertura (variabile a discrezione dello Specialist) + spread denaro/lettera variabile; "Questi costi sono gia inclusi nel prezzo di mercato" | "Premio per il rischio gap" | VERIFICATO (nessun valore tipico in %) |
| Leva | Dinamica: sale avvicinandosi al KO. Esempio in brochure: 7.6x a inizio, 16.5x a ~6% dal KO. Gamma: indici FTSE MIB, DAX, Euro Stoxx 50, Euro Stoxx Banks, Nasdaq, S&P 500, Dow Jones (elenco da articolo FinanzaOnline https://www.finanzaonline.com/?p=603483, articolo stampa; "leve fino a 20x" su titoli AI da https://www.finanzaonline.com/notizie/bnp-paribas-emette-nuovi-turbo-unlimited-su-ai) | "la Leva Finanziaria incorporata dai Turbo Unlimited cresce" | Meccanismo VERIFICATO; gamma di leve sugli indici richiesti NON VERIFICATO (schede ISIN non lette: la ricerca mostra solo DAX con leva ~4 in schede 2025-26, secondo snippet) |
| Lotto minimo | 1 certificato (snippet delle schede Borsa Italiana, es. NLBNPIT3AW28-SEDX: "Lot Size 1.00") | n/a | NON VERIFICATO (pagina scheda non leggibile dallo strumento, mostrava solo il form di ricerca) |
| Orari market maker, spread denaro/lettera tipico, Mini Future di altri emittenti (SG, UniCredit, Vontobel, Leonteq) | non trovati | n/a | NON TROVATO |
| Nessuna marginazione | "Investi a leva senza problemi di marginazione"; "Potenziale rischio di perdita totale del capitale investito in caso di Knock-Out" | brochure p.1 | VERIFICATO |

Aritmetica (non fonte): con 1000 EUR a leva 10x il nozionale e 10000 EUR; il KO a ~10% dal sottostante azzera il capitale. Il gap overnight oltre il KO non e protetto dal KO (il premio gap lo prezza).

## 2. ESMA: turbo e tetti CFD; dichiarazione 24 feb 2026

| Fatto | Citazione | Fonte | Stato |
|---|---|---|---|
| Q&A 5.10 (30-07-2018): "Are turbo certificates within the scope of the CFD Decision?" Risposta: no, Recital 10 della Decisione; motivi: non marginati (leva non modificabile con margine), nessuna passivita contingente per il cliente retail, valori mobiliari trasferibili, tipicamente quotati su mercato regolamentato/MTF | "The CFD Decision explains in Recital 10 that inter alia turbo certificates are not within its scope" | https://www.esma.europa.eu/publications-data/questions-answers/1988 (riassunto dello strumento; le quattro caratteristiche e il passo sotto sono dal riassunto) | VERIFICATO (pagina letta, citazione fedele al riassunto) |
| ESMA riconosce che i turbo hanno caratteristiche simili ai CFD (leva) e chiede alle imprese di porre attenzione alla leva offerta ai retail e al best interest; monitoraggio di elusioni | "Firms should pay particular attention to the leverage made available to retail clients" | stessa | VERIFICATO |
| Nessun tetto numerico di leva sui turbo nel Q&A | il Q&A non indica limiti | stessa | VERIFICATO (assenza nel Q&A letto) |
| Opinione ESMA su misure BaFin sui turbo (avvertenza di rischio in Germania, nov 2025) | n/a | https://www.esma.europa.eu/sites/default/files/2025-11/ESMA35-243228190-7836_ESMA_opinion_on_BaFin_PI_measures_on_turbos.pdf | NON VERIFICATO (solo snippet; non letto; non vale per l'Italia) |
| Dichiarazione ESMA 24-02-2026 (ESMA35-243228190-8024), testo letto con pdftotext. Non nomina turbo ne futures quotati. Dice: un derivato non regolato esclusivamente con consegna fisica "would likely fall in scope ... unless it classifies as one of the products excluded by the definition in the ESMA Decision" (definizione CFD = derivato diverso da opzione, future, swap, FRA); non rilevanti: "whether the product is traded on a trading venue", funding rate, NBP volontaria; la valutazione va fatta su tutti i derivati "irrespective of their commercial name" | testo citato nella nota 3 della dichiarazione | file locale del PDF scaricato | VERIFICATO |
| Conseguenza per turbo e futures quotati | La dichiarazione NON cambia ne cita il Q&A 5.10 ne l'esclusione dei future. Per i turbo la lettura "restano fuori" e un'inferenza dal Q&A + definizione; per i future standardizzati vale la definizione (esclusi). Obblighi generali per ogni derivato: appropriatezza (nota 6: "apply to all categories of derivatives"), product governance, PRIIPs/KID | stesso PDF | Inferenza; testi VERIFICATI |
| Ricadute: i "perpetual" su cripto (leva retail cripto CFD 2:1, Decisione 2019/155) | gia in venues_leverage_costs.md sez. 1 | | Da nota precedente |

## 3. Certificati a leva fissa (reset giornaliero)

| Fatto | Valore | Fonte | Stato |
|---|---|---|---|
| Leva massima | 7x long/short su S&P 500 e Nasdaq 100 (SG); 7x su DAX ed Euro Stoxx 50 (Commerzbank, UniCredit "x7" su indici europei); 5x su azioni singole (SG); la brochure BNP Paribas dice che la leva dinamica dei suoi Turbo puo essere "potenzialmente piu elevata rispetto alla massima leva attualmente presente nei Leva Finanziaria Fissa quotati in Italia" | https://www.bluerating.com/?p=648877 ; https://www.bluerating.com/?p=660098 ; https://www.finanzaonline.com/notizie/unicredit-lancia-la-nuova-gamma-di-leva-fissa-x7-senza-scadenza-sui-principali-indici-europei ; brochure BNP | NON VERIFICATO (articoli di stampa/snippet; nessun prospetto letto). La frase della brochure BNP e VERIFICATA ma e comparativa |
| Regola di reset | Leva ricalcolata ogni giorno, valida solo nella singola seduta, effetto compounding su periodi piu lunghi ("Leva Finanziaria e fissa soltanto su base giornaliera" - brochure BNP, VERIFICATO) | brochure BNP; snippet SG | Brochure VERIFICATO; per le singole emissioni NON VERIFICATO |
| Reset intraday ("airbag") | non trovato in alcuna fonte letta | n/a | NON TROVATO |
| Commissioni (gestione/leva fissa) | non trovate; la pagina Vontobel https://markets.vontobel.com/it-it/prodotti/leverage/leva-fissa-certificate mostra leve 2x, 3x, 5x (piu prodotti dietro "Carica di piu"), nessuna commissione, rimanda al prospetto | pagina letta oggi | Leve visibili VERIFICATO; costi NON TROVATO |

## 4. Kraken (EEA, MiFID) - leva per cliente retail

| Fatto | Valore | Fonte | Stato |
|---|---|---|---|
| Schedule margine EEA: 10x / 5x / 3.33x / 2x per livello di dimensione posizione; classi A (leva piu alta) ... G | "Leverage \| 10x \| 5x \| 3.33x \| 2x" | https://support.kraken.com/articles/derivatives-margin-schedule-and-maximum-leverage-eea (riletta oggi) | VERIFICATO. La pagina "non distingue retail e professionali" ne indica una leva massima per retail |
| Leva effettiva per retail dopo ESMA 24-02-2026 | nessuna pagina Kraken letta cita ESMA, 2:1 o differenza retail/pro; la pagina "overview of changes for EEA clients" dice solo che le protezioni dipendono dalla "client classification" e che serve un questionario di appropriatezza (https://support.kraken.com/gb/articles/overview-of-changes-for-eea-clients) | NON TROVATO (la leva retail effettiva). Collisione da notare: se i perpetual cripto EEA sono CFD per ESMA, per un retail varrebbe 2:1 (Decisione 2019/155, gia verificata); le pagine dicono fino a 10x ("Max Pro Leverage", colonna gia annotata in venues_leverage_costs.md) |
| Fee derivati, nome prodotto | gia in `advantages/sources/kraken.md` ("Perps 0.25% apertura + 0.25% chiusura in certain geos", da nota precedente) | | Da nota precedente |

## 5. Opzioni Eurex OESX, CBOE XSP

| Fatto | Valore | Fonte | Stato |
|---|---|---|---|
| OESX moltiplicatore | EUR 10 per punto indice; tick 0.1 punti = EUR 1 (secondo ricerca) | https://www.eurex.com/ex-en/markets/idx/stx/euro-stoxx-50-derivatives/products/EURO-STOXX-50-Index-Options-69660 ("Contract value per index point ... EUR 10") | VERIFICATO |
| Stile e cicli | Europee, esercizio solo a scadenza ("European-style; an option can only be exercised on the final settlement day"). Cicli: trimestrale (Mar/Giu/Set/Dic), semestrale (Giu/Dic), annuale (Dic); settimanali (W) esistono ("Weekly (W): the term of the contract is one calendar week after ...") | stessa pagina | VERIFICATO |
| Scadenza massima / dicembre 2027 | riga OESX della tabella termini: "119 / 41 / 10 / 16 / 8 / - / 7"; l'intestazione di colonna e persa nell'estrazione, quindi mappatura incerta; 119 mesi plausibile come termine massimo. Esiste un ciclo annuale di dicembre, quindi un dicembre 2027 e atteso ma la presenza effettiva in serie non e verificata | stessa | NON VERIFICATO (dicembre 2027 listato) |
| Mini opzioni Eurex su Euro Stoxx 50 | non trovate (solo Micro future FSXE, gia in nota precedente, e End-of-Day options) | | NON TROVATO |
| CBOE XSP (Mini-SPX) | $100 per punto indice dell'indice pari a 1/10 SPX; europee; liquidazione cash il giorno lavorativo dopo la scadenza; scadenze mensili, weekly (lun-ven), EOM, LEAPS "may also be listed" | https://www.cboe.com/tradable_products/sp_500/mini_spx_options/specifications ("European - Mini-SPX Index options generally may be exercised only on the expiration date"; "Exercise will result in delivery of cash on the business day following expiration") | VERIFICATO |
| Disponibilita a retail EEA su IBKR (OESX, XSP) | pagina IBKR sul CBOE https://www.interactivebrokers.com/en/trading/cboe.php compare nei risultati ma non letta; IBIE non provata per OESX | | NON VERIFICATO |

## 6. CME Micro Ether (MET) e Micro Bitcoin (MBT)

| Fatto | Valore | Stato |
|---|---|---|
| Dimensione contratto | MBT 0.1 BTC, MET 0.1 ETH (gia in venues_leverage_costs.md, snippet). Una pagina IBKR Irlanda (https://interactivebrokers.ie/en/trading/cme-micro-bitcoin.php) elenca MBT "1/50 del contratto da 5 BTC" (= 0.1 BTC, coerente) | NON VERIFICATO (pagina IBIE non letta; ricerca con snippet) |
| Margine IBKR MBT/MET per retail | non trovato. FAQ IBKR USA (https://www.interactivebrokers.com/support/faq/content/trading-cryptocurrency-futures-ibkr-1163257238) cita per future cripto margini del 50% del prezzo di regolamento del mese front (long) e 100% (short); "IBKR may modify margin requirements at any time". Non e il regime IBIE | NON VERIFICATO (snippet, regime USA) |
| IBKR Irlanda offre MBT/MET? | IBIE ha una pagina "CME Micro Bitcoin Futures" (snippet); MET su IBIE non trovato; nota: IBKR ha lanciato cripto spot per EEA nel marzo 2026 tramite IBIE (https://www.theblock.co/news/business/2026-03-31-interactive-brokers-launches-crypto-trading-in-eea-including-btc-eth-sol-and-xrp-395885, secondaria) - e spot, non future | MBT IBIE: NON VERIFICATO; MET IBIE: NON TROVATO |

## 7. ETP a leva giornaliera su Borsa Italiana (ETFplus), leva 3x o 5x su indici

Fonte: avvisi di ammissione Borsa Italiana (pagine primarie lette oggi). La leva e dedotta dal nome dello strumento; TER non indicato negli avvisi.

| Nome | ISIN | Leva | Emittente | Avviso/data | TER | Stato |
|---|---|---|---|---|---|---|
| WisdomTree S&P 500 5x Daily Leveraged | XS2771643025 | +5x | WisdomTree | 07 mag 2024 | NON TROVATO | VERIFICATO (esistenza e ISIN) |
| WisdomTree S&P 500 5x Daily Short | XS2771642308 | -5x | WisdomTree | stesso | NON TROVATO | VERIFICATO |
| WisdomTree Qs100 (Nasdaq 100) 5x Daily Leveraged | XS2771642134 | +5x | WisdomTree | stesso | NON TROVATO | VERIFICATO |
| WisdomTree Qs100 5x Daily Short | XS2771611840 | -5x | WisdomTree | stesso | NON TROVATO | VERIFICATO |
| WisdomTree EURO STOXX 50 5x Daily Leveraged | XS2771503104 | +5x | WisdomTree | stesso | NON TROVATO | VERIFICATO |
| WisdomTree EURO STOXX 50 5x Daily Short | XS2771502718 | -5x | WisdomTree | stesso | NON TROVATO | VERIFICATO |
| WisdomTree FTSE MIB 5x Daily Leveraged / Short | XS2771500696 / XS2771642720 | +5x / -5x | WisdomTree | stesso | NON TROVATO | VERIFICATO |
| Leverage Shares 5x Long DAX ETP | XS2472331995 | +5x | Leverage Shares | 07 set 2026 | NON TROVATO | VERIFICATO |
| Leverage Shares -5x Short DAX ETP | XS2472332290 | -5x | Leverage Shares | 07 set 2026 | NON TROVATO | VERIFICATO |
| Leverage Shares 3x Long S&P 500 ETP | XS2472197149 | +3x | Leverage Shares | 07 set 2026 | NON TROVATO | VERIFICATO |
| Leverage Shares 3x Long Nasdaq 100 ETP | XS2472197065 | +3x | Leverage Shares | 07 set 2026 | NON TROVATO | VERIFICATO |
| Leverage Shares 5x Long FTSE MIB / -5x Short FTSE MIB | XS3068786386 / XS3068786543 | +5x / -5x | Leverage Shares | 21 ott 2025 | NON TROVATO | VERIFICATO |
| Leverage Shares 5x Long S&P 500 / Nasdaq 100 | XS2399364582 / XS2399364152 | +5x | Leverage Shares | da venues_leverage_costs.md (avviso 2024) | NON TROVATO | Da nota precedente |
| Leverage Shares 5x Long Euro Stoxx 50 | XS3337013166 | +5x | Leverage Shares | avviso 2026 (https://www.borsaitaliana.it/borsa/avvisi-negoziazione/etfplus/etc/2026/24259.html) | NON TROVATO | NON VERIFICATO (solo snippet; avviso non aperto) |
| WisdomTree S&P 500 3x Daily Leveraged | IE00B7Y34M31 | +3x | WisdomTree (Irlanda) | pagina WisdomTree | "0.75%" nel testo di ricerca, illeggibile | NON VERIFICATO |

## Cosa NON e verificato (elenco)

- Spread di finanziamento in % annuo dei Turbo Unlimited / Mini Future di qualsiasi emittente (BNP, SG, UniCredit, Vontobel, Leonteq): non nei documenti letti (KID per ISIN non aperti). Orari del market maker, spread denaro/lettera tipico, lotto minimo (solo snippet) e leve su S&P 500, Nasdaq 100, Euro Stoxx 50 non letti dalle schede ISIN (la scheda Borsa Italiana ha mostrato solo il form di ricerca).
- Mini Future/turbo di emittenti diversi da BNP: nessun documento letto; valore residuo al KO per essi non noto.
- Leva massima, reset intraday e costi dei certificati a leva fissa: solo stampa e pagina Vontobel (leve 2x/3x/5x visibili); prospetti non letti.
- Leva retail effettiva dei perpetual Kraken EEA: non trovata.
- Presenza di una scadenza dicembre 2027 su OESX; opzioni Mini Euro Stoxx; disponibilita OESX e XSP per retail EEA su IBKR.
- Margini IBKR MBT/MET e se IBIE offra MET; qualunque commissione IBKR (pagine IBKR bloccate nelle sessioni precedenti; non riprovate oggi).
- TER degli ETP del punto 7.
- Il PDF della dichiarazione ESMA e stato letto per intero; il testo del Q&A 5.10 proviene dal riassunto di WebFetch della pagina ESMA (non un PDF), quindi la citazione e fedele al riassunto, non alla lettera.
