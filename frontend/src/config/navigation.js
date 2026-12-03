/**
 * navigation.js
 * ────────────────────────────────────────────────────────────────────────────
 * Single source of truth for the sidebar navigation + the model "rooms".
 *
 * Every room is declared ONCE in NAV_ITEMS; the sidebar offers two views of the
 * same set of rooms:
 *
 *   • pipelineNavigation  (default) — the operational data flow:
 *       FASE 1 pre-processing & regimes → FASE 2 mathematical dissection →
 *       FASE 3 aggregation & forecast → FASE 4 execution & advisor.
 *   • academicNavigation — the same rooms grouped by mathematical domain.
 *
 * Both views contain every room exactly once (a test enforces it), so switching
 * mode never hides a page. The router (App.js), the AppShell breadcrumb and the
 * Master dashboard consume ALL_NAV_ITEMS. `status` drives the LIVE / BETA /
 * MOCK badges.
 */

import {
    LayoutDashboard,
    CandlestickChart,
    Grid3x3,
    Waves,
    BellRing,
    BookOpen,
    Layers,
    Network,
    Box,
    Radar,
    Briefcase,
    Settings,
    Spline,
    GitBranch,
    Shapes,
    Workflow,
    AudioWaveform,
    AudioLines,
    Activity,
    Orbit,
    FlaskConical,
    Sigma,
    Gauge,
    Flame,
    Atom,
    Target,
    PlayCircle,
    Sparkles,
    Bot,
    Crosshair,
    Combine,
    BrainCircuit,
    Info,
    ScanLine,
} from "lucide-react";

/**
 * @typedef {Object} NavItem
 * @property {string} id
 * @property {string} path
 * @property {string} label
 * @property {string} short    monospace sidebar caption
 * @property {React.ComponentType} icon
 * @property {"live"|"beta"|"mock"} status
 * @property {string} [badge]
 */

