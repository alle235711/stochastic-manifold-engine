/** BooksPanel — normalized NAV and drawdown of the six simulated books. */

import React, { useMemo } from "react";
import {
    CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";

import { Panel, PALETTE } from "../quant/shared/primitives";
import { axisCommon, gridStroke, tooltipStyle } from "../quant/shared/chartTheme";
import { SafeChart } from "../quant/shared/ChartErrorBoundary";
import MetricLabel from "./MetricLabel";
import HaltDialog from "./HaltDialog";
import { BOOKS_V2, fmtPct, fmtUsd, navChart } from "../../lib/agentMonitorV2";

const COLOR = { C: PALETTE.muted, A: PALETTE.blue, B: PALETTE.accent, A0: PALETTE.purple,
    X: PALETTE.warn, H: "#F472B6" };

export default function BooksPanel({ overview, nav, meta, onHalted }) {
    const data = useMemo(() => navChart(nav), [nav]);
    const byBook = Object.fromEntries((overview?.books || []).map((b) => [b.book, b]));
    return (
        <Panel testId="agent-books" title="Book simulati" subtitle="NAV normalizzato e drawdown (1.000.000 USD iniziali)">
            <div className="grid grid-cols-3 gap-2 mb-3 font-mono text-[10px]">
                {BOOKS_V2.map((b) => {
                    const r = byBook[b];
                    const last = r?.last;
                    return (
                        <div key={b} data-testid={`agent-book-${b}`}
                            className="border border-[#1B2335] px-2 py-1.5 flex flex-col gap-0.5">
                            <div className="flex items-center justify-between">
                                <MetricLabel k={`book_${b}`} meta={meta}>
                                    <span style={{ color: COLOR[b] }}>{b}</span>
                                </MetricLabel>
                                <HaltDialog book={b} disabled={r?.halted} onHalted={onHalted} />
                            </div>
                            <div className="text-slate-100">{fmtUsd(last?.nav)}</div>
                            <div className="text-slate-500">
                                dd {fmtPct(last?.drawdown)}{r?.halted ? <span className="text-[#FF4D5E]"> · HALTED</span> : ""}
                            </div>
                        </div>
                    );
                })}
            </div>
            <div className="h-48">
                <SafeChart>
                    <ResponsiveContainer width="100%" height="100%">
                        <LineChart data={data} margin={{ top: 4, right: 8, left: 0, bottom: 0 }}>
                            <CartesianGrid stroke={gridStroke} strokeDasharray="2 4" />
                            <XAxis dataKey="as_of" {...axisCommon} minTickGap={24} />
                            <YAxis {...axisCommon} domain={["auto", "auto"]} width={48} />
                            <Tooltip contentStyle={tooltipStyle} />
                            <ReferenceLine y={1} stroke={PALETTE.borderStrong} />
                            {BOOKS_V2.map((b) => (
                                <Line key={b} type="monotone" dataKey={b} dot={false} strokeWidth={b === "B" ? 2 : 1}
                                    stroke={COLOR[b]} connectNulls isAnimationActive={false} />
                            ))}
                        </LineChart>
                    </ResponsiveContainer>
                </SafeChart>
            </div>
        </Panel>
    );
}
