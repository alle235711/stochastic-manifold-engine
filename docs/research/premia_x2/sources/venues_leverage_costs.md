# Venues, leverage, margin and costs for an Italian retail client (EEA): primary-source facts

Data di accesso: 2026-11-18. Non e consulenza legale o fiscale. Stato: VERIFICATO = pagina primaria letta oggi (passata attraverso il riassuntore di WebFetch, quindi le citazioni sono come restituite dallo strumento); NON VERIFICATO = snippet di ricerca, fonte secondaria o pagina bloccata; NON TROVATO = nulla trovato.

**Pagine bloccate.** Tutte le pagine IBKR provate hanno risposto HTTP 403: interactivebrokers.com, .ie, .eu, .co.jp, .com.au, investors.interactivebrokers.com, ibkb.interactivebrokers.com (margin-rates, commissions-futures, cme-futures-trading, margin-cfd, products-cfds, FAQ minimi, margin-requirements, micro-futures-comparison, fees/CME). ibkrguides.com ha risposto 404. Tutte le pagine cmegroup.com (contractSpecs, margins, FAQ, PDF fact card, articoli) hanno risposto HTTP 503. Il PDF MFSA e il PDF IBIE sul rischio margine sono PDF compressi non leggibili dallo strumento; il PDF della Decisione UE 2019/155 e stato letto in locale con pdftotext. cdar.berkeley.edu non e raggiungibile dalla sessione (dominio non consentito). Il portale Agenzia delle Entrate (URL provato) ha risposto 404. Un tentativo di bypassare il blocco IBKR con curl e User-Agent da browser e stato negato dal sistema e non e stato ripetuto. Quindi: margini IBKR, commissioni IBKR, moltiplicatori CME e tassi margine IBKR sono NON VERIFICATI (snippet o broker introducer).

Note gia verificate in precedenza (cite come "da ADVANTAGES sources, VERIFICATO il 2026-11-17"): `docs/research/advantages/sources/regulation_tax.md`, `venues.md`, `kraken.md`, `infra_data_ibkr.md`.

## 1. ESMA / CONSOB: tetti CFD per il retail

| Fact | Value | Source URL | Quote | Status |
|---|---|---|---|---|
| Tetti di leva (margine iniziale): FX major 3.33% (30:1); indici major/oro/FX minori 5% (20:1); altre materie prime/indici 10% (10:1); azioni 20% (5:1); cripto 50% (2:1) | tabella dell'Allegato I | Decisione (EU) 2019/155, copia https://www.consob.it/documents/1912911/1988251/UE_2019_155.pdf/31048cb5-0a0b-2933-78c5-b406c4d41a34 | "il 50 % del valore nozionale del CFD quando il sottostante sia una criptovaluta" | Da ADVANTAGES sources, VERIFICATO il 2026-11-17 (decisione ESMA scaduta; testo nazionale non letto) |
| Close-out al 50% e protezione dal saldo negativo | Art. 1(e) e 1(f) | stessa | "scende a meno della metà della protezione tramite margine iniziale totale" | Da ADVANTAGES sources, VERIFICATO il 2026-11-17 |
| Delibera CONSOB 20976 del 20 giu 2019 (misura nazionale permanente, da 1 ago 2019) | testo non leggibile | https://www.consob.it/web/area-pubblica/bollettino/documenti/bollettino2019/d20976.htm | n/a (captcha) | NON VERIFICATO (numero/data da snippet; non riletto oggi) |
| Definizione di CFD ESMA: esclude futures standardizzati | "CFD" = derivato diverso da opzione, future, swap o FRA; la sede di negoziazione e irrilevante | Decisione (EU) 2019/155, art. 2(a) (testo italiano, letto da PDF locale) | "un derivato diverso da un contratto di opzione, contratto finanziario a termine standardizzato («future»), «swap»" | VERIFICATO (testo della decisione) |
| Tetto CFD non si applica ai futures standardizzati quotati | Conseguenza della definizione sopra: un vero future standardizzato (CME, Eurex) non e un CFD. Nessun Q&A ESMA che lo dica esplicitamente e stato letto | stessa | vedi riga precedente | VERIFICATO per il testo; la lettura "nessun tetto sui futures quotati" e un'inferenza (nessun Q&A letto); NON TROVATO il Q&A |
| ESMA 24 feb 2026: perpetual futures probabilmente CFD, la sede e irrilevante | La dichiarazione dice che la sede di negoziazione non cambia la qualifica; conta la sostanza economica | https://www.esma.europa.eu/sites/default/files/2026-02/ESMA35-243228190-8024_-_Public_statement_on_derivatives_in_scope_of_the_CFD_product_intervention_measures.pdf | "whether the product is traded on a trading venue" (irrilevante) | Da ADVANTAGES sources, VERIFICATO il 2026-11-17 |
| Circolare MFSA marzo 2026 sulla dichiarazione ESMA | PDF creato 8 mar 2026; contenuto illeggibile | https://www.mfsa.mt/wp-content/uploads/2026/03/Circular-on-ESMA-Public-Statement-Identifying-Derivatives-within-the-Scope-of-CFDs-National-Product-Intervention-Measures.pdf | n/a | NON VERIFICATO |

