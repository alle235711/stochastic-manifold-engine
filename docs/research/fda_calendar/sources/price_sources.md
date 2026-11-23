# Fonti di prezzi giornalieri per azioni USA, delisted incluse (2016-2026)

Data della ricerca: 2026-11-23. Solo documentazione, pagine prezzi, FAQ e pagine di riferimento API.
Nessun prezzo, volume o rendimento di alcun titolo e' stato letto o stampato. Nessuna chiave, nessun account.

Stati: VERIFIED = pagina primaria letta ora; NOT VERIFIED = fonte secondaria o pagina non raggiungibile/vuota.
Nota di trasparenza: per errore e' stata richiesta una volta la pagina HTML di quotazioni di Stooq (`stooq.com/q/d/?s=aapl.us`); il fetcher ha restituito contenuto vuoto, quindi nessun valore e' stato visto. Non e' stata fatta nessuna altra richiesta a pagine di quotazioni.
Molte pagine di prezzi sono rese lato client o bloccate (403/404/vuote): dove manca la citazione primaria e' dichiarato.

## Yahoo Finance (yfinance)
- URL letto: https://ranaroussi.github.io/yfinance/ ; secondario: http://www.r-bloggers.com/2021/08/when-yahoo-finance-doesnt-have-de-listed-tickers-needed
- Citazione (yfinance): "intended for research and educational purposes" e "the Yahoo! finance API is intended for personal use only." (VERIFIED)
- Citazione (secondario, 2021): i delisted "often not available to the default R {quantmod} pricing sources (Yahoo Finance and Alpha Vantage)". (NOT VERIFIED come stato attuale)
- Delisted: copertura incompleta e incoerente; non esiste documentazione ufficiale Yahoo che garantisca la storia dei ticker delisted. NON survivorship-free. Ticker riusati possono mostrare la storia di un'altra entita'.
- Inizio storia: dipende dal ticker. Granularita': giornaliera (e intraday limitato). Aggiustamento: split e dividendi (Adj Close). Chiave: no. Costo: gratuito, senza limiti documentati (rate limit non documentato). Licenza: uso personale; termini Yahoo non letti (NOT VERIFIED).
- Stato: VERIFIED (solo disclaimer yfinance); copertura delisted NOT VERIFIED sul sito primario.

## Stooq
- URL tentati: https://stooq.com/db/h/ (pagina restituita vuota dal fetcher). Nessuna citazione primaria ottenibile.
- Delisted, inizio storia, licenza, adeguamenti: NOT VERIFIED. Chiave: no (da conoscenza generale, NOT VERIFIED). Download di dati bulk non effettuato.
- Stato: NOT VERIFIED.

## Alpaca Market Data
- URL letti: https://docs.alpaca.markets/docs/about-market-data-api ; https://docs.alpaca.markets/reference/get-v2-assets-1 ; https://docs.alpaca.markets/us/docs/broker-api-faq.md
- Citazioni: storia "Since 2016" per Basic; "200 / min" chiamate storiche; Algo Trader Plus "$99 / month" (10.000/min); Basic gratuito, dati storici recenti limitati ai "latest 15 minutes" per il feed (VERIFIED, pagina pricing).
- Assets: il parametro status "e.g. "active". By default, all statuses are included." e il campo status dell'oggetto e' "active or inactive" con enum `active`/`inactive` (VERIFIED). Quindi gli asset inattivi (delisted) compaiono come metadata.
- FAQ: "A delisted stock is either auto-liquidated or users are informed to close the positions..." (VERIFIED). La documentazione NON dice se le barre storiche di simboli inattivi/delisted siano interrogabili. Un thread del forum (secondario) segnala simboli inattivi non coerenti nell'elenco asset. NOT VERIFIED.
- Chiave: si (anche piano gratuito, richiede account). Granularita': barre da 1 min a giornaliere. Aggiustamento: parametro `adjustment` (raw/split/dividend/all) - NOT VERIFIED in questa sessione. Licenza: non letta.
- Costo per download una tantum: Basic 0 USD (storia dal 2016, copre 2016-2026 ma delisted non dimostrato); Algo Trader Plus 99 USD/mese.
- Stato: VERIFIED per piani e inizio storia; delisted storico NOT VERIFIED (non determinabile senza chiave).

