/**
 * ExitLevelsChart — price with the protective (ratchet) and target levels of
 * one book, the current levels with their provenance and the first-passage
 * diagnostic (Brownian approximation, labelled as such).
 */

import React, { useMemo } from "react";
import {
    CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";

import { PALETTE } from "../quant/shared/primitives";
import { axisCommon, gridStroke, tooltipStyle } from "../quant/shared/chartTheme";
import { SafeChart } from "../quant/shared/ChartErrorBoundary";
import MetricLabel from "./MetricLabel";
import { exitSeries, fmtNum } from "../../lib/agentMonitorV2";

export default function ExitLevelsChart({ explain, meta }) {
    const data = useMemo(() => exitSeries(explain), [explain]);
    const exits = explain?.exits || {};
    return (
        <div data-testid="exit-levels">
            <div className="h-48">
                <SafeChart>
                    <ResponsiveContainer width="100%" height="100%">
                        <LineChart data={data} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
                            <CartesianGrid stroke={gridStroke} strokeDasharray="2 4" />
                            <XAxis dataKey="date" {...axisCommon} minTickGap={24} />
                            <YAxis {...axisCommon} domain={["auto", "auto"]} width={52} />
                            <Tooltip contentStyle={tooltipStyle} />
                            <Line dataKey="close" name="chiusura" stroke={PALETTE.text} dot={false} isAnimationActive={false} />
                            <Line dataKey="protective" name="uscita protettiva" stroke={PALETTE.danger} dot={false}
                                strokeDasharray="4 3" connectNulls={false} isAnimationActive={false} />
                            <Line dataKey="target" name="uscita su obiettivo" stroke={PALETTE.accent} dot={false}
                                strokeDasharray="2 3" connectNulls={false} isAnimationActive={false} />
                        </LineChart>
                    </ResponsiveContainer>
                </SafeChart>
            </div>
            <div className="mt-2 grid gap-2 text-[10px] font-mono">
                {Object.entries(exits).map(([book, e]) => {
                    const pr = e.provenance || {};
                    const fp = pr.first_passage;
                    return (
                        <div key={book} className="border border-[#1B2335] p-2" data-testid={`exit-book-${book}`}>
                            <div className="text-slate-300">
                                book {book} · stato {e.state?.status || "—"}
                                {e.kind ? <> · <MetricLabel k={e.kind} meta={meta} /></> : null}
                            </div>
                            <div className="text-slate-400">
                                <MetricLabel k="level_s" meta={meta}>protettiva</MetricLabel>{" "}
                                {e.state?.level_s != null ? fmtNum(Math.exp(e.state.level_s), 2) : "—"} ·{" "}
                                <MetricLabel k="level_t" meta={meta}>obiettivo</MetricLabel>{" "}
                                {e.level_t != null ? fmtNum(Math.exp(e.level_t), 2) : "—"}
                            </div>
                            <div className="text-slate-500">
                                σ̂₁ {fmtNum(pr.sigma1, 4)} · H̃ {fmtNum(pr.h_tilde, 2)} · k_s {pr.k_s ?? "—"} · k_t {pr.k_t ?? "—"}
                                {pr.max_close ? ` · massimo ${fmtNum(pr.max_close, 2)}` : ""}
                            </div>
                            {fp ? (
                                <div className="text-slate-300" data-testid={`first-passage-${book}`}>
                                    <MetricLabel k="first_passage" meta={meta}>primo passaggio</MetricLabel>{" "}
                                    (approssimazione browniana, H = ½, drift nullo): P(protettiva prima) {fmtNum(fp.p_protective_first, 2)}
                                    {" "}· E[τ] {fmtNum(fp.expected_sessions, 1)} sedute · cuscinetto {fmtNum(fp.buffer_sigma, 2)} σ
                                </div>
                            ) : null}
                            {(e.state?.ratchet || []).length ? (
                                <div className="text-slate-600">
                                    cricchetto: {(e.state.ratchet || []).slice(-5).map(([d, l]) => `${d} ${fmtNum(Math.exp(l), 2)}`).join(" → ")}
                                </div>
                            ) : null}
                        </div>
                    );
                })}
                {!Object.keys(exits).length ? <p className="text-slate-600">Nessuna posizione con livelli di uscita.</p> : null}
            </div>
        </div>
    );
}
