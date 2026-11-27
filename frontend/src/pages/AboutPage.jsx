/**
 * AboutPage — "Informazioni": what QuantDesk is, what it is not, where the
 * code lives. Static content; the list of rooms is derived from
 * config/navigation.js so it never goes stale. The disclaimer is the same
 * component the Intraday Sniper room uses (AcademicDisclaimer).
 */

import React from "react";
import { ExternalLink } from "lucide-react";

import { PageHeader, Panel } from "../components/quant/shared/primitives";
import AcademicDisclaimer from "../components/sniper/AcademicDisclaimer";
import { ALL_NAV_ITEMS, pipelineNavigation } from "../config/navigation";
import { ABOUT } from "../constants/testIds";

export const REPO_URL = "https://github.com/alle235711/stochastic-manifold-engine";

const PRINCIPLES = [
    ["Ricerca e simulazione", "Ogni portafoglio, book e segnale mostrato è simulato. Nessun ordine reale viene inviato: l'accesso a IBKR è in sola lettura e serve solo per i dati."],
    ["Descrittivo, non predittivo", "I modelli (SDE, Fokker–Planck, TDA, olomorfia, M-SSA, operatori neurali) descrivono lo stato del mercato. Le famiglie di segnali validate finora non hanno mostrato potere predittivo oltre il rumore: sono contesto, non alfa."],
    ["Non stazionarietà", "I mercati sono trattati come sistemi non stazionari e lontani dall'equilibrio; le soglie non calibrate sono dichiarate come tali nelle singole stanze."],
    ["Protocolli congelati", "Gli esperimenti di paper trading sono pre-registrati: parametri e criteri non si modificano a posteriori."],
];

const AboutPage = () => {
    const phases = pipelineNavigation.filter((s) => s.key.startsWith("phase-"));

    return (
        <div data-testid={ABOUT.page}>
            <PageHeader
                kicker="Informazioni"
                title="Quant"
                accent="Desk"
                description="Banco di lavoro per la ricerca quantitativa sui mercati finanziari: modelli stocastici, geometrici e topologici applicati a serie non stazionarie."
            />

            <div className="mb-6">
                <AcademicDisclaimer testId={ABOUT.disclaimer} />
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                <Panel title="Che cos'è" subtitle={`${ALL_NAV_ITEMS.length} stanze · pipeline in 4 fasi`}>
                    <div className="p-5 space-y-4 text-sm text-slate-400 leading-relaxed">
                        <p>
                            QuantDesk raccoglie in un'unica interfaccia i modelli del progetto
                            <span className="text-slate-200"> stochastic-manifold-engine</span>: dati OHLCV,
                            livelli e regimi, dissezione matematica, aggregazione, validazione e
                            supporto decisionale su portafogli simulati.
                        </p>
                        <ul className="space-y-2">
                            {phases.map((s) => (
                                <li key={s.key} className="flex items-baseline justify-between gap-3 border-b border-[#1B2335] pb-2 last:border-b-0">
                                    <span>
                                        <span className="block text-[12px] font-mono text-slate-300">{s.title}</span>
                                        <span className="block text-[10px] font-mono text-slate-600">{s.caption}</span>
                                    </span>
                                    <span className="text-[10px] font-mono text-slate-500 shrink-0">{s.items.length} stanze</span>
                                </li>
                            ))}
                        </ul>
                        <p className="text-[12px] text-slate-500">
                            La vista «Domini» della sidebar raggruppa le stesse stanze per ramo della matematica.
                        </p>
                    </div>
                </Panel>

                <Panel title="Principi">
                    <dl className="p-5 space-y-4">
                        {PRINCIPLES.map(([term, text]) => (
                            <div key={term}>
                                <dt className="text-[11px] font-mono uppercase tracking-[0.2em] text-[#00E5C0]">{term}</dt>
                                <dd className="mt-1 text-sm text-slate-400 leading-relaxed">{text}</dd>
                            </div>
                        ))}
                    </dl>
                </Panel>

                <Panel title="Codice" subtitle="open source" className="lg:col-span-2">
                    <div className="p-5 flex flex-wrap items-center justify-between gap-4">
                        <p className="text-sm text-slate-400 max-w-2xl leading-relaxed">
                            Codice, documentazione, protocolli e note di ricerca sono nel repository del progetto.
                        </p>
                        <a
                            href={REPO_URL}
                            target="_blank"
                            rel="noopener noreferrer"
                            data-testid={ABOUT.repoLink}
                            className="inline-flex items-center gap-2 px-3 py-2 text-[11px] font-mono uppercase tracking-[0.2em] text-[#00E5C0] border border-[#00E5C0]/50 hover:bg-[#00E5C0] hover:text-black transition-colors"
                        >
                            <ExternalLink size={13} strokeWidth={1.6} aria-hidden="true" />
                            alle235711/stochastic-manifold-engine
                        </a>
                    </div>
                </Panel>
            </div>
        </div>
    );
};

export default AboutPage;
