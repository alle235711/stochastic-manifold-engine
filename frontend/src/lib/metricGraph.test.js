import axios from "axios";

import {
    LAMBDA_SLIDER,
    lambdaFromSlider,
    sliderFromLambda,
    groundStateBars,
    participationNumber,
    weylSeries,
    surplusSeries,
    illiquidityVsMass,
} from "./metricGraph";
import { fetchMetricGraph } from "./api";

jest.mock("axios");

const RESULT = {
    graph: {
        vertex_labels: ["AAPL", "MSFT+GOOG", "NVDA", "XOM", "CVX"],
        L_tot: 10.0,
        beta_1: 3,
        n_vertices: 5,
    },
    spectrum: {
        extrapolated: [0.0, 1.2, 4.5, 4.5, 9.0],
        raw: [0.0, 1.25, 4.6, 4.6, 9.2],
        multiplicities: [1, 1, 2, 2, 1],
    },
    modes: [
        { index: 1, mass_by_vertex: [0.6, 0.2, 0.1, 0.06, 0.04], nodal_surplus: 0 },
        { index: 2, mass_by_vertex: [0.1, 0.5, 0.2, 0.1, 0.1], nodal_surplus: 2 },
        { index: 3, mass_by_vertex: [0.2, 0.2, 0.2, 0.2, 0.2], nodal_surplus: null },
        { index: 4, mass_by_vertex: [0.2, 0.2, 0.2, 0.2, 0.2], nodal_surplus: null },
        { index: 5, mass_by_vertex: [0.1, 0.1, 0.1, 0.3, 0.4], nodal_surplus: 7 },
    ],
    potential: { D_vertex: [0.01, 0.5, 0.02, 0.08, 0.03] },
};

// ── Λ ↔ slider ────────────────────────────────────────────────────────────
it("maps slider ↔ Λ on the log lattice, round-trip stable", () => {
    expect(lambdaFromSlider(0)).toBeCloseTo(1, 10);
    expect(lambdaFromSlider(2)).toBeCloseTo(100, 6);
    expect(lambdaFromSlider(-2)).toBeCloseTo(0.01, 10);
    for (const x of [-2, -1.3, -0.1, 0, 0.7, 1.5, 2]) {
        expect(sliderFromLambda(lambdaFromSlider(x))).toBeCloseTo(x, 10);
    }
    // clamping + guards
    expect(sliderFromLambda(1e6)).toBe(LAMBDA_SLIDER.max);
    expect(sliderFromLambda(1e-9)).toBe(LAMBDA_SLIDER.min);
    expect(sliderFromLambda(0)).toBe(LAMBDA_SLIDER.min);
    expect(sliderFromLambda(-5)).toBe(LAMBDA_SLIDER.min);
});

// ── groundStateBars ─────────────────────────────────────────────────────────
it("sorts mass desc, aggregates 'altri', conserves total, keeps fused labels", () => {
    const total = RESULT.modes[0].mass_by_vertex.reduce((a, b) => a + b, 0);
    const bars = groundStateBars(RESULT, 0, 2);
    expect(bars.length).toBe(3);                       // 2 top + altri
    expect(bars[0].label).toBe("AAPL");                // largest mass first
    expect(bars[bars.length - 1].label).toBe("altri");
    expect(bars.reduce((a, b) => a + b.mass, 0)).toBeCloseTo(total, 12);
    expect(bars[bars.length - 1].aggregated).toBe(3);
    // fused vertex label preserved when not truncated
    const all = groundStateBars(RESULT, 0, 15);
    expect(all.length).toBe(5);
    expect(all.some((b) => b.label === "MSFT+GOOG")).toBe(true);
});

// ── participationNumber ─────────────────────────────────────────────────────
it("computes the effective number of assets", () => {
    expect(participationNumber([0.5, 0.5])).toBeCloseTo(2, 12);
    expect(participationNumber([1])).toBeCloseTo(1, 12);
    expect(participationNumber([0.25, 0.25, 0.25, 0.25])).toBeCloseTo(4, 12);
    expect(participationNumber([])).toBe(0);
});

// ── weylSeries ──────────────────────────────────────────────────────────────
it("builds (n, √λ) points, raw + Weyl line + multiplicity", () => {
    const s = weylSeries(RESULT);
    expect(s.length).toBe(5);
    expect(s[1].n).toBe(2);
    expect(s[1].sqrtLambda).toBeCloseTo(Math.sqrt(1.2), 12);
    expect(s[1].sqrtLambdaRaw).toBeCloseTo(Math.sqrt(1.25), 12);
    expect(s[1].weyl).toBeCloseTo((Math.PI * 2) / 10.0, 12);
    expect(s[2].multiplicity).toBe(2);
});

// ── surplusSeries ───────────────────────────────────────────────────────────
it("flags degenerate (null) and out-of-bounds surplus, never hides them", () => {
    const s = surplusSeries(RESULT.modes, RESULT.graph.beta_1);
    expect(s[0]).toMatchObject({ n: 1, surplus: 0, degenerate: false, out_of_bounds: false });
    expect(s[1]).toMatchObject({ surplus: 2, out_of_bounds: false });
    expect(s[2]).toMatchObject({ surplus: null, degenerate: true });
    expect(s[4]).toMatchObject({ surplus: 7, out_of_bounds: true });   // 7 > β₁=3
});

// ── illiquidityVsMass ───────────────────────────────────────────────────────
it("pairs D_vertex with mode mass per vertex", () => {
    const pts = illiquidityVsMass(RESULT, 0);
    expect(pts.length).toBe(5);
    expect(pts[1]).toMatchObject({ d: 0.5, mass: 0.2, label: "MSFT+GOOG" });
});

// ── fetchMetricGraph (axios mocked) ─────────────────────────────────────────
it("sends joined symbols, exact Lambda key, and omits undefined options", async () => {
    axios.get.mockResolvedValue({ data: { status: "ok" } });
    await fetchMetricGraph("SPY", {
        symbols: ["AAA", "BBB", "CCC"], lambda: 3.5, k: 12, mpClip: false,
        // nPeers, m, lookbackDays, potentialMode intentionally undefined
    });
    const [url, cfg] = axios.get.mock.calls[0];
    expect(url).toContain("/spectral/metric-graph");
    expect(cfg.params.symbols).toBe("AAA,BBB,CCC");
    expect(cfg.params.Lambda).toBe(3.5);
    expect(cfg.params.k).toBe(12);
    expect(cfg.params.mp_clip).toBe(false);
    expect("m" in cfg.params).toBe(false);
    expect("n_peers" in cfg.params).toBe(false);
    expect("lookback_days" in cfg.params).toBe(false);
    expect("potential_mode" in cfg.params).toBe(false);
    expect(cfg.timeout).toBe(180000);
});