/** Every routable room, keyed by id (declaration order = ALL_NAV_ITEMS order). */
export const NAV_ITEMS = {
    // Command
    master: { id: "master", path: "/", label: "Master Quant Dashboard", short: "Systemic risk hub", icon: LayoutDashboard, status: "mock" },

    // Operational models
    swda: { id: "swda", path: "/swda-supports", label: "Historical Supports", short: "OHLC · S/R levels", icon: CandlestickChart, status: "live" },
    matrix: { id: "matrix", path: "/support-matrix", label: "Support Probability Matrix", short: "P(S | t, T) · survival", icon: Grid3x3, status: "live" },
    sde: { id: "sde", path: "/sde-forecast", label: "Ensemble SDE Forecast", short: "GBM · OU · Jump", icon: Waves, status: "live" },
    alerts: { id: "alerts", path: "/alert-engine", label: "Risk Alert Engine", short: "Conditional rules", icon: BellRing, status: "beta" },
    backtest: { id: "backtest", path: "/backtest", label: "Walk-Forward Backtest", short: "Out-of-sample validation", icon: FlaskConical, status: "live", badge: "VALIDAZIONE" },
    convergence: { id: "convergence", path: "/convergence", label: "Convergenza Segnali", short: "5 modelli · sintesi", icon: Layers, status: "live", badge: "SINTESI" },

    // Predictive engine
    "predict-unified": { id: "predict-unified", path: "/predict", label: "Unified Predictive Signal", short: "Composite · 4 moduli", icon: Target, status: "live", badge: "FORECAST" },
    "predict-fp": { id: "predict-fp", path: "/predict/fokker-planck", label: "Fokker-Planck Density", short: "p(x,t) · VaR · prob↑", icon: Sigma, status: "live" },
    "predict-hjb": { id: "predict-hjb", path: "/predict/hjb", label: "HJB Optimal Policy", short: "LONG · FLAT · SHORT", icon: Gauge, status: "live" },
    "predict-heat": { id: "predict-heat", path: "/predict/heat-kernel", label: "Heat Kernel Propagator", short: "Cross-asset stress", icon: Flame, status: "live" },
    "predict-holo": { id: "predict-holo", path: "/predict/holomorphic", label: "Holomorphic Singularity", short: "Residui · regime · ζ", icon: Atom, status: "live" },
    screener: { id: "screener", path: "/screener", label: "Topological Quant Screener", short: "M0→M3 · informational", icon: Network, status: "live", badge: "MODULE 3" },
    sandbox: { id: "sandbox", path: "/sandbox", label: "Quant Sandbox", short: "Backtest · HMM · Risk Manager", icon: PlayCircle, status: "live", badge: "SANDBOX" },

    // AI advisor + execution agent
    advisor: { id: "advisor", path: "/advisor", label: "Quant Advisor", short: "Gemini · full context · operativo", icon: Sparkles, status: "live", badge: "GEMINI" },
    "agent-monitor": { id: "agent-monitor", path: "/agent", label: "Agent Monitor · Elfo DSS v2", short: "6 book simulati · revisione", icon: Bot, status: "beta", badge: "PAPER" },
    sniper: { id: "sniper", path: "/sniper", label: "Intraday Sniper", short: "segnali simulati · ricerca", icon: Crosshair, status: "beta", badge: "PAPER" },
    "etf-scanner": { id: "etf-scanner", path: "/etf-scanner", label: "ETF Scanner multi-venue", short: "pre-close · picco · TP/SL simulati", icon: ScanLine, status: "beta", badge: "PAPER" },

    // Topology & PDE
    neighborhoods: { id: "neighborhoods", path: "/topological-neighborhoods", label: "Topological Neighborhoods", short: "Delay embedding · PH", icon: Network, status: "mock" },
    pde: { id: "pde", path: "/pde-surface", label: "PDE Density Surface", short: "u(X, T) · Fokker-Planck", icon: Box, status: "beta" },
    regime: { id: "regime", path: "/regime-detection", label: "Regime Detection", short: "HMM · persistenza", icon: Radar, status: "beta" },

    // Geometry & algebra
    clique: { id: "clique", path: "/clique-homology", label: "Clique Complex & Homology", short: "β₀, β₁ · persistent", icon: Spline, status: "live" },
    sheaf: { id: "sheaf", path: "/sheaf-cohomology", label: "Sheaf Cohomology", short: "H¹(𝒳,ℱ) · obstruction", icon: GitBranch, status: "live" },
    scheme: { id: "scheme", path: "/affine-scheme", label: "Affine Scheme Microstructure", short: "Spec(R) · singularities", icon: Shapes, status: "live" },
    hodge: { id: "hodge", path: "/hodge-decomposition", label: "Hodge Flow Decomposition", short: "grad · curl · harmonic", icon: Workflow, status: "live" },
    spectrum: { id: "spectrum", path: "/quantum-graph-spectrum", label: "Quantum Graph Spectrum", short: "RMT · spectral density", icon: AudioWaveform, status: "live" },
    "metric-graph": { id: "metric-graph", path: "/spectral/metric-graph", label: "Metric Graph Spectrum", short: "Schrödinger · Kirchhoff", icon: Network, status: "beta" },

    // Non-stationary dynamics
    wavelet: { id: "wavelet", path: "/wavelet-cwt", label: "Wavelet CWT", short: "Morlet · COI · AR(1)", icon: AudioLines, status: "beta" },
    "rough-vol": { id: "rough-vol", path: "/rough-volatility", label: "Rough Volatility", short: "H_ret · H_vol · allarmi", icon: Activity, status: "beta" },
    "quantum-dynamics": { id: "quantum-dynamics", path: "/quantum-dynamics", label: "Quantum Dynamics", short: "H₀ + V(t) · Landau-Zener", icon: Orbit, status: "beta" },
    mssa: { id: "mssa", path: "/mssa", label: "M-SSA", short: "Hankel · SVD · break", icon: Combine, status: "beta", badge: "BETA" },
    "neural-operators": { id: "neural-operators", path: "/neural-operators", label: "Operatori Neurali · GP non stazionari", short: "HG-GFNO · Paciorek–Schervish", icon: BrainCircuit, status: "beta", badge: "RICERCA" },

    // Account
    journal: { id: "journal", path: "/journal", label: "Journal Analisi", short: "Snapshot · note · outcome", icon: BookOpen, status: "live", badge: "JOURNAL" },
    portfolio: { id: "portfolio", path: "/portfolio", label: "Portfolio", short: "Positions · capital", icon: Briefcase, status: "live" },
    settings: { id: "settings", path: "/settings", label: "Settings", short: "Broker · watchlist", icon: Settings, status: "live" },
    about: { id: "about", path: "/about", label: "Informazioni", short: "Progetto · repo · disclaimer", icon: Info, status: "live" },
};

