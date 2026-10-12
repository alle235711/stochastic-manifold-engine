/**
 * DecisionWaterfall — the persisted decision waterfall of one asset: floating
 * bars from w_core to w_final (Recharts) and the step table with delta and
 * cause. It reads the ledger record; nothing is recomputed (principle 3).
 */

import React, { useState } from "react";
import {
    Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";

import { PALETTE } from "../quant/shared/primitives";
import { axisCommon, gridStroke, tooltipStyle } from "../quant/shared/chartTheme";
import { SafeChart } from "../quant/shared/ChartErrorBoundary";
import MetricLabel from "./MetricLabel";
import { BOOKS_V2, waterfallBars, waterfallResidual } from "../../lib/agentMonitorV2";

const KIND_COLOR = { total: PALETTE.blue, up: PALETTE.accent, down: PALETTE.danger, flat: PALETTE.borderStrong };

const causeText = (c) => {
    if (c == null) return "—";
    if (typeof c === "string") return c;
    if (Array.isArray(c)) return c.join(", ");
    return Object.entries(c).map(([k, v]) => `${k}: ${typeof v === "number" ? v.toFixed(4) : JSON.stringify(v)}`).join(" · ");
};
const pp = (v) => `${(Number(v) * 100).toFixed(3)} pp`;

export default function DecisionWaterfall({ explain, meta }) {
    const books = BOOKS_V2.filter((b) => explain?.waterfall?.[b]);
    const [book, setBook] = useState("B");
    const shown = books.includes(book) ? book : books[0];
    const rec = explain?.waterfall?.[shown];
    if (!rec) return <p className="text-[11px] font-mono text-slate-500">Nessuna cascata registrata.</p>;
    const bars = waterfallBars(rec).map((b) => ({ ...b, base: b.low, size: b.high - b.low }));
    const residual = waterfallResidual(rec);
    return (
        <div data-testid="decision-waterfall">
            <div className="flex gap-1.5 mb-2" role="group" aria-label="Book della cascata">
                {books.map((b) => (
                    <button key={b} type="button" aria-pressed={b === shown} onClick={() => setBook(b)}
                        data-testid={`waterfall-book-${b}`}
                        className="px-2 py-0.5 text-[10px] font-mono border"
                        style={{ color: b === shown ? PALETTE.accent : PALETTE.muted,
                            borderColor: b === shown ? `${PALETTE.accent}66` : PALETTE.border }}>
                        {b}
                    </button>
                ))}
            </div>
            <div className="h-52">
                <SafeChart>
                    <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={bars} margin={{ top: 4, right: 8, left: 0, bottom: 28 }}>
                            <CartesianGrid stroke={gridStroke} strokeDasharray="2 4" />
                            <XAxis dataKey="step" {...axisCommon} angle={-40} textAnchor="end" interval={0} height={48} />
                            <YAxis {...axisCommon} width={52} tickFormatter={(v) => `${(v * 100).toFixed(2)}%`} />
                            <Tooltip contentStyle={tooltipStyle}
                                formatter={(v, n, p) => (n === "size" ? [pp(p.payload.delta), "Δ"] : [null, null])} />
                            <Bar dataKey="base" stackId="w" fill="transparent" isAnimationActive={false} />
                            <Bar dataKey="size" stackId="w" isAnimationActive={false}>
                                {bars.map((b) => <Cell key={b.step} fill={KIND_COLOR[b.kind]} />)}
                            </Bar>
                        </BarChart>
                    </ResponsiveContainer>
                </SafeChart>
            </div>
            <table className="w-full text-[10px] font-mono mt-2" data-testid="waterfall-steps">
                <thead>
                    <tr className="text-slate-500 text-left">
                        <th scope="col" className="py-0.5 font-normal">passo</th>
                        <th scope="col" className="py-0.5 font-normal">Δ</th>
                        <th scope="col" className="py-0.5 font-normal">peso</th>
                        <th scope="col" className="py-0.5 font-normal">causa</th>
                    </tr>
                </thead>
                <tbody>
                    <tr className="text-slate-300">
                        <td><MetricLabel k="w_core" meta={meta}>w_core</MetricLabel></td>
                        <td>—</td><td>{(rec.w_core * 100).toFixed(3)}%</td><td>inverse-volatility</td>
                    </tr>
                    {rec.steps.map((s) => (
                        <tr key={s.step} className="border-t border-[#1B2335]"
                            style={{ color: s.delta === 0 ? PALETTE.muted : PALETTE.text }}>
                            <td><MetricLabel k={s.step} meta={meta}>{s.step}</MetricLabel></td>
                            <td>{s.delta === 0 ? "0" : pp(s.delta)}</td>
                            <td>{(s.value * 100).toFixed(3)}%</td>
                            <td className="text-slate-400">{causeText(s.cause)}</td>
                        </tr>
                    ))}
                    <tr className="border-t border-[#2A3550] text-slate-100">
                        <td><MetricLabel k="w_final" meta={meta}>w_final</MetricLabel></td>
                        <td>—</td><td>{(rec.w_final * 100).toFixed(3)}%</td>
                        <td><MetricLabel k="action" meta={meta}>{rec.action}</MetricLabel></td>
                    </tr>
                </tbody>
            </table>
            <p className="mt-1 text-[9px] font-mono text-slate-600" data-testid="waterfall-residual">
                verifica: w_core + ΣΔ − w_final = {residual == null ? "—" : residual.toExponential(1)} (≤ 1e-12)
            </p>
        </div>
    );
}