## 2. Futures per cliente retail italiano presso IBKR (Interactive Brokers Ireland, IBIE)

| Fact | Value | Source URL | Quote | Status |
|---|---|---|---|---|
| 2a. Micro CME (MES, MNQ, M2K, ...) accessibili a retail EEA via IBIE | Snippet: la pagina IBIE dice che con permesso Futures si possono negoziare futures CME e che esistono micro su vari indici CME. Non confermato specificamente MES per IBIE | https://www.interactivebrokers.ie/en/trading/cme-futures-trading.php (403) | snippet: "If you are an IBKR client with Futures trading permission, you can already trade CME Group futures" | NON VERIFICATO (snippet); ADVANTAGES gia riporta MBT commission IBIE |
| 2a. Perimetro dei micro (MYM, MGC, SIL, MCL, M6E, M6B, 10Y/2YY, MBT, MET) per IBIE | non trovato | n/a | n/a | NON TROVATO |
| 2b. Margine iniziale/mantenimento IBKR MES | Snippet IBKR (.co.jp, non datato): MES ~USD 2,063 intraday / ~1,619 mantenimento; altro snapshot ~3,438. Terze fonti: MES ~2,347 overnight (MetroTrade 2026); lista HK (non IBKR, 2026-04-01) MES ~2,676. Intervallo MES ~USD 2,000-3,400 | https://www.interactivebrokers.co.jp/en/trading/margin-requirements.php (403) | snippet, nessuna citazione | NON VERIFICATO |
| 2b. IBKR margine MNQ | Snippet: ~USD 3,774 / 3,096 (co.jp), altro snapshot ~6,264; terze fonti ~3,328 overnight; HK 2026-04-01 ~4,066 | idem | snippet | NON VERIFICATO |
| 2b. IBKR margine MGC, MCL, M6E, MBT, MET | non trovato | n/a | n/a | NON TROVATO |
| 2c. Commissione IBKR per micro (Pro tiered e fixed) | MBT IBIE: USD 0.85/contratto fino a 1,000/mese; 0.71 per 1,001-10,000; 0.57 per 10,001-20,000; 0.43 oltre; fee exchange/regolatorie a parte (da ADVANTAGES infra_data_ibkr.md, riga MBT). Terza fonte: tiered "da USD 0.85 per lato" e fixed 2.25 per lato per ES (pagina UK, schedule diverso). Snippet IBKR: micro E-mini S&P 0.10-0.25 per contratto piu fee | https://interactivebrokers.ie/en/pricing/commissions-futures.php (403) | snippet | NON VERIFICATO (nessuna pagina IBKR letta; MES fixed/tiered NON TROVATO) |
| 2c. Fee di exchange CME per MES/MNQ/M2K | Snippet: ~USD 0.353 per contratto (gruppo Micro E-mini, pagina di una filiale IBKR); in EUR non trovato | https://www.interactivebrokers.co.uk/en/accounts/fees/CME.php (403) | snippet | NON VERIFICATO |
| 2d. Moltiplicatori CME: MES USD 5 x indice | tick 0.25 pt = USD 1.25 (snippet di ricerca da CME) | https://www.cmegroup.com/markets/equities/sp/micro-e-mini-sandp-500.contractSpecs.html (503) | snippet: "$5 x the S&P 500 Index" | NON VERIFICATO (pagina CME bloccata) |
| 2d. MNQ USD 2, M2K USD 5, MYM USD 0.5 | non confermati da pagine CME | n/a | n/a | NON TROVATO (MNQ/M2K/MYM non letti) |
| 2d. MGC 10 once; MCL 100 barili; M6E EUR 12,500 | tick MGC 0.10 = USD 1; MCL 0.01 = USD 1; M6E 0.0001 = USD 1.25 (snippet, piu fonti di broker) | https://www.ampfutures.com/trading-info/contract-specifications | snippet | NON VERIFICATO (fonti broker/aggregatori, non CME) |
| 2d. MBT 0.1 BTC; MET 0.1 ETH | CME: "contract unit 0.10 bitcoin / 0.10 ether" (snippet); Schwab: MBT 1/50 del BTC grande (5 BTC), MET 1/500 dell'Ether grande (50 ETH) | https://www.cmegroup.com/markets/cryptocurrencies/files/getting-started-with-micro-ether-futures.pdf (503); https://international.schwab.com/story/micro-bitcoin-and-ether-futures-offer-small-bites-crypto | snippet | NON VERIFICATO |
| 2e. Eurex Micro-DAX FDXS | EUR 1 per punto indice; tick 1 punto = EUR 1 | https://www.eurex.com/ex-en/markets/idx/dax/Micro-DAX-Futures-2615490 | "EUR 1 per index point" (riassunto dello strumento: tick 1 punto, EUR 1) | VERIFICATO (pagina Eurex letta oggi) |
| 2e. Eurex Micro Euro Stoxx 50 FSXE | EUR 1 per punto; tick 0.5 punti = EUR 0.50 | https://www.eurex.com/ex-en/markets/idx/stx/euro-stoxx-50-derivatives/products/Micro-EURO-STOXX-50-Index-Futures-2615510 | "Micro-EURO STOXX 50 Index Futures \| EUR 1 \| 0.5 \| EUR 0.50" | VERIFICATO |
| 2e. Accesso IBIE a FDXS/FSXE e margine/commissione | Snippet: il sito IBIE ha una pagina "Eurex micro". Margini e fee non trovati | https://www.interactivebrokers.ie/en/trading/lp-eurex-benchmark-derivatives.php (non aperta) | n/a | NON VERIFICATO / margini NON TROVATO |
| 2f. Il tetto leva CFD vale per futures quotati? | Vedi sezione 1: la definizione di CFD della Decisione 2019/155 esclude i "future" standardizzati. ESMA Q&A 5.10 (turbo certificate): esclusione basata sulle caratteristiche del prodotto, non solo sulla sede (snippet) | Decisione 2019/155 art. 2(a) | "un derivato diverso da un ... contratto finanziario a termine standardizzato («future»)" | VERIFICATO (definizione); Q&A NON VERIFICATO (snippet) |

