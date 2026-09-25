import React, { useCallback, useEffect, useRef, useState } from "react";
import { BrainCircuit, Loader2, Sparkles, X } from "lucide-react";

import { useTicker } from "../../context/TickerContext";
import { useHorizon } from "../../context/HorizonContext";
import { fetchQuantAgentStatus, postSystemicAnalysis } from "../../lib/api";

const PRESETS = [
    {
        id: "convergence",
        label: "Signal convergence",
        build: (t) =>
            `Analyze cross-module signal convergence for ${t}: geometry, screener topology, ` +
            `predictive PDE composite, walk-forward backtest, and HMM regime. Highlight tensions.`,
    },
    {
        id: "risk",
        label: "Systemic risk",
        build: (t) =>
            `Assess systemic risk for ${t} using heat-kernel stress, obstruction index, ` +
            `screener persistence entropy (descriptive only — not statistically validated), ` +
            `and backtest drawdown metrics. Be explicit about degraded modules.`,
    },
    {
        id: "regime",
        label: "Topology vs HMM",
        build: (t) =>
            `Compare the current HMM regime label with topological screener structure for ${t}. ` +
            `Do not treat screener entropy as a validated predictive signal. ≤6 sentences.`,
    },
];

/**
 * Global Systemic Oraculum panel — available from the main shell header on every page.
 */
