# Hyperliquid: verified documentation facts (Track B HL-01)

Access date of every item: **2026-11-28**. Method: official GitBook Markdown mirror (`https://hyperliquid.gitbook.io/hyperliquid-docs/llms-full.txt`, 544,491 bytes, grepped; page names below are the section titles in that file) plus a few metadata-only requests (`meta`, `perpDexs`, response headers). No account, no keys, no market data read. Status: VERIFICATO = quote read in this session; NON VERIFICATO = inferred / secondary / unreadable; NON TROVATO = searched, absent.

Base docs URL: `https://hyperliquid.gitbook.io/hyperliquid-docs/`. Page paths in the tables are the GitBook section titles of `llms-full.txt` turned into likely URL slugs; only `.../trading/funding`, `.../trading/fees`, `.../historical-data`, `.../for-developers/nodes/foundation-non-validating-node(.md)` and `.../llms-full.txt` were fetched directly by URL, the others should be located by section title.

## 1. Fees

| # | Fact | URL | Verbatim quote | Status |
|---|------|-----|----------------|--------|
| 1.1 | Fee tier definition: rolling 14-day volume, assessed daily UTC | `trading/fees` | "Fees are based on your rolling 14 day volume and are assessed at the end of each day in UTC." | VERIFICATO |
| 1.2 | Tier volume is weighted: spot counts double; perps and spot are summed | `trading/fees` | "`(14d weighted volume) = (14d perps volume) + 2 * (14d spot volume)`" | VERIFICATO |
| 1.3 | Is maker volume weighted? In the *fee tier* volume, no: maker and taker volume both count (the page names no distinction). The word "weighted" refers to the spot x2 rule. The rebate tiers (1.8) use "14d weighted maker volume". | `trading/fees` | (see 1.2, 1.8) | VERIFICATO for the formula; the statement "maker and taker count alike" is an inference (NON VERIFICATO as explicit text) |
| 1.4 | Perp tier 0 (base rate): taker 0.045%, maker 0.015% | `trading/fees` | table row `\| 0 \| \| 0.045% \| 0.015% \|` | VERIFICATO |
| 1.5 | Full perp table, base rate taker/maker: T1 >5M 0.040/0.012; T2 >25M 0.035/0.008; T3 >100M 0.030/0.004; T4 >500M 0.028/0.000; T5 >2B 0.026/0.000; T6 >7B 0.024/0.000 (all %) | `trading/fees` | "\| 1 \| >5M \| 0.040% \| 0.012% \|" ... "\| 6 \| >7B \| 0.024% \| 0.000% \|" | VERIFICATO |
| 1.6 | Spot tier 0: taker 0.070%, maker 0.040%. Spot tiers: T1 >5M 0.060/0.030; T2 >25M 0.050/0.020; T3 >100M 0.040/0.010; T4 >500M 0.035/0.000; T5 >2B 0.030/0.000; T6 >7B 0.025/0.000 | `trading/fees` | "\| 0 \| \| 0.070% \| 0.040% \|" | VERIFICATO |
| 1.7 | Staking discount tiers (HYPE staked -> discount): Wood >10 5%; Bronze >100 10%; Silver >1,000 15%; Gold >10,000 20%; Platinum >100,000 30%; Diamond >500,000 40%. Example tier-0 perp with Diamond: taker 0.0270%, maker 0.0090% | `trading/fees` | "\| Diamond \| >500,000 \| 40% \|" | VERIFICATO |
| 1.8 | Maker rebate tiers: share of 14d weighted maker volume >0.5% -> -0.001%; >1.5% -> -0.002%; >3.0% -> -0.003%. Denominator of the percentage is not stated on the page | `trading/fees` | "\| 1 \| >0.5% \| -0.001% \|", "\| 3 \| >3.0% \| -0.003% \|"; "Maker rebates are paid out continuously on each trade directly to the trading wallet." | VERIFICATO (numbers); denominator NON VERIFICATO (presumably share of total platform maker volume) |
| 1.9 | Referral discount for the referee: 4% off fees, first $25M of volume. Referrer earns 10% of referred fees (needs $10,000 own volume to create a code), rewards for the referred user's first $1B of volume. Discounts do not apply to vaults / sub-accounts | `referrals` and `trading/fees` | "Using a referral code will give you a 4% discount on your fees for your first $25M in volume."; "You will receive 10% of referred users' fees"; "referral discounts apply for a user's first $25M in volume" | VERIFICATO. Duration = volume-capped ($25M), no time limit stated |
| 1.10 | One fee tier across perps, HIP-3 perps, spot; sub-account volume counts toward the master | `trading/fees` | "For each user, there is one fee tier across all assets, including perps, HIP-3 perps, and spot." / "Sub-account volume counts toward the master account and all sub-accounts share the same fee tier." | VERIFICATO |
| 1.11 | HIP-3 differences: deployer fee scale; maker fee multiplier `scaleIfHip3 = deployerFeeScale<1 ? deployerFeeScale+1 : deployerFeeScale*2` applied to taker and (if positive) maker fee; deployer may configure share 0-300% (0-100% growth mode); growth mode: >=90% reduction in all-in fees, rebates, volume contribution and L1 rate-limit contribution | `trading/fees` | "HIP-3 deployers can configure an additional fee share between 0-300% (0-100% for growth mode). If the share is above 100%, the protocol fee is also increased to be equal to the deployer fee."; "there is a ≥90% reduction on the all-in fees"; "the baseline all-in taker rate under growth mode will be between 0.0045%-0.009%" | VERIFICATO |
| 1.12 | Referral discount applied only to positive maker fee, rebates are not scaled by referral (from the developer formula) | `trading/fees` ("Fee formula for developers") | `if (makerPercentage > 0) { makerPercentage *= scaleIfHip3 * (1 - activeReferralDiscount); }` | VERIFICATO (code in docs) |
| 1.13 | No DMM program / special rebates / latency advantages for market makers | `trading/market-making` | "There is no DMM program, special rebates / fees, or latency advantages." | VERIFICATO |