## Tiingo
- URL letti: https://www.tiingo.com/about/pricing ; https://www.tiingo.com/documentation/end-of-day
- Citazioni: "It is simply $30/month (or $300/year) for individuals"; commerciale $50/mese o $499/anno; Starter $0. Limiti Starter vs Power: 50 vs 10.000 richieste/ora, 1.000 vs 100.000/giorno, 500 vs 110.614 simboli unici/mese, 1 GB vs 40 GB. "Price history: 30+ years". Dati EOD "Internal Use Only" (la pagina definisce uso interno come non poter "display or share the data"). (VERIFIED)
- Documentazione EOD: "Both raw prices and adjusted prices are available." con metodo CRSP "split and dividend adjustments"; campo startDate "The earliest date we have price data available for the asset."; lista dei ticker supportati scaricabile in zip con "current coverage as well as symbol reservations". La documentazione NON dice come siano trattati i ticker delisted (VERIFIED che non lo dice). (Non verificato: Tiingo e' spesso citato come inclusivo di molti delisted.)
- Chiave: si. Granularita': giornaliera EOD (+ IEX intraday). Il piano gratuito (500 simboli unici/mese) non basta per 600 ticker; un mese di Power (30 USD) basterebbe come numero di simboli e richieste.
- Stato: VERIFIED per prezzi e limiti; delisted NOT VERIFIED.

## Polygon.io / Massive
- URL letti: https://polygon.io/pricing (301 verso https://massive.com/pricing) ; https://massive.com/docs/rest/stocks/tickers/all-tickers
- Citazioni: Stocks Advanced "$199/month", "20+ years of history", "Individual use only" (VERIFIED). Piani Basic/Starter/Developer non mostrati dal fetcher: Basic 0 USD, Starter 29, Developer 79 (o 99), 5 chiamate/min e 2 anni di storia per il gratuito sono da fonti secondarie (NOT VERIFIED). Rebrand Polygon -> Massive il 2025-10-30 (secondario).
- Tickers reference: parametro active "Specify if the tickers returned should be actively traded on the queried date. Default is true."; campo `active` "False means the asset has been delisted."; `delisted_utc` "The last date that the asset was traded."; `date` "Specify a point in time to retrieve tickers available on that date." (VERIFIED). Questo e' solo metadata, ma indica che i delisted sono elencabili con `active=false`; le barre storiche dei delisted: NOT VERIFIED.
- Chiave: si. Granularita': da tick a giornaliera. Aggiustamento: parametro adjusted (split) - NOT VERIFIED. Per 2016-2026 serve almeno 10 anni di storia: i piani con "5 anni" o meno non bastano (profondita' per piano NOT VERIFIED eccetto Advanced 20+).
- Costo una tantum: 199 USD per un mese di Advanced (VERIFIED) coprirebbe 2016-2026; piani inferiori non determinabili.
- Stato: VERIFIED per metadata e Advanced; il resto NOT VERIFIED.

## EODHD
- URL letti: https://eodhd.com/pricing ; https://eodhd.com/financial-academy/financial-faq/historical-stock-prices-for-delisted-companies
- Citazioni: piano Historian "$19.99" al mese (EOD All-World), "Active trader" 29,99, Equity analyst 59,99, All-in-one 99,99; EOD "30+ yrs" nei piani a pagamento, "1 yr" nel gratuito; gratuito "20 API calls per day". FAQ: "covers 26,000+ US stock tickers (mostly from Jan 2000)" e "Delisted tickers are available in any of our packages." (VERIFIED)
- Caveat dalla fonte secondaria (r-bloggers 2021): in EODHD i ticker riusati hanno solo l'ultima entita' (NOT VERIFIED).
- Chiave: si. Granularita': giornaliera; aggiustamento split+dividendi (adjusted_close, NOT VERIFIED qui). Licenza: non letta. Il gratuito (1 anno, 20 chiamate/giorno) non basta.
- Costo una tantum: un mese di Historian, 19,99 USD (VERIFIED prezzo). Limite di chiamate giornaliere del piano non letto (NOT VERIFIED): 600 ticker richiedono almeno 600 chiamate.
- Stato: VERIFIED.

