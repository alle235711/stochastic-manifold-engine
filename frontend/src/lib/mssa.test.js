import axios from "axios";

import {
    MSSA_GLOBAL_SCHEMA,
    mssaSummary,
    screeRows,
    energyRows,
    wcorrMatrix,
    breakRows,
    alarmSegments,
    channelRows,
    reconstructionRows,
    featureRows,
    breakBadge,
    rankMarkers,
} from "./mssa";
import { fetchMssaAnalysis } from "./api";
import { mssaResult } from "./__fixtures__/mssaPayload";

jest.mock("axios");

/** Deep "no NaN / undefined anywhere" check on plain view-model data. */
const clean = (v) => {
    if (v === undefined) return false;
    if (typeof v === "number") return Number.isFinite(v);
    if (Array.isArray(v)) return v.every(clean);
    if (v && typeof v === "object") return Object.values(v).every(clean);
    return true;
};

describe("fetchMssaAnalysis", () => {
    it("maps the options to snake_case, joins symbols and asks for the reconstruction by default", async () => {
        axios.get.mockResolvedValue({ data: { status: "ok" } });
        await fetchMssaAnalysis("AAPL", {
            symbols: ["AAPL", "MSFT"], nPeers: 15, lookbackDays: 504, asOfDate: "2026-09-30", L: 63,
            analysisLength: 252, transform: "log_price", standardize: "zscore", nSurrogates: 199,
            alpha: 0.05, breakRank: 3,
        });
        const [url, cfg] = axios.get.mock.calls[0];
        expect(url).toMatch(/\/api\/mssa\/analysis$/);
        expect(cfg.timeout).toBe(180000);
        expect(cfg.params).toEqual({
            ticker: "AAPL", symbols: "AAPL,MSFT", n_peers: 15, lookback_days: 504, as_of_date: "2026-09-30",
            L: 63, analysis_length: 252, transform: "log_price", standardize: "zscore", n_surrogates: 199,
            alpha: 0.05, break_rank: 3, include_reconstruction: true,
        });
        await fetchMssaAnalysis("SPY", { nSurrogates: 0, includeReconstruction: false });
        expect(axios.get.mock.calls[1][1].params).toEqual({ ticker: "SPY", n_surrogates: 0, include_reconstruction: false });
    });
});

describe("mssaSummary", () => {
    it("collects tiles, dimensions, labels and dates without recomputing", () => {
        const res = mssaResult();
        const s = mssaSummary(res);
        expect(s.kSignal).toBe(3);
        expect(s.noiseMethod).toBe("montecarlo");
        expect(s.etaSignal).toBeCloseTo(res.energy.eta_signal, 15);
        expect(s.etaTrend + s.etaOsc + s.etaOther).toBeCloseTo(s.etaSignal, 12);
        expect(s.etaSignal + s.etaNoise).toBeCloseTo(1, 12);
        expect(s.dominantPeriod).toBe(10);
        expect(s.structureLabel).toBe("strong");
        expect(s.breakLabel).toBe("alarm");
        expect(s.breakS).toBe(2.45);
        expect(s.breakZ).toBe(3.35);
        expect(s.alarm).toBe(1);
        expect(s.subspaceDist).toBe(0.108);
        expect([s.N, s.M, s.L, s.K, s.d, s.numericalRank]).toEqual([40, 3, 10, 31, 30, 30]);
        expect(s.svdDriver).toBe("gesdd");
        expect(s.firstDate).toBe(res.meta.dates[0]);
        expect(s.lastDate).toBe(res.meta.dates[59]);
        expect(s.analysisStart).toBe(res.meta.dates[20]);                  // last N = 40 of 60
        expect(s.calibrationStatus).toBe("uncalibrated");
        expect([s.zIn, s.zOut, s.alpha, s.nSurrogates]).toEqual([2, 1, 0.05, 199]);
    });

    it("heuristic run (monte_carlo: null), NaN and missing blocks give null, never NaN", () => {
        const res = mssaResult();
        res.monte_carlo = null;
        res.meta.noise_method = "cumulative_energy";
        res.energy.eta_osc = NaN;
        res.features.global.mssa_break_z = null;
        delete res.break_params;
        const s = mssaSummary(res);
        expect(s.noiseMethod).toBe("cumulative_energy");
        expect(s.etaOsc).toBeNull();
        expect(s.breakZ).toBeNull();
        expect(s.zIn).toBeNull();
        expect(s.nSurrogates).toBeNull();
        expect(s.alpha).toBe(0.05);                                          // from params
        expect(Object.values(mssaSummary({})).every((v) => v === null)).toBe(true);
    });
});

