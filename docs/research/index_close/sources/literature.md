# Market intraday momentum: literature extraction (2026-11-23)

> Written by a Sonnet subagent of the S3 session (2026-11-23/24) and reread by the main session; every fact carries its own VERIFIED / NOT VERIFIED mark. Not edited except for removing local scratch paths.

Status key: VERIFIED = read in the full text by me (page = JFE printed page, 377-403). NOT VERIFIED = abstract/snippet/secondary source/memory.
Local files (same folder): bdlm.pdf (JFE published version, 23 pp), bdlm2.pdf (Aug 2020 working paper with Appendix B-D, 26 Aug 2020, from twoquants.com), bdlm.txt / bdlm_pages.txt (extracted text), reading.txt (Reading paper), subs.txt (blog).
Gao-Han-Li-Zhou full text was NOT reachable (SSRN, ScienceDirect, ResearchGate return 403; WUSTL URLs 404; Semantic Scholar empty). Everything on GHLZ below is NOT VERIFIED unless a secondary source is cited.

## 1. Baltussen-Da-Lammers-Martens (BDLM 2021, JFE 142:377-403) - VERIFIED

### Data (p. 380-381, Table 1 p. 382, Table A1)
- Tick Data LLC, tick-by-tick, 1-minute bars (open, close, volume), >60 futures: 17 equity-index, 16 bond, 21 commodity, 8 currency; Dec 1974 - May 2020. Volume data from 2003 only. Most liquid contract, roll when next contract's daily tick volume exceeds the current one. S&P 500 futures (ES, standard contract replaced by the mini after its introduction): 1982-04-23 to 2020-05-01, 9,535 obs, hours 09:30-16:00 (Table A1).
- Filters (p. 380): "(i) removing all observations with non-positive prices, (ii) removing all non-business days, (iii) removing all days in which the exchange closed earlier (such as Memorial Day), and (iv) removing all days in which the total traded volume is less than 100 contracts." So early-close days are dropped; they note the S&P 500 opened 30 min later before 1985.
- Clock: they keep only "common" cash-market hours, "e.g., we select the observations of the S&P E-Mini between 09:30 and 16:00" (p. 380). Close = 16:00 cash close for the baseline (futures keep trading to 16:15, see Table 12 below).
- Returns (eq. 1-4, p. 380-381): r_ONFH = P(o+30)/P(c, t-1) - 1  (previous close to 30 min after the open, i.e. 10:00; the first return INCLUDES the overnight); r_ROD = P(c-30,t)/P(c,t-1) - 1 (previous close to 15:30); r_M = P(c-60)/P(o+30) - 1 (10:00 to 15:00); r_SLH = P(c-30)/P(c-60) - 1 (15:00-15:30); target r_LH = P(c)/P(c-30) - 1 (15:30-16:00).
- Regressions: (5) r_LH = a + b*r_ONFH; (6) with r_M, r_SLH; (7) r_LH = a + b_ROD*r_ROD; (11) r_LH on r_ONFH and r_ROD jointly. Pooled, t-stats clustered on time and market (Cameron et al.); S&P-only regressions use Newey-West. OOS R2: expanding window, min 500 obs (~2 years), benchmark = recursive historical mean, Clark-West test (p. 381).

### Baseline results (Table 2 Panel A, p. 383; Table B1 in the working paper bdlm2.pdf p. 53)
- Pooled equity futures: b_ONFH = 4.86 (t 6.52), R2 1.49%, OOS R2 -1.71%; with r_M, r_SLH: 4.72 (6.46), 2.92 (4.43), 9.08 (4.82), R2 2.74%, OOS 2.22%; r_ROD: 4.18 (7.29), R2 2.45%, OOS R2 2.88%. (Slopes and R2 are x100.)
- S&P 500 futures (ES) alone (WP Table B1, Panel B; NOT in the JFE PDF, which omits the appendix tables): b_ONFH 5.24*** (t 3.38) R2 0.98%, OOS R2 -1.68%; 3-predictor R2 3.74%, OOS 1.21%***; b_ROD 6.18*** (t 4.97), R2 3.41%, OOS R2 2.29%***. USA pool: b_ROD 5.99, R2 3.46%, OOS 3.09%. Note: for ES the first-half-hour predictor alone has NEGATIVE OOS R2; the all-day-but-last predictor r_ROD is the one that works.
- 16:00 cash index, Apr 1982 - May 2020 (Table 12 Panel A, p. 394): r_LH on r_ONFH 5.14*** (t 3.36), R2 0.96%; on r_ROD 5.98*** (t 4.78), R2 3.28%.
- Bonds R2 0.64% (OOS 0.60), commodities 0.15%, currencies 0.19% (r_ROD).
- Horse race (Table 3 p. 384): equity, r_ROD vs r_ONFH jointly: b_ONFH 1.14 (t 1.39, n.s.), b_ROD 3.65*** (5.28), R2 2.49%. When signs differ, b_ONFH is -3.71*** and b_ROD 3.59*** => the day's whole path, not the first half hour, drives the effect.
- Not cross-sectional seasonality: adding yesterday's last-half-hour return (Table 4) leaves b_ROD ~unchanged (4.14, t 7.50); coefficient on r_LH(t-1) is negative for equities (-6.81, t -2.75).

