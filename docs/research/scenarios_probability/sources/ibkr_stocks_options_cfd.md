# IBKR Ireland: azioni USA, opzioni, CFD, dati di mercato (fonti primarie)

Accesso: 2026-11-18. Cliente: retail, IBKR Pro, entità Interactive Brokers Ireland (IBIE).
Metodo: `WebFetch` ha dato HTTP 403 su tutte le pagine interactivebrokers.* (come nelle sessioni precedenti). `curl` con User-Agent da browser ha invece ottenuto HTTP 200 sulle pagine statiche (www.interactivebrokers.ie, www.interactivebrokers.com/support/faq, interactivebrokers.github.io). Ho letto il testo HTML estratto.
Limiti: le tabelle caricate via JavaScript (tariffe di borsa per sede, tab "Stocks" dei margini) NON sono nell'HTML: marcate NON TROVATO.
Stati: **VERIFICATO** = letto oggi sulla pagina primaria. **NON VERIFICATO** = snippet di ricerca o fonte secondaria.
Le citazioni sono dal testo estratto (<= 30 parole).

## 1. Commissioni azioni USA (IBKR Pro)

Pagina: https://www.interactivebrokers.ie/en/pricing/commissions-stocks.php

| Fatto | Valore | Citazione | Stato |
|---|---|---|---|
| Tiered, volume mensile <= 300.000 azioni | USD 0,0035 per azione | "≤ 300,000 ... USD 0.0035" | VERIFICATO |
| Tiered, scaglioni successivi | 0,0020 (300k-3M); 0,0015 (3M-20M); 0,0010 (20M-100M); 0,0005 (>100M) | tabella | VERIFICATO |
| Tiered, minimo per ordine | USD 0,35 | "Minimum per order (shares) USD 0.35" | VERIFICATO |
| Tiered, massimo per ordine | tabella: 1% del controvalore; note a piè di pagina: "Maximum 0.5% of trade value" e "Tiered commissions will be capped at 0.5%". La pagina e' incoerente al suo interno | "Maximum 0.5% of trade value." | VERIFICATO (incoerenza interna: 1% in tabella, 0,5% in nota) |
| Fixed | USD 0,005 per azione; minimo USD 1,00; massimo 1% del controvalore | "USD 0.005 ... Minimum per order USD 1.00 ... 1% of Trade Value" | VERIFICATO |
| Esempi Fixed | 100 az. @25 = USD 1,00; 1.000 @25 = USD 5,00; 1.000 @0,25 = USD 2,50 | "100 Shares @ USD 25 Share Price = USD 1.00" | VERIFICATO |
| Tiered: costi di terzi passati a parte | Si, sommati alla commissione: "Plus the applicable exchange, ECN and/or specialist fees based on execution venue." Ordini marketable: addebito "liquidity removing fee" | stessa frase | VERIFICATO |
| SEC Transaction Fee | USD 0,0000206 x valore delle vendite (solo vendite) | "SEC Transaction Fee: USD 0.0000206 * Value of Aggregate Sales" | VERIFICATO |
| FINRA Trading Activity Fee (TAF) | In questa pagina l'importo e' 0,00 perche' c'e' una "fee holiday" dall'1 ott al 31 dic 2026. Tariffa normale: NON TROVATO sulla pagina (snippet di ricerca danno 0,000166 o 0,000195 per azione venduta: NON VERIFICATO) | "Fee Holiday of Trading Activity Fee for trades from Oct 1, 2026 through Dec 31, 2026." | VERIFICATO (holiday); tariffa normale NON VERIFICATO |
| FINRA CAT fee | USD 0,000003 x quantita' | "FINRA Consolidated Audit Trail Fees: USD 0.000003 * Quantity" | VERIFICATO |
| Clearing NSCC/DTC | USD 0,00020 per azione | "NSCC, DTC Fees: USD 0.00020 per share" | VERIFICATO |
| Pass-through (solo Tiered) | NYSE: commissioni x 0,000175; FINRA: commissioni x 0,00056 | "NYSE Pass Through Fees: Commissions * 0.000175" | VERIFICATO |
| Tariffe per sede di esecuzione, incl. MOC/LOC | Elencate le sedi (NYSE, NASDAQ/Island, ARCA, IEX...) ma gli importi non sono nell'HTML (JS) | - | NON TROVATO |
| Ordini API | "directed API orders cannot use the Tiered fee structure. SmartRouted API orders can use either" | citazione | VERIFICATO |
| Ordini modificati | Una modifica = cancella+sostituisci: puo' riapplicare il minimo | "treated as the cancellation and replacement" | VERIFICATO |
| Frazionarie | Stesse tariffe; minimo USD 0,01 | "minimum commission of USD 0.01" | VERIFICATO |