export default function SystemicAgentPanel() {
    const { symbol } = useTicker();
    const { horizon } = useHorizon();

    const [open, setOpen] = useState(false);
    const [status, setStatus] = useState(null);
    const [query, setQuery] = useState("");
    const [loading, setLoading] = useState(false);
    const [text, setText] = useState("");
    const [meta, setMeta] = useState(null);
    const [error, setError] = useState(null);
    const panelRef = useRef(null);

    useEffect(() => {
        fetchQuantAgentStatus()
            .then(setStatus)
            .catch(() => setStatus({ configured: false, model: null }));
    }, []);

    useEffect(() => {
        if (!open) return undefined;
        const onDocClick = (e) => {
            if (panelRef.current && !panelRef.current.contains(e.target)) {
                setOpen(false);
            }
        };
        document.addEventListener("mousedown", onDocClick);
        return () => document.removeEventListener("mousedown", onDocClick);
    }, [open]);

    const run = useCallback(
        async (overrideQuery) => {
            if (!symbol || !status?.configured) return;
            const q = (overrideQuery ?? query ?? "").trim() || `Analyze systemic state for ${symbol}.`;
            setLoading(true);
            setError(null);
            setText("");
            setMeta(null);
            try {
                const data = await postSystemicAnalysis({
                    ticker: symbol,
                    query: q,
                    horizon,
                });
                setText(data.response || "");
                setMeta({
                    model: data.model,
                    timestamp_utc: data.timestamp_utc,
                    modules_ok: data.modules_ok,
                    modules_total: data.modules_total,
                });
            } catch (err) {
                const detail =
                    err?.response?.data?.detail ||
                    err?.message ||
                    "Systemic analysis failed";
                setError(typeof detail === "string" ? detail : JSON.stringify(detail));
            } finally {
                setLoading(false);
            }
        },
        [symbol, query, horizon, status?.configured],
    );

    const onPreset = useCallback(
        (preset) => {
            if (!symbol) return;
            const q = preset.build(symbol);
            setQuery(q);
            run(q);
        },
        [symbol, run],
    );

    const configured = Boolean(status?.configured);

    return (
        <div className="relative" ref={panelRef}>
            <button
                type="button"
                onClick={() => setOpen((v) => !v)}
                data-testid="systemic-oraculum-toggle"
                className={[
                    "inline-flex items-center gap-2 px-3 py-1.5 border text-[10px] font-mono uppercase tracking-[0.2em] transition-colors",
                    open
                        ? "border-[#00E5C0] bg-[#00E5C012] text-[#00E5C0]"
                        : "border-[#1B2335] text-slate-400 hover:border-[#00E5C055] hover:text-[#00E5C0]",
                ].join(" ")}
                title="Systemic Oraculum — global quant AI"
            >
                <BrainCircuit size={13} strokeWidth={1.6} />
                <span className="hidden sm:inline">Oraculum</span>
                <span
                    className={[
                        "w-1.5 h-1.5 rounded-full",
                        configured ? "bg-[#00E5C0]" : "bg-[#FF4D5E]",
                    ].join(" ")}
                    aria-hidden="true"
                />
            </button>

            {open ? (
                <div
                    data-testid="systemic-oraculum-panel"
                    className="absolute right-0 top-full mt-2 w-[min(100vw-2rem,420px)] z-50 border border-[#1B2335] bg-[#0A0F1C]/98 backdrop-blur-md shadow-2xl"
                >
                    <div className="flex items-center justify-between gap-3 px-4 py-3 border-b border-[#1B2335]">
                        <div>
                            <div className="text-[11px] font-mono uppercase tracking-[0.22em] text-[#00E5C0]">
                                Systemic Oraculum
                            </div>
                            <div className="text-[10px] font-mono text-slate-500 mt-0.5">
                                {symbol || "—"} · {horizon} · {status?.model || "gemini"}
                            </div>
                        </div>
                        <button
                            type="button"
                            onClick={() => setOpen(false)}
                            className="text-slate-500 hover:text-slate-200"
                            aria-label="Close"
                        >
                            <X size={14} />
                        </button>
                    </div>

                    <div className="p-4 flex flex-col gap-3 max-h-[70vh] overflow-y-auto">
                        {!configured ? (
                            <div className="text-[11px] font-mono text-[#FF4D5E] border border-[#FF4D5E44] bg-[#FF4D5E10] px-3 py-2">
                                GEMINI_API_KEY missing — set it in backend/.env and restart.
                            </div>
                        ) : null}

                        <textarea
                            value={query}
                            onChange={(e) => setQuery(e.target.value)}
                            rows={3}
                            placeholder={`Ask about the full systemic state for ${symbol || "ticker"}…`}
                            data-testid="systemic-query-input"
                            className="w-full bg-[#070B14] border border-[#1B2335] px-3 py-2 text-[12px] font-mono text-slate-100 placeholder:text-slate-600 focus:outline-none focus:border-[#2A3550]"
                        />

                        <div className="flex flex-wrap gap-2">
                            {PRESETS.map((p) => (
                                <button
                                    key={p.id}
                                    type="button"
                                    onClick={() => onPreset(p)}
                                    disabled={!symbol || loading || !configured}
                                    data-testid={`systemic-preset-${p.id}`}
                                    className="inline-flex items-center gap-1.5 px-2.5 py-1 border border-[#1B2335] hover:border-[#00E5C055] hover:text-[#00E5C0] text-[10px] font-mono uppercase tracking-[0.16em] text-slate-400 transition-colors disabled:opacity-40"
                                >
                                    <Sparkles size={10} />
                                    {p.label}
                                </button>
                            ))}
                        </div>

                        <button
                            type="button"
                            onClick={() => run()}
                            disabled={!symbol || loading || !configured}
                            data-testid="systemic-analyze-button"
                            className="inline-flex items-center justify-center gap-2 px-4 py-2 border border-[#00E5C055] bg-[#00E5C012] text-[11px] font-mono uppercase tracking-[0.2em] text-[#00E5C0] hover:bg-[#00E5C022] disabled:opacity-50 transition-colors"
                        >
                            {loading ? <Loader2 size={12} className="animate-spin" /> : <Sparkles size={12} />}
                            {loading ? "Aggregating engines…" : "Systemic analysis"}
                        </button>

                        {error ? (
                            <div
                                data-testid="systemic-error"
                                className="border border-[#FF4D5E55] bg-[#FF4D5E12] px-3 py-2 text-[11px] font-mono text-[#FF4D5E]"
                            >
                                {error}
                            </div>
                        ) : null}

                        {text ? (
                            <div
                                data-testid="systemic-response"
                                className="border border-[#1B2335] p-3 text-[12px] leading-relaxed text-slate-200 whitespace-pre-wrap"
                                style={{
                                    background:
                                        "linear-gradient(180deg, rgba(0,229,192,0.04), rgba(7,11,20,0.95))",
                                }}
                            >
                                {text}
                                {meta ? (
                                    <div className="mt-3 pt-3 border-t border-[#1B2335] text-[10px] font-mono text-slate-600">
                                        {meta.model} · {meta.timestamp_utc}
                                        {meta.modules_ok != null
                                            ? ` · modules ${meta.modules_ok}/${meta.modules_total}`
                                            : ""}
                                    </div>
                                ) : null}
                            </div>
                        ) : null}
                    </div>
                </div>
            ) : null}
        </div>
    );
}
