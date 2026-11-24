# Free S&P 500 intraday history: source evaluation (metadata only)

> Written by a Sonnet subagent of the S3 session (2026-11-23/24) and reread by the main session; every fact carries its own VERIFIED / NOT VERIFIED mark. Not edited except for removing local scratch paths.

Date of test: 2026-11-23. Sandbox: Linux, outbound HTTPS through the agent proxy, curl / python urllib, UA "Mozilla/5.0".
Rule followed: no price column or return was printed, inspected or computed; only timestamps, volume, row counts, file sizes, documentation text.
Nothing dated on/after 2026-08-01 was downloaded as data. (Exception, disclosed: for the HF `thillsss` files I read ONE timestamp from the last line by HTTP Range to learn the span; the other fields of that line were discarded unread.)
Every fact is marked VERIFIED (seen by me in this session: command + output) or NOT VERIFIED (memory / secondary / not tested).
Files: each source in its own directory under `(local scratch folder of the session, not committed) parsers (`meta.py`, `meta2.py`, run with `python -I` from `/tmp`) in `src_eval/`.

## Summary table

| source | instrument | reachable from sandbox | granularity | first date | last date checked | time zone (how) | session hours | gaps found | bid/ask/trade | licence / terms | key/login | verdict |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| HistData.com | SPXUSD (S&P 500 CFD; also NSXUSD, UKXGBP, JPXJPY, ...) | yes (curl 200; POST /get.php with `tk` token worked) | M1 (1 min), bar only exists if a tick occurred | 2010-11-14 18:00 (VERIFIED from file) | 2026-07-31 16:13 (monthly file 2026-07; later months exist on the site, NOT downloaded) | EST fixed UTC-5, no DST (docs VERIFIED + daily-break check VERIFIED) | ~24 h: Sun 18:00 -> Fri ~17:00 EST, break 17:00-18:00 EST every day | 1 weekday with zero rows per file (holiday: 2010-12-24, 2012-12-25, 2024-03-29); 2012 and 2010 thin intraday (median 913 and 769 rows/day vs 1277 in 2024); 2013 not tested | bid only (docs); volume column all 0 (VERIFIED) | "no warranty ... use at your own will and risk" (no formal licence text found) | no | USABLE as primary candidate for a CFD proxy; fixed-EST and tick-driven minutes need care |
| Stooq | ^SPX, SPY.US | host reachable (200) but every data URL returns a JS-challenge page | n/a | n/a | n/a | n/a | n/a | n/a | n/a | not read | n/a | NOT USABLE from curl (JS verification wall; not bypassed) |
| Finam export | SPY / S&P 500 | export.finam.ru answers (HTTP 400 "missing field `em`"), www.finam.ru 403 | n/a | not tested | n/a | n/a | n/a | n/a | n/a | not read | no (NOT VERIFIED) | NOT DETERMINABLE (instrument id `em` unobtainable because www.finam.ru is 403; not guessed) |
| Kibot free | none for S&P | yes (200 after redirect) | 1-min samples | n/a | n/a | n/a | RTH | n/a | trade | not read | account for daily | NO: free intraday only IBM, OIH (last 3 months), tick IVE, WDC |
| FirstRate Data free | SPY, ES, SPX listed | yes | 1/5/30/60 min | n/a | n/a | n/a | n/a | n/a | trade | not read | no sign-up (page text) | NO for history: "two weeks" per ticker (NOT downloaded) |
| Pi Trading | SPX, ... | yes | 1 min | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | NO: paid DVD only, no free sample found |
| BacktestMarket | S&P 500 (ES), S&P Cash | yes (307 then 200) | 1 min | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | NO: paid, no free S&P sample found |
| HF `thillsss/SPX-MES-VIX-data` | SPX cash 1-min, MES | yes | 1 min | 2008-01-02 08:30 CT (VERIFIED header + first row) | 2026-11-16 (past cut-off; not downloaded) | CT per file name (NOT VERIFIED) | 08:30-15:20+ CT = cash session (inferred from two timestamps) | not measured (file 96 MB > cap) | OHLC(+?) 5 cols | NONE: no README, no licence field | no | FLAG: provenance unknown, format suggests a paid vendor (FirstRate-style); redistribution rights unknown |
| HF `Khanhpham1992/es-futures-1m` (identical file in `msj-21/es-futures-1m`) | ES continuous | yes | 1 min | 2020-11-17 00:00 UTC (VERIFIED) | 2024-07-19 20:59 UTC | UTC (dtype tz=UTC, VERIFIED) | ~23 h Globex, UTC hours 21-22 thin | 528 distinct days in 3.7 years; 484 weekdays with zero rows (VERIFIED) | trade, volume int | NONE (no README) | no | NOT USABLE: sparse, provenance unknown |
| HF `h0d4r1/SPX` | SPXUSD M1 (MT format) | yes | 1 min | 2010 | 2023 (2013 file missing, 2024+ missing) | as HistData (NOT VERIFIED for the mirror) | as HistData | 2013 missing | bid | "apache-2.0" tag, README 31 bytes | no | = mirror of HistData (file names DAT_MT_SPXUSD_M1_YYYY.csv); licence label cannot be trusted; use HistData directly |
| HF `CarlosSilva1/us500-ticks` | US500 CFD ticks | yes | tick (ms), 90 M rows | 2021-05-24 | 2026-05-24 (card) | UTC (card) | CFD | not measured | bid + ask | card: cc-by-4.0, "Sourced from Dukascopy via Tickstory" (Dukascopy terms NOT VERIFIED) | no | candidate bid/ask 2021-2026 only; ~1 GB; aggregation to 5 min needed |
| HF `mito0o852/OHLCV-1m` | US stocks (SPY present? NOT VERIFIED) | yes | 1 min | card says 1992 | 2026-03 | UTC (card) | n/a | n/a | trade | no licence; "originally sourced from Finnhub" | no | NOT USABLE: files 20-320 MB each, 1992 minute data implausible |
| GitHub search hits | various | search API yes, repo contents API 403 for this session | - | - | - | - | - | - | - | - | - | none verified (see section 5) |
| Yahoo Finance | SPY, ^GSPC, ES=F | not tested (documented only) | 1m / 5m | last ~7-30 d / 60 d | - | - | - | - | - | - | no | useless for 2005-2026-07 |

## 1. HistData.com (SPXUSD)

Reachability. VERIFIED: `curl https://www.histdata.com/` -> 200; download page `.../?/ascii/1-minute-bar-quotes/spxusd/2012` -> 200, contains a form `POST /get.php` with hidden fields `tk, date, datemonth, platform=ASCII, timeframe=M1, fxpair=SPXUSD`. VERIFIED: a curl POST with those fields (Referer set, token taken from the page) returned a zip (HTTP 200, 261,120 B for 2010; 2,179,331 B for 2012; 4,570,331 B for 2024; 417,248 B for 2026-07). Requests 1+ s apart, no 429.