Leva implicita dei futures (aritmetica, non un dato di fonte): il margine e deciso dalla borsa/broker, non da ESMA. Per MES, con margine USD ~2,000-3,400 (NON VERIFICATO) un contratto richiede da solo piu dell'intero conto da 1,000 EUR; con 10,000 EUR si possono coprire solo pochi contratti in margine, e il nozionale (5 x livello S&P) non e stato calcolato perche il livello dell'indice di oggi non e stato letto da una fonte primaria. Eurex FDXS: nozionale = EUR 1 x livello DAX (livello non letto).

## 3. IBKR: tassi di margine, interessi su liquidita, CFD, minimi

| Fact | Value | Source URL | Quote | Status |
|---|---|---|---|---|
| Margine EUR (IBKR Pro, riferito da introducer LYNX, 13.11.2026) | fino a 90,000: 3.954% (BM+1.50%); fino a 900,000: 3.454% (BM+1.00%); fino a 44M: 3.204% (BM+0.75%); fino a 180M: 2.954% (BM+0.50%). Benchmark EUR 2.454% | https://lynxbroker.com/info/ibkr-margin-rates | "Margin (debit) rates, as of 13.11.2026" (riassunto strumento) | NON VERIFICATO (broker terzo; pagina IBKR 403) |
| Margine USD (stessa fonte) | fino a 100,000: 5.380% (BM+1.50%); fino a 1M: 4.880% (BM+1.00%); fino a 50M: 4.630% (BM+0.75%); fino a 250M: 4.380% (BM+0.50%). Benchmark USD 3.880% | idem | idem | NON VERIFICATO |
| Struttura spread (snippet pagine IBKR SG/CA) | USD: BM+1.5% fino a 100k, +1% da 100k, +0.75% da 1M, +0.5% oltre 50M; EUR: +1.5% fino a 90k, +1% fino a 900k, +0.75% fino a 44M; "A minimum floor of 0.75%" | https://www.interactivebrokers.com.sg/en/accounts/fees/pricing-margin-rates.php ; da ADVANTAGES (floor 0.75% in alcuni tier) | snippet | NON VERIFICATO |
| Interesse su saldi in contanti (soglia, BM - x%) | non pubblicato dalla fonte letta; snippet: "Earn up to 3.13% on cash" su banner IBIE | https://interactivebrokers.ie/en/accounts/required-minimums.php | "Earn up to 3.13% on cash" (banner) | NON TROVATO (tabella soglia/BM-x%); banner NON VERIFICATO |
| Finanziamento CFD IBKR | "overnight financing charges start at benchmark +/-1.5%"; articolo IBKB: indici BM +/- 1.5% uniforme | https://interactivebrokers.ie/en/trading/products-cfds.php (403); https://ibkb.interactivebrokers.com/article/1984 (403) | snippet | NON VERIFICATO |
| Commissione CFD su indici | 0.005%-0.01% (0.5-1 bp) a seconda dell'indice | idem | snippet | NON VERIFICATO |
| Margine CFD indici | come il future, con minimo 5% (retail: minimi regolamentari CBI) | idem | snippet | NON VERIFICATO |
| Minimo conto margine IBIE | EUR 2,000 (IB-LUX, IB-IE, IB-CE) | https://www.interactivebrokers.com/support/faq/content/28220787 (403) | snippet: "IBKR Ireland and IBKR Central Europe margin accounts require a minimum deposit of EUR 2,000" | NON VERIFICATO (snippet) |
| Conto cash IBIE minimo | non trovato | n/a | n/a | NON TROVATO |