describe("screeRows", () => {
    it("one 1-based row per component with null quantile / p-values only where tested", () => {
        const rows = screeRows(mssaResult());
        expect(rows).toHaveLength(12);
        expect(rows[0]).toMatchObject({ k: 1, lambda: 50, nullQ: 30, pOwn: 0.005, pData: 0.03, kind: "trend", inSignal: true, tested: true });
        expect(rows[0].periodInfinite).toBe(true);
        expect(rows[0].period).toBeNull();
        expect(rows[1]).toMatchObject({ k: 2, kind: "oscillatory", period: 10, inSignal: true, signalMark: 12 });
        expect(rows[3]).toMatchObject({ k: 4, inSignal: false, signalMark: null });
        expect(rows[8]).toMatchObject({ tested: false, nullQ: null, pOwn: null, pData: null });
        expect(rows[11].cumShare).toBeCloseTo(0.95, 12);                   // running sum of the payload shares
        for (let i = 1; i < rows.length; i += 1) expect(rows[i].cumShare).toBeGreaterThan(rows[i - 1].cumShare);
    });

    it("works without Monte Carlo and drops non-positive / NaN eigenvalues from the log axis", () => {
        const res = mssaResult();
        res.monte_carlo = null;
        res.spectrum.eigenvalues[10] = 0;
        res.spectrum.eigenvalues[11] = NaN;
        res.spectrum.kind[4] = "bogus";
        const rows = screeRows(res);
        expect(rows.every((r) => r.nullQ === null && r.pOwn === null && r.tested === false)).toBe(true);
        expect(rows[10].lambdaPlot).toBeNull();
        expect(rows[11].lambda).toBeNull();
        expect(rows[4].kind).toBe("noise");
        expect(screeRows({})).toEqual([]);
    });
});

describe("energyRows", () => {
    it("is a single stacked row whose parts sum to 1", () => {
        const [row] = energyRows(mssaResult());
        expect(row.trend + row.osc + row.other + row.noise).toBeCloseTo(1, 12);
        expect(energyRows({ energy: null })).toEqual([]);
        expect(energyRows({ energy: { eta_trend: NaN } })[0].trend).toBeNull();
    });
});

describe("wcorrMatrix", () => {
    it("returns |ρ_w| row-major and keeps NaN for missing cells", () => {
        const w = wcorrMatrix(mssaResult());
        expect([w.rows, w.cols]).toEqual([12, 12]);
        expect(w.abs).toBeInstanceOf(Float64Array);
        expect(w.abs[1 * 12 + 2]).toBeCloseTo(0.91, 12);                    // sign dropped
        expect(w.abs[0]).toBe(1);
        expect(Number.isNaN(w.abs[5 * 12 + 7])).toBe(true);
        expect(wcorrMatrix({})).toEqual({ rows: 0, cols: 0, abs: new Float64Array(0) });
    });
});

describe("breakRows / alarmSegments", () => {
    it("dates the evaluations through meta.dates[eval_idx]", () => {
        const res = mssaResult();
        const rows = breakRows(res);
        expect(rows).toHaveLength(30);
        expect(rows[0]).toMatchObject({ t: 30, date: res.meta.dates[30], S: 1, z: null, alarm: 0 });
        expect(rows[29].date).toBe(res.meta.dates[59]);
        expect(rows[29].alarm).toBe(1);
        expect(clean(rows.map((r) => ({ ...r, z: r.z ?? 0 })))).toBe(true);
    });

    it("sub-samples to the budget and always keeps the last evaluation", () => {
        const res = mssaResult();
        const n = 1000;
        res.meta.dates = Array.from({ length: n }, (_, i) => `d${i}`);
        res.breaks = {
            ...res.breaks,
            eval_idx: Array.from({ length: n }, (_, i) => i),
            S: Array.from({ length: n }, (_, i) => i),
            z: Array.from({ length: n }, () => NaN),
            alarm_state: Array.from({ length: n }, () => 0),
        };
        const rows = breakRows(res, 100);
        expect(rows.length).toBeLessThanOrEqual(101);
        expect(rows[rows.length - 1]).toMatchObject({ t: n - 1, date: `d${n - 1}`, S: n - 1, z: null });
    });

    it("finds the contiguous alarm runs, including one open at the end", () => {
        const segs = alarmSegments(breakRows(mssaResult()));
        const dates = mssaResult().meta.dates;
        expect(segs).toEqual([
            { start: dates[40], end: dates[42], n: 3 },
            { start: dates[55], end: dates[59], n: 5 },
        ]);
        expect(alarmSegments([])).toEqual([]);
        expect(breakRows({ breaks: null })).toEqual([]);
    });
});

describe("channelRows", () => {
    it("sorts by break contribution descending with nulls last", () => {
        const res = mssaResult();
        expect(channelRows(res).map((r) => r.ticker)).toEqual(["MSFT", "NVDA", "AAPL"]);
        expect(channelRows(res)[0]).toEqual({ ticker: "MSFT", zeta: 0.48, loading: 0.79, contrib: 0.5 });
        res.breaks = null;
        res.features.assets.NVDA.mssa_break_contrib_i = null;
        res.features.assets.AAPL.mssa_break_contrib_i = NaN;
        const rows = channelRows(res);
        expect(rows.map((r) => r.ticker)).toEqual(["MSFT", "AAPL", "NVDA"]);
        expect(rows[1].contrib).toBeNull();
        expect(rows[2].contrib).toBeNull();
    });
});

