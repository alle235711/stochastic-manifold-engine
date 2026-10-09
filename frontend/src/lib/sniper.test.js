import {
    DISCLAIMER_TEXT, POLL_OFF_MS, POLL_ON_MS, TICKER_RE, chartData, fmtAge, fmtBps, fmtNum, fmtPct, fmtPrice,
    fmtR, isActive, isValidTicker, normalizeTicker, openSignalView, pollIntervalMs, signalRows, stateMeta,
    statsView, txt,
} from "./sniper";

const NO_BAD = /\bNaN\b|\bundefined\b|\bnull\b|Infinity/;

const openSignal = (over = {}) => ({
    signal_id: "AAPL|5m|breakout_z|2026-10-09 15:00:00", side: "LONG", status: "pending_fill",
    filled: false, e_ref: 230.12, entry: null, tp: null, sl: null, tp_ref: 231.5, sl_ref: 229.4,
    rr: 2, H: 6, expiry_ny: "2026-10-09 11:30", bar_end_ny: "2026-10-09 11:00", z: 2.31, z_star: 2,
    p_tp_T: 0.0456, p_tp_inf: 0.3323, ev_h0_bps: -12.3, mark: null, unrealized_r: null,
    rule: "breakout_z", ...over,
});

describe("sniper view-model", () => {
    it("validates tickers like the backend SYMBOL_RE", () => {
        expect(TICKER_RE.source).toBe("^[A-Z0-9.\\-^=]{1,15}$");
        expect(isValidTicker(" aapl ")).toBe(true);
        expect(isValidTicker("BRK.B")).toBe(true);
        expect(isValidTicker("^GSPC")).toBe(true);
        expect(isValidTicker("EURUSD=X")).toBe(true);
        expect(isValidTicker("AA PL")).toBe(false);
        expect(isValidTicker("")).toBe(false);
        expect(isValidTicker("A".repeat(16))).toBe(false);
        expect(normalizeTicker(undefined)).toBe("");
    });

    it("never formats NaN / undefined / null", () => {
        for (const f of [fmtNum, fmtPrice, fmtPct, fmtBps, fmtR, fmtAge, txt]) {
            for (const v of [undefined, null, NaN, Infinity, "", "abc"]) {
                const out = f(v);
                expect(typeof out).toBe("string");
                expect(out).not.toMatch(NO_BAD);
            }
        }
        expect(fmtBps(3.21)).toBe("+3.2 bps");
        expect(fmtR(-1.234)).toBe("-1.23 R");
        expect(fmtPct(0.0456)).toBe("4.6%");
        expect(fmtAge(42)).toBe("42 s");
        expect(fmtAge(600)).toBe("10 min");
        expect(fmtPrice(230.1234)).toBe("230.12");
    });

    it("polls every 15 s when on and every 60 s when off or crashed", () => {
        expect(POLL_ON_MS).toBe(15000);
        expect(POLL_OFF_MS).toBe(60000);
        for (const s of ["running", "starting", "waiting_market", "stale_data", "uncalibrated"]) {
            expect(isActive(s)).toBe(true);
            expect(pollIntervalMs(s)).toBe(15000);
        }
        for (const s of ["off", "crashed", undefined, null]) {
            expect(isActive(s)).toBe(false);
            expect(pollIntervalMs(s)).toBe(60000);
        }
        expect(stateMeta("nope").label).toBe("Spento");
        expect(stateMeta("crashed").tone).toBe("negative");
    });

    it("shows provisional levels on E_ref before the fill and E after it", () => {
        const pre = openSignalView(openSignal());
        expect(pre.entry).toBe("in attesa del fill");
        expect(pre.tp).toBe("231.50");
        expect(pre.levelsBasis).toMatch(/E_ref/);
        expect(pre.evH0).toBe("-12.3 bps");
        expect(pre.rr).toBe("2.00 : 1");
        const post = openSignalView(openSignal({
            filled: true, status: "open", entry: 230.2, tp: 231.6, sl: 229.5,
            mark: { price: 230.9, bar_end: "x" }, unrealized_r: 0.75,
        }));
        expect(post.entry).toBe("230.20");
        expect(post.tp).toBe("231.60");
        expect(post.unrealizedR).toBe("+0.75 R");
        expect(openSignalView(null)).toBeNull();
        expect(JSON.stringify(pre)).not.toMatch(NO_BAD);
    });

    it("builds history rows with outcome, R, net bps, ambiguous flag and source", () => {
        const rows = signalRows([
            { ...openSignal({ filled: true, status: "resolved", entry: 230.2, tp: 231.6, sl: 229.5 }),
                outcome: { reason: "sl", r_multiple: -1.08, net_bps: -21.4, ambiguous: true,
                    source: "ibkr", bars_used: "1m" } },
            { ...openSignal({ signal_id: "b", status: "void" }), outcome: null },
            { ...openSignal({ signal_id: "c" }), outcome: null },
        ]);
        expect(rows[0]).toMatchObject({ outcome: "SL", r: "-1.08 R", netBps: "-21.4 bps",
            ambiguous: true, source: "IBKR", bars: "1m", fill: "230.20" });
        expect(rows[1].outcome).toBe("nullo");
        expect(rows[2].outcome).toBe("aperto");
        expect(JSON.stringify(rows)).not.toMatch(NO_BAD);
        expect(signalRows(undefined)).toEqual([]);
    });

    it("reports an insufficient sample below n = 30 and the tests above", () => {
        const small = statsView({ stats: { n: 12, tp: 1, ambiguous: 0, min_n: 30, status: "insufficient_sample" },
            rule: "breakout_z", interval: "5m", n_open: 1, n_void: 0 });
        expect(small.sufficient).toBe(false);
        expect(small.message).toBe("campione insufficiente (n = 12 < 30)");
        const big = statsView({ stats: { n: 40, tp: 6, min_n: 30, status: "ok",
            tp_test: { freq: 0.15, p_bar: 0.045, z: 3.2, p_value: 0.0012, method: "exact_poisson_binomial" },
            net_return_bps: { mean: -3.4, se_hac: 2.1, t: -1.62, p_one_sided: 0.947, lag: 3 } } });
        expect(big).toMatchObject({ sufficient: true, tpFreq: "15.0%", pBar: "4.5%", z: "3.20",
            pTp: "0.0012", meanNet: "-3.4 bps", seHac: "2.1 bps", tStat: "-1.62", lag: "3" });
        expect(statsView(undefined).sufficient).toBe(false);
        expect(JSON.stringify(statsView(undefined))).not.toMatch(NO_BAD);
    });

    it("builds chart rows and the level lines, dropping non-finite prices", () => {
        const c = chartData({ session: "2026-10-09", bars: [
            { t_ny: "09:30", close: 230, high: 230.5, low: 229.8 },
            { t_ny: "09:35", close: null },
            { t_ny: "09:40", close: 230.4, high: 230.6, low: 230.1 },
        ], signal: openSignal() });
        expect(c.rows).toHaveLength(2);
        expect(c.levels.map((l) => l.key)).toEqual(["entry", "tp", "sl"]);
        expect(c.levels[0]).toMatchObject({ label: "E_ref", value: 230.12 });
        expect(c.domain[0]).toBeLessThan(229.4);
        expect(c.domain[1]).toBeGreaterThan(231.5);
        expect(chartData(null).rows).toEqual([]);
    });

    it("carries the fixed disclaimer text", () => {
        expect(DISCLAIMER_TEXT).toMatch(/nessun ordine viene inviato/);
        expect(DISCLAIMER_TEXT).toMatch(/negativo al netto dei costi/);
    });
});