Calcolo di servizio (aritmetica mia, non citazione): un ordine da 100 azioni a 50 USD (5.000 USD) in Tiered costa 0,35 USD di commissione (100 x 0,0035) piu' pass-through e clearing (0,02 USD clearing; NYSE+FINRA = 0,00 per ordini minimi): in pratica ~0,4-0,5 USD per lato, con minimo 0,35 USD. In Fixed il minimo e' 1,00 USD.

## 2. Pattern Day Trader, margine, conto cash, T+1

| Fatto | Valore | Fonte | Citazione | Stato |
|---|---|---|---|---|
| PDT per clienti non-USA di IBIE | NON si applica | https://www.interactivebrokers.com/support/faq/content/28216926 | "Non-U.S. residents whose accounts are carried by ... IB Ireland ... are not subject to the Pattern Day Trading Rule." (IB LLC e IB UK invece si') | VERIFICATO |
| Prodotti coperti dalla regola (dove si applica) | azioni, ETF, fondi, opzioni, warrant; non futures/FX | https://www.interactivebrokers.com/support/faq/content/28216930 | "applies to both U.S. and non-U.S. securities positions, including stocks, ETFs, mutual funds, options and warrants" | VERIFICATO |
| Tipo di margine per residenti UE | **basato sul rischio (risk-based)**, non Reg T | https://www.interactivebrokers.ie/en/trading/margin-stocks.php | "As a resident of Europe you are subjected to Risk-based margin." | VERIFICATO |
| Leva Reg T 2:1 overnight / 4:1 intraday per IBIE | NON TROVATO come regola IBIE; la pagina dice risk-based. Una FAQ citata in snippet dice che IB-UK/IB LLC sono Reg T (2:1 overnight): NON VERIFICATO per IBIE | snippet ricerca | - | NON VERIFICATO |
| Equity minima per conto margin (es. 25.000 USD) per IBIE | NON TROVATO | - | - | NON TROVATO |
| Regolamento USA T+1 | Le vendite allo scoperto si regolano "one (1) business day after trade date (T+1)" | https://www.interactivebrokers.com/support/faq/content/1179663601 | "settlement date ... which is one (1) business day after trade date (T+1)" | VERIFICATO (come dato di regolamento) |
| Conto cash, good-faith, free-riding per IBIE | NON TROVATO per IBIE. Snippet su FAQ generale: free riding => "Cash Up Front" per 90 giorni | snippet ricerca | - | NON VERIFICATO |
| Rischio margine IBIE | liquidazione in tempo reale senza preavviso (disclosure IBIE su lynxbroker.com, host terzo) | snippet | - | NON VERIFICATO |
| Commissione di finanziamento margine EUR | Non letta oggi | - | - | NON TROVATO |

## 3. Vendite allo scoperto (azioni)