## 2. Order types

| # | Fact | URL | Verbatim quote | Status |
|---|------|-----|----------------|--------|
| 2.1 | ALO (post only) that would match is **cancelled/rejected, not repriced** | `for-developers/api/exchange-endpoint` (Place an order) | "ALO (add liquidity only, i.e. "post only") will be canceled instead of immediately matching." | VERIFICATO |
| 2.2 | The API error returned in that case | `for-developers/api/error-responses` (table in llms-full) | "BadAloPx \| Post only order would have immediately matched, bbo was {bbo}." ; order status `badAloPxRejected`: "Rejected due to post-only immediate match" | VERIFICATO |
| 2.3 | UI order options: Reduce Only, GTC, ALO, IOC, TP, SL | `trading/order-types` | "Post Only (ALO): An order that is added to the order book but doesn’t execute immediately. It is only executed as a resting order"; "Good Til Cancel (GTC): An order that rests on the order book until it is filled or canceled"; "Immediate or Cancel (IOC): An order that will be canceled if it is not immediately filled" | VERIFICATO |
| 2.4 | IOC API semantics | exchange-endpoint | "IOC (immediate or cancel) will have the unfilled part canceled instead of resting." ; error `IocCancel`: "Order could not immediately match against any resting orders." | VERIFICATO |
| 2.5 | Reduce-only | `trading/order-types`; error table | "Reduce Only: An order that reduces a current position as opposed to opening a new position in the opposite direction"; error `ReduceOnly`: "Reduce only order would increase position." | VERIFICATO |
| 2.6 | TP/SL: market TP/SL slippage tolerance 10%; triggered by mark price | `trading/take-profit-and-stop-loss-orders-tp-sl` | "The mark price is used to trigger TP/SL orders."; "TP/SL market orders have a slippage tolerance of 10%." | VERIFICATO |
| 2.7 | Minimum order value $10 (perps) / 10 quote tokens (spot) | error-responses table | "MinTradeNtl \| Order must have minimum value of $10."; "MinTradeSpotNtl \| Order must have minimum value of 10 {quote_token}." | VERIFICATO (the contract-specifications page states no minimum) |
| 2.8 | Tick size rule: <= 5 significant figures and <= MAX_DECIMALS - szDecimals decimals (MAX_DECIMALS = 6 perps, 8 spot); integers always allowed | `for-developers/api/tick-and-lot-size` | "Prices can have up to 5 significant figures, but no more than `MAX_DECIMALS - szDecimals` decimal places where `MAX_DECIMALS` is 6 for perps and 8 for spot. Integer prices are always allowed" | VERIFICATO |
| 2.9 | Lot size rule: sizes rounded to the asset's `szDecimals` (from `meta`) | same | "Sizes are rounded to the `szDecimals` of that asset." | VERIFICATO |
| 2.10 | Max order sizes | `trading/contract-specifications` | "Maximum market order value \| $30,000,000 for max leverage >= 25, $5,000,000 for max leverage in [20, 25), $2,000,000 for max leverage in [10, 20), otherwise $500,000"; "Maximum limit order value \| 10 * maximum market order value" | VERIFICATO |
| 2.11 | Self-trade prevention: resting order cancelled, no fee, no fill | `trading/self-trade-prevention` | "Trades between the same address cancel the resting order instead of causing a fill. No fees are deducted" | VERIFICATO |
| 2.12 | Matching is price-time priority | `hypercore/order-book` | "Orders are matched in price-time priority." | VERIFICATO |
| 2.13 | Open-order limit | `for-developers/api/rate-limits-and-user-limits` | "Each user has a default open order limit of 1000 plus one additional order for every 5M USDC of volume, capped at a total of 5000 open orders." | VERIFICATO |

