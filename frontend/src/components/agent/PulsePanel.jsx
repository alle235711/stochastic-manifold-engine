/** PulsePanel — today's intraday sentinel: events by type, last run. */

import React from "react";

import { Panel } from "../quant/shared/primitives";
import MetricLabel from "./MetricLabel";

const TYPES = ["shock_down", "breakout_up", "systemic_pulse", "protective_breach_intraday",
    "target_reached_intraday"];

export default function PulsePanel({ overview, pulse, meta, onOpenAsset }) {
    const today = overview?.pulse_today?.by_type || {};
    const events = (pulse?.events || []).slice(0, 8);
    const cal = pulse?.calibration;
    return (
        <Panel testId="agent-pulse" title="Pulse di oggi" subtitle="Sentinella intraday: allerta, non esecuzione (tranne il book ombra X)">
            <div className="font-mono text-[10px] space-y-1 mb-2">
                {TYPES.map((t) => (
                    <div key={t} className="flex justify-between">
                        <MetricLabel k={t} meta={meta} className="text-slate-400" />
                        <span className="text-slate-100" data-testid={`pulse-count-${t}`}>{today[t] || 0}</span>
                    </div>
                ))}
            </div>
            <div className="text-[10px] font-mono text-slate-500 mb-2">
                <MetricLabel k="z_star" meta={meta}>z*</MetricLabel>{" "}
                {cal ? `${Number(cal.z_star).toFixed(2)} · B* ${(Number(cal.b_star) * 100).toFixed(0)}% · ${cal.calibration_date}`
                    : "calibrazione assente"}
            </div>
            <ul className="text-[10px] font-mono space-y-0.5" aria-label="Ultimi eventi">
                {events.map((e) => (
                    <li key={`${e.session}-${e.bar_end}-${e.ticker}-${e.type}`} className="flex gap-2">
                        <span className="text-slate-500">{e.session} {String(e.bar_end).slice(11, 16)}</span>
                        {e.ticker ? (
                            <button type="button" className="text-[#00E5C0] hover:underline"
                                onClick={() => onOpenAsset?.(e.ticker)}>{e.ticker}</button>
                        ) : <span className="text-slate-300">universo</span>}
                        <span className="text-slate-300">{e.type}</span>
                        {e.z != null ? <span className="text-slate-400">z {Number(e.z).toFixed(2)}</span> : null}
                    </li>
                ))}
                {!events.length ? <li className="text-slate-600">nessun evento</li> : null}
            </ul>
        </Panel>
    );
}