describe("reconstructionRows", () => {
    it("aligns the analysis window with the last N dates and noise = y − signal", () => {
        const res = mssaResult();
        const rows = reconstructionRows(res, "MSFT");
        expect(rows).toHaveLength(40);
        expect(rows[0].date).toBe(res.meta.dates[20]);
        expect(rows[39].date).toBe(res.meta.dates[59]);
        const m = 1;
        expect(rows[7].y).toBe(res.reconstruction.y[m][7]);
        expect(rows[7].trend).toBe(res.reconstruction.trend[m][7]);
        expect(rows[7].osc).toBe(res.reconstruction.oscillatory[m][7]);
        expect(rows[7].noise).toBeCloseTo(res.reconstruction.y[m][7] - res.reconstruction.signal[m][7], 15);
        expect(reconstructionRows(res, null)[0].y).toBe(res.reconstruction.y[0][0]);
        expect(clean(rows)).toBe(true);
    });

    it("is empty without a reconstruction or for an unknown channel; NaN → null; last point kept", () => {
        const res = mssaResult();
        expect(reconstructionRows(res, "ZZZ")).toEqual([]);
        res.reconstruction.y[0][3] = NaN;
        const rows = reconstructionRows(res, "AAPL", 7);
        expect(rows[rows.length - 1].date).toBe(res.meta.dates[59]);
        expect(rows.length).toBeLessThanOrEqual(8);
        const all = reconstructionRows(res, "AAPL");
        expect(all[3].y).toBeNull();
        expect(all[3].noise).toBeNull();
        delete res.reconstruction;
        expect(reconstructionRows(res, "AAPL")).toEqual([]);
    });
});

describe("featureRows", () => {
    it("lists the 13 global entries in schema order with unit and status", () => {
        const rows = featureRows(mssaResult());
        expect(rows.map((r) => r.name)).toEqual(MSSA_GLOBAL_SCHEMA);
        expect(rows).toHaveLength(13);
        expect(rows.find((r) => r.name === "mssa_break_z")).toEqual({ name: "mssa_break_z", value: 3.35, unit: "robust_z", status: "ok" });
        expect(rows.find((r) => r.name === "mssa_dominant_period_bars").unit).toBe("bars");
    });

    it("keeps null values with their status and is empty without features", () => {
        const res = mssaResult();
        res.features.global.mssa_dominant_period_bars = null;
        res.features.statuses.mssa_dominant_period_bars = "not_significant";
        res.features.global.mssa_break_s = NaN;
        const rows = featureRows(res);
        expect(rows[6]).toEqual({ name: "mssa_dominant_period_bars", value: null, unit: "bars", status: "not_significant" });
        expect(rows[7].value).toBeNull();
        expect(featureRows({ features: null })).toEqual([]);
    });
});

describe("breakBadge", () => {
    const quiet = (z, label = null) => {
        const r = mssaResult();
        r.breaks.alarm_state = r.breaks.alarm_state.map(() => 0);
        r.breaks.z[r.breaks.z.length - 1] = z;
        r.features.global.mssa_break_alarm = 0;
        r.features.labels.break = label;
        return r;
    };

    it("reads the last alarm state, z and z_in of the payload", () => {
        expect(breakBadge(mssaResult())).toEqual({ state: "alarm", z: 3.35, zIn: 2, label: "alarm" });
        expect(breakBadge(quiet(2))).toMatchObject({ state: "elevated", z: 2, zIn: 2 });          // z = z_in included
        expect(breakBadge(quiet(1.99))).toMatchObject({ state: "normal", z: 1.99 });
        expect(breakBadge(quiet(0.1, "elevated")).state).toBe("elevated");
    });

    it("is N/D with a reason when the break series is missing, failed or undefined at the last date", () => {
        const noBreaks = mssaResult();
        noBreaks.breaks = null;
        expect(breakBadge(noBreaks)).toEqual({ state: "na", reason: "serie dei break assente nel payload" });
        const failed = mssaResult();
        failed.meta.breaks_error = "break_rank 5 exceeds the base trajectory rank";
        expect(breakBadge(failed)).toEqual({ state: "na", reason: "break_rank 5 exceeds the base trajectory rank" });
        const r = quiet(null);
        r.features.global.mssa_break_z = null;
        expect(breakBadge(r)).toMatchObject({ state: "na", reason: "z non definito all'ultima data" });
        expect(breakBadge(null).state).toBe("na");
    });
});

describe("rankMarkers", () => {
    it("returns k* and the S boundary max(S) + 1 without recomputing the rank", () => {
        expect(rankMarkers(mssaResult())).toEqual({ kStar: 3, sBoundary: 3, sSize: 3 });
        const r = mssaResult();
        r.signal_set = [0, 2, 5];
        expect(rankMarkers(r)).toEqual({ kStar: 3, sBoundary: 6, sSize: 3 });
        r.signal_set = [];
        r.k_signal = 0;
        expect(rankMarkers(r)).toEqual({ kStar: 0, sBoundary: null, sSize: 0 });
        expect(rankMarkers(null)).toEqual({ kStar: null, sBoundary: null, sSize: 0 });
    });
});
