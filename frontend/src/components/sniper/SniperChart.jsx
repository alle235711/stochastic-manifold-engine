/**
 * SniperChart — closes of the latest session with the levels of the open
 * signal (entry or E_ref, TP, SL) as reference lines.
 */

import React from "react";
import {
    ResponsiveContainer, ComposedChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ReferenceLine,
} from "recharts";

import { Panel, PALETTE } from "../quant/shared/primitives";
import { axisCommon, tooltipStyle, gridStroke } from "../quant/shared/chartTheme";
import { SafeChart } from "../quant/shared/ChartErrorBoundary";
import { chartData, fmtPrice } from "../../lib/sniper";

const LEVEL_COLOR = { entry: PALETTE.blue, tp: PALETTE.positive, sl: PALETTE.danger };

const SniperChart = ({ bars }) => {
    const { rows, levels, domain, session } = chartData(bars);
    return (
        <Panel title="Seduta corrente" subtitle={`seduta ${session} · chiusure delle barre chiuse · livelli del segnale aperto`} testId="sniper-chart">
            {rows.length === 0 ? (
                <p data-testid="sniper-no-bars" className="text-[11px] font-mono text-slate-500">Nessuna barra disponibile.</p>
            ) : (
                <SafeChart minHeight={280}>
                    <ResponsiveContainer width="100%" height={280}>
                        <ComposedChart data={rows} margin={{ top: 8, right: 56, bottom: 8, left: 4 }}>
                            <CartesianGrid strokeDasharray="3 3" stroke={gridStroke} />
                            <XAxis dataKey="t" {...axisCommon} minTickGap={24} />
                            <YAxis {...axisCommon} width={64} domain={domain} tickFormatter={fmtPrice} />
                            <Tooltip contentStyle={tooltipStyle} formatter={(v) => fmtPrice(v)} />
                            <Line dataKey="close" name="chiusura" stroke={PALETTE.accent} dot={false} strokeWidth={2} isAnimationActive={false} />
                            {levels.map((l) => (
                                <ReferenceLine key={l.key} y={l.value} stroke={LEVEL_COLOR[l.key]} strokeDasharray="5 3"
                                    label={{ value: `${l.label} ${fmtPrice(l.value)}`, position: "right", fill: LEVEL_COLOR[l.key], fontSize: 10 }} />
                            ))}
                        </ComposedChart>
                    </ResponsiveContainer>
                </SafeChart>
            )}
        </Panel>
    );
};

export default SniperChart;
