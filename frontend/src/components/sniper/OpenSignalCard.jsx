/**
 * OpenSignalCard — the live simulated signal: direction, the model's entry
 * level (E_ref, then the simulated fill E), TP / SL (provisional on E_ref
 * before the fill), R:R, horizon and time exit, the null probabilities of
 * TP and the expected value under H0 (= minus the round-trip costs), the
 * current mark and the unrealised R.
 */

import React from "react";

import { Badge } from "../ui/badge";
import { Panel, StatTile, PALETTE } from "../quant/shared/primitives";
import { openSignalView } from "../../lib/sniper";

const Row = ({ label, value, testId, strong = false }) => (
    <div className="flex items-baseline justify-between gap-4 py-1.5 border-b border-[#1B2335] last:border-b-0">
        <span className="text-[10px] font-mono uppercase tracking-[0.15em] text-slate-500">{label}</span>
        <span data-testid={testId} className={`font-mono text-[12px] ${strong ? "text-slate-100" : "text-slate-300"}`}>{value}</span>
    </div>
);

const OpenSignalCard = ({ signal }) => {
    const v = openSignalView(signal);
    if (!v) {
        return (
            <Panel title="Segnale aperto" subtitle="nessun segnale simulato in corso" testId="sniper-open-signal">
                <p data-testid="sniper-no-signal" className="text-[11px] font-mono text-slate-500">
                    Nessun segnale aperto: il runner valuta ogni barra chiusa con la regola dichiarata.
                </p>
            </Panel>
        );
    }
    const c = v.side === "LONG" ? PALETTE.positive : PALETTE.danger;
    return (
        <Panel
            title="Segnale aperto (simulato)"
            subtitle={`barra del segnale ${v.signalBar} NY · regola ${v.rule}`}
            testId="sniper-open-signal"
            badge={(
                <Badge variant="outline" data-testid="sniper-side-badge"
                    className="rounded-none font-mono text-[10px] tracking-[0.2em]"
                    style={{ color: c, borderColor: `${c}66`, background: `${c}14` }}>
                    {v.side}
                </Badge>
            )}
        >
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                <div>
                    <Row label="Livello di ingresso del modello (simulato)" value={v.eRef} testId="sniper-eref" strong />
                    <Row label="Fill simulato E = O(k+1)·(1 ± spread/2)" value={v.entry} testId="sniper-entry" strong />
                    <Row label={`Take profit · ${v.levelsBasis}`} value={v.tp} testId="sniper-tp" />
                    <Row label={`Stop loss · ${v.levelsBasis}`} value={v.sl} testId="sniper-sl" />
                    <Row label="Rapporto R:R = k_tp / k_sl" value={v.rr} testId="sniper-rr" />
                    <Row label="Orizzonte · uscita a tempo" value={`${v.horizon} · ${v.expiry} NY`} testId="sniper-horizon" />
                    <Row label="Punteggio z (soglia z*)" value={`${v.z} (${v.zStar})`} testId="sniper-z" />
                </div>
                <div>
                    <div className="grid grid-cols-2 gap-3 mb-4">
                        <StatTile label="P_TP orizzonte finito" value={v.pT} sub="sotto H₀ (Cox–Miller)" testId="sniper-pt" />
                        <StatTile label="P_TP orizzonte infinito" value={v.pInf} sub="sotto H₀ (funzione di scala eˣ)" testId="sniper-pinf" />
                        <StatTile label="Valore atteso sotto H₀" value={v.evH0} sub="= −costi di andata e ritorno" tone="warning" testId="sniper-evh0" />
                        <StatTile label="R non realizzato" value={v.unrealizedR} sub={`mark ${v.mark}`} testId="sniper-ur" />
                    </div>
                    <p className="text-[10px] font-mono text-slate-500 leading-relaxed">
                        Teorema (optional stopping): se sotto H₀ il prezzo è una martingala sull'orizzonte,
                        il tempo d'uscita τ è limitato e quindi E[P_τ / E − 1] = 0 per qualunque scelta di TP,
                        SL e scadenza. Il valore atteso netto di ogni segnale è perciò −costi.
                    </p>
                </div>
            </div>
        </Panel>
    );
};

export default OpenSignalCard;