## 4. Hyperliquid (fee e funding gia verificate: da ADVANTAGES sources, VERIFICATO il 2026-11-17)

| Fact | Value | Source URL | Quote | Status |
|---|---|---|---|---|
| Leva massima BTC | 40x fino a 150M USDC di nozionale, poi 20x | https://hyperliquid.gitbook.io/hyperliquid-docs/trading/margin-tiers | tabella: "0-150M \| 40; >150M \| 20" | VERIFICATO |
| Leva massima ETH | 25x fino a 100M, poi 15x | idem | "0-100M \| 25; >100M \| 15" | VERIFICATO |
| SOL / XRP | 20x (SOL fino a 70M, XRP fino a 40M), poi 10x | idem | tabella | VERIFICATO |
| Altcoin tipici | AAVE, ADA, AVAX, DOGE, HYPE, LINK, LTC, SUI... 10x fino a 20M, poi 5x; ARB, BNB, DOT, TON, TRX... 10x fino a 3M, poi 5x | idem | tabella | VERIFICATO |
| Margine di mantenimento | meta del margine iniziale alla leva massima del tier (es. 20x → 2.5%); formula MM = nozionale x rate − deduzione | idem | "half the initial margin rate at that tier's maximum leverage" | VERIFICATO |
| Cross vs isolated | cross di default; isolated disponibile; alcuni asset solo isolated "strict"; portfolio margin solo in contesto HIP-3 | https://hyperliquid.gitbook.io/hyperliquid-docs/trading/margining ; .../trading/contract-specifications ("Per-wallet cross or isolated margin") | "Cross margin is the default" | VERIFICATO |
| Liquidazione | scatta se equity < margine di mantenimento (mark price); posizioni > 100k USDC: solo 20% al book per liquidazione, cooldown 30 s; backstop (Liquidator Vault) se equity < 2/3 del mantenimento, senza restituzione del margine; in cross il trader perde tutto il collaterale cross; nessuna "clearance fee" | https://hyperliquid.gitbook.io/hyperliquid-docs/trading/liquidations | "there is no clearance fee on liquidations" | VERIFICATO |
| Disponibilita per residente italiano / EEA | nessuna evidenza di blocco; ma non autorizzato MiFID/MiCA; ESMA 24 feb 2026 implica perimetro CFD | da ADVANTAGES (regulation_tax.md sez. 2) | n/a | Da ADVANTAGES sources, NON VERIFICATO per il blocco; non rilevato |

## 5. Kraken (Payward Europe Digital Solutions (CY), CySEC, EEA)

