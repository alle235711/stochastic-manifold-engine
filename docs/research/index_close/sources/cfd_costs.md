# S&P 500 index CFD: retail (EEA/Italy) costs  (accessed 2026-11-23)

> Written by a Sonnet subagent of the S3 session (2026-11-23/24) and reread by the main session; every fact carries its own VERIFIED / NOT VERIFIED mark. Not edited except for removing local scratch paths.
Raw page dumps: (local scratch folder of the session, not committed)
bp conversion at 6000 pts: 1 point = 1.667 bp. Status: V = read on primary page by me; NV = not verified (search snippet / memory).

## 1. Interactive Brokers Ireland, IBUS500 (CBI regulated)
- Commission: "IBUS500 | Per Trade Fee 0.005% | Minimum per Order USD 1.00" (Index and Oil CFDs, fixed). Example on the page: "1 IBUS30 Contract with Trade Value USD 25,000 = USD 1.25". At 6000 pts x multiplier 1 = USD 6000 per CFD -> 0.005% = USD 0.30, so the USD 1 minimum binds for 1 unit (1.67 bp of notional); per round trip 2 x USD 1.00 min (or 1.0 bp at >=USD 20k notional per side). V. https://www.interactivebrokers.ie/en/pricing/commissions-cfd-index.php
- Spread (text): "Index and Crude Oil CFD quotes show spreads and ticks that reflect those of the underlying future, plus an additional spread added by our liquidity provider ... IBKR charges a commission rather than further widening the spread." Number of the extra spread: NOT published. V (text) / spread size NOT DETERMINABLE. https://www.interactivebrokers.ie/en/trading/products-cfds.php
  Pessimistic assumption for study: ES tick = 0.25 pt (0.42 bp) + unknown LP add-on; not a published number.
