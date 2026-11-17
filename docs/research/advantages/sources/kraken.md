# Kraken primary-source facts (accessed 2026-11-17)

Method: WebFetch (page loaded, but returned through a summarising model: quotes are as returned, not byte-checked) and WebSearch snippets. VERIFIED = page fetched; NOT VERIFIED = search snippet / secondary only. No login, no private endpoint. Geo-dependence: fetches came from a US-side proxy; the kraken.com pages may differ by country (an Italian view was not obtained).

## 1. Spot fees (Kraken Pro)

| fact | value | source URL | quote | status |
|---|---|---|---|---|
| Spot maker/taker by 30d volume | T1 $0 0.40/0.80; T2 $2.5K 0.30/0.60; T3 $10K 0.22/0.38; T4 $25K 0.20/0.35; T5 $50K 0.15/0.30; T6 $100K 0.12/0.25; T7 $250K 0.10/0.22; T8 $500K 0.08/0.20; T9 $1M 0.06/0.18; T10 $2.5M 0.04/0.15; T11 $5M 0.02/0.12; T12 $10M 0.00/0.10; T13 $50M 0.00/0.09; T14 $100M 0.00/0.08; T15 $250M 0.00/0.07; T16 $400M 0.00/0.06; T17 $500M 0.00/0.05 (%) | https://www.kraken.com/pro/fees | "Qualify for lower fees through your trading volume or assets held." | VERIFIED (US-side view) |
| Stablecoin/FX/pegged pairs (e.g. USDT/USD) | maker=taker 0.20 ($0), 0.16 ($50K), 0.12 ($100K), 0.08 ($250K), 0.04 ($500K), 0.02 ($1M), 0.00/0.01 ($10M), 0.00/0.001 ($100M) | https://www.kraken.com/pro/fees | "Symmetric maker and taker fees for FX, stablecoin-base and pegged-token pairs on Kraken Pro" | VERIFIED |
| USDG/USD, USDe | USDG/USD 0.00 maker / 0.01 taker at $0+ (0.001 at $100M); USDe pairs 0/0 | same | n/a (table) | VERIFIED |
| Maker rebate on crypto spot | none; lowest spot maker = 0.00% (T12+). Negative maker only on xStocks T6-T9 (-0.003% to -0.010%) | same | "A negative maker fee is a rebate paid to you." | VERIFIED |
| Selected-pair discount | 0.02% off selected spot pairs, all tiers (pairs not identified) | same | n/a | VERIFIED (vague) |
| Kraken+ (zero-fee) | 4.99/month or 49.99/year (USD/GBP/CAD/AUD/EUR/CHF); 0% fee on up to $10K/month volume; spread and card fees still apply; excess at standard fees; first month free. **Covers Kraken web/app only; Kraken Pro excluded** | https://support.kraken.com/articles/kraken-faq-subscription-service-overview | "Benefits cover Kraken web and app only" (summary: Pro, Desktop, Wallet excluded) | VERIFIED. Italy eligibility: page says "launched globally", no country list; not confirmed |

## 2. Derivatives / futures fees and maker programmes