## Nasdaq Data Link - Sharadar SEP
- URL: https://data.nasdaq.com/databases/SEP (solo titolo, nessun contenuto); https://quantrocket.com/pricing/data/sharadar (secondario).
- Citazione (QuantRocket, secondario): "No survivorship bias: includes active and delisted tickers."; "Covers over 20,000 US companies"; licenza personale (Sharadar) o istituzionale. Storia dal 1998 e prezzo ~9-39 USD/mese per uso personale: stime di terzi (marketparquet), NOT VERIFIED.
- Chiave: si (Nasdaq Data Link). Granularita': giornaliera. Aggiustamento: prezzi grezzi e adjusted - NOT VERIFIED.
- Stato: NOT VERIFIED (pagina primaria non leggibile). Candidata migliore a pagamento se i prezzi si confermano.

## Financial Modeling Prep (FMP)
- URL tentati: pagine pricing e delisted-companies di site.financialmodelingprep.com (403). Dati dai risultati di ricerca (secondario).
- Secondario: endpoint delisted-companies = elenco (symbol, name, exchange, ipoDate, delistedDate), ma la tabella prezzi mostra accesso pieno solo Premium (69 USD/mese) o Ultimate (139 USD/mese), con indicazioni contrastanti sul gratuito (250 chiamate/giorno). Le barre storiche dei delisted non sono documentate. NOT VERIFIED.
- Stato: NOT VERIFIED.

## Alpha Vantage
- URL: https://www.alphavantage.co/documentation/ (pagina di 819.000 caratteri, letti solo i primi 100.000: la sezione LISTING_STATUS non e' stata raggiunta); secondario: https://www.macroption.com/alpha-vantage-delisted-stocks/
- Citazioni (secondario): "For delisted symbols you need to use an extra parameter state=delisted."; output CSV con symbol, name, exchange, assetType, ipoDate, delistingDate, status; "This url does not work with apikey=demo". Una guida secondaria menziona un parametro `date` per snapshot storici (non confermato). Quindi la demo key NON funziona per LISTING_STATUS (secondario). Prezzi di delisted via TIME_SERIES: non verificato e non richiesto.
- Chiave: si. Il piano gratuito ha limiti stretti (NOT VERIFIED qui); i premium "150, 300, 600 o 1200 richieste al minuto" (VERIFIED nella pagina letta, prezzi non letti).
- Stato: NOT VERIFIED come primaria. Uso: solo elenco dei delisted con date (metadata), non serie di prezzi.

## Norgate Data
- URL letti: https://norgatedata.com/stockmarketpackages.php ; https://norgatedata.com/
- Citazioni: delisted US "Back to 1990" (Platinum) e "Back to 1950" (Diamond); "Silver and Gold tiers don't include delisted securities"; prezzi 6 mesi / 12 mesi: Platinum 346,50 / 630,00 USD, Diamond 433,13 / 787,50 USD, Silver 148,50 / 270,00, Gold 198,00 / 360,00; add-on US OTC 49,50 / 90,00; "survivorship bias-free data for US, Australian and Canadian stock markets"; prova gratuita "3-week free trial" (limiti della prova non letti). (VERIFIED)
- Chiave/software: richiede l'abbonamento e il software Norgate Data Updater (Windows) - NOT VERIFIED in dettaglio. Granularita': giornaliera. Aggiustamento: disponibile (split/dividendi, NOT VERIFIED). Licenza uso personale/ricerca: non letta.
- Costo una tantum: nessun piano mensile visibile; minimo 346,50 USD per 6 mesi (Platinum) per avere i delisted. OTC non incluso: i biotech passati a OTC dopo il delisting richiedono verosimilmente l'add-on (NOT VERIFIED).
- Stato: VERIFIED.

