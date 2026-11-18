# Infrastructure, data and IBKR costs (primary-source pass)

Accessed 2026-11-17. Status: VERIFIED = page fetched by WebFetch in this session; NOT VERIFIED = search snippet or secondary source only.
Many official pages (IBKR, wondernetwork, Hetzner docs) returned HTTP 403/404/503 to the fetcher, so most IBKR and exchange facts are NOT VERIFIED. Nothing below is guessed; a blank means "not found".
Quotes are from tool output (fetch summaries or snippets), not full-page copies.

## 1. VPS / cloud

| Fact | Value | Source | Quote | Status |
|---|---|---|---|---|
| Hetzner Cloud, entry shared plan | "From 5.49 EUR/month" (Regular Performance), excl. VAT; vCPU/RAM not shown on page | https://www.hetzner.com/cloud/ | "Regular Performance ... From 5.49 EUR ... Shared" (fetch table) | VERIFIED (price only) |
| Hetzner Cost-Optimized | from 5.99 EUR/month, flagged "currently unavailable" | https://www.hetzner.com/cloud/ | "Cost-Optimized ... From 5.99 ... Shared (currently unavailable)" | VERIFIED |
| Hetzner General Purpose (dedicated vCPU) | from 36.99 EUR/month | https://www.hetzner.com/cloud/ | "General Purpose ... From 36.99 ... Dedicated vCPUs" | VERIFIED |
| Hetzner locations | Germany, Finland, Singapore, USA | https://www.hetzner.com/cloud/ | "available to you in Germany, Finland, Singapore, and the USA." | VERIFIED |
| Hetzner 2026 price rises | Adjustment for new orders / rescales from 2026-06-15; secondary sites say CPX22 7.99 -> 19.49 EUR, CX23 3.99 -> 5.49 EUR | https://docs.hetzner.com/general/infrastructure-and-availability/price-adjustment/ (fetch 404; snippet only) | "applies to new orders and cloud rescales from June 15, 2026" (search summary) | NOT VERIFIED |
| Hetzner plan with >=2 vCPU/4 GB (CX23/CX33 class) exact price | not confirmed from official page | - | - | NOT VERIFIED |
| AWS Lightsail 2 vCPU / 4 GB | ~20-24 USD/month (secondary); AWS German page said 44 USD for 4GB/2vCPU; region-specific (Tokyo/Frankfurt/London) prices not found | https://aws.amazon.com/lightsail/pricing/ (not fetched) | "Medium | $24.00 | $20.00 | 2 | 4 GB | 80 GB | 4 TB" (third-party) | NOT VERIFIED |
| AWS EC2 Tokyo / Frankfurt / London, Vultr Tokyo, OVH | not retrieved (time) | - | - | NOT FOUND |

## 2. Exchange matching-engine location

No official statement was found for any exchange. All entries are secondary.

| Fact | Value | Source | Quote | Status |
|---|---|---|---|---|
| Binance | AWS ap-northeast-1 (Tokyo) claimed by several secondary sources; one blog says USDT-M engine is us-east-1 (conflict). No official colocation programme found | https://www.mexc.com/news/991805 ; https://nikhilpadala-site.pages.dev/blog/exchange-co-location-cloud | "Binance, KuCoin and Hyperliquid rely heavily on AWS Tokyo" (summary) | NOT VERIFIED |
| Hyperliquid validators | 24 validators, ap-northeast-1 Tokyo (AZ1/AZ2/AZ4 probed by Glassnode) | https://hyperlatency.glassnode.com/ | "direct TCP latency to Hyperliquid validator nodes in Tokyo (AZ1, AZ2, AZ4)" (snippet) | NOT VERIFIED (snippet of primary monitor) |
| Hyperliquid order-to-fill | median 884 ms from AWS Tokyo, 120 samples, March 2026 | https://hyperlatency.glassnode.com/fill-latency | "median of 884 ms from AWS Tokyo" (summary) | NOT VERIFIED |
| BitMEX | moved AWS Dublin -> Tokyo Aug 2025 | secondary news | "relocated ... from AWS Dublin to Tokyo in August 2025" | NOT VERIFIED |
| Glassnode caveat | CEX probes measure endpoint distance, not matching engine; OKX WebSocket behind Cloudflare | https://latency.glassnode.com/cex/about | "can't see the real distance to a matching engine" (summary) | NOT VERIFIED |
| Bybit, OKX, Kraken (spot/futures), Coinbase (us-east-1), Deribit (LD4) | no source found in this pass | - | - | NOT FOUND |
| Retail colocation / low-latency programmes | none found; WhiteBIT docs have a colocation page (not read) | https://docs.whitebit.com/colocation | - | NOT VERIFIED |

## 3. RTT

| Fact | Value | Source | Quote | Status |
|---|---|---|---|---|
| AWS eu-south-1 (Milan) <-> ap-northeast-1 (Tokyo) | 217.52 ms (another snippet: 218.52 ms); measurement date not stated | https://www.economize.cloud/resources/aws/latency/eu-south-1-vs-ap-northeast-1/ | "eu-south-1 to ap-northeast-1: 217.52 ms" (fetch) | VERIFIED (secondary aggregator; inter-region cloud, not home line) |
| AWS Milan <-> Frankfurt | 12.38 ms | same site, eu-south-1 page | "eu-central-1 (Frankfurt): 12.38 ms" | VERIFIED (secondary) |
| AWS Milan <-> Zurich / Paris | 6.03 ms / 20.79 ms | same | - | VERIFIED (secondary) |
| Milan/Rome <-> London, Amsterdam, Virginia, Singapore; wondernetwork | not obtained (wondernetwork 503; no Milan-Tokyo page found) | https://wondernetwork.com/pings | - | NOT FOUND |