### Timing strategy (eq. 12, Table 6, p. 386-387) - equity-index futures, 1/N portfolio, annualised, 1974-2020
- Rule: long during the last half hour if the predictor return > 0, short otherwise. NO transaction costs in the table.
- eta(r_ONFH): avg 4.21%, sd 3.95%, SR 1.07, success rate 0.55; eta(r_ROD): avg 6.86%, sd 3.96%, SR 1.73, success 0.55; eta(r_ONFH & r_ROD agree, else flat): 5.47%, sd 3.42, SR 1.60, success 0.61. Always-long last half hour: 0.44%, SR 0.11; buy & hold 8.76%, sd 17.29, SR 0.51. Bonds SR 1.62, commodities 1.42, currencies 0.87 (r_ROD). Strong in Feb-May 2020 (p. 386).
- Costs (p. 386): "we do not consider transaction costs ... exploiting the effect in the S&P 500 futures yields a positive net Sharpe ratio when we assume transaction cost equal to a tick." No number is reported. NOT quantified in the paper.

### Subsamples / stability (Table 5, p. 385)
- Equity pooled, r_ROD: 1974-1999 b = 5.96*** (t 4.80), R2 3.41%; 2000-2020 b = 3.98*** (t 6.65), R2 2.34%. r_ONFH alone: 3.73 (R2 0.53%) vs 4.97 (R2 1.67%). Text (p. 384): "The results are similar in the first and second half of our sample." Slope on r_ROD is smaller after 2000 but still significant. No split after 2010 or 2013; no evidence in this paper on post-2013 decay (sample ends May 2020, only pooled across 17 markets). No separate out-of-sample period other than the expanding-window OOS R2.

### Conditioning: gamma and ETF demand
- Gamma measure (p. 388): Net Gamma Exposure NGE of S&P 500 option market makers, built from OptionMetrics open interest, 1996-2017, extended to May 2020 with SqueezeMetrics data (checked vs OptionMetrics 2002-2017, "virtually identical", fn. 7). Assumptions: market makers are long all calls and short all puts; NGE_C = Gamma*OI*100*P_t, NGE_P = Gamma*OI*(-100)*P_t, summed over strikes/maturities and divided by index market value (eq. 13-15). Days: 2,930 with NGE<0 and 3,158 with NGE>=0. Only listed cash options; OTC not captured (fn. 8). This is a paid/derived proxy (OptionMetrics, SqueezeMetrics); no free proxy is used.
- Table 7 (S&P 500 futures, Jan 1996 - May 2020, NW t): NGE(t-1) >= 0: b_ROD = 0.82 (t 1.03), R2 0.05%; NGE(t-1) < 0: b_ROD = 6.63*** (t 4.78), R2 3.58%. => no momentum on positive-gamma days.
- Table 8 (p. 389): interaction b(NGE*r_ROD) = -123.04*** (t -3.42); with indicator I(NGE<=0)*r_ROD = 5.05*** (t 3.04); r_ROD alone 5.08*** (4.72), R2 2.32%; best fit R2 4.63%.
- Leveraged ETFs (Cheng-Madhavan rebalancing = NAV*(x^2-x)*r; Table 9, June 2006 - May 2020): LETF market share interaction with r_ROD, equity: 1.79** (t 2.20) (no FE; same 1.79 with FE); diff-in-diff specification 2.94*** (t 3.10); bonds 0.67** (1.96). Fig. 4: LETF share vs t(b_ROD) slopes upward across markets. Data: daily NAV from Bloomberg.
- Intraday jumps (Table 10): cumulative return up to a jump predicts post-jump returns (intraday hedging).
- Closing-time test (Table 12 Panel B, 16:15 futures close): r_ROD does NOT predict the 16:00-16:15 return (e.g. r_c-15 on r_ROD -0.37, t -0.97) => consistent with hedging at the 16:00 cash/option/LETF settlement, against late informed trading.
- NOT in the paper: breakdowns by volatility, volume, recessions, news days (grep of the full text and the working paper: no such tables; only a remark that the effect was strong in Feb-Mar 2020). These conditionings are in GHLZ.

### Reversal over the next days (Fig. 5, Table 11, p. 392-393)
- Regress next-day / next-2-day / next-3-day close-to-close return on today's r_LH. Equity futures: b = -14.51* (t -1.70), -29.05*** (t -3.16), -27.98*** (t -2.61); R2 0.13 / 0.27 / 0.17%. Bonds: -19.64** at 3 days; commodities -12.22** at 3 days; currencies n.s. Text: predictive power of r_ROD "reverts to zero" in two days for equity and commodity futures, three for bonds, one for currencies. Interpreted as transitory price pressure (hedging) rather than news.

