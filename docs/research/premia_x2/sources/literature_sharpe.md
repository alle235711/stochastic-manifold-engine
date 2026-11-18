# Literature Sharpe ratios of well-known risk premia (collected 2026-11-18)

Method: primary PDFs downloaded and read as text (pdftotext) or, for tables stored as images, rendered and read visually.
Status: VERIFICATO = number read today in the primary document; NON VERIFICATO = abstract snippet, secondary source or "a memoria"; NON TROVATO.
Quotes <= 25 words. Sharpe = annualised unless stated. "Gross" = before costs and fees unless stated.

## 1. Equity market premium
| Premium | Paper | Sample | Sharpe | Gross/Net | Vol | MaxDD | URL | Quote | Status |
|---|---|---|---|---|---|---|---|---|---|
| US equity market | Hurst-Ooi-Pedersen 2017 JPM (60/40 benchmark rows, Exhibit 6 of 2014 whitepaper) | 1880-2013 | 0.38 (60/40 portfolio, net) | net of costs/fees of the portfolio | 10.8% | -62.3% | https://www.TrendFollowing.com/whitepaper/Century_Evidence_Trend_Following.pdf | "60/40 Portfolio 7.8% 10.8% -62.3% 0.38" | VERIFICATO (60/40, not 100% equity) |
| US equity Sharpe, AMP 2013 benchmark | Moskowitz-Ooi-Pedersen 2012 | 1985-2009 | "roughly 2.5 times the Sharpe ratio for the equity market" => equity about 0.4 (derived from ">1" / 2.5) | gross | n/a | n/a | https://w4.stern.nyu.edu/facdir/lpederse/papers/TimeSeriesMomentum.pdf | "yielding a Sharpe ratio greater than one on an annual basis, or roughly 2.5 times the Sharpe ratio for the equity market" | VERIFICATO (ratio statement; the 0.4 is my division) |
| Global/long-run equity premium (Dimson-Marsh-Staunton yearbook) | DMS / Credit Suisse Yearbook | 1900-2022 | not found | - | - | - | https://www.credit-suisse.com/articles/media-releases/2023/02/en/credit-suisse-global-investment-returns-yearbook-2023.html | search snippet: historical ERP 4.6% (2022 ed.), real stock return 5% p.a. 1900-2022 | NON TROVATO (Sharpe); premium figure NON VERIFICATO (snippet) |
| Ken French data descriptions | - | - | not found | - | - | - | - | - | NON TROVATO (a memoria: long-run US equity Sharpe about 0.4; not verified) |