Index/instrument symbols. VERIFIED from the "1-minute-bar-quotes" index page: SPXUSD, NSXUSD, UDXUSD, UKXGBP, JPXJPY, HKXHKD, GRXEUR, FRXEUR, ETXEUR, AUXAUD, plus WTIUSD, BCOUSD, XAUUSD, XAGUSD and the FX pairs. FAQ: "SPX/USD = S&P 500 in USD", "UDX/USD = US DOLLAR INDEX in USD".

Available span. VERIFIED from the SPXUSD page: yearly zips 2010 ... 2025, monthly zips 2026/1 ... 2026/11. (Months 2026-08..2026-11 were NOT downloaded.) VERIFIED first row of the 2010 file: `20101114 180000`; so first data = 2010-11-14 18:00 (a Sunday evening). Also on the site: tick data and other timeframes (NOT VERIFIED here).

Format. VERIFIED: semicolon-separated, 6 fields per row: `YYYYMMDD HHMMSS;O;H;L;C;volume` (prices not looked at). Zip also contains a `.txt` status report listing "Gap of NNs found between ..." lines (VERIFIED it exists; contents beyond the first lines not read).

Granularity. 1-minute bars, but a minute appears only if at least one tick arrived (VERIFIED: rows/day well below 1440; status report lists gaps of 60-73 s).