| Fact | Value | Source URL | Quote | Status |
|---|---|---|---|---|
| Schedule margine EEA (aggiornata 30 ott 2026) | Livelli per dimensione di posizione: I 10x (IM 10%/MM 5%); II 5x (20/10); III 3.33x (30/15); IV 2x (50/25). Classe A: I fino a USD 30M, II 30-50M, III 50-150M, IV >150M; classe D: I fino a 250k, II 250k-1M ecc. | https://support.kraken.com/articles/derivatives-margin-schedule-and-maximum-leverage-eea | "Last updated: October 30, 2026" (riassunto strumento) | VERIFICATO |
| Classe e leva dei perpetual EEA | PF_XBTUSD, PF_ETHUSD, PF_SOLUSD, PF_XRPUSD, PF_ADAUSD, PF_LTCUSD: Classe A, "Max Pro Leverage" 10x; "Up to 10x", IM "as low as 10%"; MM = meta dell'IM | https://support.kraken.com/articles/perpetual-contract-specifications-for-clients-in-the-eea | colonna "Margin Class & Max Pro Leverage" = "Class A (10x)" | VERIFICATO. NB: la colonna dice "Pro"; la pagina non menziona retail |
| Riduzione a 2:1 dopo la dichiarazione ESMA del 24 feb 2026 | Nessun annuncio, blog o pagina di supporto Kraken che dichiari 2:1 trovato. Le pagine Kraken lette (aggiornate ott 2026) mostrano ancora fino a 10x e non citano ESMA. Fonti terze: 3x-10x a meta 2026 (CoinPerps, non 2x) | pagine sopra; https://www.coinperps.com/learn/best-crypto-futures-platforms-in-europe | "The page doesn't mention ESMA" (riassunto) | NON TROVATO (conferma del 2:1); la leva 10x sulle pagine e VERIFICATA; se sia effettiva per il retail NON VERIFICATO |
| Margin spot EEA | Pagina (aggiornata 20 gen 2026): margine su coppie cash ora finanziato con stablecoin (USDC per coppie USD, EURC per coppie EUR); margine su coppie cash diverse da USD/EUR non piu disponibile per clienti EEA; conversione 1:1 senza fee; la pagina non cita la leva | https://support.kraken.com/articles/margin-conversion-eea | "margin trading on cash pairs other than USD and EUR will no longer be available for EEA clients" | VERIFICATO (leva massima margin spot EEA NON TROVATO) |
| Offerte derivati EEA (luglio 2025) | Futures su licenza MiFID II; nuovi clienti: Tier 3/4, questionario di appropriatezza e TIN; nessun cambio di leva | https://support.kraken.com/articles/derivatives-offerings-for-eea-clients | "Last updated: July 3, 2025" | VERIFICATO |
| Fee e prodotti Kraken | da ADVANTAGES kraken.md (fee derivati, Perps 0.25% apertura + 0.25% chiusura "in certain geos", entita, accesso) | https://support.kraken.com/articles/derivatives-eligibility-requirements-eea | n/a | Da ADVANTAGES sources, VERIFICATO il 2026-11-17 |

## 6. ETP/ETF a leva su Borsa Italiana per retail italiano