## 3. In-block ordering (critical)

| # | Fact | URL | Verbatim quote | Status |
|---|------|-----|----------------|--------|
| 3.1 | **Exact in-block action sorting rule** | `hypercore/order-book` | "One unique aspect of the Hyperliquid L1 is that the mempool and consensus logic are semantically aware of transactions that interact with HyperCore order books. Within a block, actions are sorted within each consensus batch (there are usually 1-2 consensus batches of actions in a block) as\n\n1. Actions that do not send GTC or IOC orders to any book\n2. Cancels\n3. Actions that send at least one GTC or IOC\n\nWithin each category, actions are sorted in the order they were proposed by the block proposer. Modifies are categorized according to the new order they place." | VERIFICATO. Consequence: category 1 contains ALO-only order actions (no GTC/IOC), so ALO-only batches go **before** cancels, which go **before** any action containing a GTC or IOC. A batch mixing ALO and GTC/IOC is category 3 |
| 3.2 | Same rule restated in the latency page | `for-developers/api/optimizing-latency` (section in llms-full) | "cancels and ALO orders sent at time `t` will almost always execute before IOC and GTC orders sent at time `t`. This prioritization spans several blocks. The secondary effect is that each L1 block contains only a few consensus bundles. Within each bundle, ALO and cancels are executed before other transactions." | VERIFICATO |
| 3.3 | Advice to batch ALO separately from IOC/GTC | `for-developers/api/nonces-and-api-wallets` | "It is recommended to batch IOC and GTC orders separately from ALO orders because ALO order-only batches are prioritized by the validators." | VERIFICATO |
| 3.4 | Cancels with the `fast` flag; mempool prioritisation only for Standard abstraction accounts and only for actions `noop, scheduledCancel, cancel, cancelByCloid, order, modify, batchModify`; any other action deprioritises all | `for-developers/api/optimizing-latency` | "Mempool prioritization will only work for users in Standard abstraction." / "Actions other than `noop, scheduledCancel, cancel, cancelByCloid, order, modify, batchModify` sent on HyperCore will cause all actions to be deprioritized while that action has not yet been committed." | VERIFICATO |
| 3.5 | Write priority fees (IOC / ALO): IOC priority fee gives about 45 ms per 1 bp (0-8 bps); ALO queue position sorted by priority rate within a 400 ms window; needs 10 HYPE delegatable | `for-developers/api/priority-fees` | "The current empirical effect of order priority fees on mainnet is approximately 45 ms reduction in end-to-end latency per 1 bp of priority fee paid."; "On the timescale of `T = 400ms`, ALO orders are sorted by priority."; "IOC and ALO priority fees require a minimum delegatable balance of 10 HYPE." | VERIFICATO (statements are the doc's "current empirical" claims) |
| 3.6 | E2E latency of a cancel / ALO order about 380 ms; < 10 ms variation in ordering | `for-developers/api/optimizing-latency` | "While a cancel or ALO order can show ~380ms end-to-end latency, users should be able to run experiments with <10ms variation between send times and see predictable ordering on the L1." | VERIFICATO |

## 4. Rate limits

IP-based (per IP address), page `for-developers/api/rate-limits-and-user-limits`:

| # | Fact | Verbatim quote | Status |
|---|------|----------------|--------|
| 4.1 | REST aggregate weight | "REST requests share an aggregated weight limit of 1200 per minute." | VERIFICATO |
| 4.2 | Exchange weight | "All documented `exchange` API requests have a weight of `1 + floor(batch_length / 40)`." | VERIFICATO |
| 4.3 | Info weights | "The following `info` requests have weight 2: `l2Book, allMids, clearinghouseState, orderStatus, spotClearinghouseState, exchangeStatus.`" / "weight 60: `userRole`" / "All other documented `info` requests have weight 20." | VERIFICATO |
| 4.4 | Extra weight per returned items | "additional rate limit weight per 20 items returned in the response: `recentTrades`, `historicalOrders`, `userFills`, `userFillsByTime`, `fundingHistory`, `userFunding`, ..."; "The `candleSnapshot` info endpoint has an additional rate limit weight per 60 items returned" | VERIFICATO |
| 4.5 | Explorer | "All `explorer` API requests have a weight of 40." | VERIFICATO |
| 4.6 | WebSocket | "Maximum of 10 websocket connections"; "Maximum of 30 new websocket connections per minute"; "Maximum of 1000 websocket subscriptions"; "Maximum of 10 unique users across user-specific websocket subscriptions"; "Maximum of 2000 messages sent to Hyperliquid per minute across all websocket connections"; "Maximum of 100 simultaneous inflight post messages across all websocket connections" | VERIFICATO |
| 4.7 | EVM JSON-RPC | "Maximum of 100 EVM JSON-RPC requests per minute for `rpc.hyperliquid.xyz/evm`." | VERIFICATO |

Address-based (per user; sub-accounts are separate users):

| # | Fact | Verbatim quote | Status |
|---|------|----------------|--------|
| 4.8 | Requests per traded USDC; initial buffer; throttled rate | "The rate limiting logic allows 1 request per 1 USDC traded cumulatively since address inception. For example, with an order value of 100 USDC, this requires a fill rate of 1%. Each address starts with an initial buffer of 10000 requests. When rate limited, an address is allowed one request every 10 seconds." | VERIFICATO |
| 4.9 | Cancel allowance | "Cancels have cumulative limit `min(limit + 100000, limit * 2)` where `limit` is the default limit for other actions." | VERIFICATO |
| 4.10 | Applies to actions only, batched n orders count as n | "this rate limit only applies to actions, not info requests." / "A batched request with `n` orders (or cancels) is treated as one request for IP based rate limiting, but as `n` requests for address-based rate limiting." | VERIFICATO |
| 4.11 | Buying extra actions | `for-developers/api/exchange-endpoint` (Reserve Additional Actions) | "this action allows reserving additional actions for 0.0005 USDC per request." | VERIFICATO |
| 4.12 | Congestion rule | "During high congestion, addresses are limited to use their previous day maker share percentage of the block space." | VERIFICATO |
| 4.13 | Stale `expiresAfter` costs 5x | exchange-endpoint | "actions consume 5x the usual address-based rate limit when canceled due to a stale `expiresAfter` field." | VERIFICATO |
| 4.14 | Open-order limit | see 2.13 | | VERIFICATO |

## 5. Margin and liquidation

| # | Fact | URL | Verbatim quote | Status |
|---|------|-----|----------------|--------|
| 5.1 | Initial margin (position open) | `trading/margining` | "The margin required to open a position is `position_size * mark_price / leverage`." Leverage integer 1..max, "Leverage is only checked upon opening a position." | VERIFICATO |
| 5.2 | Maintenance margin = half of initial margin at max leverage | `trading/margining`, `trading/perpetual-assets` | "The maintenance margin is currently set to half of the initial margin at max leverage." Max leverage "ranging from 3x to 40x" (docs); `meta` today lists maxLeverage up to 50 for BTC/ETH (docs example), see 5.4 | VERIFICATO |
| 5.3 | Tiered formula | `trading/margin-tiers` | "`maintenance_margin = notional_position_value * maintenance_margin_rate - maintenance_deduction`"; "`maintenance_margin_rate(tier = n) = (Initial Margin Rate at Maximum leverage at tier n) / 2`. For example, at 20x max leverage, `maintenance_margin_rate = 2.5%`."; "`maintenance_deduction(tier = n) = maintenance_deduction(tier = n - 1) + notional_position_lower_bound(tier = n) * (maintenance_margin_rate(tier = n) - maintenance_margin_rate(tier = n - 1))`" | VERIFICATO |
| 5.4 | Margin tables: per-asset tables are in the `meta` response (`marginTables`); "For IDs less than 50, there is a single tier with max leverage equal to the ID." The docs page shows tables only for testnet ETH/BTC. Live `meta` (metadata request, 2026-11-28) returned 7 margin-table ids (50..56), 235 universe entries | `margin-tiers`; `POST https://api.hyperliquid.xyz/info {"type":"meta"}` | "Margin tables have unique IDs and the tiers can be found in the `meta` Info response." | VERIFICATO (structure); the mainnet tier values per table were not transcribed here: re-read `marginTables` when needed |
| 5.5 | Isolated vs cross; strict isolated; HIP-3 "no cross" | `trading/margining` | "*Cross margin* is the default"; "*Isolated margin* ... Liquidations in that asset do not affect other isolated positions or cross positions."; "Some assets are *strict isolated* ... margin cannot be removed" | VERIFICATO |
| 5.6 | Liquidation trigger and use of mark price | `trading/liquidations` | "A liquidation event occurs when a trader's positions move against them to the point where the account equity falls below the maintenance margin."; "Liquidations use the mark price, which combines external CEX prices with Hyperliquid's book state." | VERIFICATO |
| 5.7 | First step: market orders to the book | `trading/liquidations` | "the positions are first attempted to be entirely closed by sending market orders to the book. ... If the positions are entirely or partially closed such that the maintenance margin requirements are met, any remaining collateral remains with the trader." | VERIFICATO |
| 5.8 | Backstop liquidation threshold and loss | `trading/liquidations` | "If the account equity drops below 2/3 of the maintenance margin without successful liquidation through the book, a backstop liquidation happens through the liquidator vault."; "if the trader has no isolated positions, the trader ends up with zero account equity."; "During backstop liquidation, the maintenance margin is not returned to the user." | VERIFICATO |
| 5.9 | Liquidator vault is a component of HLP; profit goes to HLP | `trading/liquidations` | "the liquidator vault, which is a component strategy of HLP." / "the pnl stream from liquidations go entirely to the community through HLP." | VERIFICATO |
| 5.10 | Liquidation fee | `trading/liquidations` | "Unlike CEXs there is no clearance fee on liquidations." (the margin-not-returned effect of backstop in 5.8 is the cost) | VERIFICATO |
| 5.11 | Partial liquidations | `trading/liquidations` | "For liquidatable positions larger than 100k USDC (10k USDC on testnet for easier testing), only 20% of the position will be sent as a market liquidation order to the book. After a block where any position of a user is partially liquidated, there is a cooldown period of 30 seconds. During this cooldown period, all market liquidation orders for that user will be for the entire position." | VERIFICATO |
| 5.12 | Liquidation price formula | `trading/liquidations` | "`liq_price = price - side * margin_available / position_size / (1 - l * side)`", `l = 1 / MAINTENANCE_LEVERAGE`, `margin_available (cross) = account_value - maintenance_margin_required` | VERIFICATO |
| 5.13 | Auto-deleveraging as final safeguard; ADL index | `trading/auto-deleveraging` | "The specific sorting index to determine the affected users in profit is `(mark_price / entry_price) * (notional_position / account_value)`." | VERIFICATO |
| 5.14 | Withdraw/transfer margin rule | `trading/margining` | "`transfer_margin_required = max(initial_margin_required, 0.1 * total_position_value)`" | VERIFICATO |
| 5.15 | **Mark price** = median of 3 inputs | `trading/robust-price-indices` | "*Mark price* is the median of the following prices: 1. Oracle price plus a 150 second exponential moving average (EMA) of the difference between Hyperliquid's mid price and the oracle price 2. The median of best bid, best ask, last trade on Hyperliquid 3. Median of Binance, OKX, Bybit, Gate IO, MEXC perp mid prices with weights 3, 2, 2, 1, 1, respectively. If exactly two out of the three inputs above exist, the 30 second EMA of the median of best bid, best ask, and last trade on Hyperliquid is also added to the median inputs." | VERIFICATO |
| 5.16 | Mark price use and update | same | "used for margining, liquidations, triggering TP/SL, and computing unrealized pnl. Mark price is updated whenever validators publish new oracle prices. Therefore, mark and oracle price are updated approximately once every 3 seconds." EMA: `numerator * exp(-t / 2.5 minutes) + sample * t` | VERIFICATO |
| 5.17 | **Oracle price** sources and weights | `hypercore/oracle` | "The validators are responsible for publishing spot oracle prices for each perp asset every 3 seconds."; "computed by each validator as the weighted median of Binance, OKX, Bybit, Kraken, Kucoin, Gate IO, MEXC, and Hyperliquid spot mid prices for each asset, with weights 3, 2, 2, 1, 1, 1, 1, 1 respectively."; "The final oracle price used by the clearinghouse is the weighted median of each validator's submitted oracle prices, where the validators are weighted by their stake." | VERIFICATO |
| 5.18 | Oracle exceptions | `hypercore/oracle` | "Perps on assets which have primary spot liquidity on Hyperliquid (e.g. HYPE) do not include external sources in the oracle until sufficient liquidity is met. Perps on assets that have primary spot liquidity outside of Hyperliquid (e.g. BTC) do not include Hyperliquid spot prices in the oracle." | VERIFICATO |
| 5.19 | HIP-3 backstop liquidator per dex; cross margin only for eligible assets | `hyperliquid-improvement-proposals-hips/hip-3-builder-deployed-perpetuals` | "Each HIP-3 DEX is associated with a fully onchain strategy at `0x400..00 + {dex_index}` that takes over backstop liquidatable positions" | VERIFICATO |

## 6. Funding (re-verified)

All on `trading/funding` unless noted.

| # | Fact | Verbatim quote | Status |
|---|------|----------------|--------|
| 6.1 | Formula | "`Funding Rate (F) = Average Premium Index (P) + clamp (interest rate - Premium Index (P), -0.0005, 0.0005)`. The premium is sampled every 5 seconds and averaged over the hour." | VERIFICATO |
| 6.2 | Premium definition (validator-operated perps) | "`premium = impact_price_difference / oracle_price`" with "`impact_price_difference = max(impact_bid_px - oracle_px, 0) - max(oracle_px - impact_ask_px, 0)`" | VERIFICATO |
| 6.3 | HIP-3 premium | "`premium = (0.5 * (impact_bid_px + impact_ask_px) / oracle_px) - 1`" | VERIFICATO |
| 6.4 | Impact notional | `trading/contract-specifications`: "Funding impact notional \| 20000 USDC for BTC and ETH / 6000 USDC for all other assets" | VERIFICATO |
| 6.5 | Interest component | "interest rate component is predetermined at 0.01% every 8 hours, which is 0.00125% every hour, or 11.6% APR paid to short." | VERIFICATO |
| 6.6 | Hourly payment, 1/8 of the 8h rate | "The funding rate on Hyperliquid is paid every hour."; "funding is paid every hour at one eighth of the computed rate for each hour." | VERIFICATO |
| 6.7 | **Cap: 0.5%/hour (not 4%)** | "Funding on Hyperliquid is capped at 0.5%/hour. Note that this is much less aggressive capping than CEX counterparts. The funding cap and funding interval do not depend on the asset." A grep of the whole current docs file finds no "4%/hour" statement (only the referral "4% discount"). The 4%/h figure is therefore not supported by the current docs (it may come from older versions or other venues) | VERIFICATO (current docs); older value NON TROVATO |
| 6.8 | Payment base | "the funding payment at the end of the interval is `position_size * oracle_price * funding_rate`. In particular, the spot oracle price is used to convert the position size to notional value, *not the mark price.*" | VERIFICATO |
| 6.9 | Direction | "If the contract's price is higher than the oracle price, the premium and hence the funding rate will be positive, and the long position will pay the short position." "Funding is purely peer-to-peer and no fees are collected on the payments." | VERIFICATO |
| 6.10 | API field `fundingHistory`: returns `fundingRate`, `premium`, `time` per hour | `for-developers/api/info-endpoint/perpetuals` | request fields `coin`, `startTime` (inclusive), `endTime` (inclusive) | VERIFICATO (fields only; no values read) |
| 6.11 | Whether the position counts at the instant or accrues continuously | page says only "The funding rate is added or subtracted from the balance of contract holders at the funding interval." | NON VERIFICATO (not stated; discrete payment at the interval on `position_size` is an inference) |

## 7. Infrastructure and latency

| # | Fact | URL | Quote / evidence | Status |
|---|------|-----|------------------|--------|
| 7.1 | Foundation non-validating node is in AWS apne1-az1 (the Tokyo region, ap-northeast-1) | `for-developers/nodes/foundation-non-validating-node` | "The Foundation non-validating node runs in apne1-az1 on AWS." | VERIFICATO for the quote. "apne1 = ap-northeast-1 = Tokyo" is AWS naming (inference, standard) |
| 7.2 | Docs do **not** state where validators / API servers are | llms-full grep for Tokyo / ap-northeast / region / colocat: only the quote below | no match for Tokyo/Japan/ap-northeast | NON TROVATO (docs); secondary: Tardis metadata `exchangeDataCenter: {"host":"AWS","regionId":"ap-northeast-1","location":"Tokyo, Japan"}` and Tardis docs "Hyperliquid servers are located in AWS ap-northeast-1 region (Tokyo, Japan)." (`https://api.tardis.dev/v1/exchanges/hyperliquid`, `https://docs.tardis.dev/historical-data-details/hyperliquid`) | VERIFICATO as a third-party statement; NON VERIFICATO officially |
| 7.3 | Latency figure | `hypercore/overview` | "For an order placed from a geographically co-located client, end-to-end latency has a median 0.2 seconds and 99th percentile 0.9 seconds." Throughput: "approximately 200k orders/sec" | VERIFICATO |
| 7.4 | Block / commit | `for-developers/api/optimizing-latency` | "End-to-end latency includes time to API server, mempool inclusion time, and time to commit (usually 2 blocks in pipelined HyperBFT consensus)."; blocks bucketed in "70ms unix time bucket (usually corresponding to 1 block)" (priority-fees page) | VERIFICATO (block time ~70 ms is read from the 70 ms bucket phrase, an inference) |
| 7.5 | Colocation recommendation | optimizing-latency | "Run a non-validating node against a reliable peer, such as Hyper Foundation non-validator."; node spec "at least 32 logical cores, 128 GB RAM, and 500 MB/s disk throughput"; "an automated strategy geographically near an API server" (nonces page). No explicit "colocate in Tokyo" text | VERIFICATO (quotes); explicit region advice NON TROVATO |
| 7.6 | Foundation node access criteria | foundation-non-validating-node | "You must have staked 10,000 HYPE." and "You must be Tier 1 or above in Maker Rebate Tiers, i.e., >0.5% of 14 day weighted maker volume." (this fixes the denominator question of 1.8 only partly: it is again "weighted maker volume") | VERIFICATO |
| 7.7 | api.hyperliquid.xyz behind a CDN: **yes, CloudFront** (response headers of a HEAD/POST to `/info`, no data read) | `https://api.hyperliquid.xyz/info` | `Server: nginx/1.30.6`, `Via: 1.1 ...cloudfront.net (CloudFront)`, `X-Cache: Miss from cloudfront`, `X-Amz-Cf-Pop: IAD61-P7` (the PoP seen from this sandbox; location of the sandbox unknown) | VERIFICATO (headers, 2026-11-28). Caveat: the CDN may only front the HTTP API; the WebSocket path was not tested |
| 7.8 | RTT Milan -> Tokyo (secondary) | `https://www.economize.cloud/resources/aws/latency/eu-south-1-vs-ap-northeast-1/` | AWS inter-region eu-south-1 (Milan) <-> ap-northeast-1 about 218.5-218.9 ms (unit not stated; probably RTT). AWS blog (Avelacom case, P50 TCP ping-pong measured 2026-04-28): Tokyo-Frankfurt 224.3 ms over VPC peering, 136.5 ms over Direct Connect path (`https://aws.amazon.com/blogs/industries/ultra-low-latency-cross-region-crypto-trading-with-avelacom-and-aws/`) | Secondary; NON VERIFICATO for a residential Italian line. Working assumption 200-250 ms RTT on the public path |
| 7.9 | Price of a small Tokyo VPS (AWS Lightsail, Linux, with public IPv4, on-demand, AWS Price List API `AmazonLightsail`, published 2026-11-13) | `https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonLightsail/current/index.json` | 0.5 GB: $0.00672/h (about $4.9/month at 730 h); 1 GB: $0.0094/h ($6.9); 2 GB: $0.01612/h ($11.8); 4 GB: $0.03225/h ($23.5); 8 GB: $0.05913/h ($43.2). "730 h/month" is my assumption; the monthly bundle price on the Lightsail page was not read | VERIFICATO (per-hour list prices); monthly = computed. Vultr Tokyo: not checked, NON TROVATO. Hetzner: no Tokyo location (user note, not re-checked) |

## 8. Delisting and universe

| # | Fact | URL | Quote / evidence | Status |
|---|------|-----|------------------|--------|
| 8.1 | `meta` response keeps delisted perps and flags them `isDelisted` | `for-developers/api/info-endpoint/perpetuals` (docs example) + live `meta` call | docs example: `{"name": "LOOM", ..., "isDelisted": true, "marginMode": "strictIsolated", ...}`. Live (2026-11-28, metadata only): universe length 235, of which 56 have `isDelisted: true` (e.g. MATIC, RNDR, FTM, MKR, FXS, LOOM), 179 active. Universe index is therefore stable (asset id = index) | VERIFICATO |
| 8.2 | Perps can be removed by validator vote and settle to the 1-hour TWAP of the oracle before the vote time | `trading/delisting` | "Validators vote on whether to delist validator-operated perps. If validators vote to delist an asset, the perps will settle to the 1 hour time weighted spot oracle price before the scheduled delisting voting time."; "When an asset is delisted, all positions are settled and open orders are cancelled. ... After settlement, no new orders will be accepted." | VERIFICATO |
| 8.3 | HIP-3 builder perps live on separate dexes (own margining, order books); asset ids differ; `perpDexs` lists them. Live `perpDexs` call: 11 entries (index 0 is `null` = the main dex) with names xyz, flx, vntl, hyna, km, abcd, cash, para, mkts, io. HIP-3 deployer can halt/settle an asset | `hyperliquid-improvement-proposals-hips/hip-3-builder-deployed-perpetuals`; info `perpDexs` | "each perp dex features independent margining, order books, and deployer settings."; "The deployer may settle an asset using the `haltTrading` action. This cancels all orders and settles positions to the current mark price." Funding premium formula differs for HIP-3 (6.3). HIP-3 symbols in `fundingHistory` are `dex:COIN`, e.g. `xyz:XYZ100` | VERIFICATO |
| 8.4 | Growth-mode perps are excluded for crypto perps etc. | `trading/fees` | "Crypto perps against any collateral" not eligible for growth mode | VERIFICATO |

## 9. Terms of use and restricted jurisdictions

| # | Fact | URL | Quote | Status |
|---|------|-----|-------|--------|
| 9.1 | `https://hyperliquid.xyz/terms` returns HTTP 403 to curl; `https://app.hyperliquid.xyz/terms` returns a JavaScript shell (8,483 bytes, no text) | (both) | n/a | NON LEGGIBILE directly |
| 9.2 | The terms text is shipped in a static JS chunk of the app, `https://app.hyperliquid.xyz/assets/TermsOfUse-vXZLOcZ3.js` (referenced from the app bundle). Header text: "Terms of Use ... Last updated on June 15, 2026". It governs the **web Interface** at app.hyperliquid.xyz (operator "Hyperliquid Corp."). Whether API-only use is covered is not stated in what I read | `https://app.hyperliquid.xyz/assets/TermsOfUse-vXZLOcZ3.js` | "These Terms of Use (“Terms”) explain the terms and conditions by which you may access and use this website-hosted user interface (“Interface”), available at app.hyperliquid.xyz." | VERIFICATO (text extracted from the JS chunk; not the rendered page) |
| 9.3 | Restricted Persons | same chunk, clause 1.6 | "The Interface is not available to “Restricted Persons.” For the purposes of these Terms, Restricted Persons include: (a) persons or entities who reside in, are located in, are incorporated in, or have a registered office in the United States of America or Ontario, Canada; (b) persons or entities who reside in, are located in, are incorporated in, or have a registered office in jurisdictions subject to applicable economic and trade sanctions or export control laws and regulations (collectively, “Restricted Territories”); and (c) citizens of Restricted Territories, regardless of their location." | VERIFICATO |
| 9.4 | Italy / EU are **not** named as restricted in the Terms; the user is responsible for local legality, and VPN circumvention is prohibited | clauses 1.9, 3.1.5 | "You are solely responsible for determining whether your access to and use of the Interface complies with applicable laws and regulations in your jurisdiction, including, but not limited to, laws governing leveraged or derivative trading and outcome markets." / "using technologies such as VPNs, proxies, or other methods to conceal your location" | VERIFICATO (absence of Italy/EU in the text); the legal status of perpetuals for Italian retail clients (ESMA statement 2026-02-24, see `docs/research/direction_next/sources/venues_funding.md`) is a separate point, NON RE-VERIFICATO here |
| 9.5 | Docs-site restricted jurisdictions (validator delegation program) | `validators/delegation-program` | "You must not be from a restricted jurisdiction, which includes, but is not limited to, Ontario, the U.S., Cuba, Iran, Myanmar, North Korea, Syria, and certain Russian-occupied regions of Ukraine." (eligibility for that program only) | VERIFICATO as text of that page |

## Summary table

| Item | Number / rule |
|------|---------------|
| Perp tier 0 | taker 0.045%, maker 0.015% (spot 0.070% / 0.040%) |
| Tier volume | 14d, perps + 2 x spot, daily UTC |
| Best perp tier (>7B) | taker 0.024%, maker 0.000%; maker rebate max -0.003% |
| Referral | -4% on fees for the first $25M |
| In-block order | non-GTC/IOC actions (ALO-only) -> cancels -> actions with any GTC/IOC; within each: proposer order |
| ALO that would match | rejected ("canceled instead of immediately matching"), error BadAloPx |
| Min order | $10 |
| IP limit | 1200 weight/min REST; WS 10 conn, 30 new/min, 1000 subs, 2000 msg/min |
| Address limit | 1 request / USDC traded, buffer 10,000, 1 request / 10 s when throttled, cancel limit min(limit+100000, 2 limit), open orders 1000 (+1 per 5M, cap 5000) |
| Maintenance margin | half of initial margin at max leverage (1.25%..16.7%), tiered with deduction |
| Backstop | equity < 2/3 of maintenance margin -> liquidator vault (HLP); maintenance margin not returned; no clearance fee |
| Mark | median(oracle + 150 s EMA of mid - oracle; median(bid, ask, last); weighted CEX perp mids) |
| Oracle | validator weighted median of CEX spot (Binance 3, OKX 2, Bybit 2, Kraken, Kucoin, Gate, MEXC, HL spot 1 each), every 3 s |
| Funding | hourly, 1/8 of 8h formula, premium sampled 5 s, interest 0.00125%/h, cap 0.5%/h |
| Infra | Foundation node in AWS apne1-az1 (docs); servers in Tokyo (third party); api.hyperliquid.xyz behind CloudFront (headers) |
| Delisting | `meta` keeps delisted perps with `isDelisted`: 56 of 235 on 2026-11-28 |

## Everything NON VERIFICATO / NON TROVATO

- Whether maker volume is weighted differently from taker volume in the fee tier (docs give only the spot x2 rule); denominator of the rebate-tier percentages.
- Funding: whether the position at the settlement instant or a continuous accrual counts (docs silent).
- Official statement of the validators / API server region (only a node in apne1-az1 and third-party statements); explicit colocation region advice.
- CDN coverage of the WebSocket endpoint (only the HTTP `/info` response was seen).
- Mainnet margin-table tiers per table id (structure verified, values not transcribed).
- Terms: read from the JS chunk, not the rendered page; API-only use and Italy-specific regulatory treatment not covered.
- RTT Milan-Tokyo: secondary sources only, unit of the 218 ms figure unstated; no own measurement.
- Vultr Tokyo price: not looked up; monthly Lightsail price is computed from hourly list price (730 h assumption).
- Older "4%/hour" funding cap: not found in current docs.
