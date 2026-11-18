# Venues: fees, access, API limits (primary-source facts)

Accessed 2026-11-17. VERIFIED = page fetched (content passed through a page-to-text summariser, so quotes are as returned by the tool; re-read the page before relying on a number). NOT VERIFIED = search snippet / secondary only. Not legal advice. Quotes are short or paraphrased where the tool did not return verbatim text.

## A. Hyperliquid

| Fact | Value | Source URL | Quote | Status |
|---|---|---|---|---|
| Perp base tier 0 (14d weighted vol) | taker 0.045% / maker 0.015% | https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees | table row Tier 0 "0.045% / 0.015%" | VERIFIED |
| Perp tiers (taker/maker) | >5M 0.040/0.012; >25M 0.035/0.008; >100M 0.030/0.004; >500M 0.028/0.000; >2B 0.026/0.000; >7B 0.024/0.000 | same | table | VERIFIED |
| Spot tiers (taker/maker) | T0 0.070/0.040; >5M 0.060/0.030; >25M 0.050/0.020; >100M 0.040/0.010; >500M 0.035/0; >2B 0.030/0; >7B 0.025/0 | same | table | VERIFIED |
| Volume weighting | perps + 2 x spot | same | "(14d weighted volume) = (14d perps volume) + 2 * (14d spot volume)." | VERIFIED |
| Maker REBATE tiers (share of 14d weighted maker volume) | >0.5% : -0.001% ; >1.5% : -0.002% ; >3.0% : -0.003% (i.e. 0.1 / 0.2 / 0.3 bp) | same | table "Tier 1 >0.5% -0.001%" | VERIFIED |
| HYPE staking discount | >10 HYPE 5%; >100 10%; >1,000 15%; >10,000 20%; >100,000 30%; >500,000 40% | same | table | VERIFIED |
| Perp tier 0 with Diamond (40%) | 0.0270% taker / 0.0090% maker | same | table | VERIFIED |
| Referral discount | applies to first $25M volume; percentage not stated on the page (comes from `userFees` info endpoint) | same | referral discounts "apply for a user's first $25M in volume" | VERIFIED (percentage NOT on page) |
| HIP-3 fees | deployer fee share 0-300% (0-100% growth mode); above 100% protocol fee raised to equal deployer fee; growth mode cuts all-in fees >=90% | same | "If the share is above 100%, the protocol fee is also increased to be equal to the deployer fee." | VERIFIED |
| Builder codes max | 0.1% perps, 1% spot; user must approve; builder needs >=100 USDC perps account value | https://hyperliquid.gitbook.io/hyperliquid-docs/trading/builder-codes | "Builder fees charged can be at most 0.1% on perps and 1% on spot." | VERIFIED |
| REST IP limit | 1200 weight/min aggregate; exchange action weight 1+floor(batch/40); info weight 2 (l2Book, allMids, clearinghouseState, orderStatus), 20 (most others), 60 (userRole) | https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/rate-limits-and-user-limits | "REST requests share an aggregated weight limit of 1200 per minute." | VERIFIED |
| Address-based limit | 1 request per 1 USDC traded cumulatively; initial buffer 10,000; when limited 1 request / 10 s; applies to actions only | same | "1 request per 1 USDC traded cumulatively since address inception." | VERIFIED |
| Open orders | default 1,000, +1 per 5M USDC volume, cap 5,000 | same | page text | VERIFIED |
| WebSocket limits | 10 connections; 30 new conn/min; 1,000 subscriptions; 2,000 msgs/min; 100 inflight posts | same | page text | VERIFIED |
| Latency | median 0.2 s, p99 0.9 s end-to-end "from a geographically co-located client"; block time NOT stated; one-block finality | https://hyperliquid.gitbook.io/hyperliquid-docs/llms-full.txt (first 100k chars only) | "end-to-end latency has a median 0.2 seconds and 99th percentile 0.9 seconds." | VERIFIED (partial; Tokyo/API hosting NOT found in the part read) |
| Non-validating node requirements | not found; Nodes docs page only points to GitHub repo hyperliquid-dex/node | https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/nodes | - | NOT VERIFIED |
| Terms of Use text | official page (app.hyperliquid.xyz/terms) is JS-rendered, not retrievable; gitbook legal page 404 | https://app.hyperliquid.xyz/terms | - | NOT VERIFIED |
| Restricted jurisdictions | secondary: s.1.5 lists US, Ontario, sanctioned jurisdictions; no EU/EEA/Italy listed in the Jan-2025 version; s.1.6 puts compliance with local derivatives rules on the user; one source claims a 15 Jun 2026 update (unchecked) | https://fintelegram.com/perps-at-the-eu-perimeter-when-permissionless-meets-mifid-ii/ ; https://www.datawallet.com/it/crypto/hyperliquid-supported-and-restricted-countries | (paraphrase; no verbatim clause obtained) | NOT VERIFIED |
| MiCA statement in ToS | none found | - | - | NOT VERIFIED |
| Funding | paid hourly; F = avg premium + clamp(interest - premium, -0.0005, 0.0005) as 8h rate, hourly payment = 1/8; premium sampled every 5 s; cap 0.5%/hour | https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding | "Funding on Hyperliquid is capped at 0.5%/hour." | VERIFIED |