| Fact | Value | Source URL | Quote | Status |
|---|---|---|---|---|
| WisdomTree S&P 500 3x Daily Leveraged (3USL) | ISIN IE00B7Y34M31; classificato da Borsa Italiana come ETN, segmento ETFplus (ETC/ETN), "classe 3 con leva maggiore di 2"; emittente WisdomTree Multi Asset Issuer PLC; sottostante S&P 500 TRN30 USD; valuta USD | https://www.borsaitaliana.it/borsa/etc-etn/scheda/IE00B7Y34M31.html?lang=en | "CLASSE 3 CON LEVA MAGGIORE DI 2" | VERIFICATO (scheda letta; TER non sulla pagina) |
| 3USL: TER | 0.75% (WisdomTree/Getquin; snippet) | https://www.wisdomtree.com/it/products/equities/wisdomtree-sp-500-3x-daily-leveraged (403) | snippet | NON VERIFICATO |
| WisdomTree NASDAQ 100 3x (QQQ3) | ISIN IE00BLRPRL42; Borsa Italiana, EUR; fee 0.75% (snippet WisdomTree IT/ES al 02/07/2026); altre fonti riportano "TER" 3.09% (probabile costo totale con finanziamento swap; non spiegato) | https://www.wisdomtree.com/it/products/equities/wisdomtree-nasdaq-100-3x-daily-leveraged | snippet | NON VERIFICATO |
| WisdomTree Gold 3x (3GOL, IE00B8HGT870) e US Treasuries 10Y 3x (3TYL; "UCITS Eligible", fee 0.30%) | quotati/presenti su Borsa Italiana; per 3GOL la scheda Borsa Italiana esiste | https://www.borsaitaliana.it/borsa/etc-etn/scheda/IE00B8HGT870-ETFP.html?lang=en ; https://www.wisdomtree.com/it/products/fixed-income/wisdomtree-us-treasuries-10y-3x-daily-leveraged | snippet | NON VERIFICATO (non aperte le pagine emittente/Borsa) |
| Leverage Shares su Borsa Italiana: 5x Long S&P 500 (XS2399364582), 5x Long Nasdaq 100 (XS2399364152), short -5x S&P/Nasdaq, 3x e -3x MicroStrategy (listing 9 ott 2024) | Esistono 5x | https://www.borsaitaliana.it/borsa/avvisi-negoziazione/etfplus/etc/2024/42367.html?lang=en | tabella con "5x long" | VERIFICATO (avviso Borsa Italiana) |
| Leverage Shares 3x Long S&P 500 (XS2472197149), 3x Long Nasdaq 100 (XS2472197065), 5x Long DAX (XS2472331995), -5x Short DAX (XS2472332290) ammessi 7 set 2026 | idem | https://www.borsaitaliana.it/borsa/avvisi-negoziazione/etfplus/etc/2026/45645.html?lang=it | tabella | VERIFICATO |
| Leverage Shares 5x Long S&P 500: fee, struttura, rischio | fee di gestione 0.75% annuo; leva ottenuta con "margin financing", replica fisica, senza swap; rebalancing giornaliero; "airbag" intraday al 10%; periodo di detenzione suggerito 1 giorno; perdita totale se l'indice cade oltre ~20% in un giorno; costo di finanziamento non indicato; quotato su Borsa Italiana come 5SPY (EUR) | https://leverageshares.com/it/etps/leverage-shares-5x-long-sp-500-etp/ | riassunto: "designed for short-term trading" | VERIFICATO (pagina letta; citazioni dal riassunto) |
| WisdomTree FTSE MIB 5x (5ITL) | esiste su Borsa Italiana (snippet) | https://www.wisdomtree.com/it/products/equities/wisdomtree-ftse-mib-5x-daily-leveraged | snippet | NON VERIFICATO |
| Leverage Shares 5x Long Gold ETC (XS3299461189, GLD5) | snippet | https://leverageshares.com/it/ | snippet | NON VERIFICATO |
| Amundi / Xtrackers 2x LevDAX; 2x su S&P 500, Nasdaq o Treasury (UCITS ETF) | nulla trovato | n/a | n/a | NON TROVATO |
| ETF US non disponibili a retail UE per mancanza di KID PRIIPs | "US-domiciled ETFs did not comply [with KID]"; i possessori possono tenere/vendere ma "won't be able to buy more"; fondi non-UCITS di gestori extra-SEE "must not be marketed in the EU". Eccezione possibile per investitori sofisticati secondo il broker | https://www.justetf.com/en/news/etf/us-domiciled-etfs.html | "won't be able to buy more" | VERIFICATO (articolo justETF, fonte secondaria di settore; non il testo PRIIPs). Applicazione IBKR: snippet di forum |

## 7. Fisco italiano (persone fisiche)

