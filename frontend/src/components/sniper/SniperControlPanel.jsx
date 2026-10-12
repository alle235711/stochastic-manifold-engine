/**
 * SniperControlPanel — ticker, interval and the ON/OFF switch of the runner
 * process, its state badge and the data source (IBKR / Yahoo) with the
 * fallback reason and the age of the newest closed bar.
 */

import React, { useEffect, useState } from "react";

import { Switch } from "../ui/switch";
import { Input } from "../ui/input";
import { Badge } from "../ui/badge";
import { Panel, PALETTE } from "../quant/shared/primitives";
import { API } from "../../lib/api";
import {
    INTERVALS, fallbackLabel, fmtAge, isActive, isValidTicker, normalizeTicker,
    sourceLabel, stateMeta, txt,
} from "../../lib/sniper";

const TONE = {
    positive: PALETTE.positive,
    warning: PALETTE.warn,
    negative: PALETTE.danger,
    info: PALETTE.blue,
    muted: PALETTE.muted,
};

export const StateBadge = ({ state }) => {
    const meta = stateMeta(state);
    const c = TONE[meta.tone] || PALETTE.muted;
    return (
        <Badge
            variant="outline"
            data-testid="sniper-state-badge"
            data-state={state || "off"}
            className="rounded-none font-mono text-[10px] uppercase tracking-[0.15em]"
            style={{ color: c, borderColor: `${c}66`, background: `${c}14` }}
        >
            {meta.label}
        </Badge>
    );
};

const SniperControlPanel = ({ status, defaultTicker = "AAPL", busy = false, onActivate, onDeactivate }) => {
    const state = status?.state || "off";
    const active = isActive(state);
    const [ticker, setTicker] = useState(() => normalizeTicker(status?.ticker || defaultTicker));
    const [interval, setIntervalValue] = useState(status?.interval || "5m");
    const [touched, setTouched] = useState(false);

    // follow the running instance until the user edits the form
    useEffect(() => {
        if (!touched && status?.ticker && active) {
            setTicker(normalizeTicker(status.ticker));
            if (INTERVALS.includes(status.interval)) setIntervalValue(status.interval);
        }
    }, [status?.ticker, status?.interval, active, touched]);

    const valid = isValidTicker(ticker);
    const sym = normalizeTicker(ticker);
    const otherTicker = active && status?.ticker && sym !== status.ticker;
    const meta = stateMeta(state);
    const fb = fallbackLabel(status?.fallback_reason);
    const logHref = status?.ticker ? `${API}/sniper/log?ticker=${encodeURIComponent(status.ticker)}` : null;

    const toggle = (checked) => {
        if (busy) return;
        if (checked) {
            if (!valid) return;
            onActivate?.(sym, interval, false);
        } else {
            onDeactivate?.();
        }
    };

    return (
        <Panel title="Pannello di controllo" subtitle="processo Sniper · segnali simulati" testId="sniper-control">
            <div className="flex flex-wrap items-end gap-5">
                <label className="flex flex-col gap-1 text-[10px] font-mono uppercase tracking-wider text-slate-500">
                    Ticker
                    <Input
                        data-testid="sniper-ticker-input"
                        value={ticker}
                        maxLength={15}
                        onChange={(e) => { setTouched(true); setTicker(e.target.value.toUpperCase()); }}
                        className="w-32 rounded-none border-[#1B2335] bg-[#0A0F1C] font-mono text-slate-200"
                        aria-invalid={!valid}
                    />
                </label>
                <label className="flex flex-col gap-1 text-[10px] font-mono uppercase tracking-wider text-slate-500">
                    Intervallo
                    <select
                        data-testid="sniper-interval-select"
                        value={interval}
                        onChange={(e) => { setTouched(true); setIntervalValue(e.target.value); }}
                        className="h-9 bg-[#0A0F1C] border border-[#1B2335] text-[12px] font-mono px-2 text-slate-300"
                    >
                        {INTERVALS.map((iv) => <option key={iv} value={iv}>{iv}</option>)}
                    </select>
                </label>
                <div className="flex items-center gap-3 pb-1">
                    <Switch
                        data-testid="sniper-switch"
                        aria-label="Sniper acceso o spento"
                        checked={active}
                        disabled={busy || (!active && !valid)}
                        onCheckedChange={toggle}
                    />
                    <span className="text-[11px] font-mono text-slate-400">{active ? "ON" : "OFF"}</span>
                </div>
                {otherTicker && valid ? (
                    <button
                        type="button"
                        data-testid="sniper-replace-btn"
                        disabled={busy}
                        onClick={() => onActivate?.(sym, interval, true)}
                        className="mb-1 px-3 py-2 border border-[#1B2335] text-[10px] font-mono uppercase tracking-wider text-slate-300 hover:border-slate-500 disabled:opacity-40"
                    >
                        Passa a {sym}
                    </button>
                ) : null}
                <div className="ml-auto flex flex-col items-end gap-1 pb-1">
                    <StateBadge state={state} />
                    <span data-testid="sniper-state-hint" className="text-[10px] font-mono text-slate-500">
                        {state === "waiting_market"
                            ? `prossima apertura: ${txt(status?.next_open_ny)} New York`
                            : meta.hint}
                    </span>
                    {state === "crashed" && logHref ? (
                        <a data-testid="sniper-log-link" href={logHref} target="_blank" rel="noreferrer"
                            className="text-[10px] font-mono text-[#FF4D5E] underline">
                            log del runner (solo da 127.0.0.1)
                        </a>
                    ) : null}
                </div>
            </div>
            {!valid ? (
                <div data-testid="sniper-ticker-error" className="mt-2 text-[10px] font-mono text-[#FF4D5E]">
                    ticker non valido (A–Z, 0–9, . - ^ =, massimo 15 caratteri)
                </div>
            ) : null}
            <div data-testid="sniper-source" className="mt-4 flex flex-wrap gap-x-6 gap-y-1 text-[11px] font-mono text-slate-400">
                <span>Attivo: <strong className="text-slate-200">{txt(status?.ticker)}</strong> · {txt(status?.interval)}</span>
                <span>Sorgente dati: <strong className="text-slate-200">{sourceLabel(status?.data_source)}</strong></span>
                {fb ? <span className="text-[#FFB020]">fallback su Yahoo: {fb}</span> : null}
                <span>Ultima barra chiusa: {txt(status?.last_bar_end_ny)} NY</span>
                <span>Età del dato: {fmtAge(status?.data_age_s)}</span>
                <span>Regola: {txt(status?.rule)}</span>
            </div>
        </Panel>
    );
};

export default SniperControlPanel;