## B. Lighter

| Fact | Value | Source URL | Quote | Status |
|---|---|---|---|---|
| Standard account fees | zero maker and taker on regular perp and spot orders; TWAP/advanced orders and RFQ 1 bp | https://docs.lighter.xyz/trading/trading-fees | "Standard Accounts pay no maker or taker fees on regular orders." | VERIFIED |
| Standard account latency | taker 300 ms, maker 0 ms, cancel/modify 300 ms | same | (table) | VERIFIED |
| Premium account | maker 0.0040% / taker 0.0280% at 0 LIT staked; down to 0.0028% / 0.0196% at 500k LIT; taker latency 140 ms; Post Only and cancels no added latency | same | "all order cancelations and Post Only order placements are not subject to any additional latency." | VERIFIED |
| Plus account | 0.5 bp maker and taker; taker 300 ms, cancel 300 ms, maker 0 ms | same | (table) | VERIFIED |
| Terms / restricted jurisdictions | no legal/terms page in docs index (llms.txt); search found nothing | https://docs.lighter.xyz/llms.txt | - | NOT VERIFIED |

## C. Other perp venues

| Venue / fact | Value | Source URL | Quote | Status |
|---|---|---|---|---|
| OKX EEA X-Perps: entity/regulator | OKX Europe Markets Ltd, Malta MFSA (Investment Services Act); available to retail and institutional in EEA after appropriateness assessment; structured as 5-year-expiry futures | https://www.okx.com/en-eu/x-perps ; https://www.fintechfutures.com/press-releases/okx-launches-x-perps-in-europe-mifid-regulated-crypto-derivatives-with-up-to-10x-leverage | page names "Malta Financial Services Authority" | VERIFIED (entity/regulator), Italy-specific availability NOT VERIFIED |
| OKX X-Perps leverage and fees | up to 10x; standard 2 bps maker / 5 bps taker, lower with monthly volume/VIP; no maker rebate seen | https://www.okx.com/en-eu/x-perps | "Standard accounts start at 2 bps maker and 5 bps taker" (tool paraphrase) | VERIFIED |
| Bybit EU | Bybit EU GmbH MiCA authorisation (Austria FMA, May 2025); bybit.eu appears spot + margin only, no perps (MiFID II licence pursued); EEA users migrated from 1 Jul 2026; perp fee figures (0.02/0.055) refer to global platform | https://cointelegraph.com/news/bybit-secures-mica-license-establishes-eu-hq-in-vienna ; https://wherelegalcrypto.pages.dev/exchanges/bybit/review/ | n/a | NOT VERIFIED (secondary) |
| Coinbase EU futures | perpetual-style futures (5-year expiry, hourly funding) launched 9 Mar 2026 in 26 European countries via Coinbase Advanced; leverage up to 10x select, else 5x; fees "start at 0.02%" per contract plus third-party costs; entity reported CBFSE (CySEC) or MiFID entity (conflict); Italy listed by one explainer only | https://www.theblock.co/news/markets/2026-03-09-coinbase-opens-crypto-futures-trading-europe-392797 ; https://help.coinbase.com/en/coinbase/derivatives/global-derivatives-get-started | n/a | NOT VERIFIED (search snippets) |
| Deribit fees | conflicting: Deribit page (14 Oct 2026 "New Fee Tier on Perpetuals and Futures") and a snippet give standard perp 1.5 bp maker / 3.5 bp taker from 1 Aug 2026 (rebates only VIP4 -0.2 bp, VIP5 -0.3 bp); older third-party: 0 maker / 5 bp taker. Headline "0 bps Maker Fees on Linear Daily Options" (2 Nov 2026) | https://insights.deribit.com/?p=116325 ; https://www.coinperps.com/exchanges/deribit | headline only | NOT VERIFIED (fee article not opened) |
| Deribit access for EEA retail | now "Deribit by Coinbase"; EEA retail eligibility not confirmed | https://www.deribit.com/kb/fees | "Crypto Futures and Options Exchange - Deribit by Coinbase" | NOT VERIFIED |
| dYdX v4 fees | 30d vol: <1M 5.0 taker / 1.0 maker bp; >=1M 4.5/1.0; >=5M 4.0/0.5; >=25M 3.5/0; >=50M 3.0/0; >=100M 2.5/-0.7; >=200M 2.5/-1.1 (rebates not subject to staking discount; governance can change) | https://docs.dydx.xyz/concepts/trading/rewards | table "Tier 6 >=$100M -0.7" | VERIFIED |
| dYdX restricted jurisdictions | not retrieved | - | - | NOT VERIFIED |
| Drift (docs now redirect to docs.velocity.exchange) | page is "Velocity Protocol"; perps: taker 6 bp at <5M 30d vol falling to 2 bp >200M; flat maker REBATE 0.25 bp all tiers (post-only); spot no fees. Page does not mention Drift, so identity with Drift NOT confirmed. Jurisdictions not retrieved | https://docs.velocity.exchange/trading/trading-fees | "Maker: receives a 0.25 bps rebate" (tool paraphrase) | VERIFIED (page), identity/jurisdiction NOT VERIFIED |
| Bitget EU, Paradex, Aevo, GMX | not fetched (time budget) | - | - | NOT VERIFIED |