## 2. Gao-Han-Li-Zhou (GHLZ 2018, JFE 129(2):394-414) - NOT VERIFIED (no full text obtained)
What is known from secondary sources and memory (flagged):
- Data: S&P 500 ETF (SPY) high-frequency, 1993-2013 (abstract; confirmed by SSRN listing text, Rutgers page, blog). Ten equity ETFs plus one bond ETF (BDLM p. 381 describes GHLZ this way: VERIFIED as a description of GHLZ inside BDLM).
- Definition (BDLM p. 381 and Reading paper eq. 1, both describing GHLZ): first half-hour return r_1 = P(first 30 min)/P(prev close) - 1, i.e. INCLUDES overnight, the previous-day close to 10:00; last half-hour r_13 = P(close)/P(15:30) - 1. Regression r_13 = a + b*r_1 (+ r_12, the 15:00-15:30 return, as second predictor). BDLM: GHLZ find r_ONFH strongest, then r_SLH. [secondary VERIFIED]
- In-sample R2 of about 1.6% for the headline SPY regression (Reading paper fn. 9 and the blog both quote "R2 = 1.6%"): secondary. Memory (NOT VERIFIED): R2 rises to ~3.3-3.5% with the 12th half-hour predictor; OOS R2 about 1% or more; timing strategy long/short at 15:30 with annualised return of roughly 6.7% and Sharpe about 1.1 (SPY), t-stats of the first-half-hour coefficient near 5 in the 1993-2013 sample. Do not rely on these figures; the paper must be read.
- Conditioning (abstract, NOT VERIFIED at table level): stronger on volatile days, high-volume days, recession days, days with macro news (CPI/FOMC etc.). Reading paper (describing GHLZ) uses financial-crisis period 2 Dec 2007 - 30 Jun 2009 and OECD recession dummies "following Gao et al."; for 16 countries recession slope 4.05 vs expansion 2.52 (Reading, own data, not GHLZ's).
- Mechanism (abstract): rebalancing and informed late-day trading; no gamma data.
- Close definition, half days, holidays, transaction costs: NOT VERIFIED for GHLZ.

## 3. Later evidence on post-2013 persistence (all weak; none peer-reviewed US replication found)
- Temperance Capital Substack, 19 Nov 2026 (AI-assisted blog, NOT peer reviewed; read in full): https://temperancecapital.substack.com/p/market-intraday-momentum-replicates . SPY 1-minute bars, 2000-08-01 to 2019-12-31, 4,785 sessions; early-close days dropped; predictor = prev close to 10:00, target = 15:30-16:00, Newey-West 5 lags. Whole sample slope 0.060, t 3.30, R2 1.39%. By period: 2000-2007 slope 0.053 (t 3.31); 2008-2012 0.091 (t 2.64); 2013-2019 0.003 (t 0.20); yearly slopes zero or negative every year 2015-2019; 2008 alone slope 0.202, R2 7.0%. Mean |last half hour return| 20.1 bp, sd 34 bp. In sample, no holdout.
- FirmTape post on DEV, 27 Aug 2026 (vendor blog, single author; read): https://dev.to/firmtape/intraday-momentum-is-dead-in-the-0dte-era-we-measured-it-on-1085-spx-sessions-43g0 . SPX, 1,085 sessions 2022-04-14 to 2026-08-20, rest-of-day return (open to 30 min before close; no overnight) vs last-30-min return: slope +0.006 +/- 0.009 overall (t 0.6); by year 2022 +0.009 (t 0.4), 2023 +0.002 (0.1), 2024 -0.016 (-0.7), 2025 +0.016 (1.0), 2026 -0.012 (-0.6). Conditional on a short-gamma 0DTE dealer book at 15:30: extra +0.055 (t 3.1), only 15% of sessions, holdout rests on four days. Treat as suggestive only.
- Search snippet only (NOT VERIFIED, not opened): Diva-portal thesis "Intraday Momentum and Return Predictability" (https://www.diva-portal.org/smash/get/diva2:1878991/FULLTEXT01.pdf; download failed) reportedly finds predictability disappears out of sample.
- Reading working paper (Intraday Time Series Momentum: International Evidence, https://centaur.reading.ac.uk/95566/1/Accepted-Version.pdf, read): 16 markets, 2005-2017 sample, first-half-hour slope significant in 12/16; pooled 2.86 (t 7.53); US scaled slope 18.28; not a US post-2013 test.

## 4. Implications for a causal implementation (analysis, not from papers)
- BDLM's winning predictor is r_ROD (prev 16:00 close to 15:30), target 15:30-16:00 at the 16:00 cash close; the futures 16:15 settlement shows no effect, so a fill at the 16:00 cash close/MOC-type price is what the effect lives in.
- BDLM S&P-only OOS R2 for r_ONFH is negative (-1.68%); only r_ROD is robustly positive (2.29%).
- No published net-of-cost number for S&P 500 exists in either paper; BDLM gives only the qualitative one-tick statement.