## 2. Time-series momentum / trend
| Premium | Paper | Sample | Sharpe | Gross/Net | Vol | MaxDD | URL | Quote | Status |
|---|---|---|---|---|---|---|---|---|---|
| Diversified TSMOM, 58 futures | Moskowitz-Ooi-Pedersen 2012 JFE | Jan 1985-Dec 2009 | > 1 (exact figure not extracted; Fig. 2 plots gross Sharpe per instrument) | GROSS ("annualized gross Sharpe ratio"); strategy at 12% ann. vol | 12% | - | https://w4.stern.nyu.edu/facdir/lpederse/papers/TimeSeriesMomentum.pdf | "a diversified portfolio of time series momentum across all assets is remarkably stable and robust, yielding a Sharpe ratio greater than one" | VERIFICATO (">1"; precise value NON TROVATO) |
| Century TSMOM, 67 markets, gross of fee gross of cost | Hurst-Ooi-Pedersen 2017 JPM, Exhibit 1 | Jan 1880-Dec 2016 | return 18.0% / vol 9.7% => gross Sharpe about 1.9 (my division, not printed) | gross fee + gross cost | 9.7% | - | https://fairmodel.econ.yale.edu/ec439/hurst.pdf | Exhibit 1 full-sample row: 18.0% / 11.0% / 7.3% / vol 9.7% / Sharpe 0.76 | VERIFICATO (returns, vol); 1.9 derived |
| Century TSMOM, net of costs, gross of fees | same | 1880-2016 | 11.0%/9.7% => about 1.13 (derived) | net cost, gross fee | 9.7% | "losing up to 25%" (gross of fee, net of cost, Exhibit 8) | same | "10 largest drawdowns ... losing up to 25%" | VERIFICATO (inputs); Sharpe derived |
| Century TSMOM, net of costs and 2/20 fees | same | 1880-2016 | **0.76** | NET of simulated costs and 2/20 | 9.7% | - | same | Exhibit 1 "Sharpe Ratio, Net of Fees and Costs 0.76" | VERIFICATO |
| Same by decade, net Sharpe (net of fees and costs) | same | decades | 1880s 0.27; 1890s 0.73; 1900s 0.34; 1910s 0.13; 1920s 1.09; 1930s 0.74; 1940s 0.99; 1950s 1.45; 1960s 0.56; 1970s 1.70; 1980s 0.96; 1990s 0.98; **2000-2009 0.61; 2010-2016 0.41** | net | 8.1-12.6% | - | same | Exhibit 1, read from rendered page 4 | VERIFICATO |
| Same by decade, returns net of cost gross of fee / net 2/20 (2010-2016) | same | 2010-2016 | 6.2% net-of-cost, 3.3% net 2/20, vol 8.1% | net | 8.1% | - | same | Exhibit 1 | VERIFICATO |
| 2014 whitepaper version | Hurst-Ooi-Pedersen (AQR, 2014) | 1880-2013 | 0.77 net of 2/20 and costs; 2000-2013: 0.62 | net | 9.7% | -50.2% for 80% 60/40 + 20% TSMOM is a portfolio row, not TSMOM alone | https://www.TrendFollowing.com/whitepaper/Century_Evidence_Trend_Following.pdf | "Jan 1880-Dec 2013 14.9% 11.2% 9.7% 0.77" | VERIFICATO |
| Average single-market gross Sharpe, 67 markets | HOP 2017 | 1880-2016 | about 0.4 | gross of fee, gross of cost | - | - | https://fairmodel.econ.yale.edu/ec439/hurst.pdf | "positive average returns in each market, with an average Sharpe ratio of approximately 0.4" | VERIFICATO |
| Author's own forward guess | HOP 2014 whitepaper | future | 0.4 net "conservative assumption" | net | - | - | same whitepaper | "suppose that the strategy only realizes a Sharpe ratio of 0.4 net of fees and transaction costs" | VERIFICATO (it is an assumption, not a result) |
| SG Trend Index realised | Fidelity Canada research note citing SG data (not SG's page) | Dec 2000-Dec 2025 | **0.31** (ex. return 4.2%, vol 13.4%) | net of mgmt and incentive fees | 13.4% | - | https://institutional-prd1.fidelity.ca/content/dam/fci/en/articles/Trend-following_crisis_alpha-en.pdf | search-engine summary of table (host not reachable from this sandbox) | NON VERIFICATO (secondary, not read by me) |
| SG Trend Index max DD / CAGR | Top Traders Unplugged posts | since 2000 | CAGR 4.9-5.2%, maxDD 20.6% | net (index) | - | -20.61% | https://www.toptradersunplugged.com/trend-following-performance-report-may-2025/ | snippets only | NON VERIFICATO |
| SG CTA Index realised | CFM blog | Jan 2000-(2023) | 0.56 | fee basis not stated | - | - | https://www.cfm.com/is-trend-really-having-a-bad-year/ | "the SG CTA Index has a Sharpe ratio of 0.56 since its inception in January 2000" | VERIFICATO as a quote of a manager blog; end date and fee basis NOT stated; not SG's own page |
| Baltas & Kosowski | - | - | not looked up | - | - | - | - | - | NON TROVATO |

Gap to note: the simulated net century Sharpe 0.76 vs realised SG Trend since 2000 about 0.31 (secondary) vs SG CTA 0.56 (blog), vs the HOP decade 2000-2009 0.61 and 2010-2016 0.41.

## 3. Value and momentum everywhere
| Premium | Paper | Sample | Sharpe | Gross/Net | Vol | MaxDD | URL | Quote | Status |
|---|---|---|---|---|---|---|---|---|---|
| Global 50/50 value+momentum, all asset classes | Asness-Moskowitz-Pedersen 2013 JF | 1972-2011 (Table VII: 1972-2010) | **1.45** | gross (paper's own return series, no costs in main tables) | 10% scaled for plots | - | https://w4.stern.nyu.edu/facdir/lpederse/papers/ValMomEverywhere.pdf | "The 50/50 value and momentum combination portfolio produces an annual Sharpe ratio of 1.45" | VERIFICATO |
| Decay inside sample | same, Table VII Panel A | 1972-91 vs 1992-2010 | value 0.78 -> 0.68; momentum 0.90 -> 0.71; combination 1.40 -> 1.43 | gross | - | - | same | table row "1st half 0.78 0.90 1.40 / 2nd half 0.68 0.71 1.43" | VERIFICATO |

## 4. Carry
| Premium | Paper | Sample | Sharpe | Gross/Net | Vol | MaxDD | URL | Quote | Status |
|---|---|---|---|---|---|---|---|---|---|
| Carry strategies per asset class, average | Koijen-Moskowitz-Pedersen-Vrugt 2018 JFE (accepted manuscript) | asset-class dependent (FX Nov 1983-Sep 2012, commodities from Jan 1980) | 0.8 average (range 0.37 calls to 1.2) | gross in main table | - | global carry: three largest drawdowns listed (Aug 1972-Sep 1975 etc.) | https://research-api.cbs.dk/ws/files/57294842/lasse_heje_pedersen_et_al_carry_acceptedmanuscript.pdf | "earns significant returns in each asset class with an annualized Sharpe ratio of 0.8 on average" | VERIFICATO |
| Diversified global carry factor (GCF) | same | to Sep 2012 | **1.20** (passive long diversified: 0.40) | gross | 10% per asset class | - | same | "the diversified carry trade portfolio has a Sharpe ratio of 1.20 per annum" | VERIFICATO |
| After-cost, carry1m, half-spread multiples | same, Table 9 | - | global equities 0.91 -> 0.82 at 5x half-spread; FI slope 1.03 -> 0.55; commodities 0.60 -> 0.53; currencies 0.68 -> 0.63; **options puts 1.80 -> 0.42 (1x) -> -2.71 (5x)** | net of half-spread costs | - | - | same | "For options, the impact is large." | VERIFICATO |
| Carry timing (global) | same | - | 0.9 | gross | - | - | same | "A global carry timing strategy that combines all asset classes has a Sharpe ratio of 0.9." | VERIFICATO |

## 5. Century of factor premia
| Premium | Paper | Sample | Sharpe | Gross/Net | URL | Quote | Status |
|---|---|---|---|---|---|---|---|
| Value / momentum / carry / defensive, all asset classes, and multi-style composite | Ilmanen-Israel-Lee-Moskowitz-Thapar 2021 JOIM (the task wrote JFE; the venue is Journal of Investment Management) | about 1920-2019 (a memoria) | 0.53 / 0.64 / 0.57 / 0.68 and composite 1.46 per Swedroe's summary; 0.62/0.67/0.84/0.78 and 1.59 gross per CXO summary of the 2019 version | gross (per summaries) | https://www.evidenceinvestor.com/?p=21201 ; https://cxoadvisory.com/value-premium/factor-premium-reliability-and-timing | summaries only | NON VERIFICATO (I did not obtain the paper text; SSRN/AQR PDFs not readable) |
| Out-of-sample decay | same | - | ~30% lower out of sample, attributed more to overfitting than to informed trading | - | https://papers.ssrn.com/abstract=3400998 | "30% drop in estimated premia out of sample" (SSRN abstract snippet) | NON VERIFICATO (abstract snippet) |
| Implementation costs | AQR dataset page | - | "modest predictability that likely fails to overcome implementation frictions" (about factor TIMING, not the premia) | - | https://www.aqr.com/Insights/Datasets/Century-of-Factor-Premia-Monthly | quote as in cell | VERIFICATO (page text read, applies to timing only) |

## 6. Betting against beta
| Premium | Paper | Sample | Sharpe | Gross/Net | Vol | URL | Quote | Status |
|---|---|---|---|---|---|---|---|---|
| US equity BAB | Frazzini-Pedersen 2014 JFE | 1926-Mar 2012 | **0.78** | gross, no transaction costs | - | https://research-api.cbs.dk/ws/portalfiles/portal/60082899/lasse_heje_pedersen_et_al_betting_against_beta_publishersversion.pdf | "The US BAB factor realizes a Sharpe ratio of 0.78 between 1926 and March 2012." | VERIFICATO |
| Treasury bond BAB | same | - | 0.81 | gross | - | same | "returns with a Sharpe ratio of 0.81" (bond BAB paragraph) | VERIFICATO |
| Credit BAB | same | - | 0.82 | gross | - | same | "large annual Sharpe ratio of 0.82" | VERIFICATO |
| Futures BAB (equity idx 0.51, country bonds 0.14, FX 0.22, commodities 0.11, all futures 0.40) and all assets 0.76 | same, Table 11 | - | 0.40 all futures; 0.76 all assets | gross | 7.73% (all futures), 8.39% (all assets) | same | table rows | VERIFICATO |
| Cost caveat | Novy-Marx & Velikov 2022 JFE | - | BAB still positive after costs but via profitability/investment tilt; no Sharpe read | net | - | https://econpapers.repec.org/RePEc:eee:jfinec:v:143:y:2022:i:1:p:80-106 | search snippet | NON VERIFICATO |

## 7. Volatility risk premium
| Premium | Paper | Sample | Sharpe | Gross/Net | Vol | URL | Quote | Status |
|---|---|---|---|---|---|---|---|---|
| Short-vol component of ATM covered call (S&P 500) | Israelov-Nielsen 2015 FAJ "Covered Calls Uncovered", Table 1 | BXM-type sample (dates not extracted; about 1990-2014, a memoria) | **0.98** (short vol), covered call 0.52, passive equity 0.41; skew -1.1, kurtosis 5.4, vol 1.9% on the vol leg | simple excess returns, no transaction costs stated | 1.9% (leg) | https://abramofranchetti.github.io/FireSWR/covered_call/Covered%20Calls%20Uncovered.pdf | "The short volatility exposure realized a Sharpe ratio of nearly 1.0 but contributed only 10% of the risk." | VERIFICATO (sample dates NON VERIFICATO) |
| Risk-managed covered call | same | - | Sharpe 0.37 -> 0.52 | - | - | same | "increasing its Sharpe ratio from 0.37 to 0.52" | VERIFICATO |
| Variance swap short, S&P 500 | Carr-Wu 2009 RFS | - | not extracted | - | - | https://econpapers.repec.org/RePEc:oup:rfinst:v:22:y:2009:i:3:p:1311-1341 | - | NON TROVATO |
| Ilmanen 2012 FAJ insurance vs lottery | Ilmanen 2012 | - | qualitative: "selling volatility ... earns profits in the long run" | - | - | https://www.aqr.com/Insights/Research/Journal-Article/Do-Financial-Markets-Reward-Buying-or-Selling-Insurance-and-Lottery-Tickets | abstract snippet | NON VERIFICATO (no Sharpe read) |
| XIV termination Feb 2018 | press (Nasdaq, Benzinga, CNBC) | 5-6 Feb 2018 | n/a | - | - | https://www.nasdaq.com/articles/volatility-spike-triggers-inverse-etf-xiv-closure-2018-02-07 | single-day drop reported 80-93% (sources disagree; the "96%" figure was NOT supported) | NON VERIFICATO (secondary) |

## 8. Crypto
| Premium | Paper | Sample | Sharpe | Gross/Net | URL | Quote | Status |
|---|---|---|---|---|---|---|---|
| BTC buy-and-hold | Liu-Tsyvinski 2021 RFS (NBER w24877) | BTC from 2011-01-01 to about 2018 | 0.09 daily, **0.23 weekly, 0.31 monthly** (PER-PERIOD, not annualised) | gross | https://www.nber.org/system/files/working_papers/w24877/w24877.pdf | "The Sharpe ratios of bitcoin returns are 0.09 at the daily frequency, 0.23 at the weekly frequency, and 0.31 at the monthly frequency." | VERIFICATO |
| BTC weekly momentum quintiles | same | same | top quintile 11.22%/week, Sharpe 0.45 (weekly); bottom 2.60%/week, 0.19 | gross, unconditional sort, not a tradable net result | same | "the average return of the top quintile is 11.22 percent per week with the Sharpe ratio of 0.45" | VERIFICATO (per-week Sharpe; annualising by sqrt(52) is NOT legitimate for this sample size and regime) |
| Market, size, momentum factor Sharpes | Liu-Tsyvinski-Wu 2022 JF (NBER w25882) | Jan 2014-Dec 2018 | the paper text gives only squared weekly Sharpe in an overlay test; no factor Sharpe table found | gross (reviewer comment: "All returns are gross") | https://www.nber.org/papers/w25882.pdf | - | NON TROVATO (Sharpe) |
| Crypto carry | Schmeling-Schrimpf-Todorov BIS WP 1087 (Apr 2023, rev. Oct 2025) | - | no Sharpe on the abstract page | - | https://bis.org/publ/work1087.htm | "averaging above 10% annually ... up to 60% p.a."; high carry predicts crashes | carry magnitude VERIFICATO (BIS abstract page); Sharpe NON TROVATO (PDF blocked) |
| Crypto trend following with costs | - | - | not searched in depth | - | - | - | NON TROVATO |

## 9. Decay and data mining
| Item | Paper | Result | URL | Quote | Status |
|---|---|---|---|---|---|
| Post-publication decay | McLean-Pontiff 2016 JF (forthcoming manuscript, 97 predictors) | **-26% out of sample, -58% post-publication**, implied publication effect 32% | https://counterpointfunds.com/wp-content/uploads/2017/07/PredictabilityMcleanPontiff.pdf | "Portfolio returns are 26% lower out-of-sample and 58% lower post-publication." | VERIFICATO (note: 2013 draft with 82 predictors said about 35%) |
| t-stat hurdle | Harvey-Liu-Zhu 2016 RFS (NBER w20592) | newly discovered factor needs t > 3.0 (p = 0.27%); t = 3.9 FWER 5%, 3.0 FDR 1% | https://www.nber.org/system/files/working_papers/w20592/w20592.pdf | "a newly discovered factor today should have a t-ratio that exceeds 3.0" | VERIFICATO |
| Deflated Sharpe | Bailey-Lopez de Prado 2014 JPM | corrects for selection bias (number of trials), non-normality, track length; defines MinBTL | http://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf | Abstract: "analysts can backtest millions (if not billions) of alternative investment strategies" | VERIFICATO (existence and purpose); formula not transcribed here |
| SE of Sharpe | Lo 2002 FAJ | IID: asymptotic variance of SR-hat per sqrt(T) is V = 1 + SR^2/2, so SE = sqrt((1 + SR^2/2)/T) with T observations at the same frequency as SR; monthly SR cannot be annualised by simple scaling unless IID | https://traders.studentorg.berkeley.edu/papers/The-Statistics-of-Sharpe-Ratios.pdf | "V_IID = 1 + (mu - Rf)^2 / (2 sigma^2) = 1 + SR^2/2" | VERIFICATO |

## 10. Kelly
| Item | Paper | Result | URL | Quote | Status |
|---|---|---|---|---|---|
| P(double before halving), blackjack example (2% edge) | MacLean-Thorp-Ziemba 2010 QF, Table 3 (source MacLean-Ziemba 1999) | full Kelly 0.67; 0.5 Kelly 0.89; 0.4: 0.94; 0.3: 0.98; 1.5x Kelly 0.56; 2x Kelly 0.50; relative growth rate 0.75 at half Kelly | https://www.stat.berkeley.edu/~aldous/157/Papers/Good_Bad_Kelly.pdf | "Probability of doubling and quadrupling before halving and relative growth rates versus fraction of wealth wagered" | VERIFICATO (extraction of the table columns is slightly garbled; read row-wise) |
| Probability wealth ever halves | derivation: continuous lognormal, fraction f of Kelly: P(ever hit x<1) = x^(2/f - 1) => full Kelly 50%, half Kelly 12.5% | - | - | - | NON VERIFICATO (own derivation from memory; not quoted from the paper) |
| Kelly bad outcome | same paper | "700 wagers all with a 14% advantage ... can turn $1000 into $18"; half Kelly "does not help much" | same | verbatim in paper text | VERIFICATO |

## Not reachable / limitations
- institutional-prd1.fidelity.ca not resolvable from the sandbox; SSRN/AQR pages blocked or JS-only; BIS PDF returned JS gate.
- Several "derived" Sharpes (HOP gross 1.9 and net-of-cost-gross-of-fee 1.13) are my own return/vol divisions from verified numbers, flagged as such.
