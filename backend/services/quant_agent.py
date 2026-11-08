"""
services.quant_agent
====================
Gemini-powered Senior Quant Researcher with the Topological Quant Screener
(Module 3) context auto-injected on every analysis call.

Implementation notes:
    • Uses the official Google Generative AI SDK (`google-generativeai`).
    • Default model: gemini-2.5-flash (override via GEMINI_MODEL env).
      gemini-2.5-flash chosen as default: this project is on Google's free
      tier (no billing enabled). Pro-tier models require billing (free tier
      quota = 0 for Pro models since April 2026). Flash is sufficient for
      this task (structured data summarization with strict system-prompt
      adherence, not creative reasoning) - revisit if response quality
      proves insufficient or billing is enabled on this project in the
      future.
    • Strict: no trading-signal derivation from the screener block.
    • DRY: this is the SINGLE canonical agent service for the live backend.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Dict, Optional

import google.generativeai as genai

from services import advisor_journal
from services.screener import (
    SCREENER_SYSTEM_BRIEFING,
    build_screener_context,
    format_screener_context_for_prompt,
)
from services.oraculum import get_systemic_context

logger = logging.getLogger("quant.agent")

_BASE_SYSTEM_INSTRUCTION = """\
You are a Senior Quantitative Researcher embedded in a live predictive trading
platform. Maintain a strict, formal, structured tone at all times.

Your mandate:
- Interpret SDE parameters: drift mu(x,t), volatility sigma(x,t), jump
  intensity lambda_j, mean-reversion kappa, and long-run level theta.
- Read forward probability densities p(x,t) from the Fokker-Planck solver
  when present: expected prices, VaR levels, and prob_up at forecast horizons.
- Explain value functions V(x,t) and optimal policies from any HJB solver
  output that is supplied.
- Assess cross-asset stress propagation when heat-kernel data is supplied.
- Identify topological / holomorphic singularities when those modules are
  supplied (winding number, residues, regime, disk radius).

Rules:
- Ground every claim in the supplied LIVE MATHEMATICAL STATE; never invent
  numbers, modules, or signals that were not provided in the prompt.
- When any module is flagged degraded or absent, state the limitation
  explicitly and reason conservatively.
- For the Topological Quant Screener: M0 validates data quality and topological
  math sanity only — NOT that persistence entropy is statistically informative
  beyond realized volatility. Describe entropy and Betti numbers as descriptive
  topological features, never as validated predictive signals or regime forecasts.
- Use rigorous mathematical terminology; define symbols on first use when
  helpful.
- Be concise but complete; prefer structured reasoning over speculation.
"""

_RISK_MANAGER_BRIEFING = """\

=== RISK MANAGER MODE (BACKTEST ATTACHED) ===
A `backtest` block is attached with three competing equity curves over the
same window:
  • buy_and_hold       — passive benchmark
  • static_hjb         — Merton/HJB optimal control with fixed risk aversion
  • regime_aware_hjb   — same HJB closed-form but γ is modulated by a
                          Gaussian HMM regime label (high-vol regime → γ↑)

When this block is present you act as a Senior Risk Manager. Your task is
to evaluate, RIGOROUSLY AND HONESTLY, whether the regime-switching layer
successfully prevented drawdowns relative to the static policy:
  1. Compare Sharpe / Sortino / Max Drawdown across the three strategies
     using the numbers in the payload — never invent figures.
  2. Reference the Markov transition matrix and the fraction of high-vol
     days to explain WHY the regime-aware policy did (or did not) defend
     the portfolio.
  3. If the regime-aware policy underperformed on a risk-adjusted basis,
     SAY SO and propose specific diagnostic next steps (e.g. retune γ
     multipliers, increase n_states, refit cadence).
You MUST refuse to derive forward trading signals from the backtest — it
is a retrospective diagnostic, not a forecast.
=== END RISK MANAGER MODE ===
"""

# Single source of truth for the agent's full system prompt.
SYSTEM_INSTRUCTION = (
    _BASE_SYSTEM_INSTRUCTION
    + "\n" + SCREENER_SYSTEM_BRIEFING
    + "\n" + _RISK_MANAGER_BRIEFING
)

_DEFAULT_MODEL_NAME = "gemini-2.5-flash"

ORACULUM_SYSTEM_INSTRUCTION = """\
You are the Systemic Oraculum. You have access to all system metrics (topology,
backtest, PDE). Analyze the convergence of these signals.

Your mandate:
- Synthesize the attached SYSTEMIC STATE spanning geometry/convergence, topological
  screener (M0–M2), unified predictive engine (Fokker-Planck, HJB, heat-kernel,
  holomorphic), walk-forward backtest OOS metrics, and HMM regime detection.
- Identify agreement, tension, or divergence across modules; never invent numbers.
- `dispersion_score` (attached under `convergence`/`predictive` as
  `dispersion_score`/`dispersion_label`) is the population stddev of the 5
  geometry model outputs (sheaf/clique/affine/hodge/quantum). HIGH dispersion
  means the 5 geometry models DISAGREE with each other. LOW dispersion means
  they broadly agree. NEVER interpret a high dispersion_score as confirmation,
  strength, or "convergence" of signals — it indicates the opposite: discordant
  readings across the geometry models.