const section = (key, title, ids, caption) => ({
    key,
    title,
    caption,
    items: ids.map((id) => {
        const item = NAV_ITEMS[id];
        if (!item) throw new Error(`navigation: unknown item id ${id}`);
        return item;
    }),
});

const ACCOUNT_IDS = ["journal", "portfolio", "settings", "about"];

/** Operational data flow (default sidebar mode). */
export const pipelineNavigation = [
    section("command", "Command Center", ["master"]),
    section("phase-1", "FASE 1 · Pre-processing & Regimi",
        ["swda", "screener", "regime"],
        "dati OHLCV → livelli, validazione, regime"),
    section("phase-2", "FASE 2 · Dissezione Matematica",
        ["matrix", "predict-fp", "predict-hjb", "pde", "predict-heat", "predict-holo",
            "wavelet", "rough-vol", "quantum-dynamics", "mssa", "metric-graph", "neural-operators", "spectrum",
            "neighborhoods", "clique", "sheaf", "scheme", "hodge"],
        "ogni matematica sul dato preparato"),
    section("phase-3", "FASE 3 · Aggregazione & Forecast",
        ["predict-unified", "convergence", "sde", "backtest", "sandbox"],
        "sintesi, previsione, validazione"),
    section("phase-4", "FASE 4 · Execution & Advisor",
        ["alerts", "advisor", "agent-monitor", "sniper", "etf-scanner"],
        "allerta, spiegazione, book simulati"),
    section("account", "Account", ACCOUNT_IDS),
];

/** The same rooms grouped by mathematical domain. */
export const academicNavigation = [
    section("command", "Command Center", ["master"]),
    section("stochastic", "Motore Stocastico",
        ["sde", "predict-fp", "predict-hjb", "pde", "matrix"],
        "SDE, Fokker-Planck, controllo, sopravvivenza"),
    section("geometry", "Geometria & Topologia",
        ["screener", "neighborhoods", "clique", "sheaf", "scheme", "hodge", "predict-holo"],
        "TDA, fasci, schemi, Hodge, analisi complessa"),
    section("spectral", "Analisi Spettrale",
        ["spectrum", "metric-graph", "neural-operators", "predict-heat"],
        "RMT, grafi metrici, Laplaciano ibrido, nucleo del calore"),
    section("nonstationary", "Dinamica Non-Stazionaria",
        ["wavelet", "rough-vol", "quantum-dynamics", "mssa", "regime"],
        "tempo-frequenza, rugosità, evoluzione, regimi"),
    section("synthesis", "Sintesi & Segnali",
        ["predict-unified", "convergence", "swda", "backtest", "sandbox", "alerts", "advisor", "agent-monitor", "sniper",
            "etf-scanner"],
        "aggregazione, validazione, esecuzione"),
    section("account", "Account", ACCOUNT_IDS),
];

export const NAV_MODES = {
    pipeline: { key: "pipeline", label: "Pipeline", hint: "flusso operativo del dato", sections: pipelineNavigation },
    academic: { key: "academic", label: "Domini", hint: "matematiche per branca", sections: academicNavigation },
};

export const DEFAULT_NAV_MODE = "pipeline";
export const NAV_MODE_STORAGE_KEY = "quantdesk.navMode";

/** Sections for a mode; unknown modes fall back to the pipeline view. */
export const navigationFor = (mode) => (NAV_MODES[mode] || NAV_MODES[DEFAULT_NAV_MODE]).sections;

/** Flat list of all routable nav items. */
export const ALL_NAV_ITEMS = Object.values(NAV_ITEMS);
