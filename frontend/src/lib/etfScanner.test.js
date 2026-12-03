import {
    DASH, DISCLAIMER_TEXT, POLL_ACTIVE_MS, POLL_IDLE_MS, VENUES, VENUE_OPTIONS, candidateRow, dbNotice, fmtFracPct,
    fmtPct, fmtPrice, idiosyncraticMeta, isValidTicker, levelPosition, monthlyJsonText, monthlyView, outcomeRow,
    paramsView, pollIntervalMs, scopeArgs, sectorList, sectorOptions, signalRow, stageView, stateMeta, summaryTiles,
    universeTile,
} from "./etfScanner";
import {
    candidatesPayload, monthlyPayload, outcomesPayload, signalsPayload, statusPayload, universePayload,
} from "./__fixtures__/etfScannerPayload";

describe("formatting never prints NaN or undefined", () => {
    it.each([null, undefined, "", NaN, Infinity, "x"])("%p → dash", (v) => {
        expect(fmtFracPct(v)).toBe(DASH);
        expect(fmtPct(v)).toBe(DASH);
        expect(fmtPrice(v, "EUR")).toBe(DASH);
    });
    it("formats fractions, percents and prices", () => {
        expect(fmtFracPct(0.036458)).toBe("+3.65 %");
        expect(fmtFracPct(-0.01)).toBe("-1.00 %");
        expect(fmtPct(3.6458, 2, true)).toBe("+3.65 %");
        expect(fmtPrice(99.5, "EUR")).toBe("99.500 EUR");
        expect(fmtPrice(510.2, "USD")).toBe("510.20 USD");
        expect(fmtPrice(7123.4, "GBX")).toBe("7123.4 GBp");
    });
    it("validates tickers like the backend", () => {
        expect(isValidTicker(" eunl.de ")).toBe(true);
        expect(isValidTicker("bad ticker!")).toBe(false);
    });
});

