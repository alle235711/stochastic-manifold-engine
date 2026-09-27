/**
 * metricGraph.js — pure transforms of the /api/spectral/metric-graph payload.
 * Kept out of the React component so the data shaping is unit-testable.
 */

// Λ slider lives on a log10 lattice: log₁₀Λ ∈ [-2, 2], step 0.1.
export const LAMBDA_SLIDER = { min: -2, max: 2, step: 0.1 };

/** slider value x (= log₁₀Λ) → Λ. */
export function lambdaFromSlider(x) {
    return Math.pow(10, Number(x));
}

/** Λ → nearest slider position on the lattice (clamped; Λ ≤ 0 → min). */
export function sliderFromLambda(lambda) {
    const L = Number(lambda);
    if (!Number.isFinite(L) || L <= 0) return LAMBDA_SLIDER.min;
    const x = Math.log10(L);
    const clamped = Math.min(LAMBDA_SLIDER.max, Math.max(LAMBDA_SLIDER.min, x));
    return Number((Math.round(clamped / LAMBDA_SLIDER.step) * LAMBDA_SLIDER.step).toFixed(1));
}

/**
 * Per-vertex L² mass of a mode, sorted descending, truncated to `topN` with an
 * aggregated "altri" bucket. Total mass is conserved.
 */
export function groundStateBars(result, modeIndex = 0, topN = 15) {
    const labels = result?.graph?.vertex_labels || [];
    const mass = result?.modes?.[modeIndex]?.mass_by_vertex || [];
    const pairs = mass.map((mVal, i) => ({ label: labels[i] ?? `v${i}`, mass: mVal, index: i }));
    pairs.sort((a, b) => b.mass - a.mass);
    if (pairs.length <= topN) return pairs;
    const top = pairs.slice(0, topN);
    const rest = pairs.slice(topN);
    const restMass = rest.reduce((s, p) => s + p.mass, 0);
    top.push({ label: "altri", mass: restMass, index: null, aggregated: rest.length });
    return top;
}

/** Participation number 1/Σ mᵢ² — the effective number of assets in a mode. */
export function participationNumber(mass) {
    const arr = mass || [];
    const s = arr.reduce((acc, mVal) => acc + mVal * mVal, 0);
    return s > 0 ? 1 / s : 0;
}

/**
 * Spectrum vs Weyl: per mode (n, √λ_n) [extrapolated + raw] and the Weyl line
 * √λ ≈ π n / L_tot. Multiplicity is carried through for marker styling.
 */
export function weylSeries(result) {
    const ext = result?.spectrum?.extrapolated || [];
    const raw = result?.spectrum?.raw || [];
    const mult = result?.spectrum?.multiplicities || [];
    const L = result?.graph?.L_tot || 0;
    return ext.map((lam, i) => ({
        n: i + 1,
        sqrtLambda: Math.sqrt(Math.max(lam, 0)),
        sqrtLambdaRaw: raw[i] != null ? Math.sqrt(Math.max(raw[i], 0)) : null,
        weyl: L > 0 ? (Math.PI * (i + 1)) / L : 0,
        multiplicity: mult[i] ?? 1,
    }));
}

/**
 * Nodal surplus per mode. Degenerate modes (nodal_surplus == null) are kept as
 * null (rendered "n/d", never hidden); out_of_bounds flags a surplus outside
 * [0, β₁] — surfaced, not silently clipped.
 */
export function surplusSeries(modes, beta1) {
    return (modes || []).map((mode, i) => {
        const s = mode?.nodal_surplus;
        if (s == null) {
            return { n: i + 1, surplus: null, degenerate: true, out_of_bounds: false };
        }
        return { n: i + 1, surplus: s, degenerate: false, out_of_bounds: s < 0 || s > beta1 };
    });
}

/** Scatter of (D_vertex illiquidity, mode mass) per vertex. */
export function illiquidityVsMass(result, modeIndex = 0) {
    const D = result?.potential?.D_vertex || [];
    const labels = result?.graph?.vertex_labels || [];
    const mass = result?.modes?.[modeIndex]?.mass_by_vertex || [];
    return mass.map((mVal, i) => ({ d: D[i] ?? 0, mass: mVal, label: labels[i] ?? `v${i}` }));
}