## D. Binance

| Fact | Value | Source URL | Quote | Status |
|---|---|---|---|---|
| Italy / EEA status 2026 | press release (competitor CheckSig, 25 Jun 2026): Binance Italy emailed clients 24 Jun; no MiCAR licence by 30 Jun 2026; from 1 Jul no crypto services in Italy/EU, only orderly closing of positions | https://www.checksig.com/our-news/2026-06-25-binance-stop-europa.pdf | "Né Binance Italy né altre entità del gruppo Binance otterranno una licenza MiCAR entro il 30 giugno 2026" | VERIFIED (document), claim not independently verified; no Binance/CONSOB/ESMA primary source |
| Binance derivatives in Italy | futures/derivatives wound down in Italy since 2022 (secondary) | https://blockworks.co/news/binance-gains-regulatory-approval-in-italy | n/a | NOT VERIFIED |
| Spot fee 0.1% / BNB discount | not fetched | - | - | NOT VERIFIED |
| Announcement WebSocket base URL | wss://api.binance.com/sapi/wss | https://developers.binance.com/en/docs/products/announcements/general-info | base endpoint as given | VERIFIED |
| Auth required | yes: API key in header `X-MBX-APIKEY`, plus `signature` (HMAC-SHA256 of sorted params), `timestamp`, optional `recvWindow` (max 60000) | same | "valid API key is required" (tool paraphrase) | VERIFIED |
| Topic name `com_announcement_en` | page only uses placeholder `topic1\|topic2`; the specific topic NOT confirmed there | same | - | NOT VERIFIED |
| Connection limits | 5 msgs/s; ping every 30 s; connection max 24 h; repeated disconnects may mean IP block | same | page text | VERIFIED |

## Gaps to close before relying on this
- Hyperliquid and Lighter ToS text (JS-rendered / not found); Binance topic name and spot fees; Bitget EU, Paradex, Aevo, GMX; dYdX and Drift/Velocity jurisdictions; Coinbase and Deribit primary fee/eligibility pages.
