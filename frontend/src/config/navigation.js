/**
 * navigation.js
 * ────────────────────────────────────────────────────────────────────────────
 * Single source of truth for the sidebar navigation + the model "rooms".
 * The router (App.js) and the Sidebar both consume this so adding a model is a
 * one-entry change. `status` drives the LIVE / BETA / R&D badges.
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
    FlaskConical,
    Sigma,
    Gauge,
    Flame,
    Atom,
    Target,
    PlayCircle,
    Sparkles,
    Bot,
} from "lucide-react";

/**
 * @typedef {Object} NavItem
 * @property {string} id
 * @property {string} path
 * @property {string} label
 * @property {string} short    monospace sidebar caption
 * @property {React.ComponentType} icon
 * @property {"live"|"beta"|"rnd"} status
 */

/** @type {{title:string, items:NavItem[]}[]} */
export const NAV_SECTIONS = [
    {
        title: "Command",
        items: [
            {
                id: "master",
                path: "/",
                label: "Master Quant Dashboard",
                short: "Systemic risk hub",
                icon: LayoutDashboard,
                status: "mock",
            },
        ],
    },
    {
        title: "Modelli Operativi",
        items: [
            {
                id: "swda",
                path: "/swda-supports",
                label: "Historical Supports",
                short: "OHLC · S/R levels",
                icon: CandlestickChart,
                status: "live",
            },
            {
                id: "matrix",
                path: "/support-matrix",
                label: "Support Probability Matrix",
                short: "P(S | t, T) · survival",
                icon: Grid3x3,
                status: "live",
            },
            {
                id: "sde",
                path: "/sde-forecast",
                label: "Ensemble SDE Forecast",
                short: "GBM · OU · Jump",
                icon: Waves,
                status: "live",
            },
            {
                id: "alerts",
                path: "/alert-engine",
                label: "Risk Alert Engine",
                short: "Conditional rules",
                icon: BellRing,
                status: "beta",
            },
            {
                id: "backtest",
                path: "/backtest",
                label: "Walk-Forward Backtest",
                short: "Out-of-sample validation",
                icon: FlaskConical,
                status: "live",
                badge: "VALIDAZIONE",
            },
            {
                id: "convergence",
                path: "/convergence",
                label: "Convergenza Segnali",
                short: "5 modelli · sintesi",
                icon: Layers,
                status: "live",
                badge: "SINTESI",
            },
        ],
    },
    {
        title: "Motore Predittivo — Forecast",
        items: [
            {
                id: "predict-unified",
                path: "/predict",
                label: "Unified Predictive Signal",
                short: "Composite · 4 moduli",
                icon: Target,
                status: "live",
                badge: "FORECAST",
            },
            {
                id: "predict-fp",
                path: "/predict/fokker-planck",
                label: "Fokker-Planck Density",
                short: "p(x,t) · VaR · prob↑",
                icon: Sigma,
                status: "live",
            },
            {
                id: "predict-hjb",
                path: "/predict/hjb",
                label: "HJB Optimal Policy",
                short: "LONG · FLAT · SHORT",
                icon: Gauge,
                status: "live",
            },
            {
                id: "predict-heat",
                path: "/predict/heat-kernel",
                label: "Heat Kernel Propagator",
                short: "Cross-asset stress",
                icon: Flame,
                status: "live",
            },
            {
                id: "predict-holo",
                path: "/predict/holomorphic",
                label: "Holomorphic Singularity",
                short: "Residui · regime · ζ",
                icon: Atom,
                status: "live",
            },
            {
                id: "screener",
                path: "/screener",
                label: "Topological Quant Screener",
                short: "M0→M3 · informational",
                icon: Network,
                status: "live",
                badge: "MODULE 3",
            },
            {
                id: "sandbox",
                path: "/sandbox",
                label: "Quant Sandbox",
                short: "Backtest · HMM · Risk Manager",
                icon: PlayCircle,
                status: "live",
                badge: "SANDBOX",
            },
        ],
    },
    {
        title: "AI Advisor",
        items: [
            {
                id: "advisor",
                path: "/advisor",
                label: "Quant Advisor",
                short: "Gemini · full context · operativo",
                icon: Sparkles,
                status: "live",
                badge: "GEMINI",
            },
        ],
    },
    {
        title: "Execution Agent",
        items: [
            {
                id: "agent-monitor",
                path: "/agent",
                label: "Agent Monitor · Elfo DSS v2",
                short: "6 book simulati · revisione",
                icon: Bot,
                status: "beta",
                badge: "PAPER",
            },
        ],
    },
    {
        title: "Topology & PDE — R&D",
        items: [
            {
                id: "neighborhoods",
                path: "/topological-neighborhoods",
                label: "Topological Neighborhoods",
                short: "Delay embedding · PH",
                icon: Network,
                status: "mock",
            },
            {
                id: "pde",
                path: "/pde-surface",
                label: "PDE Density Surface",
                short: "u(X, T) evolution",
                icon: Box,
                status: "mock",
            },
            {
                id: "regime",
                path: "/regime-detection",
                label: "Topological Regime",
                short: "Structural breaks",
                icon: Radar,
                status: "mock",
            },
        ],
    },
    {
        title: "Geometria & Algebra — R&D",
        items: [
            {
                id: "clique",
                path: "/clique-homology",
                label: "Clique Complex & Homology",
                short: "β₀, β₁ · persistent",
                icon: Spline,
                status: "mock",
            },
            {
                id: "sheaf",
                path: "/sheaf-cohomology",
                label: "Sheaf Cohomology",
                short: "H¹(𝒳,ℱ) · obstruction",
                icon: GitBranch,
                status: "live",
            },
            {
                id: "scheme",
                path: "/affine-scheme",
                label: "Affine Scheme Microstructure",
                short: "Spec(R) · singularities",
                icon: Shapes,
                status: "mock",
            },
            {
                id: "hodge",
                path: "/hodge-decomposition",
                label: "Hodge Flow Decomposition",
                short: "grad · curl · harmonic",
                icon: Workflow,
                status: "mock",
            },
            {
                id: "spectrum",
                path: "/quantum-graph-spectrum",
                label: "Quantum Graph Spectrum",
                short: "RMT · spectral density",
                icon: AudioWaveform,
                status: "mock",
            },
            {
                id: "metric-graph",
                path: "/spectral/metric-graph",
                label: "Metric Graph Spectrum",
                short: "Schrödinger · Kirchhoff",
                icon: Network,
                status: "beta",
            },
        ],
    },
    {
        title: "Account",
        items: [
            {
                id: "journal",
                path: "/journal",
                label: "Journal Analisi",
                short: "Snapshot · note · outcome",
                icon: BookOpen,
                status: "live",
                badge: "JOURNAL",
            },
            {
                id: "portfolio",
                path: "/portfolio",
                label: "Portfolio",
                short: "Positions · capital",
                icon: Briefcase,
                status: "live",
            },
            {
                id: "settings",
                path: "/settings",
                label: "Settings",
                short: "Broker · watchlist",
                icon: Settings,
                status: "live",
            },
        ],
    },
];

/** Flat list of all routable nav items. */
export const ALL_NAV_ITEMS = NAV_SECTIONS.flatMap((s) => s.items);
