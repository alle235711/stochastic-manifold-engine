/-
Ceiling/HorseRace.lean — the discrete base case: a repeated horse race with side information and a proportional
cost `c` per unit of rebalancing turnover (docs/research/CEILING_THEORY.md §2).

Model (finite alphabets `X`, `Y`).
* `pX x`      law of the side information, `cond x y = p(y | x)`, so the joint law is `pX x * cond x y`;
* `beta y`    the reference ("no trade") portfolio, strictly positive; `odds y > 0`;
* a *strategy* `b x y` is, for every `x`, a strictly positive law on `Y` (a zero bet on an outcome that can happen
  has growth `−∞`; Lean's `Real.log 0 = 0` would silently turn that into `0`, so such bets are excluded);
* moving from `beta` to `b x` turns over `tv (b x) beta` and multiplies wealth by `exp (−c · tv (b x) beta)`.

Quantities: `growth c b` (net growth rate), `baseline` (growth of never trading), `info b` (extracted information
`J`), `turnover b` (`T`), `infoMax` (`I_β`), `kellyTurnover` (`T_K`), `residual b` (information left on the table).

Results: decomposition (Lemma 2.1), Kelly / Cover–Thomas (Cor. 2.2, with the equality case), `I_β = I(X;Y) +
D(p_Y ‖ β)`, the linear bound (Prop. 2.4 (c)), the Pinsker–Huber bound (Thm 2.5 (iii)), the no-trade condition
(Thm 2.5 (ii), "⇐"), and the linear ceiling (Thm 2.5 (iv)).
-/
import Ceiling.Pinsker

namespace Ceiling

open Finset

variable {X Y : Type*} [Fintype X] [Fintype Y]

/-- A horse race with side information, a reference portfolio and odds. -/
structure Market (X Y : Type*) [Fintype X] [Fintype Y] where
  /-- law of the side information -/
  pX : X → ℝ
  /-- conditional law of the outcome given the side information -/
  cond : X → Y → ℝ
  /-- reference portfolio: what is held without trading -/
  beta : Y → ℝ
  /-- odds (`o` for one) -/
  odds : Y → ℝ
  pX_law : IsLaw pX
  cond_law : ∀ x, IsLaw (cond x)
  beta_law : IsLaw beta
  beta_pos : ∀ y, 0 < beta y
  odds_pos : ∀ y, 0 < odds y

/-- A strategy: for every value of the side information, a strictly positive law on the outcomes. -/
structure IsStrategy (b : X → Y → ℝ) : Prop where
  pos : ∀ x y, 0 < b x y
  sum_one : ∀ x, ∑ y, b x y = 1

omit [Fintype X] in
theorem IsStrategy.isLaw {b : X → Y → ℝ} (hb : IsStrategy b) (x : X) : IsLaw (b x) :=
  ⟨fun y => (hb.pos x y).le, hb.sum_one x⟩

omit [Fintype X] in
/-- A convex mixture of two strategies is a strategy. -/
theorem IsStrategy.mix {b₁ b₂ : X → Y → ℝ} (h₁ : IsStrategy b₁) (h₂ : IsStrategy b₂) {θ : ℝ}
    (h0 : 0 ≤ θ) (h1 : θ ≤ 1) : IsStrategy (fun x y => θ * b₁ x y + (1 - θ) * b₂ x y) := by
  constructor
  · intro x y
    have p1 := h₁.pos x y
    have p2 := h₂.pos x y
    rcases h0.eq_or_lt with h | h
    · rw [← h]
      simpa using p2
    · have ha := mul_pos h p1
      have hb := mul_nonneg (sub_nonneg.mpr h1) p2.le
      linarith
  · intro x
    rw [Finset.sum_add_distrib, ← Finset.mul_sum, ← Finset.mul_sum, h₁.sum_one, h₂.sum_one]
    ring

/-- Static Huber function `h_c(t) = min_{e ≥ 0} [2 e² + c (t − e)⁺]`. -/
noncomputable def huber (c t : ℝ) : ℝ := if t ≤ c / 4 then 2 * t ^ 2 else c * t - c ^ 2 / 8

/-- `h_c(t) ≤ 2 e² + c u` whenever `u ≥ (t − e)⁺`. -/
theorem huber_le {c t e u : ℝ} (hc : 0 ≤ c) (he : 0 ≤ e) (ht : 0 ≤ t) (hu : t - e ≤ u) (hu0 : 0 ≤ u) :
    huber c t ≤ 2 * e ^ 2 + c * u := by
  unfold huber
  have hcu : c * (t - e) ≤ c * u := mul_le_mul_of_nonneg_left hu hc
  split_ifs with h
  · rcases le_or_gt t e with hte | hte
    · nlinarith [mul_nonneg hc hu0, mul_nonneg ht (sub_nonneg.mpr hte), mul_nonneg he (sub_nonneg.mpr hte)]
    · nlinarith [sq_nonneg (t - e), mul_nonneg (sub_nonneg.mpr hte.le) (sub_nonneg.mpr h)]
  · nlinarith [sq_nonneg (e - c / 4)]

/-- `c t − c²/8 ≤ h_c(t)`. -/
theorem linear_le_huber (c t : ℝ) : c * t - c ^ 2 / 8 ≤ huber c t := by
  unfold huber
  split_ifs with h
  · nlinarith [sq_nonneg (t - c / 4)]
  · exact le_refl _

namespace Market

variable (M : Market X Y)

/-- Marginal law of the outcome. -/
noncomputable def pY (y : Y) : ℝ := ∑ x, M.pX x * M.cond x y

/-- Net growth rate `g_c(b) = ∑ p(x,y) log (b_x(y) o(y)) − c ∑ p_X(x) TV(b_x, β)`. -/
noncomputable def growth (c : ℝ) (b : X → Y → ℝ) : ℝ :=
  ∑ x, M.pX x * (∑ y, M.cond x y * Real.log (b x y * M.odds y) - c * tv (b x) M.beta)

/-- Growth of never trading, `g_0(β) = ∑ p_Y(y) log (β(y) o(y))`. -/
noncomputable def baseline : ℝ := ∑ y, M.pY y * Real.log (M.beta y * M.odds y)

/-- Extracted information `J(b) = ∑ p(x,y) log (b_x(y) / β(y))`. -/
noncomputable def info (b : X → Y → ℝ) : ℝ :=
  ∑ x, M.pX x * ∑ y, M.cond x y * Real.log (b x y / M.beta y)

/-- Turnover `T(b) = ∑ p_X(x) TV(b_x, β)`. -/
noncomputable def turnover (b : X → Y → ℝ) : ℝ := ∑ x, M.pX x * tv (b x) M.beta

/-- `I_β = ∑ p_X(x) D(p(·|x) ‖ β)`: the most the side information can add. -/
noncomputable def infoMax : ℝ := ∑ x, M.pX x * kl (M.cond x) M.beta

/-- Turnover of the frictionless (Kelly) bets, `T_K = ∑ p_X(x) TV(p(·|x), β)`. -/
noncomputable def kellyTurnover : ℝ := ∑ x, M.pX x * tv (M.cond x) M.beta

/-- Information left on the table, `∑ p_X(x) D(p(·|x) ‖ b_x)`. -/
noncomputable def residual (b : X → Y → ℝ) : ℝ := ∑ x, M.pX x * kl (M.cond x) (b x)

/-- Mutual information `I(X;Y) = ∑ p_X(x) D(p(·|x) ‖ p_Y)`. -/
noncomputable def mutualInfo : ℝ := ∑ x, M.pX x * kl (M.cond x) M.pY

/-- The no-trade strategy: keep the reference portfolio whatever the side information. -/
def hold : X → Y → ℝ := fun _ y => M.beta y

theorem hold_isStrategy : IsStrategy (X := X) M.hold :=
  ⟨fun _ y => M.beta_pos y, fun _ => M.beta_law.sum_one⟩

/-- Exchange of the two sums: `∑_y p_Y(y) f(y) = ∑_x p_X(x) ∑_y p(y|x) f(y)`. -/
theorem sum_pY_mul (f : Y → ℝ) : ∑ y, M.pY y * f y = ∑ x, M.pX x * ∑ y, M.cond x y * f y := by
  unfold pY
  calc ∑ y, (∑ x, M.pX x * M.cond x y) * f y
      = ∑ y, ∑ x, M.pX x * (M.cond x y * f y) := by
        apply Finset.sum_congr rfl
        intro y _
        rw [Finset.sum_mul]
        apply Finset.sum_congr rfl
        intro x _
        ring
    _ = ∑ x, ∑ y, M.pX x * (M.cond x y * f y) := Finset.sum_comm
    _ = ∑ x, M.pX x * ∑ y, M.cond x y * f y := by
        apply Finset.sum_congr rfl
        intro x _
        rw [Finset.mul_sum]

theorem turnover_nonneg (b : X → Y → ℝ) : 0 ≤ M.turnover b :=
  Finset.sum_nonneg (fun x _ => mul_nonneg (M.pX_law.nonneg x) (tv_nonneg _ _))

theorem kellyTurnover_nonneg : 0 ≤ M.kellyTurnover :=
  Finset.sum_nonneg (fun x _ => mul_nonneg (M.pX_law.nonneg x) (tv_nonneg _ _))

theorem residual_nonneg {b : X → Y → ℝ} (hb : IsStrategy b) : 0 ≤ M.residual b :=
  Finset.sum_nonneg (fun x _ =>
    mul_nonneg (M.pX_law.nonneg x) (kl_nonneg (M.cond_law x) (hb.pos x) (hb.sum_one x).le))

/-- **Lemma 2.1, first identity.** `g_c(b) = g_0(β) + J(b) − c T(b)`. -/
theorem growth_eq (c : ℝ) {b : X → Y → ℝ} (hb : IsStrategy b) :
    M.growth c b = M.baseline + M.info b - c * M.turnover b := by
  have key : ∀ x, ∑ y, M.cond x y * Real.log (b x y * M.odds y)
      = ∑ y, M.cond x y * Real.log (M.beta y * M.odds y)
        + ∑ y, M.cond x y * Real.log (b x y / M.beta y) := by
    intro x
    rw [← Finset.sum_add_distrib]
    apply Finset.sum_congr rfl
    intro y _
    have hb' := hb.pos x y
    have hβ := M.beta_pos y
    have ho := M.odds_pos y
    rw [Real.log_mul hb'.ne' ho.ne', Real.log_mul hβ.ne' ho.ne', Real.log_div hb'.ne' hβ.ne']
    ring
  have hbase : M.baseline = ∑ x, M.pX x * ∑ y, M.cond x y * Real.log (M.beta y * M.odds y) :=
    M.sum_pY_mul _
  unfold growth info turnover
  rw [hbase, Finset.mul_sum, ← Finset.sum_add_distrib, ← Finset.sum_sub_distrib]
  apply Finset.sum_congr rfl
  intro x _
  rw [key x]
  ring

/-- **Lemma 2.1, second identity.** `J(b) = I_β − ∑ p_X(x) D(p(·|x) ‖ b_x)`. -/
theorem info_eq {b : X → Y → ℝ} (hb : IsStrategy b) : M.info b = M.infoMax - M.residual b := by
  unfold info infoMax residual kl
  rw [← Finset.sum_sub_distrib]
  apply Finset.sum_congr rfl
  intro x _
  rw [← mul_sub, ← Finset.sum_sub_distrib]
  congr 1
  apply Finset.sum_congr rfl
  intro y _
  rcases ((M.cond_law x).nonneg y).eq_or_lt with h | h
  · rw [← h]
    simp
  · have hb' := hb.pos x y
    have hβ := M.beta_pos y
    rw [Real.log_div hb'.ne' hβ.ne', Real.log_div h.ne' hβ.ne', Real.log_div h.ne' hb'.ne']
    ring

/-- **Corollary 2.2 (Kelly; Cover–Thomas).** No strategy extracts more than `I_β`. -/
theorem info_le_infoMax {b : X → Y → ℝ} (hb : IsStrategy b) : M.info b ≤ M.infoMax := by
  rw [M.info_eq hb]
  linarith [M.residual_nonneg hb]

/-- Equality case of Corollary 2.2: `J(b) = I_β` exactly for the proportional (Kelly) bets `b_x = p(·|x)`. -/
theorem info_eq_infoMax_iff {b : X → Y → ℝ} (hb : IsStrategy b) (hpX : ∀ x, 0 < M.pX x) :
    M.info b = M.infoMax ↔ ∀ x, b x = M.cond x := by
  rw [M.info_eq hb]
  constructor
  · intro h
    have hres : M.residual b = 0 := by linarith
    unfold residual at hres
    have hnn : ∀ x ∈ (Finset.univ : Finset X), 0 ≤ M.pX x * kl (M.cond x) (b x) := fun x _ =>
      mul_nonneg (hpX x).le (kl_nonneg (M.cond_law x) (hb.pos x) (hb.sum_one x).le)
    have hz := (Finset.sum_eq_zero_iff_of_nonneg hnn).mp hres
    intro x
    have hx := hz x (Finset.mem_univ x)
    have hkl : kl (M.cond x) (b x) = 0 := by
      rcases mul_eq_zero.mp hx with h1 | h1
      · exact absurd h1 (hpX x).ne'
      · exact h1
    exact ((kl_eq_zero_iff (M.cond_law x) (hb.isLaw x) (hb.pos x)).mp hkl).symm
  · intro h
    have hres : M.residual b = 0 := by
      unfold residual
      apply Finset.sum_eq_zero
      intro x _
      rw [h x, kl_self, mul_zero]
    linarith

/-- `I_β = I(X;Y) + D(p_Y ‖ β)`; in particular `I_β = I(X;Y)` for the uninformed Kelly portfolio `β = p_Y`. -/
theorem infoMax_eq : M.infoMax = M.mutualInfo + kl M.pY M.beta := by
  have h1 : kl M.pY M.beta = ∑ x, M.pX x * ∑ y, M.cond x y * Real.log (M.pY y / M.beta y) :=
    M.sum_pY_mul _
  rw [h1]
  unfold infoMax mutualInfo kl
  rw [← Finset.sum_add_distrib]
  apply Finset.sum_congr rfl
  intro x _
  rcases (M.pX_law.nonneg x).eq_or_lt with h0 | hpos
  · rw [← h0]
    simp
  · rw [← mul_add, ← Finset.sum_add_distrib]
    congr 1
    apply Finset.sum_congr rfl
    intro y _
    rcases ((M.cond_law x).nonneg y).eq_or_lt with hc0 | hcpos
    · rw [← hc0]
      simp
    · have hβ := M.beta_pos y
      have hpY : 0 < M.pY y := by
        have hle : M.pX x * M.cond x y ≤ ∑ x', M.pX x' * M.cond x' y :=
          Finset.single_le_sum (f := fun x' => M.pX x' * M.cond x' y)
            (fun x' _ => mul_nonneg (M.pX_law.nonneg x') ((M.cond_law x').nonneg y)) (Finset.mem_univ x)
        have hprod := mul_pos hpos hcpos
        unfold pY
        linarith
      rw [Real.log_div hcpos.ne' hβ.ne', Real.log_div hcpos.ne' hpY.ne', Real.log_div hpY.ne' hβ.ne']
      ring

theorem info_hold : M.info (X := X) M.hold = 0 := by
  unfold info hold
  apply Finset.sum_eq_zero
  intro x _
  have h : ∑ y, M.cond x y * Real.log (M.beta y / M.beta y) = 0 := by
    apply Finset.sum_eq_zero
    intro y _
    rw [div_self (M.beta_pos y).ne', Real.log_one, mul_zero]
  rw [h, mul_zero]

theorem turnover_hold : M.turnover (X := X) M.hold = 0 := by
  unfold turnover
  apply Finset.sum_eq_zero
  intro x _
  have h : tv (M.hold x) M.beta = 0 := tv_self M.beta
  rw [h, mul_zero]

/-- Not trading earns exactly the baseline, whatever the cost. -/
theorem growth_hold (c : ℝ) : M.growth c M.hold = M.baseline := by
  rw [M.growth_eq c M.hold_isStrategy, M.info_hold, M.turnover_hold]
  ring

/-- With strictly positive conditional laws the Kelly bets are a strategy. -/
theorem kelly_isStrategy (hpos : ∀ x y, 0 < M.cond x y) : IsStrategy M.cond :=
  ⟨hpos, fun x => (M.cond_law x).sum_one⟩

/-- Kelly's bets extract all the information and pay `c T_K`: `g_c(Kelly) = g_0 + I_β − c T_K`. -/
theorem growth_kelly (c : ℝ) (hpos : ∀ x y, 0 < M.cond x y) :
    M.growth c M.cond = M.baseline + M.infoMax - c * M.kellyTurnover := by
  have hs := M.kelly_isStrategy hpos
  have hres : M.residual M.cond = 0 := by
    unfold residual
    apply Finset.sum_eq_zero
    intro x _
    rw [kl_self, mul_zero]
  have hturn : M.turnover M.cond = M.kellyTurnover := rfl
  rw [M.growth_eq c hs, M.info_eq hs, hres, hturn]
  ring

/-- **Proposition 2.4 (c), one state.** If the likelihood ratio `p(·|x)/β` oscillates by at most `ρ`, then
`∑_y p(y|x) log (b_x(y)/β(y)) ≤ ρ · TV(b_x, β)`: one unit of turnover buys at most `ρ` nats. -/
theorem info_state_le_osc {b : X → Y → ℝ} (hb : IsStrategy b) (x : X) {ρ : ℝ}
    (hρ : ∀ y y', M.cond x y / M.beta y - M.cond x y' / M.beta y' ≤ ρ) :
    ∑ y, M.cond x y * Real.log (b x y / M.beta y) ≤ ρ * tv (b x) M.beta := by
  have hne : (Finset.univ : Finset Y).Nonempty := by
    rw [Finset.univ_nonempty_iff]
    by_contra h
    rw [not_nonempty_iff] at h
    have hsum := M.beta_law.sum_one
    simp at hsum
  obtain ⟨y₁, -, hmax⟩ := Finset.exists_max_image Finset.univ (fun y => M.cond x y / M.beta y) hne
  obtain ⟨y₀, -, hmin⟩ := Finset.exists_min_image Finset.univ (fun y => M.cond x y / M.beta y) hne
  obtain ⟨m, hm⟩ : ∃ m, m = (M.cond x y₁ / M.beta y₁ + M.cond x y₀ / M.beta y₀) / 2 := ⟨_, rfl⟩
  have hosc := hρ y₁ y₀
  have hterm : ∀ y ∈ (Finset.univ : Finset Y), M.cond x y * Real.log (b x y / M.beta y)
      ≤ ρ / 2 * |b x y - M.beta y| + m * (b x y - M.beta y) := by
    intro y _
    have hβ := M.beta_pos y
    have hb' := hb.pos x y
    have hc := (M.cond_law x).nonneg y
    have hlog : Real.log (b x y / M.beta y) ≤ b x y / M.beta y - 1 :=
      Real.log_le_sub_one_of_pos (div_pos hb' hβ)
    have h1 : M.cond x y * Real.log (b x y / M.beta y) ≤ M.cond x y * (b x y / M.beta y - 1) :=
      mul_le_mul_of_nonneg_left hlog hc
    have h2 : M.cond x y * (b x y / M.beta y - 1) = M.cond x y / M.beta y * (b x y - M.beta y) := by
      field_simp
    have hu := hmax y (Finset.mem_univ y)
    have hl := hmin y (Finset.mem_univ y)
    have h3 : |M.cond x y / M.beta y - m| ≤ ρ / 2 := by
      rw [abs_le, hm]
      constructor <;> linarith
    have h4 : (M.cond x y / M.beta y - m) * (b x y - M.beta y) ≤ ρ / 2 * |b x y - M.beta y| :=
      calc (M.cond x y / M.beta y - m) * (b x y - M.beta y)
          ≤ |(M.cond x y / M.beta y - m) * (b x y - M.beta y)| := le_abs_self _
        _ = |M.cond x y / M.beta y - m| * |b x y - M.beta y| := abs_mul _ _
        _ ≤ ρ / 2 * |b x y - M.beta y| := mul_le_mul_of_nonneg_right h3 (abs_nonneg _)
    nlinarith [h1, h2, h4]
  have hsum := Finset.sum_le_sum hterm
  have hzero : ∑ y, m * (b x y - M.beta y) = 0 := by
    rw [← Finset.mul_sum, Finset.sum_sub_distrib, hb.sum_one x, M.beta_law.sum_one]
    ring
  rw [Finset.sum_add_distrib, hzero, ← Finset.mul_sum] at hsum
  unfold tv
  linarith

/-- **Proposition 2.4 (c).** `J(b) ≤ ρ · T(b)` when `ρ` bounds the oscillation of every likelihood ratio. -/
theorem info_le_osc_mul_turnover {b : X → Y → ℝ} (hb : IsStrategy b) {ρ : ℝ}
    (hρ : ∀ x y y', M.cond x y / M.beta y - M.cond x y' / M.beta y' ≤ ρ) :
    M.info b ≤ ρ * M.turnover b := by
  unfold info turnover
  rw [Finset.mul_sum]
  apply Finset.sum_le_sum
  intro x _
  have h := mul_le_mul_of_nonneg_left (M.info_state_le_osc hb x (hρ x)) (M.pX_law.nonneg x)
  linarith

/-- One state of the Pinsker–Huber bound: `h_c(TV(p(·|x), β)) ≤ D(p(·|x) ‖ b_x) + c · TV(b_x, β)`. -/
theorem state_loss_ge_huber {b : X → Y → ℝ} (hb : IsStrategy b) (x : X) {c : ℝ} (hc : 0 ≤ c) :
    huber c (tv (M.cond x) M.beta) ≤ kl (M.cond x) (b x) + c * tv (b x) M.beta := by
  have hpin := pinsker (M.cond_law x) (hb.isLaw x) (hb.pos x)
  have htri := tv_triangle (M.cond x) (b x) M.beta
  have h := huber_le hc (tv_nonneg (M.cond x) (b x)) (tv_nonneg (M.cond x) M.beta)
    (u := tv (b x) M.beta) (by linarith) (tv_nonneg _ _)
  linarith

/-- **Theorem 2.5 (iii), upper bound (Huber form).** `J(b) − c T(b) ≤ I_β − ∑ p_X(x) h_c(TV(p(·|x), β))`. -/
theorem net_info_le_huber {b : X → Y → ℝ} (hb : IsStrategy b) {c : ℝ} (hc : 0 ≤ c) :
    M.info b - c * M.turnover b ≤ M.infoMax - ∑ x, M.pX x * huber c (tv (M.cond x) M.beta) := by
  rw [M.info_eq hb]
  have h : ∑ x, M.pX x * huber c (tv (M.cond x) M.beta) ≤ M.residual b + c * M.turnover b := by
    unfold residual turnover
    rw [Finset.mul_sum, ← Finset.sum_add_distrib]
    apply Finset.sum_le_sum
    intro x _
    have hx := mul_le_mul_of_nonneg_left (M.state_loss_ge_huber hb x hc) (M.pX_law.nonneg x)
    linarith
  linarith

/-- `∑ p_X(x) h_c(TV(p(·|x), β)) ≥ c T_K − c²/8`. -/
theorem huber_sum_ge (c : ℝ) :
    c * M.kellyTurnover - c ^ 2 / 8 ≤ ∑ x, M.pX x * huber c (tv (M.cond x) M.beta) := by
  have h : ∑ x, M.pX x * (c * tv (M.cond x) M.beta - c ^ 2 / 8)
      ≤ ∑ x, M.pX x * huber c (tv (M.cond x) M.beta) :=
    Finset.sum_le_sum (fun x _ => mul_le_mul_of_nonneg_left (linear_le_huber c _) (M.pX_law.nonneg x))
  have e : ∑ x, M.pX x * (c * tv (M.cond x) M.beta - c ^ 2 / 8) = c * M.kellyTurnover - c ^ 2 / 8 := by
    unfold kellyTurnover
    have e1 : ∀ x ∈ (Finset.univ : Finset X), M.pX x * (c * tv (M.cond x) M.beta - c ^ 2 / 8)
        = c * (M.pX x * tv (M.cond x) M.beta) - M.pX x * (c ^ 2 / 8) := fun x _ => by ring
    rw [Finset.sum_congr rfl e1, Finset.sum_sub_distrib, ← Finset.mul_sum, ← Finset.sum_mul, M.pX_law.sum_one]
    ring
  linarith

/-- **Theorem 2.5 (iii), upper bound.** `J(b) − c T(b) ≤ I_β − c T_K + c²/8` for every strategy. -/
theorem net_info_le_pinsker {b : X → Y → ℝ} (hb : IsStrategy b) {c : ℝ} (hc : 0 ≤ c) :
    M.info b - c * M.turnover b ≤ M.infoMax - c * M.kellyTurnover + c ^ 2 / 8 := by
  linarith [M.net_info_le_huber hb hc, M.huber_sum_ge c]

/-- **Theorem 2.5 (ii), "⇐" (no trade).** If the cost is at least the oscillation of every likelihood ratio,
no strategy extracts a positive net information: `J(b) − c T(b) ≤ 0`. -/
theorem net_info_nonpos_of_osc_le {b : X → Y → ℝ} (hb : IsStrategy b) {c ρ : ℝ}
    (hρ : ∀ x y y', M.cond x y / M.beta y - M.cond x y' / M.beta y' ≤ ρ) (hρc : ρ ≤ c) :
    M.info b - c * M.turnover b ≤ 0 := by
  have h1 := M.info_le_osc_mul_turnover hb hρ
  have h2 := mul_le_mul_of_nonneg_right hρc (M.turnover_nonneg b)
  linarith

/-- **Theorem 2.5 (iv).** `J(b) − c T(b) ≤ I_β · (1 − c/ρ)⁺`. -/
theorem net_info_le_linear {b : X → Y → ℝ} (hb : IsStrategy b) {c ρ : ℝ} (hc : 0 ≤ c) (hρ0 : 0 < ρ)
    (hρ : ∀ x y y', M.cond x y / M.beta y - M.cond x y' / M.beta y' ≤ ρ) :
    M.info b - c * M.turnover b ≤ M.infoMax * max (1 - c / ρ) 0 := by
  have hI : 0 ≤ M.infoMax := by
    have h := M.info_le_infoMax M.hold_isStrategy
    rwa [M.info_hold] at h
  have h1 := M.info_le_osc_mul_turnover hb hρ
  have hT := M.turnover_nonneg b
  have hJ := M.info_le_infoMax hb
  rcases le_or_gt ρ c with hρc | hρc
  · have hle := M.net_info_nonpos_of_osc_le hb hρ hρc
    exact le_trans hle (mul_nonneg hI (le_max_right _ _))
  · have hfrac : 0 < 1 - c / ρ := by
      rw [sub_pos, div_lt_one hρ0]
      exact hρc
    have hmax : max (1 - c / ρ) 0 = 1 - c / ρ := max_eq_left hfrac.le
    rw [hmax]
    rcases le_or_gt (M.info b) 0 with hJ0 | hJ0
    · have h3 : M.info b - c * M.turnover b ≤ 0 := by nlinarith [mul_nonneg hc hT]
      exact le_trans h3 (mul_nonneg hI hfrac.le)
    · -- `T ≥ J/ρ`, so `J − cT ≤ J (1 − c/ρ) ≤ I_β (1 − c/ρ)`
      have hTge : M.info b / ρ ≤ M.turnover b := by
        rw [div_le_iff₀ hρ0]
        linarith
      have h4 : M.info b - c * M.turnover b ≤ M.info b * (1 - c / ρ) := by
        have h5 := mul_le_mul_of_nonneg_left hTge hc
        have e : M.info b * (1 - c / ρ) = M.info b - c * (M.info b / ρ) := by
          field_simp
        rw [e]
        linarith
      exact le_trans h4 (mul_le_mul_of_nonneg_right hJ hfrac.le)

end Market

end Ceiling