## CRSP via WRDS
- URL letto: https://wrds-www.wharton.upenn.edu/pages/about/data-vendors/center-for-research-in-security-prices-crsp/ ; https://www.library.hbs.edu/services/help-center/delisted-securities-prices
- Citazioni: CRSP Stock (Monthly) intervallo "1923-01-01 to 2099-12-31"; uso "Niche Extensive", "All users must agree to the following terms" (VERIFIED). La pagina HBS cita LSEG Workspace e Datastream per i prezzi dei delisted (non CRSP nel testo letto).
- CRSP e' il riferimento standard survivorship-free con ritorni di delisting (conoscenza generale, NOT VERIFIED qui). Richiede abbonamento istituzionale WRDS (nessun accesso privato). Chiave: account WRDS. Costo: dipende dall'istituzione. Stato: VERIFIED parziale (accesso/licenza); copertura delisted NOT VERIFIED da fonte primaria.

## FirstRate Data
- URL letto: https://firstratedata.com/b/22/stock-complete-historical-intraday
- Citazioni: "Over 7000 delisted stocks"; intervallo "Jan 2000 - Nov 2026" (ogni ticker ha una propria data di inizio); "All prices and volumes are adjusted for dividends and splits (unadjusted data is also included)"; aggiornamenti mensili 59,95 USD dopo il primo mese gratuito, o 79 con fondamentali. Il prezzo del bundle completo non e' mostrato dal fetcher (pulsante "Buy Now"). (VERIFIED, pagina molto lunga, letti solo i primi 100.000 caratteri)
- Chiave: no (download di file, acquisto una tantum). Granularita': 1 min fino a giornaliero. Costo del bundle: NOT VERIFIED (il prezzo non e' apparso). Licenza: non letta.
- Stato: VERIFIED per copertura; prezzo NOT VERIFIED.

## Databento
- URL letti: https://databento.com/equities ; https://databento.com/pricing (vuota); secondario: blog Databento via ricerca.
- Citazioni: dataset US Equities "Since 2018"; "20,000+ stocks and ETFs since inception across all US exchanges and ATSs"; storico "from $0.40/GB"; security master con "External symbology mappings since 2005". La pagina non menziona i delisted (VERIFIED che non li menziona). (VERIFIED)
- Secondario: piano Standard 199 USD/mese con 7 anni di OHLCV (gennaio 2025), Plus 1.500 USD, avviso giugno 2026 di modifiche prezzi; dati contrastanti. NOT VERIFIED.
- Chiave: si. Granularita': OHLCV-1s/1m/1h/1d. Inizio 2018: il periodo 2016-2017 non e' coperto dal dataset DBEQ (storia da 2018): NON adatto a uno studio dal 2016. Costo: pay-as-you-go possibile ma non stimato.
- Stato: VERIFIED per inizio storia; prezzi piani NOT VERIFIED.

## IEX Cloud
- URL: risultati di ricerca (alphavantage.co/iexcloud_shutdown..., waterstechnology.com, databento.com/blog/migrating-from-iex-cloud). Secondario: "IEX alerted clients that they had three months to find alternatives, as it planned to retire all IEX Cloud products on August 31." (2024). Un articolo Waters parla di un acquisto degli asset da parte di ex-dirigenti; esito NOT VERIFIED.
- Stato: chiuso il 2024-08-31 (secondario, NOT VERIFIED da pagina primaria). Non utilizzabile.

