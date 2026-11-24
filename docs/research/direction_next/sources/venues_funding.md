# Venue e funding: verifica da fonti primarie

Data di accesso di tutte le pagine: **2026-11-24**. Strumento: lettura web pubblica (WebFetch/curl), nessun account, nessuna chiave. Le citazioni sono quelle restituite dal fetch della pagina ufficiale in questa sessione; per Hyperliquid ho letto anche il mirror Markdown ufficiale del GitBook (`.md`, `llms-full.txt`).

## A. Hyperliquid

### A1. Funding

- **Formula del funding rate** — https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding — "Funding Rate (F) = Average Premium Index (P) + clamp (interest rate - Premium Index (P), -0.0005, 0.0005)" — stato: **VERIFICATO** (2026-11-24)
- **Premium e impact price** — stessa pagina (sezione Technical details) — "premium = impact_price_difference / oracle_price" con "impact_price_difference = max(impact_bid_px - oracle_px, 0) - max(oracle_px - impact_ask_px, 0)" — stato: **VERIFICATO** (2026-11-24, letto su funding.md / llms-full.txt)
- **Premium per i perp HIP-3 (formula diversa)** — stessa pagina — "premium = (0.5 * (impact_bid_px + impact_ask_px) / oracle_px) - 1" — stato: **VERIFICATO** (2026-11-24)
- **Componente interesse fissa** — stessa pagina — "predetermined at 0.01% every 8 hours, which is 0.00125% every hour" — stato: **VERIFICATO** (2026-11-24)
- **Frequenza di pagamento: oraria, 1/8 del tasso a 8h** — stessa pagina — "The funding rate on Hyperliquid is paid every hour." e "funding is paid every hour at one eighth of the computed rate for each hour." — stato: **VERIFICATO** (2026-11-24)
- **Campionamento premio** — stessa pagina — "The premium is sampled every 5 seconds and averaged over the hour." — stato: **VERIFICATO** (2026-11-24)
- **Importo del pagamento** — stessa pagina — "the funding payment at the end of the interval is `position_size * oracle_price * funding_rate`" (usa l'oracle price, non il mark) — stato: **VERIFICATO** (2026-11-24)
- **Cap del funding: 0,5%/ora (non 4%)** — stessa pagina — "Funding on Hyperliquid is capped at 0.5%/hour." Cap e intervallo non dipendono dall'asset — stato: **VERIFICATO** (2026-11-24)
- **Chi paga** — stessa pagina — "the long position will pay the short position" se il contratto tratta sopra l'oracle; il contrario se sotto — stato: **VERIFICATO** (2026-11-24)
- **Regola esatta "posizioni aperte all'istante di funding" vs accrual continuo** — stessa pagina — l'unica formulazione è "The funding rate is added or subtracted from the balance of contract holders at the funding interval." La pagina NON dice esplicitamente se conta la posizione all'istante o un accrual continuo; è un pagamento discreto a fine intervallo orario su `position_size`. — stato: **NON VERIFICATO** per la regola esplicita (la docs non la enuncia; l'interpretazione "posizione detenuta al momento del pagamento" è inferenza dalla formula)
- **Impact notional** — https://hyperliquid.gitbook.io/hyperliquid-docs/trading/contract-specifications.md — "20000 USDC for BTC and ETH" e "6000 USDC for all other assets" (tabella Crypto Perps, riga funding impact notional) — stato: **VERIFICATO** (2026-11-24)

### A2. Fee

- **Fee base perp (Tier 0)** — https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees — taker 0,045%, maker 0,015% (valori letti nella tabella Base rate; il fetch ha restituito i numeri, non una frase citabile) — stato: **VERIFICATO** (2026-11-24; la citazione testuale della riga di tabella non è stata catturata)
- **HIP-3: fee share del deployer** — stessa pagina — "HIP-3 deployers can configure an additional fee share between 0-300% (0-100% for growth mode)." e "If the share is above 100%, the protocol fee is also increased to be equal to the deployer fee." — stato: **VERIFICATO** (2026-11-24)
- **Growth mode** — stessa pagina — "When a deployer activates growth mode, there is a ≥90% reduction on the all-in fees." e "the baseline all-in taker rate under growth mode will be between 0.0045%-0.009%" — stato: **VERIFICATO** (2026-11-24)
- **Tier unico per utente** — stessa pagina — "For each user, there is one fee tier across all assets, including perps, HIP-3 perps, and spot." — stato: **VERIFICATO** (2026-11-24)

### A3. Ordine minimo, tick, lot

- **Valore minimo ordine 10 USD** — https://hyperliquid.gitbook.io/hyperliquid-docs/llms-full.txt (sezione error responses; pagina singola non aperta) — "Order must have minimum value of $10." (errore `MinTradeNtl`) — stato: **VERIFICATO** (2026-11-24). La pagina contract-specifications NON indica il minimo; solo i massimi.
- **Tick/prezzo** — https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/tick-and-lot-size — "Prices can have up to 5 significant figures"; "no more than `MAX_DECIMALS - szDecimals` decimal places"; "`MAX_DECIMALS` is 6 for perps and 8 for spot"; "Integer prices are always allowed" — stato: **VERIFICATO** (2026-11-24)
- **Lot/dimensione** — stessa pagina — "Sizes are rounded to the `szDecimals` of that asset." (`szDecimals` nel `meta` dell'info endpoint) — stato: **VERIFICATO** (2026-11-24)

### A4. Info API

- **candleSnapshot** — https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint — "Only the most recent 5000 candles are available" — stato: **VERIFICATO** (2026-11-24)
- **Paginazione generale per intervallo di tempo** — stessa pagina — "Responses that take a time range will only return 500 elements or distinct blocks of data. To query larger ranges, use the last returned timestamp as the next `startTime` for pagination." — stato: **VERIFICATO** (2026-11-24)
- **fundingHistory** — https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals — parametri `type`, `coin`, `startTime` (inclusivo), `endTime` (inclusivo, default ora). La sezione NON cita un limite proprio; vale la regola generale delle 500 righe per risposta (sopra) — stato: **NON VERIFICATO** come limite specifico di fundingHistory (applicabilità della regola generale è inferenza)
- **Rate limit REST** — https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/rate-limits-and-user-limits — "REST requests share an aggregated weight limit of 1200 per minute." — stato: **VERIFICATO** (2026-11-24)
- **Pesi richieste info** — stessa pagina — peso 2 per `l2Book`, `allMids`, `clearinghouseState`, `orderStatus`, ecc.; "All other documented info requests have weight 20."; `userRole` peso 60; exchange: "1 + floor(batch_length / 40)" — stato: **VERIFICATO** (2026-11-24)
- **Limite WebSocket** — stessa pagina — "Maximum of 10 websocket connections"; "Maximum of 30 new websocket connections per minute"; "2000 messages sent to Hyperliquid per minute" — stato: **VERIFICATO** (2026-11-24)

### A5. Dati storici (S3)

- **Bucket `hyperliquid-archive`** — https://hyperliquid.gitbook.io/hyperliquid-docs/historical-data — "Historical data is uploaded to the bucket `hyperliquid-archive` approximately once a month." "There is no guarantee of timely updates and data may be missing." Contiene snapshot L2 book (`market_data`) e asset contexts (`asset_ctxs`); "No other historical data sets are provided via S3 (e.g. candles or spot asset data)." — stato: **VERIFICATO** (2026-11-24; frasi riportate dal fetch)
- **Bucket `hl-mainnet-node-data`** — stessa pagina — `node_fills_by_block` (fill via `--write-fills --batch-by-block` da nodo non-validatore), storici `node_fills` e `node_trades`, `explorer_blocks`, `replica_cmds`, `misc_events_by_block` (eventi non-trade: trasferimenti, staking, funding) — stato: **VERIFICATO** (2026-11-24)
- **Requester pays** — stessa pagina — "Note that the requester of the data must pay for transfer costs." (esempio con `--request-payer requester`; servono quindi credenziali AWS) — stato: **VERIFICATO** (2026-11-24)
- **Date di copertura** — la pagina non dichiara un intervallo; compare solo un path d'esempio con `20230916` — stato: **NON VERIFICATO** (data di inizio non indicata dalla docs; non ho listato i bucket, richiederebbe credenziali AWS)

### A6. Terms of Use e giurisdizioni

- **Pagina Terms ufficiale** — https://app.hyperliquid.xyz/terms (200 ma solo shell JavaScript, nessun testo) e https://hyperliquid.xyz/terms (403) — testo dei Terms non leggibile — stato: **NON VERIFICATO**
- **Giurisdizioni ristrette (solo documentazione GitBook, sezione Delegation program/validatori)** — https://hyperliquid.gitbook.io/hyperliquid-docs (llms-full.txt) — "You must not be from a restricted jurisdiction, which includes, but is not limited to, Ontario, the U.S., Cuba, Iran, Myanmar, North Korea, Syria, and certain Russian-occupied regions of Ukraine." Attenzione: è un requisito di eleggibilità per validatori, NON i Terms of Use del trading — stato: **VERIFICATO** come testo di quella pagina, ma **NON VERIFICATO** come regola per i trader
- **Italia/UE ristrette?** — fonti secondarie (datawallet.com, coinperps.com via ricerca web) citano USA, Ontario e paesi sanzionati; nessuna menziona l'Italia come ristretta; hanno date di versione discordanti — stato: **NON VERIFICATO** (fonti secondarie, Terms non leggibili)

## B. Binance USDⓈ-M futures

- **Funding solo con posizione aperta all'istante** — https://www.binance.com/en/support/faq/introduction-to-binance-futures-funding-rates-360033525031 — "You are only liable for funding payments in either direction if you have open positions at the pre-specified funding times." — stato: **VERIFICATO** (2026-11-24)
- **Orari** — stessa pagina — default ogni 8 ore a "00:00 (UTC), 08:00 (UTC), and 16:00 (UTC)", con tolleranza di 15 secondi — stato: **VERIFICATO** (2026-11-24)
- **Cap/floor** — stessa pagina — per la maggior parte dei contratti USDⓈ-M ±2%; per un elenco di simboli maggiori i limiti derivano dal maintenance margin ratio; Binance può "update the funding rate floor and cap" in caso di forte volatilità — stato: **VERIFICATO** (2026-11-24; riassunto del fetch, le cifre esatte per simbolo vanno rilette sulla pagina)
- **Intervalli variabili** — stessa pagina — Binance può modificare l'intervallo (es. a 1 ora se si tocca cap/floor; ritorno a 4 ore dopo 16 cicli consecutivi sotto 0,025% in valore assoluto, regole 2026) — stato: **VERIFICATO** (2026-11-24; riassunto del fetch, non una citazione verbatim)
- **B2. Binance e SEE: comunicazione ufficiale** — https://www.binance.com/en/blog/regulation/4457979419755346760 (data 2026-06-24) — "Binance has withdrawn its MiCA application in Greece and will pursue authorisation in another EU Member State." e "Some users may be impacted depending on their country and account status." — stato: **VERIFICATO** per il ritiro della domanda MiCA in Grecia. Il post parla di "EU users", non di SEE, e non dà una data del 2026-07-01.
- **Stop servizi SEE al 2026-07-01 (nuovi depositi, ordini spot, registrazioni; Earn/staking)** — fonti secondarie: financemagnates.com, cointelegraph.com, tech-insider.org (via ricerca web, non aperte per intero) — stato: **NON VERIFICATO** (nessun annuncio ufficiale Binance trovato; il trattamento dei futures per utenti SEE non è documentato nelle fonti trovate)

## C. Kraken derivati

- **C1. Funding: accrual continuo vs pagamento discreto (futures EEA)** — https://support.kraken.com/gb/articles/pnl-calculations — la pagina letta dice "Funding payments are aggregated throughout the day" e applicati una volta al giorno alle 15:00 CT, e "Funding payments are not included in your realized PnL calculation." Il testo appare riferito alla versione US; non mostra la meccanica per i perp EEA. Pagina mtf (support.mtf.kraken.com/hc/en-us/articles/360008643453): 403. Pagina funding rates kraken.com/gb/...: 404 — stato: **NON VERIFICATO** per EEA. Fonte secondaria (sintesi di ricerca web su pagine Kraken Pro): "funding payments occur every hour for UK, European, and global clients", ma non ho letto la pagina; l'esistenza di "unrealized funding" non è confermata.
- **Definizione di funding** — https://support.kraken.com/hc/articles/multi-collateral-derivatives-contracts-eea — "The funding rate is a dynamic user-to-user transfer determined by the premium of a perpetual contract" — stato: **VERIFICATO** (2026-11-24; solo la definizione, non la frequenza)
- **C2. Fee perp lowest tier (maker/taker)** — https://www.kraken.com/be/pro/fees — Tier 1 ($0+): 0,02% maker, 0,05% taker, valide per futures crypto e FX inclusi i perp (riga di tabella: "| 1 | $0+ | $0+ | — | 0.40% | 0.80% | 0.02% | 0.05% |") — stato: **VERIFICATO** (2026-11-24; è la pagina Belgio/EU, non una pagina specifica "EEA retail"). La pagina support.kraken.com/gb/articles/fees-for-derivatives-trading-eea rimanda al fee schedule e mostra solo una tabella promozionale (RWA/xStocks, 12/11/2026-10/02/2027) con gli stessi 0,02%/0,05% al Tier 1; i perp crypto "remain on the main fee schedule".
- **C3. Leva massima perp crypto EEA retail** — https://www.kraken.com/be/pro/perps/crypto-perpetuals — "EU-based clients can access up to 10x leverage on eligible pairs." e "Leverage varies by contract and region, and is subject to margin requirements." — stato: **VERIFICATO** come testo della pagina, ma **non riconciliato** con il tetto 2:1 della nota CFD (vedi D). Il tetto per retail vs professionali non è specificato; la pagina multi-collateral EEA dice "Up to 10x leverage" per il wallet — stato: **NON VERIFICATO** per "retail" in senso stretto.

## D. Regolamentazione

- **Dichiarazione ESMA del 2026-02-24 sui perpetual futures** — https://www.esma.europa.eu/node/228326 — titolo: "ESMA reminds firms of their obligations under CFD product intervention measures amid rising offerings of perpetual futures" (24/02/2026); estratto: "are likely to fall within the scope of the existing national product intervention measures on CFDs" — stato: **VERIFICATO** (2026-11-24; estratto parziale; il testo è prudente: "likely")
- **Tetto di leva 2:1 sui sottostanti crypto** — fonte secondaria: financemagnates datalab (via ricerca web); il tetto discende dalle misure nazionali di product intervention sui CFD, non da questa dichiarazione — stato: **NON VERIFICATO** (non letto su fonte ufficiale)

## Riassunto per chi decide

- Hyperliquid paga il funding **ogni ora**, con premio campionato ogni 5 s e mediato sull'ora; il tasso orario è 1/8 di quello a 8h; la componente interesse è 0,00125%/ora. (VERIFICATO)
- Cap del funding **0,5%/ora** (non 4%). Pagamento = `position_size * oracle_price * funding_rate`. (VERIFICATO)
- Per una posizione tenuta pochi minuti attraverso l'istante di funding il pagamento è la posizione all'istante di fine intervallo orario; la docs non enuncia esplicitamente "solo chi è aperto in quell'istante" (come invece fa Binance). Da confermare con test o con dati `misc_events_by_block`. (NON VERIFICATO)
- Costi di esecuzione base perp: taker **0,045%** / maker **0,015%** per lato; minimo ordine **10 USD**; l'impact notional è 20000 USDC per BTC/ETH, 6000 per gli altri. (VERIFICATO)
- Dati: candele ultime 5000 per richiesta; risposte a intervalli di tempo max 500 elementi; rate limit REST 1200 pesi/min (info "altri" peso 20). Archivio S3 (`hyperliquid-archive`: L2 book e asset contexts, aggiornamento mensile; `hl-mainnet-node-data`: fill ed eventi incl. funding) è **requester pays** (servono credenziali AWS). (VERIFICATO)
- Binance: funding solo per posizioni aperte alle 00/08/16 UTC (intervallo variabile, cap tipico ±2%). Binance ha ritirato la domanda MiCA in Grecia (2026-06-24); lo stop servizi SEE del 2026-07-01 è NON VERIFICATO.
- Kraken EEA: fee futures Tier 1 0,02%/0,05%; leva dichiarata fino a 10x sulla pagina UE; la meccanica del funding EEA e il tetto di leva per retail sono NON VERIFICATI. ESMA: i perp "likely" CFD secondo le misure nazionali.
- Accesso a Hyperliquid dall'Italia: Terms non leggibili (JS-only/403); gli USA risultano ristretti solo da fonti secondarie e dalla pagina validatori. Verificare i Terms in browser prima di operare.

### Elenco NON VERIFICATO

- Regola esplicita Hyperliquid su chi paga/riceve al momento del funding (la docs non la enuncia).
- Limite specifico di `fundingHistory` (si applica forse la regola generale delle 500 righe).
- Date di copertura degli archivi S3 Hyperliquid.
- Testo dei Terms of Use di Hyperliquid, restrizioni per Italia/UE (solo fonti secondarie: datawallet.com, coinperps.com).
- Stop servizi Binance per SEE al 2026-07-01 e trattamento dei futures (solo cointelegraph, financemagnates, tech-insider).
- Meccanica del funding Kraken Futures EEA (continuo vs discreto; pagina mtf 403, pagina funding 404).
- Leva massima Kraken per retail EEA e tetto 2:1 (financemagnates datalab, secondaria).