| Fatto | Valore | Fonte | Citazione | Stato |
|---|---|---|---|---|
| Meccanismo | Per vendere short, IBKR deve "expect to have shares available to lend you on settlement day"; disponibilita' e borrow fee mostrati in tempo reale sulle piattaforme | https://www.interactivebrokers.com/support/faq/content/1179663601 | "IBKR's trading platforms display share availability and stock borrow fees in real-time." | VERIFICATO |
| Borrow fee | tasso annualizzato variabile; calcolato sul valore del collaterale marcato ogni giorno; puo' salire tra data operazione e regolamento; buy-in possibile | stessa | "The borrow fee amount that short sellers pay is based on the collateral value of the stock they borrowed." | VERIFICATO |
| Abilitazione short per retail UE a IBIE | NON TROVATO (nessuna pagina letta dice si' o no; l'FAQ non distingue entita') | - | - | NON TROVATO |
| Tariffe borrow per titolo | NON TROVATO (servono la piattaforma o la pagina "short securities availability") | - | - | NON TROVATO |
| Rule 201 (SSR, circuit breaker a -10%) | solo snippet IBKR KB: "applies to all National Market System (NMS) securities" | snippet | - | NON VERIFICATO |

## 4. Dati di mercato (non professionisti) e dati storici API

Pagina: https://www.interactivebrokers.ie/en/pricing/market-data-pricing.php (HTML statico letto)

| Fatto | Valore | Citazione | Stato |
|---|---|---|---|
| US Securities Snapshot and Futures Value Bundle | USD 10,00/mese non-pro; "Base Waived for Activity" + USD 0,01 per snapshot; waiver quando le commissioni mensili raggiungono USD 30,00 | "US Securities Snapshot and Futures Value Bundle ... USD 10.00 ... USD 30.00" | VERIFICATO |
| US Equity and Options Add-On Streaming Bundle | USD 4,50/mese non-pro (USD 125,00 pro). Include NYSE (Network A), NYSE American, BATS, ARCA, IEX, Network B, NASDAQ (Network C) e OPRA in streaming; richiede lo Snapshot Bundle (la corrispondenza nota-numero e' dedotta: note 25/26 del testo: "Includes NYSE ... OPRA(US Options)" e "Requires US Securities Snapshot and Futures Value Bundle for NonProfessionals") | "Requires US Securities Snapshot and Futures Value Bundle for NonProfessionals or Professional US Securities Snapshot Bundle." | VERIFICATO (prezzo e requisito); mappatura nota->riga dedotta |
| Costo totale non-pro per streaming consolidato USA | 10,00 + 4,50 = USD 14,50/mese prima del waiver (aritmetica mia) | - | derivato |
| Dati gratuiti | "free real-time streaming market data on all US-listed stocks and ETFs from Cboe One and IEX. (Non-consolidated)"; 100 snapshot gratuiti/mese | citazione | VERIFICATO |
| Snapshot singolo | USD 0,01 per richiesta su azioni/ETF USA; USD 1,00 di waiver mensile | "US-listed equities and ETFs are USD 0.01 per request" | VERIFICATO |
| Definizione non-professionista | "Any individual not registered with financial regulatory bodies, not acting as an investment advisor, and not employed by financial institutions..." | citazione | VERIFICATO |
| Imbalance di borsa | NYSE Order Imbalances USD 1,00 (non-pro e pro); NYSE Arca / MKT Order Imbalances USD 1,00; NASDAQ TotalView-OpenView (L1,L2) USD 16,50 non-pro; NYSE OpenBook (L2) USD 25,00 | tabella | VERIFICATO (prezzi); se l'imbalance Nasdaq sia dentro TotalView: da Nasdaq (vedi `aste_borse_usa.md`) |
| Storico via API: serve abbonamento? | "Historical data generally needs a market data subscription for the instrument, just like live data." | https://www.interactivebrokers.com/campus/?p=260244 | citazione | VERIFICATO (formula "generally") |
| Pacing barre <= 30 s | no richieste identiche entro 15 s; no 6+ richieste stesso contratto/borsa/tipo in 2 s; no oltre 60 richieste in 10 minuti; BID_ASK conta doppio; max 50 richieste aperte | https://interactivebrokers.github.io/tws-api/historical_limitations.html (doc marcata "deprecated"), confermata da Campus p=260244 | "Making more than 60 requests within any ten minute period." | VERIFICATO |
| Barre >= 1 minuto | limiti rigidi tolti ma "soft" slow-down; troppo uso puo' portare a disconnessione | stessa | "Historical Data Limitations for barSize = "1 mins" and greater have been lifted" | VERIFICATO |
| Barre <= 30 s | non disponibili oltre 6 mesi | stessa | "Bars whose size is 30 seconds or less older than six months" | VERIFICATO |
| Titoli delistati / non piu' negoziati | NON disponibili | stessa (lista "Unavailable Historical Data") | "Data for securities which are no longer trading." | VERIFICATO (sulla doc deprecata; la pagina Campus non lo ripete) |
| Opzioni scadute | non disponibili | Campus p=260244 | "expired options" | VERIFICATO |
| Tick storici | max 1000 per richiesta, non oltre una sessione; non oltre 3 anni | Campus p=260244 | "tick history (Time and Sales) older than three years" | VERIFICATO |

Implicazione (nostra, non IBKR): backtest su titoli delistati NON possibile via IBKR => survivorship bias se si usa solo IBKR.

## 5. Opzioni USA per retail UE

Pagina commissioni: https://www.interactivebrokers.ie/en/pricing/commissions-options.php

| Fatto | Valore | Citazione | Stato |
|---|---|---|---|
| Tiered USA, <= 10.000 contratti/mese | premio < 0,05: USD 0,25/contratto; 0,05 <= premio < 0,10: USD 0,50; premio >= 0,10: USD 0,65 (soglie dedotte dagli esempi della pagina) | "Premium ≥ USD 0.10 ... USD 0.65" ; esempio "2 Contract @ USD 5 Premium = USD 1.30" | VERIFICATO (soglie via esempi) |
| Minimo per ordine | USD 1,00 | "Minimum Per Order USD 1.00" | VERIFICATO |
| Oneri di terzi | OCC clearing USD 0,025/contratto; CAT USD 0,0003/contratto; ORF (lista per sede, importo non nell'HTML); SEC fee 0,0000206 x vendite; TAF in holiday | citazioni | VERIFICATO (ORF importo NON TROVATO) |
| Opzioni su titoli quotati per clienti MiFID retail | ammesse: gli emittenti hanno prodotto i KID | https://www.interactivebrokers.com/support/faq/content/40360001 : "These options are therefore eligible for European clients classified as MiFID Retail to purchase and sell." | VERIFICATO |
| Sottostante ETF senza KID | l'assenza del KID dell'ETF non fa chiudere l'opzione; esercizio/assegnazione consentiti; poi posizione in sola chiusura | stessa FAQ | VERIFICATO |
| SPY / XSP specificamente per retail UE | NON TROVATO (la FAQ e' generale; non nomina SPY ne' XSP). Da provare sul contract search o col messaggio di rifiuto | - | NON TROVATO |

## 6. PRIIPs/KID e ETF USA

| Fatto | Valore | Fonte | Citazione | Stato |
|---|---|---|---|---|
| Acquisto diretto di ETF USA da retail SEE | NON consentito | https://www.interactivebrokers.com/support/faq/content/1117389637 | "EEA and UK Retail clients may not purchase the product." | VERIFICATO (regola generale; SPY/QQQ non nominati ma sono ETF USA) |
| Blocco | "IBKR is required to block direct trading of US ETFs for retail clients in the EEA and UK." | https://www.interactivebrokers.com/support/faq/content/options-eea-uk-retail-clients-691845113 | citazione | VERIFICATO |
| Alternative | ETF europei equivalenti con KID; CFD sugli ETF USA ("most large US ETFs as CFDs"); riclassificazione a cliente professionale | stesse | - | VERIFICATO |
| Ordini rifiutati | opening orders su prodotti senza KID rifiutati con messaggio dedicato | FAQ 1117389637 (link "PRIIP order rejection") | - | VERIFICATO (esistenza del rifiuto) |
| Vendere allo scoperto un ETF USA | NON TROVATO (non letto nulla di esplicito; "opening orders" rifiutati suggerisce di no) | - | - | NON TROVATO |
| Opzioni su SPY/QQQ | vedi sez. 5: opzioni ammesse in generale | - | - | VERIFICATO (generale) / NON TROVATO (specifico) |

## 7. CFD per retail IBIE

| Fatto | Valore | Fonte | Citazione | Stato |
|---|---|---|---|---|
| Margini minimi CBI | 3,33% coppie FX maggiori; 5% indici maggiori (IBUS500, IBUS30, IBUST100, IBGB100, IBDE40, IBEU50, IBFR40, IBJP225, IBAU200), oro, FX minori; 10% indici minori, argento, petrolio; **20% azioni singole** | https://www.interactivebrokers.com/support/faq/content/1136190948 | "20% for: Individual equities" ; "5% for: ... Major indices are IBUS500; IBUS30; IBUST100 ..." | VERIFICATO |
| Equivalente in leva | azioni 5:1; indici maggiori 20:1 (aritmetica mia da 20% e 5%) | - | derivato |
| Margine IBKR proprio e concentrazione | si applica il piu' alto; margine di concentrazione: stress -30% sulle 3 posizioni maggiori e -5% sulle altre | stessa | "30% adverse move on the three largest positions and a 5% adverse move on the remaining" | VERIFICATO |
| Margine iniziale CFD | solo cash; non si puo' usare un margin loan per finanziare i CFD | stessa | "You can only use cash to post initial margin to open a CFD position." | VERIFICATO |
| Close-out | liquidazione quando equity qualificante < 50% del margine iniziale | stessa | "below 50% of the initial margin posted" | VERIFICATO |
| Rischio dichiarato | "58.9% of retail investor accounts lose money when trading CFDs with us." | stessa | citazione | VERIFICATO |
| Commissione CFD azioni USA | tiered per mese: USD 0,0050/azione (<= 300k), 0,0045, 0,0040, 0,0035, 0,0030; **minimo USD 1,00 per ordine** (0,65 oltre 100M); include tutte le fee di borsa e regolatorie | https://www.interactivebrokers.ie/en/pricing/commissions-cfd-share.php | "≤ 300,000 ... 0.0050 ... 1.00" | VERIFICATO |
| Commissione CFD indici | IBUS500 0,005% min USD 1,00; IBUS30 0,005%; IBUST100 0,010%; esempio 1 IBUS30 con controvalore 25.000 USD = USD 1,25; moltiplicatore 1 (1 unita' = livello indice, es. 1550 USD) | https://www.interactivebrokers.ie/en/pricing/commissions-cfd-index.php | "US 500 IBUS500 0.005% USD 1.00 1" | VERIFICATO |
| Finanziamento overnight | benchmark +/- 1,5% (indici e metalli; "Overnight financing charges start at benchmark +/-1.5%" per i CFD in generale); nessun finanziamento sui CFD petrolio | https://interactivebrokers.ie/en/trading/products-cfds.php?menu=B | "Overnight financing rates for equity index CFDs and Precious Metals are just benchmark +/-1.5%." | VERIFICATO (formula; benchmark e valore corrente NON letti) |
| Orari CFD indici | "Most equity indices, oil contracts and metals are tradable 23 hours" (ore esatte NON TROVATO) | stessa | citazione | VERIFICATO (generico) / ore esatte NON TROVATO |
| Spread | quote CFD indice riflettono il future piu' uno spread aggiuntivo del liquidity provider; IBKR addebita commissione | stessa | "plus an additional spread added by our liquidity provider" | VERIFICATO |
| Nessuna imposta di bollo/FTT sui CFD | "UK Stamp Duty, French FTT and Spanish FTT are not payable for CFD transactions." (non cita l'italiana) | stessa | citazione | VERIFICATO (italiana NON citata) |

## Cosa resta da chiedere/provare sul conto
- Equity minima per margin, conto cash, regole good-faith per IBIE.
- Short availability e borrow fee del singolo titolo (sezione "short securities availability").
- SPY/XSP options: provare in TWS il contract search.
- Tariffe di sede (inclusi MOC/LOC) e tariffa normale TAF dopo il 31/12/2026.
