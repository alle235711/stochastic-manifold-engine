/**
 * colorScales.js — perceptual colour ramps shared by the heatmap views.
 */

const VIRIDIS_STOPS = [
    [13, 17, 33],     // deep navy (low)
    [40, 60, 134],
    [33, 144, 141],
    [94, 201, 98],
    [253, 231, 37],   // yellow (high)
];

/** Viridis-like ramp for t ∈ [0, 1] → [r, g, b] (0–255). */
export function viridisRgb(t) {
    const c = Math.max(0, Math.min(1, Number.isFinite(t) ? t : 0));
    const seg = c * (VIRIDIS_STOPS.length - 1);
    const i = Math.min(VIRIDIS_STOPS.length - 2, Math.floor(seg));
    const f = seg - i;
    const a = VIRIDIS_STOPS[i];
    const b = VIRIDIS_STOPS[i + 1];
    return [0, 1, 2].map((k) => Math.round(a[k] + f * (b[k] - a[k])));
}

/** CSS rgb() string of the viridis ramp. */
export function viridisCss(t) {
    const [r, g, b] = viridisRgb(t);
    return `rgb(${r}, ${g}, ${b})`;
}

/** CSS linear-gradient of the ramp, for legends. */
export const viridisGradient = (steps = 5) =>
    `linear-gradient(90deg, ${Array.from({ length: steps }, (_, i) => viridisCss(i / (steps - 1))).join(", ")})`;
