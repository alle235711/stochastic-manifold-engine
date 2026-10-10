/**
 * SniperStatsPanel — forward statistics of the resolved signals: TP
 * frequency against the null mean probability with the exact
 * Poisson-binomial p-value, mean net return with the Newey-West HAC standard
 * error; below n = 30 only "campione insufficiente".
 */

import React from "react";

import { Panel, StatTile } from "../quant/shared/primitives";
import { statsView } from "../../lib/sniper";

const SniperStatsPanel = ({ stats }) => {
    const v = statsView(stats);
    return (
        <Panel title="Statistiche forward" subtitle={`regola ${v.rule} · ${v.interval} · solo segnali risolti`} testId="sniper-stats">
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mb-4">
                <StatTile label="Segnali risolti" value={String(v.n)} sub={`aperti ${v.nOpen} · nulli ${v.nVoid}`} testId="sniper-stats-n" />
                <StatTile label="TP" value={v.tp} sub={`ambigui ${v.ambiguous} (contati come SL)`} />
                {v.sufficient ? (
                    <>
                        <StatTile label="Frequenza TP vs nullo" value={`${v.tpFreq} vs ${v.pBar}`}
                            sub={`Z = ${v.z} · p = ${v.pTp} (${v.tpMethod})`} testId="sniper-stats-tp" />
                        <StatTile label="Rendimento netto medio" value={v.meanNet}
                            sub={`SE HAC ${v.seHac} · t = ${v.tStat} · p = ${v.pMean} (lag ${v.lag})`} testId="sniper-stats-mean" />
                    </>
                ) : (
                    <div data-testid="sniper-stats-insufficient"
                        className="col-span-2 border border-[#1B2335] bg-[#0A0F1C] p-4 flex items-center text-[12px] font-mono text-[#FFB020]">
                        {v.message}: nessuna statistica inferenziale
                    </div>
                )}
            </div>
            <p className="text-[10px] font-mono text-slate-500 leading-relaxed">
                H1 unilaterale in entrambi i test (più TP del nullo; rendimento netto medio &gt; 0). Le regole e z* sono
                ipotesi dichiarate e non calibrate: un p-value piccolo su un campione forward è l'unica evidenza ammessa.
            </p>
        </Panel>
    );
};

export default SniperStatsPanel;