describe("views", () => {
    it("an active signal shows the four levels, the 3 % close stop and where the entry sits", () => {
        const r = signalRow(signalsPayload().signals[0]);
        expect([r.peak, r.entry, r.tp, r.sl]).toEqual(["100.00 EUR", "96.000 EUR", "99.500 EUR", "93.120 EUR"]);
        expect(r.gain).toBe("+3.65 %");
        expect(r.risk).toBe("−3.00 %");
        expect(r.rewardRisk).toBe("1.22×");
        expect(r.drawdown).toBe("-4.0 %");
        expect(r.stopMode).toBe("chiusura");
        expect(r.stopPct).toBe("−3.0 %");
        expect(r.isolated.label).toBe("isolato");
        expect(r.isolated.detail).toBe("SWDA.MI -0.4 % nelle k sedute");
        expect(r.universeSize).toBe("1043");
        expect(r.barsSeen).toBe("2/20");
        expect(r.expiresOn).toBe("2026-09-29");
        expect(r.entryPos).toBeCloseTo((96 - 93.12) / (99.5 - 93.12), 9);
        expect(signalRow({}).tp).toBe(DASH);
        expect(signalRow({}).stopPct).toBe(DASH);
    });
    it("a row from before the two-stage scanner keeps its 1 % intraday stop and shows no flag", () => {
        const legacy = outcomeRow(outcomesPayload().outcomes[1]);
        expect(legacy.sl).toBe("95.040 EUR");
        const r = signalRow({ ...signalsPayload().signals[0], stop_pct: null, sl_pct: 0.01, stop_mode: "intrabar",
            idiosyncratic_flag: null, benchmark: null, market_drawdown: null, universe_size: null });
        expect([r.stopPct, r.stopMode, r.isolated.label, r.universeSize]).toEqual(["−1.0 %", "intraday", DASH, DASH]);
    });
    it("the idiosyncratic label: isolated, systemic, unknown", () => {
        expect(idiosyncraticMeta(1, "SPY", 0.001)).toMatchObject({ label: "isolato", tone: "positive" });
        expect(idiosyncraticMeta(0, "SPY", 0.031)).toMatchObject({ label: "sistemico", tone: "warning",
            detail: "SPY -3.1 % nelle k sedute" });
        expect(idiosyncraticMeta(null, null, null)).toEqual({ label: DASH, tone: "muted", detail: null });
        expect(idiosyncraticMeta(undefined, "SPY", undefined).detail).toBe(`SPY ${DASH} nelle k sedute`);
    });
    it("levelPosition is clipped and null without coherent levels", () => {
        expect(levelPosition(100, 95, 99)).toBe(1);
        expect(levelPosition(90, 95, 99)).toBe(0);
        expect(levelPosition(96, 99, 95)).toBeNull();
        expect(levelPosition(null, 95, 99)).toBeNull();
    });
    it("outcomes carry the conservative state and the optimistic alternative", () => {
        const [tp, sl] = outcomesPayload().outcomes.map(outcomeRow);
        expect([tp.label, tp.tone, tp.ret, tp.optimisticLabel]).toEqual(["TP raggiunto", "positive", "+3.65 %", null]);
        expect([sl.label, sl.ambiguous, sl.optimisticLabel, sl.retOptimistic]).toEqual(["Stop", true, "TP raggiunto", "+3.65 %"]);
        expect(sl.retTone).toBe("negative");
        expect(stateMeta("NOPE").label).toBe("NOPE");
    });
    it("summary tiles", () => {
        const t = Object.fromEntries(summaryTiles(outcomesPayload().summary).map((x) => [x.key, x]));
        expect(t.closed.value).toBe("2");
        expect(t.tp.value).toBe("50.0 %");
        expect(t.ret.value).toBe("+1.32 %");
        expect(t.ret.sub).toContain("+3.65 %");
        expect(t.days.value).toBe("2");
        expect(summaryTiles(undefined).map((x) => x.value)).toEqual(["0", DASH, DASH, DASH, DASH]);
    });
    it("monthly view: tickers, newest month first, the incomplete month flagged", () => {
        const v = monthlyView(monthlyPayload().rows);
        expect(v.tickers).toEqual(["EUNL.DE", "SXR8.DE"]);
        expect(v.ticker).toBe("EUNL.DE");
        expect(v.rows.map((r) => r.month)).toEqual(["2026-10", "2026-09", "2026-08"]);
        expect(v.rows[0].complete).toBe(false);
        expect(v.rows[0].ret).toBe("-2.32 %");
        expect(v.rows[2].ret).toBe(DASH);
        expect(monthlyView(monthlyPayload().rows, "SXR8.DE").rows).toHaveLength(1);
        expect(monthlyView(null).ticker).toBeNull();
        expect(JSON.parse(monthlyJsonText(monthlyPayload().rows))).toHaveLength(4);
    });
    it("sectors, polling and database notices", () => {
        expect(sectorList(universePayload().by_sector)[0]).toEqual({ sector: "broad", n: 16 });
        expect(pollIntervalMs(1)).toBe(POLL_ACTIVE_MS);
        expect(pollIntervalMs(0)).toBe(POLL_IDLE_MS);
        expect(dbNotice({ state: "ok" })).toBeNull();
        expect(dbNotice({ state: "missing" })).toContain("etf_scanner.runner");
        expect(dbNotice({ state: "weird" })).toBe("Database: weird");
    });

    it("the venue and sector scope only carries what is set", () => {
        expect(scopeArgs("", "")).toEqual({});
        expect(scopeArgs("NYSE", "")).toEqual({ venue: "NYSE" });
        expect(scopeArgs("", "defense")).toEqual({ sector: "defense" });
        expect(scopeArgs("MIL", "bonds")).toEqual({ venue: "MIL", sector: "bonds" });
        expect(VENUE_OPTIONS.map((o) => o.value)).toEqual(["", ...VENUES]);
        const opts = sectorOptions({ broad: 400, defense: 25 });
        expect(opts[0]).toEqual({ value: "", label: "Tutti i settori" });
        expect(opts.slice(1).map((o) => o.label)).toEqual(["broad (400)", "defense (25)"]);
        expect(sectorOptions(undefined)).toHaveLength(1);
    });
});

