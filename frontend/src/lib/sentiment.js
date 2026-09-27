/**
 * Collective-sentiment index ψ ∈ [-1, 1] of the backend ParameterField
 * (-1 panic · 0 neutral · +1 exuberance). Single source of truth for the
 * slider domain and for the value that is actually sent to the API.
 */

export const SENTIMENT_MIN = -1.0;
export const SENTIMENT_MAX = 1.0;
export const SENTIMENT_STEP = 0.1;

/**
 * Project ψ onto the slider lattice {-1.0, -0.9, …, 1.0}: clamp to the domain,
 * round to one decimal (removes binary-float artefacts such as
 * 0.30000000000000004) and map -0 to 0. Non-finite input → 0 (neutral).
 */
export function quantizeSentiment(value) {
    const v = Number(value);
    if (!Number.isFinite(v)) return 0;
    const clamped = Math.min(SENTIMENT_MAX, Math.max(SENTIMENT_MIN, v));
    const q = Math.round(clamped / SENTIMENT_STEP) * SENTIMENT_STEP;
    const r = Math.round(q * 10) / 10;
    return r === 0 ? 0 : r;
}

/** Italian regime label used next to the slider. */
export function sentimentLabel(value, eps = 0.05) {
    const v = Number(value);
    if (!Number.isFinite(v) || Math.abs(v) < eps) return "neutro";
    return v < 0 ? "panico" : "esuberanza";
}
