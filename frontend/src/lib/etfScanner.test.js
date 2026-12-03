import {
    DASH, POLL_ACTIVE_MS, POLL_IDLE_MS, dbNotice, fmtFracPct, fmtPct, fmtPrice, isValidTicker, levelPosition,
    monthlyJsonText, monthlyView, outcomeRow, pollIntervalMs, sectorList, signalRow, stateMeta, summaryTiles,
} from "./etfScanner";
import { monthlyPayload, outcomesPayload, signalsPayload, universePayload } from "./__fixtures__/etfScannerPayload";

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
    it("an active signal shows the four levels and where the entry sits", () => {
        const r = signalRow(signalsPayload().signals[0]);
        expect([r.peak, r.entry, r.tp, r.sl]).toEqual(["100.00 EUR", "96.000 EUR", "99.500 EUR", "95.040 EUR"]);
        expect(r.gain).toBe("+3.65 %");
        expect(r.risk).toBe("−1.00 %");
        expect(r.rewardRisk).toBe("3.65×");
        expect(r.drawdown).toBe("-4.0 %");
        expect(r.stopMode).toBe("intraday");
        expect(r.barsSeen).toBe("2/20");
        expect(r.expiresOn).toBe("2026-09-29");
        expect(r.entryPos).toBeCloseTo((96 - 95.04) / (99.5 - 95.04), 9);
        expect(signalRow({}).tp).toBe(DASH);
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
});