describe("two-stage views", () => {
    it("the universe tile: built, off target, hand catalogue, unreadable", () => {
        const u = statusPayload().universe;
        expect(universeTile(u)).toEqual({ value: "1043", sub: "universo costruito · universe_1000.csv", tone: "positive" });
        expect(universeTile({ ...u, size: 890, within_target: false })).toMatchObject({ value: "890", tone: "warning" });
        expect(universeTile({ ...u, size: 890, within_target: false }).sub).toContain("fuori dall'intervallo 1000–1200");
        expect(universeTile({ ...u, kind: "hand_catalogue", file: "etf_catalogue.csv", size: 72 }))
            .toMatchObject({ value: "72", tone: "warning" });
        expect(universeTile({ state: "unreadable" })).toEqual({ value: DASH, sub: "universo non leggibile", tone: "muted" });
        expect(universeTile(undefined).value).toBe(DASH);
    });
    it("the parameter strip shows the live defaults and follows the payload", () => {
        const p = Object.fromEntries(paramsView(statusPayload().scanner).map((x) => [x.key, x.value]));
        expect(p.trigger).toBe("calo ≥ 4.0 % in k = 3 sedute");
        expect(p.tp).toBe("picco × (1 − 0.5 %)");
        expect(p.sl).toBe("ingresso × (1 − 3.0 %) · sulla chiusura");
        expect(p.stage1).toBe("≥ 2.5 % dal picco · trend regolare");
        expect(p.idio).toBe("SWDA.MI (UE) · SPY (USA) · benchmark < 2.0 %");
        const q = Object.fromEntries(paramsView({ stop_pct: 0.02, stop_mode: "intrabar",
            idiosyncratic: { only_default: true } }).map((x) => [x.key, x.value]));
        expect(q.sl).toBe("ingresso × (1 − 2.0 %) · intraday");
        expect(q.idio).toContain("solo isolati");
        const legacy = Object.fromEntries(paramsView({ sl_pct: 0.01 }).map((x) => [x.key, x.value]));
        expect(legacy.sl).toContain("1.0 %");
        expect(paramsView(undefined).every((x) => !/NaN|undefined/.test(x.value))).toBe(true);
    });
    it("stage view: one row per venue, the errors flagged, the last intraday scan", () => {
        const v = stageView(statusPayload().stages);
        expect(v.stage1.map((r) => r.venue)).toEqual(["NYSE", "XETRA"]);
        const x = v.stage1[1];
        expect([x.universe, x.loaded, x.candidates, x.errors, x.errorTone, x.duration])
            .toEqual(["100", "97", "2", "3", "warning", "41.5 s"]);
        expect(v.stage1[0].errorTone).toBe("neutral");
        expect(v.stage2).toMatchObject({ venue: "XETRA", candidates: "3", evaluated: "3", signals: "1", duration: "2.2 s" });
        expect(stageView(undefined)).toEqual({ stage1: [], stage2: null });
        expect(stageView({ stage1: [{ venue: "MIL", target_session: "x", duration_s: 125 }], stage2: null }).stage1[0])
            .toMatchObject({ duration: "2 min 05 s", universe: DASH, errors: DASH });
    });
    it("a Stage-1 candidate row", () => {
        const [a, , c] = candidatesPayload().candidates.map(candidateRow);
        expect([a.ticker, a.venue, a.last, a.peak, a.drawdown, a.slope, a.r2, a.basis])
            .toEqual(["DFEN.DE", "XETRA", "94.800 EUR", "100.00 EUR", "-5.2 %", "+12.0 %", "0.80", "adj_close"]);
        expect([c.ticker, c.last, c.drawdown]).toEqual(["ITA", "97.300 USD", "-2.7 %"]);
        expect(candidateRow({}).last).toBe(DASH);
    });
    it("the disclaimer states the 3 % close stop and that nothing is withheld by a backtest", () => {
        expect(DISCLAIMER_TEXT).toContain("SL = ingresso −3 % a chiusura di seduta");
        expect(DISCLAIMER_TEXT).toContain("senza alcun blocco derivato da backtest");
        expect(DISCLAIMER_TEXT).not.toContain("−1 %");
    });
});