## Fonte GRATUITA con delisted e storia completa?
Nessuna fonte gratuita verificata in questa sessione garantisce storia giornaliera completa per i delisted USA 2016-2026:
- Yahoo/yfinance: delisted spesso assenti o non affidabili (secondario, 2021); nessuna garanzia documentale.
- Stooq: NOT VERIFIED.
- Alpaca Basic: storia dal 2016 e asset `inactive` elencabili, ma le barre storiche dei delisted non sono documentate (NOT VERIFIED).
- FirstRate: primo mese gratuito del bundle (condizione della pagina "after the first free month"), da verificare se si applica al download iniziale. NOT VERIFIED.
- Norgate: prova di 3 settimane (limiti non letti; verosimilmente storia ridotta, NOT VERIFIED).
- SEC EDGAR / Nasdaq Trader: solo elenchi di delisting, nessun prezzo.

## Tabella riassuntiva

| Fonte | Delisted | Inizio storia | Chiave | Costo download una tantum ~600 small-cap 2015-2026 | Verdetto studio senza survivorship bias |
|---|---|---|---|---|---|
| Yahoo (yfinance) | Incompleti, non garantiti | variabile | no | 0 USD | No (NOT VERIFIED/inaffidabile) |
| Stooq | NOT VERIFIED | NOT VERIFIED | no | 0 USD | Non determinabile |
| Alpaca Basic | Elenco `inactive` si; barre NOT VERIFIED | 2016 | si | 0 USD (Plus 99 USD/mese) | Non determinabile, da testare con una chiave |
| Tiingo | NOT VERIFIED (documentazione silente) | 30+ anni | si | 30 USD (Power, 1 mese) | Non determinabile |
| Polygon/Massive | `active=false` e `delisted_utc` nei metadata; barre NOT VERIFIED | 20+ anni (Advanced) | si | 199 USD (Advanced, 1 mese) | Probabile, da verificare |
| EODHD | "Delisted tickers are available in any of our packages" | mostly Jan 2000 | si | 19,99 USD (Historian, 1 mese) | Si' per dichiarazione, con riserve su ticker riusati |
| Sharadar SEP | Si' (fonte secondaria) | 1998 (secondario) | si | NOT VERIFIED (stima 9-39 USD/mese) | Si' se confermato |
| FMP | elenco delisted; barre NOT VERIFIED | NOT VERIFIED | si | 69-139 USD (NOT VERIFIED) | Non determinabile |
| Alpha Vantage | solo elenco (state=delisted), demo key non funziona | n/d | si | n/d | No (solo metadata) |
| Norgate | Si' dalla tier Platinum (1990) | 1990 / 1950 | abbonamento | 346,50 USD (6 mesi) | Si', ma OTC separato |
| CRSP/WRDS | Standard di settore (NOT VERIFIED qui) | 1923 (mensile) | account istituzionale | dipende dall'istituzione | Si' se si ha accesso accademico |
| FirstRate | "Over 7000 delisted stocks" | Jan 2000 | no | NOT VERIFIED (prezzo bundle non letto) | Si' per dichiarazione |
| Databento | non menzionati | 2018 | si | n/d | No (non copre 2016-2017) |
| IEX Cloud | n/d | n/d | n/d | n/d | Chiuso (2024-08-31, secondario) |

## Conclusione

Senza chiave: nessuna fonte verificata permette uno studio survivorship-free di ~600 small-cap biotech 2016-2026-07. Le uniche opzioni senza chiave sono Yahoo/yfinance (delisted inaffidabili) e Stooq (NOT VERIFIED); FirstRate e' senza chiave ma a pagamento (il costo del bundle non e' stato verificato).

Con chiave/pagamento, la piu' economica che dichiara esplicitamente i delisted e la storia 2000+: EODHD Historian a 19,99 USD per un mese (VERIFIED), con il limite da verificare delle chiamate giornaliere e dei ticker riusati. Alternative: Tiingo Power 30 USD (delisted NOT VERIFIED), Sharadar SEP (stima 9-39 USD/mese, NOT VERIFIED), Norgate Platinum 346,50 USD per 6 mesi (VERIFIED, survivorship-free, OTC a parte). Prima di acquistare, controllare con 2-3 ticker delisted noti solo la presenza dei metadata (non dei prezzi) e leggere termini di licenza per ricerca.