| fact | value | source URL | quote | status |
|---|---|---|---|---|
| Main EEA crypto/FX perpetual tier table | not obtained. Both fetched EEA/global fee pages reproduce only the promo table below and say crypto/FX "remain on the main fee schedule" | https://support.kraken.com/articles/fees-for-derivatives-trading-eea | "Crypto and FX contracts will remain on the main fee schedule." | non verificato |
| Main table, search snippets only | Swedish EEA page snippet: base 0.0200% maker / 0.0500% taker; top (>=1B) -0.0050% / 0.0100%. Conflicting versions exist | https://support.kraken.com/sv/articles/fees-for-derivatives-trading-eea | n/a | NOT VERIFIED |
| Promo schedule (xStocks, indices, equities, commodities perps), 12 Nov 2026 - 10 Feb 2027 | Tier1 <$5M 0.020/0.050; T2 $5M 0.0175/0.045; T3 $10M 0.015/0.040; T4 $15M 0.0125/0.035; T5 $25M 0.010/0.030; T6 $40M 0.0075/0.0275; T7 $50M 0.005/0.025; T8 $75M 0.005/0.0225; T9 $100M 0.000/0.020; T10 $150M 0.000/0.018; T11 $250M -0.002/0.015; T12 $300M -0.0025/0.0125; Pro1 $400M -0.003/0.010; Pro2 $500M -0.0035/0.009; Pro3 $1B -0.004/0.008; Pro4 $2B -0.0045/0.007; Pro5 >$5B -0.005/0.006 (%) | https://support.kraken.com/articles/fees-for-derivatives-trading-eea | "From 12 November 2026 and run until 10 February 2027" | VERIFIED (last updated shown Oct 30 / Nov 16 2026 on two fetches) |
| Negative maker fee on derivatives | yes, in the promo table from >= $250M 30d volume; same page for crypto not seen. Irrelevant at retail volume | same | n/a | VERIFIED (promo table only) |
| Fee currency | multi-collateral: fees charged in USD; non-USD collateral converted (EUR example); spot volume discounts do not carry to derivatives | same | "fees are charged in USD" | VERIFIED |
| "Perps 0.25% open / 0.25% close" | Kraken app/web "Perps" product: fee on notional at open and close. "Currently available in certain geos." Separate from Kraken Pro futures schedule | https://www.kraken.com/features/fee-schedule | "A 0.25% fee is applied to the notional value of the trade to open the position." | VERIFIED; whether EEA/Italy gets this product: non verificato |
| Liquidity Provider Program | 5 tiers LP1-LP5, rolling 30d, spot + futures + xStocks; "up to 0.020%" rebate (blog: spot up to -0.005%, futures -0.006%, xStocks -0.020%); LP1 zero maker fee, rebates from LP2, credit line from LP3; entry via maker-share routes; thresholds only in a fee-schedule PDF; apply via form/relationship manager; no minimums on page; "Live September 1" (year not stated) | https://www.kraken.com/pro/liquidity-provider-program | "Maker rebates up to 0.020% across spot, futures and xStocks. Five tiers." | VERIFIED page; thresholds, EEA/retail eligibility: non verificato. Blog figures NOT VERIFIED (https://blog.kraken.com/product/promotions/kraken-liquidity-provider-program, snippet) |

## 3. Kraken EU derivatives (legal and risk)

| fact | value | source URL | quote | status |
|---|---|---|---|---|
| Entity | Payward Europe Digital Solutions (CY) Limited (ex I.F. Greenfields Wealth Ltd), HE 356603, Nicosia | https://support.kraken.com/articles/derivatives-eligibility-requirements-eea | "Investment services in relation to derivatives are provided by Payward Europe Digital Solutions (CY) Limited" | VERIFIED |
| CySEC licence | 342/17 | same | "authorised and regulated by the Cyprus Securities and Exchange Commission with licence number 342/17." | VERIFIED |
| Products | perpetual and fixed-maturity crypto futures, retail + institutional, EEA, launched 2025-05-20; later also stock/index/commodity perps | https://www.businesswire.com/news/home/20250520169459/en/Kraken-Launches-Europes-Largest-Regulated-Futures-Offering-Strengthening-Market-Leading-Position-in-Region | n/a (snippet) | NOT VERIFIED (press release, search snippet) |
| Access requirements | fully verified account; on-platform knowledge/experience questionnaire; TIN | derivatives-eligibility-requirements-eea (above) | "Complete an on-platform questionnaire on derivatives knowledge and experience" | VERIFIED |
| Max leverage (EEA) | set by position-size level: I 10x (IM 10%/MM 5%); II 5x (20/10); III 3.33x (30/15); IV 2x (50/25). Per-contract class/size bands are in the contract specs, not fetched. **Retail vs professional split and the crypto-perp class not stated on the page.** 2:1 ESMA-style cap NOT confirmed; page implies up to 10x at small size | https://support.kraken.com/articles/derivatives-margin-schedule-and-maximum-leverage-eea | "Kraken Derivatives reserve the right to update the margin schedule at any time without warning." | VERIFIED (schedule); retail cap on crypto perps: non verificato. Third parties say 3x-10x (NOT VERIFIED) |
| Margin close-out 50% rule | not found on Kraken pages; liquidation if wallet below requirement. MM = half of IM in schedule | same | "position(s) can be liquidated" | non verificato |
| Negative balance protection | not on eligibility page; risk-disclosure article URL guessed returned 404 | https://support.kraken.com/gb/sections/intro-to-kraken-derivatives-for-eea-clients (lists "Risk disclosure & Derivative disclaimers for EEA clients") | n/a | non verificato |
| Professional opt-up | not mentioned on eligibility page | derivatives-eligibility-requirements-eea | n/a | non verificato |
| Collateral | article "Derivatives collateral currencies for clients in the EEA" exists; URL guess 404; haircuts unknown. Fee article confirms multi-collateral (EUR example). Press: crypto holdings usable as margin | section page above | n/a | non verificato (list/haircuts) |
| Countries | page says "clients residing in the EEA", no country list; Italy not named. Spot EEA services across 30 EEA countries under MiCA (snippet) | https://financemagnates.com/cryptocurrency/kraken-launches-crypto-services-across-30-eea-countries-under-mica-license/ | n/a | NOT VERIFIED for Italy derivatives |
| API trading for EEA derivatives | Derivatives platform has REST/WebSocket/FIX, keys up to 50 per account, demo-futures.kraken.com; **no page found stating PEDSL-CY accounts may use it** | https://docs.kraken.com/exchange/guides/futures/introduction | n/a (snippet) | NOT VERIFIED for EEA: confirm in account/support |