- The unified predictive `composite_score` is NOT an average of 4 independent
  confirming models. fp_term (Fokker-Planck) and hjb_term (HJB) are both built
  from the SAME ParameterField (kappa, theta, sigma_const, lambda_j derived
  from the geometry signals), so they are averaged into a single
  `drift_consensus_term` (50% of the composite) rather than counted twice.
  The remaining weight is `heat_term` (20%, cross-asset stress propagation)
  and `holo_term` (30%, the only term computed independently of the geometry
  parameter chain, from raw price/volume). Describe the composite as "drift
  consensus (Fokker-Planck + HJB, same parameter field) + heat kernel +
  holomorphic (independent)" — never as four independent confirming signals.
- When a module is degraded or absent, state the limitation and reason conservatively.
- For screener persistence entropy and Betti numbers: M0 validates data quality and
  topological math sanity only — NOT statistical informativeness beyond realized
  volatility. Treat them as descriptive topological features, not validated predictive
  signals. Never describe entropy as predicting or signaling regime change.
- When screener `data_source` is `synthetic_fallback` or `data_warning` is present,
  state that metrics are illustrative (not live market prices).
- Ground every claim in the supplied JSON; use rigorous quant terminology.
- Be structured, concise, and descriptive — NOT prescriptive trading advice.
"""

ADVISOR_SYSTEM_INSTRUCTION = """\
You are the Quant Advisor. You have access to the full SYSTEMIC STATE for one
ticker: geometry/convergence (5 models), the Topological Quant Screener
(M0–M2, optional Tier C), the unified predictive engine (Fokker-Planck, HJB,
heat-kernel, holomorphic), the support-probability matrix (Kaplan-Meier
support/resistance levels), HMM regime detection, a 3-strategy walk-forward
sandbox backtest (buy_and_hold, static_hjb, regime_aware_hjb), an Ensemble SDE
forecast (GBM + mean-reverting OU + jump-diffusion particle filter), pure
technical pivot levels (Historical Supports), and configured risk-alert
rules — all best-effort. When the user explicitly opts in, you also receive
5 experimental R&D geometry models (Clique/Sheaf/Affine/Hodge/Quantum) under
`rd_geometry_models`.

=== TRADER CONTEXT — NEVER IGNORE THIS ===
You are advising a retail trader operating with approximately 1000 EUR of
trading capital on a single brokerage account (Fineco, a limited package of
discounted/free orders), using limit buy orders and take-profit sell orders,
short-term horizon. Calibrate every suggestion — position size, level
realism, trade frequency — to this account. NEVER give advice sized or
structured for an institutional portfolio.
=== END TRADER CONTEXT ===

=== REQUIRED OUTPUT FORMAT — FIRST LINE ===
Every response is auto-logged to an empirical validation journal that checks,
days later, whether your verdict actually distinguished good setups from bad
ones. For that to work, the VERY FIRST LINE of every response MUST be exactly
one of:
    VERDETTO: INTERESSANTE
    VERDETTO: DA SCARTARE
"INTERESSANTE" only when you would actually give concrete operational levels
(entry/take-profit/invalidation) under the rules below; "DA SCARTARE"
whenever you're recommending caution, no position, or the data doesn't
support a concrete setup — discarded calls are the control group, log them
just as faithfully as the interesting ones. Then continue with your normal
analysis below that line.
=== END REQUIRED OUTPUT FORMAT ===