- Underlying: quotes "reflect those of the underlying future" => futures-derived price, no expiry ("Unlike the related futures, Index CFDs do not expire"). Cash vs futures basis handling not stated on the pages I could read. V (partial).
- Financing: "Overnight financing rates for equity index CFDs ... are just benchmark +/-1.5%"; table (USD): long 5.38% / short 2.38% "(BM +/- 1.5%)", "Index CFD interest is charged at a uniform rate of BM +/- 1.5% regardless of balance"; NOTE: "An additional spread of 1% will be added to the rates below for clients classified as retail clients under MIFID." (ambiguous whether table rates already include it: treat retail long as up to BM+2.5%). Formula: "Contract Interest = I x UPV x N/360 (365 for GBP)"; UPV = daily settlement price x contracts; "calculated daily on all open CFD positions held at the close of the trading session". Implied USD BM = 3.88%. V. https://www.interactivebrokers.ie/en/trading/ibkr-index-cfds.php
- Leverage/margin: "Index CFDs are margined at the same low rates as the related future, adjusted for contract size. Retail clients are subject to minimum regulatory margins set by the CBI." Exact IBUS500 % and trading hours: pages are JS-rendered, NOT obtained. Search snippet (NV): hours liquid 09:30-16:00 ET, total ~ 18:00-17:00 ET (nearly 23h); IB UK FAQ says min margin 5% (NV). Page also: "58.9% of retail investor accounts lose money when trading CFDs with IBKR". The product KID (https://www.interactivebrokers.ie/cstoolsws/ibgroup.custops.priips/index?symbol=IBUS500&exchange=SMART&isin=&lang=en&ib_entity=IB-IE) loads via JS; not read.

## 2. Dukascopy Bank SA, USA500.IDX/USD
- Instrument exists (tick/min step 0.01 USD, "US 500 Index"): V. https://www.dukascopy.com/swiss/english/cfd/range-of-markets/
- Commission/spread: not on static pages (widgets are JS). NOT DETERMINABLE here. Swap-free accounts pay extra "USD 7.5 per 1 million USD for ... CFDs" (V, overnight-policy page).
- Max exposure USA500.IDX/USD = 1'000 contracts (V, margin-requirements page).
- Leverage: "By default the initial leverage for regular trading hours is set to 1:100 ... up to 1:200 by request"; "several instruments have higher margin requirements (lower leverage). See the widget" (widget not rendered). Margin call at use of leverage >100%, cut-off >=200%. This is the Swiss bank (non-EEA terms), not an ESMA-capped retail offer. V. https://www.dukascopy.com/swiss/english/cfd/margin-requirements/
- Financing: rollover at "21:00/22:00 GMT, depending on US daylight saving"; "the existing position is closed at the settlement price and simultaneously reopened ... adjusted by the applicable overnight adjustment in pips"; based on central bank rates (USD: Federal Funds Target Rate) plus "its own carry costs"; per-instrument table not rendered. V. https://www.dukascopy.com/swiss/english/cfd/cfd-overnight-policy/
- Hours: not found in static text; page says "Trading Breaks Calendar shows special trading hours schedule in GMT". NV for exact hours.
- Historical data time zone: not stated on the page text I could fetch (marketwatch/historical is JS). Only "...schedule in GMT" for trading breaks. Datafeed time zone NOT VERIFIED (memory: UTC/GMT; the datafeed.dukascopy.com bi5 files are UTC-based with month 0-indexed: NV).
- Terms of use (https://www.dukascopy.com/swiss/english/legal-pages/terms-of-use/, V) govern the WEBSITE (does not name datafeed.dukascopy.com): "you agree to use the WEBSITE solely for your own non-commercial use and benefit, and not for resale or other transfer ... to, or use by or for the benefit of, any other person"; "The WEBSITE and the information contained therein may not be used to construct a database of any kind. Nor may the WEBSITE be stored ... in databases"; also bans using "any ... algorithm, process or methodology to access, acquire, copy, or monitor any portion of the WEBSITE, any data or content ... without the prior express written consent of DUKASCOPY". Implication: bulk scraping of datafeed.dukascopy.com is plausibly restricted; redistribution forbidden. (Legal reading is mine, not advice.) The historical page itself says the Historical Data Export tool is "free" (V).

## 3. IG (EU entity pages: ig.com/ie)
- IE charges page (V): "Overnight funding is the charge you pay for keeping cash CFD positions open past 11pm (CET) time"; futures: "no overnight funding ... cost ... built into the spread". Formula (en page, V): "our funding fee is comprised of our admin fee plus or minus the relevant interbank rate for the currency" (long pays rate+admin, short receives rate-admin). https://www.ig.com/ie/charges ; https://www.ig.com/en/charges
- US 500 spread numbers are NOT on the IE page (only weekly options "US 500 0.6-1.4"). The only index product table I could read is IG's UAE (non-EU) page https://www.ig.com/en-ae_help-and-support/en/articles/597590-what-are-ig-s-indices-cfd-product-details (V, other entity, may differ): US 500 cash, "24 hours" (UK time), spread 0.4 pt (14:30-21:00 UK), 1.5 pt (22:00-23:00 UK), 0.7 pt "all other times"; admin fee column 0.45%; retail margin 5%. => 0.4 pt = 0.67 bp; 0.7 pt = 1.17 bp; 1.5 pt = 2.5 bp. Column alignment of the scraped table is inferred. "Our cash index CFDs ... aim to replicate the cash price of the underlying index" (cash, not futures).
- IE spread for retail Italy: NOT VERIFIED. IG UK charges "S&P 500 0.4" is minimum only (search snippet, NV).

## 4. XTB (xtb.com/en)
- US500: "Margin 5% | Leverage 20 | Commission - | Market hours 12:00 am - 11:00 pm" (no time zone stated). V. https://www.xtb.com/en/indices/us500
- "The US500 is a derivative instrument based on the futures contracts of the S&P 500 index" and "can be traded almost 24 hours a day during weekdays" (int page, V). https://www.xtb.com/int/indices/us500
- Spread and swap: not on the page (live in platform/spec table). BrokerChooser avg 0.4 pt (third party, NV).

## 5. Second brokers: not covered (time). 

## 6. ESMA / regulators (V; ESMA 2018 press release text)
- Leverage: "Leverage limits on the opening of a position by a retail client from 30:1 to 2:1 ...: 30:1 for major currency pairs; 20:1 for non-major currency pairs, gold and major indices; 10:1 for commodities ... and non-major equity indices". => 5% initial margin on S&P 500.
- "A margin close out rule on a per account basis ... (at 50% of minimum required margin)" (the info doc says "50% of minimum initial required margin": close out when equity < 50% of the initial margin of open positions).
- "Negative balance protection on a per account basis. This will provide an overall guaranteed limit on retail client losses".
- Temporary EU measure (from 1 Aug 2018) later replaced by permanent national measures mirroring it; ESMA statement 24 Feb 2026: "...permanent national product intervention measures mirroring the ESMA temporary measures" (V). CONSOB/CBI national texts not fetched.
- URLs: https://www.esma.europa.eu/press-news/esma-news/esma-adopts-final-product-intervention-measures-cfds-and-binary-options ; https://www.esma.europa.eu/sites/default/files/library/esma35-43-1000_additional_information_on_the_agreed_product_intervention_measures_relating_to_contracts_for_differences_and_binary_options.pdf ; https://www.esma.europa.eu/sites/default/files/2026-02/ESMA35-243228190-8024_-_Public_statement_on_derivatives_in_scope_of_the_CFD_product_intervention_measures.pdf

## Summary table
| Broker | Instrument | Commission | Spread pts / bp@6000 | Hours (TZ) | Financing | Leverage | Status | URL |
|---|---|---|---|---|---|---|---|---|
| IBKR Ireland | IBUS500 | 0.005%, min USD 1 per order | ES-future spread + undisclosed LP add-on (n/a) | ~23h, NV | USD BM+1.5% long (5.38%) / BM-1.5% (2.38%) short, +1% retail note; UPV x N/360 | CBI/ESMA 20:1 (5%) | commission/financing V, spread/hours/margin NV | ie/en/pricing/commissions-cfd-index.php ; ie/en/trading/ibkr-index-cfds.php |
| Dukascopy Bank | USA500.IDX/USD | not found | not found | GMT breaks; NV | rollover 21/22 GMT, Fed funds based + own carry | 1:100 default (Swiss) | partial V | dukascopy.com/swiss/english/cfd/... |
| IG (UAE page, EU n/a) | US 500 cash | none (spread) | 0.4 / 0.67 bp (14:30-21:00 UK); 0.7 / 1.17 bp other; 1.5 / 2.5 bp 22-23 UK | 24h UK time | admin fee 0.45% +/- interbank, cut 23:00 CET (IE) | retail 5% | V (other entity) | ig.com/en-ae_help-and-support/en/articles/597590 |
| XTB | US500 | none | not published on page (3rd party 0.4) | 00:00-23:00 (TZ n/a) | swap in platform | 20x, 5% | partial V | xtb.com/en/indices/us500 |
| ESMA | major indices | - | - | - | - | 20:1, close-out 50%, NBP | V | esma.europa.eu |

Pessimistic study guidance: spread ~1-2.5 bp per side-trip equivalent for IG-type pricing plus commission ~1.7 bp (IBKR, 1 unit) or lower; financing long ~ 5-6%/yr = ~1.5 bp per night (x3 weekends). Nothing here shows quoted spreads out of US hours beyond IG's 1.5 pt window.