## 4. API limits, colocation, hosting

| fact | value | source URL | quote | status |
|---|---|---|---|---|
| Spot REST counter | max/decay: Starter 15 / -0.33 s; Intermediate 20 / -0.5 s; Pro 20 / -1 s; ledger/trade-history calls cost 2, others 1; counter per API key | https://docs.kraken.com/api/docs/guides/spot-rest-ratelimits | "Each API key's counter is separate" | VERIFIED |
| Spot matching-engine order limits (REST+WS+FIX, per pair) | threshold/decay/max open orders: Starter 60 / -1 / 60; Intermediate 125 / -2.34 / 80; Pro 180 / -3.75 / 225. Add +1; cancel +8 (<5s) ... +1 (<300s); amend +1 + time part | https://docs.kraken.com/api/docs/guides/spot-ratelimits | "When the rate counter threshold is reached, the engine will generate EOrder:Rate limit exceeded rejection message." | VERIFIED |
| Futures REST | /derivatives: 500 per 10 s; /history: pool 100, refill 100 per 10 min (public endpoints not counted) | https://docs.kraken.com/api/docs/guides/futures-rate-limits | "clients can spend up to 500 every 10 seconds." | VERIFIED |
| Futures WebSocket | 100 concurrent connections; 100 requests per connection, replenishing every 1 s | same | "limits to both the number of connections a client can have open concurrently" | VERIFIED |
| FIX gateway | spot trading engine limits apply across REST/WS/FIX; Derivatives lists FIX. Retail availability: non verificato | URLs above | n/a | non verificato |
| Colocation | non verificato (not searched deeply) | - | - | non verificato |
| Data-center location of matching engines | non verificato | - | - | non verificato |

## 5. Spot margin for EEA residents

| fact | value | source URL | quote | status |
|---|---|---|---|---|
| Availability | EEA Terms (eff. 15 Dec 2025) reportedly list margin as "Part K" marked unregulated in EEA; a news item suggests margin is not offered in EEA. Conflicting. Leverage: non verificato | https://www.kraken.com/legal (not fetched; from search) | n/a | NOT VERIFIED |

## 6. Rewards / risk-free benchmark

| fact | value | source URL | quote | status |
|---|---|---|---|---|
| EEA fiat/stablecoin opt-in rewards | wound down: no new allocations after 2025-05-30, ended 2025-06-30 | https://support.kraken.com/articles/360044886311-overview-of-opt-in-rewards-on-kraken (snippet) | "Clients will not be able to manually allocate new assets to the impacted Opt-in Rewards products after May 30, 2025" | NOT VERIFIED (snippet); current EEA status non verificato |
| Non-EEA reference rate | AU page (updated 2026-07-20): USDC/USDT 3.75% flexible APR, 4.00-4.25% bonded; not applicable to Italy | https://support.kraken.com/au/articles/360044886311-overview-of-opt-in-rewards-on-kraken | n/a | NOT VERIFIED |
| Payment for order flow / referrals | not found | - | - | non verificato |

## Gaps to close next
Main crypto-perp tier table (EEA), retail leverage cap on crypto perps, negative balance protection, collateral list/haircuts, EEA API eligibility, FIX/colocation/hosting, EEA margin and rewards status.
