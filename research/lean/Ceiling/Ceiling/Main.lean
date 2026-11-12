/-
Ceiling/Main.lean — the main theorems of the discrete base case, in one place
(docs/research/CEILING_THEORY.md §2: Lemma 2.1, Cor. 2.2, Def. 2.3, Thm 2.5).

Setting: a repeated horse race with side information (`Market`), a reference portfolio `beta`, and a cost `c ≥ 0`
per unit of rebalancing turnover. For a strategy `b`:

    growth c b   net growth rate               baseline     growth of never trading
    info b       extracted information  J(b)   infoMax      I_β = I(X;Y) + D(p_Y ‖ β)
    turnover b   turnover               T(b)   kellyTurnover  T_K
    minTurnover  information–turnover function 𝒯            gamma  Γ(c) = sup_b [J(b) − c T(b)]
-/
import Ceiling.InfoTurnover
import Ceiling.NoTrade
import Ceiling.Dynamic

namespace Ceiling

variable {X Y : Type*} [Fintype X] [Fintype Y]

/-- **The ceiling theorem (discrete base case).** For every cost `c ≥ 0` and every strategy `b`:

1. the net growth decomposes exactly as `baseline + J(b) − c T(b)`;
2. the extracted information is at most `I_β` (Kelly; Cover–Thomas);
3. the turnover is at least the information–turnover function of the extracted information;
4. hence `growth ≤ baseline + J(b) − c 𝒯(J(b))`;
5. hence `growth ≤ baseline + Γ(c)`;
6. `Γ(c) = sup_J [J − c 𝒯(J)]` (the cost is the Lagrange multiplier of the information–turnover trade-off);
7. `Γ(c) ≤ I_β − c T_K + c²/8` (Pinsker). -/
theorem ceiling_theorem (M : Market X Y) {c : ℝ} (hc : 0 ≤ c) {b : X → Y → ℝ} (hb : IsStrategy b) :
    M.growth c b = M.baseline + M.info b - c * M.turnover b
    ∧ M.info b ≤ M.infoMax
    ∧ M.minTurnover (M.info b) ≤ M.turnover b
    ∧ M.growth c b ≤ M.baseline + (M.info b - c * M.minTurnover (M.info b))
    ∧ M.growth c b ≤ M.baseline + M.gamma c
    ∧ M.gamma c = sSup (M.dualValues c)
    ∧ M.gamma c ≤ M.infoMax - c * M.kellyTurnover + c ^ 2 / 8 := by
  have h1 := M.growth_eq c hb
  have h3 := M.minTurnover_le hb (le_refl (M.info b))
  refine ⟨h1, M.info_le_infoMax hb, h3, ?_, M.growth_le_baseline_add_gamma hc hb,
    M.gamma_eq_sSup_dual hc, M.gamma_le_pinsker hc⟩
  rw [h1]
  have h4 := mul_le_mul_of_nonneg_left h3 hc
  linarith

/-- **Sharpness to first order in the cost.** With strictly positive conditional laws, Kelly's bets earn
`baseline + I_β − c T_K`, so `I_β − c T_K ≤ Γ(c) ≤ I_β − c T_K + c²/8`, and `Γ(0) = I_β` (Cover–Thomas). -/
theorem ceiling_sharp (M : Market X Y) (hpos : ∀ x y, 0 < M.cond x y) {c : ℝ} (hc : 0 ≤ c) :
    M.growth c M.cond = M.baseline + M.infoMax - c * M.kellyTurnover
    ∧ M.infoMax - c * M.kellyTurnover ≤ M.gamma c
    ∧ M.gamma c ≤ M.infoMax - c * M.kellyTurnover + c ^ 2 / 8
    ∧ M.gamma 0 = M.infoMax :=
  ⟨M.growth_kelly c hpos, M.kelly_le_gamma hpos hc, M.gamma_le_pinsker hc, M.gamma_zero hpos⟩

/-- **No trade.** Not trading is optimal — no strategy grows faster than holding the reference portfolio — if
and only if the cost is at least the oscillation of every likelihood ratio `p(·|x)/β`. -/
theorem no_trade_iff (M : Market X Y) (hpX : ∀ x, 0 < M.pX x) {c : ℝ} (hc : 0 ≤ c) :
    (∀ b : X → Y → ℝ, IsStrategy b → M.growth c b ≤ M.growth c M.hold)
      ↔ ∀ x y y', M.cond x y / M.beta y - M.cond x y' / M.beta y' ≤ c := by
  rw [← M.gamma_eq_zero_iff hpX hc]
  constructor
  · intro h
    apply le_antisymm _ (M.gamma_nonneg hc)
    have h' : M.baseline + M.gamma c ≤ M.baseline := by
      apply M.baseline_add_gamma_le
      intro b hb
      have hb' := h b hb
      rwa [M.growth_hold] at hb'
    linarith
  · intro h b hb
    have hb' := M.growth_le_baseline_add_gamma hc hb
    rw [M.growth_hold]
    linarith

end Ceiling