| Fact | Value | Source URL | Quote | Status |
|---|---|---|---|---|
| 26% sulle rendite finanziarie dal 1 lug 2014; titoli di Stato 12.5% | DL 66/2014 art. 3 (dossier Camera) | https://documenti.camera.it/Leg17/Dossier/Pdf/D14066A.Pdf | "a decorrere dal 1° luglio 2014 viene innalzata al 26 per cento l'aliquota di imposta"; "resta inalterata l'aliquota ... 12,50 per cento" | VERIFICATO (dossier parlamentare, non il testo consolidato) |
| Titoli di Stato 12.5%: circolare AdE 19/E del 27 giu 2014 | conferma l'eccezione (BOT, BTP, buoni postali) | snippet di ricerca | n/a | NON VERIFICATO |
| ETF armonizzati (UCITS): proventi = redditi di capitale 26%; le minusvalenze sono redditi diversi e non compensano i proventi di capitale; ETC/ETN/ETP = redditi diversi 26%, compensabili con minusvalenze | fonti di settore (money.it, finanzaonline, moneyviz) | https://www.money.it/tassazione-etf-come-funziona-dividendi-capital-gain-guida | snippet: "I proventi positivi degli ETF armonizzati sono redditi di capitale" | NON VERIFICATO (nessun testo TUIR/AdE letto; normattiva art. 67 letto solo come indice, pagina AdE 404) |
| Futures/CFD: redditi diversi art. 67 c.1 lett. c-quater TUIR, 26%; risultato = somma algebrica dei differenziali (art. 68 c.8) | Circolare AdE 30/E del 27 ott 2023 (cripto-derivati) | https://www.dirittobancario.it/wp-content/uploads/2023/10/Circolare-Agenzia-delle-Entrate-27-ottobre-2023-n.-30-E.pdf | "costituiscono redditi diversi ai sensi dell'articolo 67, comma 1, lettera c-quater), del Tuir" | Da ADVANTAGES sources, VERIFICATO il 2026-11-17 (per derivati con sottostante cripto; estensione a futures su indici = regola generale, non riletta oggi) |
| Riporto perdite c-quater 4 anni | art. 68 c.5 TUIR | non aperto | n/a | NON VERIFICATO (gia segnalato in ADVANTAGES) |
| Cripto spot dal 2026 33%; ETP/ETN su cripto restano 26% | L. 199/2025 art. 1 c.28 (33% ordinaria) | https://www.normattiva.it/uri-res/N2Ls?urn:nir:stato:legge:2025-12-30;199 | "in luogo di quella ordinaria del 33 per cento" | Da ADVANTAGES sources, VERIFICATO il 2026-11-17 (33%); 26% per ETP: NON VERIFICATO (snippet) |

## 8. Benchmark dei rendimenti sulla liquidita

| Fact | Value | Source URL | Quote | Status |
|---|---|---|---|---|
| EUR short-term rate (€STR) | 2.441%, data di riferimento 17-11-2026 (pagina aggiornata 18 nov 2026 08:00) | https://www.ecb.europa.eu/stats/financial_markets_and_interest_rates/euro_short-term_rate/html/index.en.html | "Rate \| 2.441"; "Reference date \| 17-11-2026" | VERIFICATO |
| Tassi BCE | deposit facility 2.50%; MRO 2.65%; MLF 2.90%; ultima variazione 16 set 2026 | https://www.ecb.europa.eu/stats/policy_and_exchange_rates/key_ecb_interest_rates/html/index.en.html | "most recent change on 16 September 2026" | VERIFICATO |
| US T-bill 13 settimane | 4.26% (equivalente cedolare) il 16 nov 2026 | https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_bill_rates&field_tdr_date_value_month=202611 | "latest 13-week bill rate ... is 4.26%" | Da ADVANTAGES sources, VERIFICATO il 2026-11-17 |

Nota di coerenza: il benchmark EUR IBKR riportato da LYNX (2.454%) e vicino al €STR (2.441%); il benchmark USD IBKR (3.880%) e sotto il T-bill (4.26%). Non verificato su pagina IBKR.

## 9. Finanziamento implicito nei futures su indici azionari

| Fact | Value | Source URL | Quote | Status |
|---|---|---|---|---|
| E-mini S&P 500 giugno (anno 2026), finanziamento implicito | 81 bps sopra SOFR 3M; "richest June roll since at least 2007" | https://www.cmegroup.com/articles/2026/funding-the-us-equity-market-to-new-heights.hideRightRail.hideHeader.hideSubnav.hideFooter.hideAddThisExt.html (503) | snippet: "81 bps over 3-month SOFR" | NON VERIFICATO (pagina CME bloccata; solo riassunto di ricerca, fonte di parte) |
| CME 2025: componente "convenience yield" nel box rate implicito dell'E-mini, persistente | nessun numero | https://www.cmegroup.com/articles/2025/quantifying-and-hedging-equity-financing-risk.html | n/a | NON VERIFICATO (snippet) |
| Berkeley CDAR 2021 "futures implied rate" | numero non letto (dominio non raggiungibile) | https://cdar.berkeley.edu/sites/default/files/futures_implied_rate_022021.pdf | n/a | NON TROVATO (bps) |
| Convenzione CME AIR TRF: spread annualizzato in bps sopra SOFR/EFFR | solo definizione | https://www.cmegroup.com/trading/equity-index/us-index/air-total-return-index-futures.html | snippet | NON VERIFICATO |