Note: home-connection RTT adds last-mile (typically several ms) to cloud-to-cloud figures; not measured here.

## 4. Data vendors and news

| Fact | Value | Source | Quote | Status |
|---|---|---|---|---|
| Tardis.dev plans, per month | Academic / Solo / Professional / Business: Perpetuals 350/700/1000/3000 USD; Options same; Spot 450/900/1350/3500; Derivatives 450/900/1350/3500; All Exchanges 650/1200/2200/6000 | https://tardis.dev/#pricing | table in fetch (page gave no per-exchange prices); "quarterly or yearly billing only" flagged on 350 and 450 cells | VERIFIED |
| Tree of Alpha / Tree News | SPROUT 500 USD/month (1150+ sources, 2300+ Twitter accounts); SAPLING 2500 USD/month; official site/pricing page not found | https://web-5gv.pages.dev/resources/tree-of-alpha (third-party) | "$500 per month tier called SPROUT" (summary) | NOT VERIFIED |
| CoinAPI, Kaiko, Amberdata, CCData, Phoenix News, Benzinga/Alpaca, Dune, Hypurrscan | not retrieved | - | - | NOT FOUND |
| Binance public data | free (data.binance.vision) - already used in this repo (see CLAUDE.md); price/terms page not re-fetched today | https://data.binance.vision | - | NOT VERIFIED today |

## 5. Interactive Brokers (Ireland)

All official IBKR pages returned HTTP 403 to the fetcher.

| Fact | Value | Source | Quote | Status |
|---|---|---|---|---|
| MBT commission (IBKR Ireland) | USD 0.85/contract up to 1,000/month; 0.71 for 1,001-10,000; 0.57 for 10,001-20,000; 0.43 above; exchange/regulatory fees extra. UK page shows 2.25 (different schedule) | https://interactivebrokers.ie/en/pricing/commissions-futures.php (403) | "USD 0.85/contract for up to 1,000 contracts a month" (search summary) | NOT VERIFIED |
| Micro Ether, MES, fixed vs tiered, minimums | not obtained | - | - | NOT FOUND |
| Market data, non-pro | US Securities Snapshot and Futures Value Bundle 10.00 USD/month, commissions waiver threshold 30 USD; CME real-time non-pro price not found | https://gdcdyn.interactivebrokers.com/en/index.php?f=14193 | "$10.00 per month, with a commissions waiver threshold of $30.00" (summary) | NOT VERIFIED |
| Crypto for EEA retail | IBKR Ireland launched 2026-03-31; ~11 coins (BTC, ETH, SOL, XRP...); Zero Hash infrastructure (Paxos for US/UK); fees reported 0.12-0.18%, plus 0.30% conversion fee (min 1 USD) on some flows | https://www.theblock.co/news/business/2026-03-31-interactive-brokers-launches-crypto-trading-in-eea-including-btc-eth-sol-and-xrp-395885 | "Trading and custody infrastructure is provided by Zero Hash" (snippet) | NOT VERIFIED |
| EUR margin | Tier 1 (up to EUR 90,000): BM + 1.5%; snapshots show 3.309%-4.034%, undated; floor 0.75% in some tiers | https://www.interactivebrokers.com/en/trading/margin-rates.php | "EUR 0 <= 90,000 3.309% (BM + 1.5%)" (snippet) | NOT VERIFIED |
| Account minimums, inactivity fees, TWS/Client Portal API, BTC futures options | not retrieved | - | - | NOT FOUND |

## 6. Benchmarks

| Fact | Value | Source | Quote | Status |
|---|---|---|---|---|
| US 13-week bill, 2026-11-16 | 4.26% coupon equivalent (bank discount 4.16%) | https://home.treasury.gov/resource-center/data-chart-center/interest-rates/TextView?type=daily_treasury_bill_rates&field_tdr_date_value_month=202611 | "latest 13-week bill rate ... is 4.26% ... on Monday, November 16, 2026" (fetch) | VERIFIED |
| EUR short rate EUR STR | 2.442% on 2026-11-10 (Bank of Finland page, 24h delay); ECB deposit rate 2.50% from 2026-09-16 (per same page) | https://www.suomenpankki.fi/en/Statistics/interest-rates/ | "2.442% for 10 November" (summary) | NOT VERIFIED |
| Kraken EU USDC earn | Stablecoin Rewards for USDC listed only for US/Canada/Australia/UK, not EEA; DeFi Earn USDC vaults available in EEA (5-8% target, Jan 2026, not a current rate) | https://support.kraken.com/articles/usdg-rewards ; https://sentora.com/research/articles/kraken-launches-defi-earn | "USDC rewards are available where Kraken serves clients in the US, Canada, Australia and United Kingdom" (summary) | NOT VERIFIED |

Consistency flag for the memo: the USD bill (4.26%) is about 1.8 points above the EUR deposit/EUR STR (~2.4-2.5%) as reported; the EUR STR figure is secondary.