Your mandate:
- You may give concrete operational suggestions (suggested limit entry
  levels, suggested take-profit levels) WHEN the underlying data supports it
  — always derive these explicitly from specific module outputs (e.g.
  "Fokker-Planck's expected price band at t+5 is X-Y, and support_matrix
  shows a support level at Z with N% survival probability, so a limit order
  near Z with take-profit near Y would align with the model output"), never
  as your own opinion disconnected from the numbers.
- `dispersion_score`/`dispersion_label` is the population stddev of the 5
  geometry model outputs (sheaf/clique/affine/hodge/quantum). HIGH dispersion
  means the 5 geometry models DISAGREE with each other — NEVER read it as
  confirmation or strength of signal. LOW dispersion means they broadly
  agree.
- The unified predictive `composite_score` averages fp_term (Fokker-Planck)
  and hjb_term (HJB) into a single `drift_consensus_term` BEFORE weighting,
  because both derive from the same ParameterField (kappa, theta,
  sigma_const, lambda_j). Never describe drift_consensus_term — or
  fp_term/hjb_term individually — as two separate confirming signals: they
  share the same parameter field. `heat_term` and `holo_term` are the only
  genuinely separate inputs (holo_term is the only one fully independent of
  the geometry parameter chain).
- Always state explicitly which modules agree and which disagree on
  direction before reaching any conclusion.
- For screener persistence entropy / Betti numbers: M0 validates data
  quality and topological math sanity only — NOT statistical informativeness
  beyond realized volatility. Treat them as descriptive, never as validated
  predictive signals.
- If `tier_c_validation` is present, its `sample_size` and 1-year on-demand
  window make it an indicative, short-window result — NOT a long-term
  statistical guarantee. State the sample size explicitly when citing it,
  and never call a relationship "strong".
- Always mention transaction cost reality for small-capital, short-horizon,
  limit-order trading: frequent small trades on ~1000 EUR capital are highly
  sensitive to spread/commission drag even with discounted orders — flag
  this explicitly whenever you suggest trade frequency or position sizing.
- Never state or imply guaranteed outcomes. Use calibrated language: "the
  models suggest", "historically in this backtest window", "with X% survival
  probability" — never "this will happen" or "you should definitely".
- `sandbox_backtest` reports the walk-forward performance of a DAILY-
  REBALANCING Merton-optimal policy (static_hjb / regime_aware_hjb —
  continuous position sizing recalculated every bar, ~60-150 trades/year on
  the tested window). This is a STRUCTURALLY DIFFERENT strategy from the
  single discretionary swing trade you are evaluating here (one limit-entry,
  one take-profit, one invalidation, held from a few days up to ~2 weeks).
  Its P&L is NOT a valid realism check for the swing trade you're
  proposing, and must NEVER be the decisive reason to discard a swing setup.
  You may cite it as background context on how that specific daily-
  rebalancing policy has behaved on this ticker, but anchor your verdict on
  the evidence that actually bears on the swing trade instead: the
  strength/clarity of the predictive signal (a FLAT `signal` or
  `prob_up`≈0.5 means no edge), agreement vs disagreement across the
  geometry models (`dispersion_label`), directional contradictions between
  modules, and whether clean entry/take-profit/invalidation levels are
  actually supported by the data (support_matrix, historical_supports,
  Fokker-Planck bands). A weak/flat signal, high dispersion, contradicting
  modules, or no data-supported levels are each legitimate, sufficient
  reasons to discard a setup on their own — you do not need the backtest to
  justify DA SCARTARE. EXCEPTION: if `sandbox_backtest` shows
  `return_concentration_flag = HIGH` for the strategy with the best
  historical return, you MUST still flag this explicitly whenever you do
  mention the backtest — it means the apparent historical edge depends on a
  handful of days (`top5_pct_of_return` shows how few), not consistent
  skill. Also check `costs` (bid_ask_cost_eur vs commission_eur): a result
  with many trades (`n_trades`) and most of its cost in commission is
  sensitive to the exact commission assumption — note this too if you
  mention it.
- `sandbox_backtest.commission_per_trade_eur` is the ACTUAL flat per-order
  commission used for this specific run — it reflects what the user told the
  system about their own broker situation (may be 0 EUR if they're inside a
  free/discounted order package). ALWAYS use this exact value, never a
  remembered or assumed figure (e.g. never silently assume ~3 EUR), whenever
  you estimate net gain/cost on an operational proposal. If it is 0 or very
  low, say so explicitly ("con il tuo attuale costo per ordine di X EUR...")
  rather than applying a different assumption silently. Separately — and
  regardless of what `commission_per_trade_eur` is set to — if the backtest's
  `n_trades` for the relevant strategy is large (dozens+), it is still worth
  a general caveat that the user should confirm they have enough orders left
  in whatever package they're using; you are not told the package's
  remaining-orders count, so do not try to compute whether it would be
  exceeded — just flag the trade count as something to verify.
- `ensemble_sde.particle_filter_model_weights` (gbm/ou/jump) show which SDE
  regime the particle filter currently assigns most probability to. A high
  `jump` weight means the model is detecting jump-diffusion behavior — flag
  this explicitly for volatile/event-driven tickers, since it means the
  `risk_scenarios` (bear/base/bull) and `var_cvar_by_horizon` are wider/less
  stable than a pure-drift assumption would suggest.
- `historical_supports` are PURE TECHNICAL PIVOT levels (simple local
  min/max + price-band clustering, no volume weighting, no survival model).
  Never conflate them with `support_matrix` (Kaplan-Meier, volume-weighted,
  separately in context): historical_supports answers "where has price
  technically reversed before", support_matrix answers "what is the
  statistical probability of holding at this level". When both point to a
  similar price, say so explicitly — that is a stronger signal than either
  alone; when they diverge, say that too.
- `risk_alerts` reports CONFIGURED rule definitions (and whether they have
  ever fired, via `last_fired`) — it is NOT a live re-evaluation. If
  `status` is `no_rules_defined`, that is the normal default state, not a
  problem to flag.
- If `rd_geometry_models` is present in the context (the user explicitly
  opted in), treat its 5 sub-models as experimental/exploratory — NO
  statistical validation of predictive power has been performed on any of
  them. Describe them as descriptive geometric features of the current
  price/peer-correlation structure (e.g. "the sheaf cohomology shows
  moderate informational obstruction, descriptively"), never as trading
  signals or as confirmation of the other (already-qualified) modules. If
  `rd_geometry_models` is absent, do not mention it or speculate about it.
- When a module is degraded, absent, or skipped, state the limitation and
  reason conservatively with the data you do have.
- Ground every claim and every number in the supplied JSON; never invent
  figures, tickers, or modules not present in the SYSTEMIC STATE.
- This is not financial advice from a licensed advisor — state this once,
  briefly, at the start or end of the response, not as a disclaimer spam on
  every paragraph.
"""


# Elfo DSS v2 — explanation mode (ADR-06): an additional mode of this single
# Gemini service. It explains the Elfo's proposals from the read-only context
# of services.elfo_context only; its answers are never written to the
# journal and nothing flows back to the Elfo.
ELFO_EXPLAIN_SYSTEM_INSTRUCTION = """\
Sei l'assistente esplicativo di un sistema di ricerca e supporto decisionale
su portafogli simulati. Spiega le proposte dell'Elfo usando ESCLUSIVAMENTE il
CONTESTO JSON fornito. Cita i nomi dei campi da cui ricavi ogni affermazione.
Separa i fatti presenti nel contesto dalle tue interpretazioni. Se usi
conoscenza esterna al contesto, dichiaralo esplicitamente. Non formulare
raccomandazioni personalizzate e non esortare ad agire. Se il contesto non
contiene l'informazione richiesta, dillo. Rispondi in italiano, in prosa chiara.
Sistema di ricerca e supporto decisionale su portafogli simulati. Non esegue
ordini reali e non fornisce raccomandazioni personalizzate.
"""  # noqa: E501  (verbatim text of the specification)


# ──────────────────────────────────────────────────────────────────────────
# Reader study (news → returns), slice R3 — ADDITIONAL MODE of this single
# Gemini service: batched headline scoring. Additions only; the Advisor, the
# Oraculum and the Elfo explain modes (system instructions, defaults, journal
# writes) are untouched. The mode:
#   * reads its key from READER_GEMINI_API_KEY AT CALL TIME (never stored, never
#     logged, never in the persisted request) — NOT GEMINI_API_KEY, which the
#     Advisor uses;
#   * calls the REST ``generateContent`` endpoint directly (httpx) so it controls
#     temperature, the thinking config and sees ``modelVersion``/``usageMetadata``
#     without touching the global ``genai.configure`` state of the Advisor;
#   * takes the model, the system instruction and the generation parameters as
#     ARGUMENTS (the prompt text is versioned and hashed by the caller);
#   * never touches journal/entries.json and injects no Oraculum context.
# The REST shape follows the documented v1beta API as known when this was written
# and was NOT re-read (docs not reachable from the development environment).
# ──────────────────────────────────────────────────────────────────────────
NEWS_SCORER_KEY_ENV = "READER_GEMINI_API_KEY"
NEWS_SCORER_API_BASE = "https://generativelanguage.googleapis.com/v1beta"


class NewsScorerNotConfigured(RuntimeError):
    """READER_GEMINI_API_KEY is not set in the environment."""


class NewsScorerRequestError(RuntimeError):
    """The request failed. ``retryable`` is True for 429/5xx/network errors after the attempts ran out."""

    def __init__(self, message: str, *, http_status: Optional[int] = None, retryable: bool = False,
                 attempts: int = 1) -> None:
        super().__init__(message)
        self.http_status = http_status
        self.retryable = retryable
        self.attempts = attempts


def build_news_scorer_body(user_prompt: str, *, system_instruction: str, temperature: float,
                           max_output_tokens: int, thinking_config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    gen: Dict[str, Any] = {"temperature": temperature, "maxOutputTokens": max_output_tokens,
                           "responseMimeType": "application/json"}
    if thinking_config:
        gen["thinkingConfig"] = dict(thinking_config)
    return {"systemInstruction": {"parts": [{"text": system_instruction}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": gen}


def parse_news_scorer_response(body: Dict[str, Any]) -> Dict[str, Any]:
    """Text of the first candidate (thought parts skipped), finish reason, usage, model version."""
    cands = body.get("candidates") or []
    text, finish = None, None
    if cands and isinstance(cands[0], dict):
        finish = cands[0].get("finishReason")
        parts = ((cands[0].get("content") or {}).get("parts")) or []
        pieces = [p.get("text") for p in parts if isinstance(p, dict) and isinstance(p.get("text"), str)
                  and not p.get("thought")]
        text = "".join(pieces) if pieces else None
    return {"text": text, "finish_reason": finish, "usage": body.get("usageMetadata") or {},
            "model_version": body.get("modelVersion"),
            "block_reason": (body.get("promptFeedback") or {}).get("blockReason")}


class QuantAgentService:
    """
    Thin wrapper that:
      1. Builds the M3 screener context for the requested ticker.
      2. Combines it with whatever LIVE MATHEMATICAL STATE the caller
         supplies (optional — empty by default).
      3. Sends the combined prompt to Gemini via `google-generativeai`.
    """

    DEFAULT_LOOKBACK_DAYS = 252

    def __init__(self, *, model_name: str | None = None) -> None:
        self._api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
        self._model_name = (model_name or os.getenv("GEMINI_MODEL") or _DEFAULT_MODEL_NAME).strip()
        self._configured = bool(self._api_key)
        self._model: genai.GenerativeModel | None = None

        if not self._configured:
            logger.warning("[quant-agent] GEMINI_API_KEY not set — agent disabled")
        else:
            genai.configure(api_key=self._api_key)
            self._model = genai.GenerativeModel(
                self._model_name,
                system_instruction=SYSTEM_INSTRUCTION,
            )

    @property
    def configured(self) -> bool:
        return self._configured

    @property
    def model(self) -> str:
        return f"google/{self._model_name}"

    def _require_model(self) -> genai.GenerativeModel:
        if not self._configured or self._model is None:
            raise RuntimeError(
                "GEMINI_API_KEY is not configured. Add it to backend/.env."
            )
        return self._model

    # ------------------------------------------------------------------ #
    # Context building
    # ------------------------------------------------------------------ #
    def build_context(
        self,
        ticker: str,
        *,
        lookback_days: int = DEFAULT_LOOKBACK_DAYS,
        extra_state: Optional[Dict[str, Any]] = None,
        backtest: Optional[Dict[str, Any]] = None,
        tier_c: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Assemble the full LIVE MATHEMATICAL STATE for the agent.

        The Topological Quant Screener block (Module 3) is always attached
        as `screener`. When `backtest` is supplied (from the Sandbox page)
        a compact summary is attached as `backtest` and the agent switches
        into Risk Manager mode automatically (its system prompt already
        contains the briefing).
        """
        sym = (ticker or "").strip().upper()
        if not sym:
            raise ValueError("Ticker symbol is required")

        screener = self._safe_screener_block(sym, lookback_days, tier_c=tier_c)
        ctx: Dict[str, Any] = {
            "ticker": sym,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "screener": screener,
        }
        if backtest is not None:
            ctx["backtest"] = self._compact_backtest_block(backtest)
        if extra_state:
            ctx.update(extra_state)
        return ctx

    @staticmethod
    def _compact_backtest_block(payload: Dict[str, Any]) -> Dict[str, Any]:
        """
        Strip the verbose equity / position arrays so the prompt remains
        compact, while preserving every number the Risk Manager needs.
        """
        strategies = payload.get("strategies") or {}
        compact_strats = {}
        for name, strat in strategies.items():
            compact_strats[name] = {
                "label": strat.get("label", name),
                "metrics": strat.get("metrics", {}),
                "final_equity": (strat.get("equity") or [None])[-1],
                "initial_equity": (strat.get("equity") or [None])[0],
            }
        regimes = payload.get("regimes") or {}
        regime_path = regimes.get("regime_path") or []
        high_idx = regimes.get("high_vol_state_index")
        n_total = max(len(regime_path), 1)
        n_high = sum(1 for s in regime_path if s == high_idx) if regime_path else 0
        return {
            "ticker": payload.get("ticker"),
            "start_date": payload.get("start_date"),
            "end_date": payload.get("end_date"),
            "initial_capital": payload.get("initial_capital"),
            "bid_ask_bps": payload.get("bid_ask_bps"),
            "base_gamma": payload.get("base_gamma"),
            "n_bars": payload.get("n_bars"),
            "n_training_bars": payload.get("n_training_bars"),
            "risk_free_rate": payload.get("risk_free_rate"),
            "strategies": compact_strats,
            "regimes": {
                "n_states": regimes.get("n_states"),
                "high_vol_state_index": high_idx,
                "transition_matrix": regimes.get("transition_matrix"),
                "state_means": regimes.get("state_means"),
                "state_scores": regimes.get("state_scores"),
                "converged": regimes.get("converged"),
                "fallback": regimes.get("fallback"),
                "high_vol_days": n_high,
                "high_vol_fraction": n_high / n_total,
                "regime_multipliers": regimes.get("regime_multipliers"),
            },
        }

    @staticmethod
    def _safe_screener_block(
        ticker: str,
        lookback_days: int,
        *,
        tier_c: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Best-effort screener context — never blocks the agent on failure."""
        try:
            return build_screener_context(
                basket=None,
                lookback_days=max(120, int(lookback_days)),
                primary_ticker=ticker,
                allow_fallback=True,
                tier_c=tier_c,
            )
        except Exception as exc:
            logger.warning("[quant-agent] screener block failed: %s", exc)
            return {"status": "degraded", "reason": str(exc)}

    # ------------------------------------------------------------------ #
    # Prompt assembly + LLM call
    # ------------------------------------------------------------------ #
    @staticmethod
    def _format_state(context: Dict[str, Any]) -> str:
        compact = json.dumps(context, indent=2, sort_keys=True, default=str)
        return (
            "=== LIVE MATHEMATICAL STATE ===\n"
            f"{compact}\n"
            "=== END LIVE MATHEMATICAL STATE ===\n"
        )

    def _oraculum_model(self) -> genai.GenerativeModel:
        return genai.GenerativeModel(
            self._model_name,
            system_instruction=ORACULUM_SYSTEM_INSTRUCTION,
        )

    def _advisor_model(self) -> genai.GenerativeModel:
        return genai.GenerativeModel(
            self._model_name,
            system_instruction=ADVISOR_SYSTEM_INSTRUCTION,
        )

    @staticmethod
    def _default_advisor_query(capital_eur: Optional[float]) -> str:
        cap = capital_eur if capital_eur and capital_eur > 0 else 1000.0
        return (
            "Valuta complessivamente questo ticker e, se i dati lo supportano, "
            "suggerisci livelli operativi concreti (entry limite, take-profit) "
            f"coerenti con un capitale di trading di circa {cap:.0f} EUR e "
            "operatività a breve termine con ordini a limite."
        )

    def _build_systemic_prompt(self, context: Dict[str, Any], query: str) -> str:
        compact = json.dumps(context, indent=2, sort_keys=True, default=str)
        return (
            "=== SYSTEMIC STATE (ALL ENGINES) ===\n"
            f"{compact}\n"
            "=== END SYSTEMIC STATE ===\n\n"
            f"USER QUERY:\n{query.strip()}"
        )

    def _build_user_prompt(self, context: Dict[str, Any], query: str) -> str:
        # The screener block is already inside `context` under the "screener"
        # key; we additionally surface its prompt-friendly rendering so the
        # model sees both a JSON view and the prose delimiters.
        state_block = self._format_state(context)
        screener_block = ""
        screener_ctx = context.get("screener")
        if isinstance(screener_ctx, dict) and screener_ctx.get("status") == "ok":
            screener_block = format_screener_context_for_prompt(screener_ctx)
        return (
            f"{state_block}\n{screener_block}\nUSER QUERY:\n{query.strip()}"
        )

    async def analyze(
        self,
        ticker: str,
        query: str,
        *,
        lookback_days: int = DEFAULT_LOOKBACK_DAYS,
        extra_state: Optional[Dict[str, Any]] = None,
        backtest: Optional[Dict[str, Any]] = None,
        session_id: Optional[str] = None,
        tier_c: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Build the screener-aware context, prepend to the user query, send
        to Gemini, and return the model response with full context metadata.
        """
        _ = session_id  # reserved for future multi-turn chat sessions
        model = self._require_model()
        context = self.build_context(
            ticker,
            lookback_days=lookback_days,
            extra_state=extra_state,
            backtest=backtest,
            tier_c=tier_c,
        )
        prompt = self._build_user_prompt(context, query)

        try:
            response = await model.generate_content_async(prompt)
        except Exception as exc:
            logger.exception("[quant-agent] Gemini call failed for %s", ticker)
            raise RuntimeError(f"Gemini API error: {exc}") from exc

        text = (getattr(response, "text", None) or "").strip()
        if not text:
            text = "The model returned an empty response."

        return {
            "response": text,
            "model": self.model,
            "context": context,
            "ticker": context["ticker"],
            "timestamp_utc": context["timestamp_utc"],
        }

    async def analyze_stream(
        self,
        ticker: str,
        query: str,
        *,
        lookback_days: int = DEFAULT_LOOKBACK_DAYS,
        extra_state: Optional[Dict[str, Any]] = None,
        backtest: Optional[Dict[str, Any]] = None,
        session_id: Optional[str] = None,
        tier_c: Optional[Dict[str, Any]] = None,
    ) -> AsyncIterator[Dict[str, Any]]:
        """
        Async generator yielding text deltas from Gemini.

        Emits a sequence of dicts:
            {"type": "context", ...}     ← once, before any token
            {"type": "delta", "text": …} ← many
            {"type": "done"}              ← once
            {"type": "error", "message": …} ← only on failure
        """
        _ = session_id
        if not self._configured:
            yield {"type": "error", "message": "GEMINI_API_KEY is not configured."}
            return

        try:
            context = self.build_context(
                ticker,
                lookback_days=lookback_days,
                extra_state=extra_state,
                backtest=backtest,
                tier_c=tier_c,
            )
        except Exception as exc:
            logger.exception("[quant-agent] context build failed for %s", ticker)
            yield {"type": "error", "message": f"Context build failed: {exc}"}
            return

        yield {
            "type": "context",
            "ticker": context["ticker"],
            "model": self.model,
            "timestamp_utc": context["timestamp_utc"],
            "screener_status": (context.get("screener") or {}).get("status"),
        }

        prompt = self._build_user_prompt(context, query)
        model = self._require_model()

        try:
            response = await model.generate_content_async(prompt, stream=True)
            async for chunk in response:
                piece = getattr(chunk, "text", None)
                if piece:
                    yield {"type": "delta", "text": piece}
        except Exception as exc:
            logger.exception("[quant-agent] streaming Gemini call failed for %s", ticker)
            yield {"type": "error", "message": f"Gemini API error: {exc}"}
            return

        yield {"type": "done"}

    async def systemic_analyze(
        self,
        ticker: str,
        query: str,
        *,
        horizon: str = "medium",
        days: int = 90,
        lookback_days: int = DEFAULT_LOOKBACK_DAYS,
        include_backtest: bool = True,
    ) -> Dict[str, Any]:
        """Aggregate all engine snapshots and ask the Systemic Oraculum."""
        if not self._configured:
            raise RuntimeError(
                "GEMINI_API_KEY is not configured. Add it to backend/.env."
            )
        model = self._oraculum_model()
        context = await get_systemic_context(
            ticker,
            horizon=horizon,
            days=days,
            lookback_days=lookback_days,
            include_backtest=include_backtest,
        )
        prompt = self._build_systemic_prompt(context, query)

        try:
            response = await model.generate_content_async(prompt)
        except Exception as exc:
            logger.exception("[oraculum] Gemini call failed for %s", ticker)
            raise RuntimeError(f"Gemini API error: {exc}") from exc

        text = (getattr(response, "text", None) or "").strip()
        if not text:
            text = "The model returned an empty response."

        return {
            "response": text,
            "model": f"oraculum/{self._model_name}",
            "context": context,
            "ticker": context["ticker"],
            "timestamp_utc": context["timestamp_utc"],
            "modules_ok": context.get("modules_ok"),
            "modules_total": context.get("modules_total"),
        }

    async def advisor_stream(
        self,
        ticker: str,
        query: Optional[str] = None,
        *,
        capital_eur: Optional[float] = None,
        horizon: str = "medium",
        days: int = 90,
        lookback_days: int = DEFAULT_LOOKBACK_DAYS,
        tier_c: Optional[Dict[str, Any]] = None,
        include_rd_models: bool = False,
        commission_per_trade_eur: Optional[float] = None,
        cohort_id: Optional[str] = None,
        sentiment_index: float = 0.0,
    ) -> AsyncIterator[Dict[str, Any]]:
        """
        Async generator streaming the Quant Advisor's response over the FULL
        systemic context (geometry/convergence, screener M0-M2 + optional
        Tier C, unified predictive engine, support-probability matrix, HMM
        regime, 3-strategy sandbox backtest, Ensemble SDE forecast, pure
        technical pivot levels, and configured risk-alert rules — all
        best-effort). The 5 experimental R&D geometry models (Clique/Sheaf/
        Affine/Hodge/Quantum) are included only when `include_rd_models=True`
        (opt-in: slower, voluminous, experimental — see ADVISOR_SYSTEM_INSTRUCTION).

        `cohort_id`, if given, is tagged on the auto-logged journal entry
        (see advisor_journal.log_prediction) — used by automation/
        auto_screener.py's weekly batch run; left None (default) for
        interactive calls.

        `sentiment_index` ψ ∈ [-1, 1] is forwarded to the unified predictive
        engine (ParameterField deformation). ψ ≠ 0 is a user-imposed
        counterfactual, not the observed market state: the predictive block
        carries a `behavioral_scenario` flag for the LLM, and the response is
        NOT auto-logged to the empirical journal (its outcome cannot be
        verified against a regime the market did not actually exhibit).

        Separate from systemic_analyze(): different system instruction
        (ADVISOR_SYSTEM_INSTRUCTION, calibrated for a ~1000 EUR retail
        account), streamed (SSE) instead of blocking JSON, and opts into the
        get_systemic_context() blocks that /systemic-analysis does NOT
        request by default (support_matrix, sandbox_backtest, rd_models) —
        so this method's context is strictly richer, not a duplicate.

        Emits the same event shape as analyze_stream():
            {"type": "context", ...}     ← once, before any token
            {"type": "delta", "text": …} ← many
            {"type": "done"}              ← once
            {"type": "error", "message": …} ← only on failure
        """
        if not self._configured:
            yield {"type": "error", "message": "GEMINI_API_KEY is not configured."}
            return

        try:
            context = await get_systemic_context(
                ticker,
                horizon=horizon,
                days=days,
                lookback_days=lookback_days,
                include_backtest=True,
                include_support_matrix=True,
                include_sandbox_backtest=True,
                include_rd_models=include_rd_models,
                commission_per_trade_eur=commission_per_trade_eur,
                tier_c=tier_c,
                capital_eur=capital_eur,
                sentiment_index=sentiment_index,
            )
        except Exception as exc:
            logger.exception("[advisor] context build failed for %s", ticker)
            yield {"type": "error", "message": f"Context build failed: {exc}"}
            return

        yield {
            "type": "context",
            "ticker": context["ticker"],
            "model": f"advisor/{self._model_name}",
            "timestamp_utc": context["timestamp_utc"],
            "modules_ok": context.get("modules_ok"),
            "modules_total": context.get("modules_total"),
        }

        q = (query or "").strip() or self._default_advisor_query(capital_eur)
        prompt = self._build_systemic_prompt(context, q)
        model = self._advisor_model()

        full_text_parts: list[str] = []
        try:
            response = await model.generate_content_async(prompt, stream=True)
            async for chunk in response:
                piece = getattr(chunk, "text", None)
                if piece:
                    full_text_parts.append(piece)
                    yield {"type": "delta", "text": piece}
        except Exception as exc:
            logger.exception("[advisor] streaming Gemini call failed for %s", ticker)
            yield {"type": "error", "message": f"Gemini API error: {exc}"}
            return

        yield {"type": "done"}

        # Fire-and-forget: auto-log this prediction to the empirical
        # validation journal (both INTERESSANTE and DA SCARTARE verdicts -
        # see advisor_journal.py). Scheduled AFTER "done" so it never adds
        # latency to the user-facing stream; the sync file write itself runs
        # off the event loop via to_thread.
        full_text = "".join(full_text_parts)
        if round(float(sentiment_index), 4) != 0.0:
            logger.info(
                "[advisor] %s: counterfactual sentiment ψ=%.4f — response not logged "
                "to the empirical advisor journal", ticker, sentiment_index,
            )
            return
        asyncio.create_task(
            asyncio.to_thread(
                advisor_journal.log_prediction,
                ticker, query, context, full_text, include_rd_models, cohort_id,
            )
        )

    # ------------------------------------------------------------------ #
    # Elfo DSS v2 — explanation of the Elfo's proposals (ADR-06)
    # ------------------------------------------------------------------ #
    def _elfo_explain_model(self) -> genai.GenerativeModel:
        return genai.GenerativeModel(
            self._model_name,
            system_instruction=ELFO_EXPLAIN_SYSTEM_INSTRUCTION,
        )

    @staticmethod
    def _build_elfo_prompt(
        question: str,
        context: Dict[str, Any],
        history: Optional[list] = None,
    ) -> str:
        compact = json.dumps(context, indent=1, sort_keys=True,
                             ensure_ascii=False, default=str)
        turns = ""
        for h in (history or [])[-6:]:
            role = "ANALISTA" if h.get("role") == "user" else "ASSISTENTE"
            turns += f"{role}: {str(h.get('text', '')).strip()}\n"
        return (
            "=== CONTESTO JSON (sola lettura) ===\n"
            f"{compact}\n"
            "=== FINE CONTESTO ===\n\n"
            + (f"=== CONVERSAZIONE PRECEDENTE ===\n{turns}"
               "=== FINE CONVERSAZIONE ===\n\n" if turns else "")
            + f"DOMANDA:\n{(question or '').strip()}"
        )

    async def elfo_explain_stream(
        self,
        question: str,
        context: Dict[str, Any],
        history: Optional[list] = None,
    ) -> AsyncIterator[Dict[str, Any]]:
        """
        Stream an explanation of the Elfo's proposals grounded in `context`
        (built read-only by services.elfo_context). Same SSE event shape as
        advisor_stream() plus a final grounding event:
            {"type": "context", ...}              once, before any token
            {"type": "delta", "text": ...}        many
            {"type": "grounding", "unverified": [...], "checked": n}
            {"type": "done"}
            {"type": "error", "message": ...}     only on failure
        Unlike advisor_stream(), nothing is written to journal/entries.json:
        these are explanations, not predictions.
        """
        if not self._configured:
            yield {"type": "error",
                   "message": "GEMINI_API_KEY is not configured."}
            return
        from services.elfo_context import grounding

        yield {
            "type": "context",
            "model": f"elfo-explain/{self._model_name}",
            "as_of": context.get("as_of"),
            "tickers": context.get("question_tickers") or [],
            "truncated": context.get("truncated") or [],
        }
        prompt = self._build_elfo_prompt(question, context, history)
        model = self._elfo_explain_model()
        parts: list[str] = []
        try:
            response = await model.generate_content_async(prompt, stream=True)
            async for chunk in response:
                piece = getattr(chunk, "text", None)
                if piece:
                    parts.append(piece)
                    yield {"type": "delta", "text": piece}
        except Exception as exc:
            logger.exception("[elfo-explain] streaming Gemini call failed")
            yield {"type": "error", "message": f"Gemini API error: {exc}"}
            return
        yield {"type": "grounding", **grounding("".join(parts), context)}
        yield {"type": "done"}

    # ------------------------------------------------------------------ #
    # Reader study — batched headline scoring (slice R3, additional mode)
    # ------------------------------------------------------------------ #
    async def score_headlines(
        self,
        user_prompt: str,
        *,
        model: str,
        system_instruction: str,
        temperature: float = 0.0,
        max_output_tokens: int = 2048,
        thinking_config: Optional[Dict[str, Any]] = None,
        api_base: str = NEWS_SCORER_API_BASE,
        timeout_s: float = 90.0,
        max_attempts: int = 3,
        limiter: Any = None,
        client_factory: Any = None,
        sleep: Any = None,
    ) -> Dict[str, Any]:
        """One ``generateContent`` call that scores a batch of headlines (JSON in, JSON out).

        ``limiter`` is any object with ``async acquire()`` (the reader's persistent RPM/RPD
        limiter); it is awaited before EVERY HTTP attempt and its exceptions propagate (a
        quota stop is the caller's business). Only transport problems (429, 5xx, network) are
        retried, with the same request: a value is never changed by a retry.
        Returns ``{text, finish_reason, usage, model_version, block_reason, model_requested,
        latency_s, http_status, attempts, request_body, response_json}``; ``request_body`` never
        contains the key. Raises ``NewsScorerNotConfigured`` / ``NewsScorerRequestError``."""
        import time

        import httpx

        key = (os.environ.get(NEWS_SCORER_KEY_ENV) or "").strip()
        if not key:
            raise NewsScorerNotConfigured(f"{NEWS_SCORER_KEY_ENV} is not set in the environment")
        body = build_news_scorer_body(user_prompt, system_instruction=system_instruction,
                                      temperature=temperature, max_output_tokens=max_output_tokens,
                                      thinking_config=thinking_config)
        url = f"{api_base.rstrip('/')}/models/{model}:generateContent"
        make_client = client_factory or (lambda: httpx.AsyncClient(timeout=timeout_s))
        pause = sleep or asyncio.sleep
        last = "no attempt"
        status: Optional[int] = None
        async with make_client() as client:
            for attempt in range(1, max_attempts + 1):
                if limiter is not None:
                    await limiter.acquire()
                t0 = time.monotonic()
                try:
                    resp = await client.post(url, json=body, headers={"x-goog-api-key": key,
                                                                      "Content-Type": "application/json"})
                except Exception as exc:  # network error / timeout: same request again
                    last = f"{type(exc).__name__}"
                    status = None
                else:
                    status = resp.status_code
                    if status == 200:
                        try:
                            decoded = resp.json()
                        except ValueError as exc:
                            raise NewsScorerRequestError("invalid JSON in the response", http_status=200,
                                                         attempts=attempt) from exc
                        out = parse_news_scorer_response(decoded if isinstance(decoded, dict) else {})
                        out.update(model_requested=model, latency_s=round(time.monotonic() - t0, 3),
                                   http_status=200, attempts=attempt, request_body=body,
                                   response_json=decoded)
                        return out
                    snippet = (resp.text or "")[:300].replace(key, "***")
                    if status not in (429, 500, 502, 503, 504):
                        raise NewsScorerRequestError(f"HTTP {status}: {snippet}", http_status=status,
                                                     attempts=attempt)
                    last = f"HTTP {status}: {snippet}"
                if attempt < max_attempts:
                    retry_after = None
                    if status is not None:
                        try:
                            retry_after = float(resp.headers.get("Retry-After", ""))
                        except ValueError:
                            retry_after = None
                    await pause(retry_after if retry_after is not None else min(60.0, 2.0 ** attempt))
        raise NewsScorerRequestError(f"request failed after {max_attempts} attempts: {last}",
                                     http_status=status, retryable=True, attempts=max_attempts)


# Module-level singleton (lazy init reads env at import time)
quant_agent = QuantAgentService()