Bid/ask. VERIFIED (FAQ text): "All timeframes that are bar based, like M1 ... the bar prices: Open, High, Low, Close in the data files are based on the tick Bid price. The Ask price is only included in the Tick data". Volume: VERIFIED all 334,398 rows of 2024 have volume field == "0" (and the same holds for the checked file; 2010/2012 not checked).

Time zone. VERIFIED (FAQ, https://www.histdata.com/f-a-q/): "The timezone of all data is: Eastern Standard Time (EST) time-zone WITHOUT Day Light Savings adjustments." Counts check (VERIFIED, 2024 file): the daily break stays at 17:00-18:00 in the file clock all year (hour 17 has 0 rows in every month except March (792) and October (299), the weeks around the US DST change; hour 18 is the restart). A clock that followed New York DST would move the break by one hour between winter and summer. Consistent with a fixed UTC-5 stamp. Caveat: this shows the stamps do not shift with DST; it does not prove which UTC offset (docs say -5).
Consequence: US cash session 09:30-16:00 New York = 09:30-16:00 file time in winter, 10:30-17:00 file time in summer (derivation, NOT VERIFIED on data).

Session hours (VERIFIED from row counts by hour, 2024): hours 00-15 and 18-23 each ~14-15.5k rows (= ~313 days x 60 min = 18.8k possible), hour 16 only 3,410 rows, hour 17 1,091 rows. Days with rows by weekday include Sunday (evening open at 18:00) and Monday-Friday; no Saturday rows. So ~23-24 h/day, Sunday 18:00 to Friday ~17:00 file time. Rows by hour 2012: hours 03-15 ~12-15k of 18.7k possible, hours 17 only 2,309; lower coverage than 2024.

Per-file statistics (VERIFIED by `meta.py`; times in file clock):

| file | rows | first | last | distinct dates | weekday dates with zero rows | min / median / max rows per date |
|---|---|---|---|---|---|---|
| 2010 | 29,008 | 2010-11-14 18:00:00 | 2010-12-31 14:57:00 | 41 | 1 (2010-12-24) | 152 / 769 / 1134 |
| 2012 | 251,514 | 2012-01-03 06:00:00 | 2012-12-31 16:58:00 | 311 | 1 (2012-12-25) | 129 / 913 / 1223 |
| 2024 | 334,398 | 2024-01-01 18:00:00 | 2024-12-31 16:12:00 | 313 | 1 (2024-03-29, Good Friday) | 244 / 1277 / 1335 |
| 2026-07 | 30,108 | 2026-07-01 00:00:00 | 2026-07-31 16:13:00 | 27 | 0 | not computed |

Notes: dates here are the calendar date of the stamp, and a Sunday evening session counts as its own date (about 52 Sundays per year). 2012 starts on 2012-01-03 06:00 (nothing on 2012-01-02, a US holiday, nor earlier on 01-03). Other US holidays (e.g. 2012-07-04, 2024-07-04) were NOT specifically checked and are not in the zero-day list, so the feed seems to carry thin CFD ticks on those days (inference; NOT VERIFIED). Only 4 files were read; the other years are NOT VERIFIED (2013 etc.).

Licence / terms. VERIFIED text on the home, FAQ and download pages: "Since it's free data, you'll not get from us any kind of warranty or certification. Use the data at your own will and risk." No terms-of-use page found (https://www.histdata.com/terms-of-use/ -> 404). The zip's status report header says "HistData.com (c) 2012". No explicit redistribution licence: NOT VERIFIED beyond the above. FTP/SFTP download is also documented (https://www.histdata.com/download-by-ftp/, not tested).

Instrument nature. A broker CFD price of the S&P 500 (the page says "S&P 500 in USD"); it is not the cash index SPX nor ES; origin of the quotes (which broker feed) is not stated: NOT VERIFIED. Automatic updates via https://www.histdata.com/automatic-updates-forex-historical-data/ exist (not read).

Verdict: the only source found that offers free, no-login, 1-minute S&P 500 history back to 2010-11 with a documented time zone. Limits: CFD bid only, fixed EST clock, no volume, tick-driven missing minutes (thin early years), start 2010 not 2005.

## 2. Stooq

VERIFIED: `https://stooq.com/` -> 200 (openresty). `https://stooq.com/q/d/l/?s=spy.us&i=5` and `...?s=^spx&i=d` -> 200 but the body is a ~800 B page "This site requires JavaScript to verify your browser" (meta robots noindex), i.e. a JS challenge, not CSV. `...?s=^spx&i=5` and `https://stooq.com/db/h/` -> connection failed (000) on this try. `https://stooq.pl/` -> 000 (not reachable from sandbox). Not bypassed. Documented intraday depth: NOT VERIFIED (from memory Stooq offers 5-minute only for a short recent window; I cannot confirm). Verdict: not usable from the sandbox; for the user's own machine it would need a test.

## 3. Finam export

VERIFIED: `https://www.finam.ru/` -> 403 (nginx); `https://export.finam.ru/` -> HTTP 400 `Failed to deserialize query string: missing field "em"` (so the service answers and wants the numeric instrument id `em`). The `em` of SPY / S&P 500 could not be looked up (finam.ru 403) and I did not guess. Coverage, terms, login: NOT VERIFIED. Verdict: NOT DETERMINABLE.

## 4. Kibot / FirstRate / Pi Trading / BacktestMarket

Kibot. VERIFIED (page https://www.kibot.com/free-historical-intraday-data.html, 200): "Free one-minute intraday data ... covering the most recent three months": IBM (paid history from Jan 1998) and OIH (paid from Dec 2011); one month of tick and aggregate bid/ask for IVE and WDC; free daily (EOD) for every US stock/ETF with a guest account (login). No SPY, ES or SPX free intraday. Terms not read.
FirstRate Data. VERIFIED (https://firstratedata.com/free-intraday-data, 200): "Download two weeks of intraday data for any ticker listed below: 1-minute, 5-minute, 30-minute, 1-hour and daily bars ... No sign-up needed." Tickers listed include SPY, E-Mini S&P 500 (ES), S&P 500 (SPX). Two weeks only; not downloaded; terms not read. Useless for a 2005-2026 history; only a format sample.
Pi Trading. VERIFIED (https://pitrading.com/historical-data.html and /historical-market-data.html, 200): products are paid DVD-ROM packages of one-minute data including indices; no free sample found on those pages.
BacktestMarket. VERIFIED (https://www.backtestmarket.com/en/historical-data/stock-indices): paid packs "S&P 500 Pack", "S&P 500 Pack Back Adjusted", "S&P Cash" (prices in EUR); no free S&P sample found on the page (a "Free" item on the home page is an EA product, not data).

## 5. Hugging Face and GitHub

HF searches (https://huggingface.co/api/datasets?search=..., 200, terms: spy, sp500, s&p 500, es futures, spx, intraday, minute bars, ohlcv, stock 1min, e-mini, us500). Candidates examined by metadata only (file lists via `?blobs=true`, README text):

- `thillsss/SPX-MES-VIX-data` (VERIFIED metadata): files `SPX_full_1min_CT.txt` (96.7 MB), `MES_full_1min_continuous_absolute_adjusted_CT_market_close.txt` (104.6 MB), `..._market_open.txt` (41.8 MB), `VIX_daily.txt`, `mnq_minute_data_CT.txt` (72 MB). No README, no licence field, no provenance. By HTTP Range (header + first row, last row; timestamp field only): SPX 1-min from 2008-01-02 08:30:00 to 2026-11-16 15:20:00 (CT per file name); MES from 2019-05-05 17:00:00 to 2026-11-16 17:33:00; MNQ 2022-01-02 to 2025-09-03. Files not downloaded (over my cap), so rows, gaps and days NOT measured. Flag: provenance unknown; "full 1min ... absolute_adjusted" naming looks like a commercial vendor's product, so redistribution rights are doubtful; time zone CT is only inferred from names and from 08:30 = cash open in Chicago time.
- `Khanhpham1992/es-futures-1m` and `msj-21/es-futures-1m` (byte-identical size 14,918,499 B for `es_continuous_1m.parquet`; the second is a copy): downloaded and read only `datetime` and `instrument_id` (VERIFIED): 646,948 rows, 2020-11-17 00:00 UTC to 2024-07-19 20:59 UTC, 528 distinct UTC dates, 484 weekdays with zero rows in that span (the data is long stretches of missing days), 15 distinct instrument ids (contracts), time-of-day UTC hours 21-22 thin (daily break). No README/licence/provenance. Not usable.
- `h0d4r1/SPX` (VERIFIED file names): `DAT_MT_SPXUSD_M1_{2010,2011,2012,2014..2023}.csv`: a repackaged HistData SPXUSD M1 export (MetaTrader format) with a README of 31 bytes and tag `license: apache-2.0`. The licence tag was put by the uploader, who is not the data owner: do not rely on it. Missing 2013 and 2024+.
- `CarlosSilva1/us500-ticks` (VERIFIED card): US500 CFD tick bid/ask, ms timestamps UTC, 2021-05-24 -> 2026-05-24, ~90 M rows, 97 parquet files up to ~25 MB each (~1 GB), `license: cc-by-4.0`, "Sourced from Dukascopy via Tickstory". Dukascopy's own redistribution terms: NOT VERIFIED. Only 5 years, post-2021, and bid/ask ticks (aggregation to 5 min possible). Did not download.
- `mito0o852/OHLCV-1m` (VERIFIED card): "US stock minute data 1992-2026, originally sourced from Finnhub", 411 monthly parquet files (22 MB for 1992 months, 290-320 MB for 2024 months), no licence. Whether SPY is present: NOT VERIFIED (files too large). 1-minute data from 1992 is implausible for a free API source, so provenance is doubtful.
- `deerfieldgreen/stk-intraday-data-5min` (VERIFIED card): one parquet, 1,099,083 rows of (date, symbol, OHLCV) 5-minute bars, 36.8 MB, no licence/provenance, symbols and span not read. NOT VERIFIED whether SPY is in it.
- `misikoff/SPX` (VERIFIED): single `^SPX.csv` 1.7 MB, MIT tag, certainly too small for intraday (likely daily; NOT VERIFIED).

GitHub. `gh api -X GET search/repositories` works (search only); reading repo contents returned HTTP 403 "GitHub access to this repository is not enabled for this session" (not circumvented), so no repo was inspected. Search hits (descriptions only; provenance and data NOT VERIFIED):
- `ICC05/SP500-ETF-5-minutes-dataset`: "Cleaned S&P500 ETF 5-minute return dataset (1990-2013) and the Python code used to build it" (created 2026-10-02, licence null). A returns dataset, so unsuitable for price bars; source unknown.
- `getdata-finance/spx500-1m-ohlcv-index-historical-data` (MIT, 7.2 MB, 2026-09-26): "Ultra high-quality 1-minute OHLCV ... SPX500 ... Global sessions"; a vendor sample (span unknown, repo size 7 MB suggests short).
- `chemicoPy/SP500-data` (licence null, 715 MB): 1/5/30-minute and daily S&P 500 data "via Alpha Vantage API" (created 2021: Alpha Vantage free intraday historically covers ~2 years, so span probably short; NOT VERIFIED).
- `unaifmm/information-diffusion-nasdaq-sp500` (MIT): "10 years of 1-minute data and 1-second data" for Nasdaq-100 and S&P 500 futures/ETFs: probably code only; data provenance NOT VERIFIED.

## 6. Yahoo Finance (documented limits only; nothing downloaded)

NOT VERIFIED (from memory of the yfinance/Yahoo documentation, and the project CLAUDE.md mentions yfinance 15m/5m `period="60d"` = 60 sessions): 1m about 7 days per request and about 30 days back; 5m, 15m about 60 days back; hourly about 730 days. Only recent history, so useless for 2005-2026-07.

## Recommendation

1. HistData SPXUSD M1 is the only verified free, key-less, deep source (2010-11 -> 2026-07). It is a CFD, bid only, with a fixed UTC-5 clock and tick-driven minutes. Aggregation to 5 minutes is straightforward; US cash hours move by one hour between winter and summer in file time.
2. Nothing found free before 2010-11 and nothing with real index/ES volume. Free-sample vendors give only 2 weeks to 3 months.
3. HF/GitHub mirrors without provenance should not be used as a holdout or confirmatory source; `thillsss` SPX (2008-2026, CT) is the largest but its rights and provenance are unknown.
