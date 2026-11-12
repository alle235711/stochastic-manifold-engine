/-
Ceiling/NoTrade.lean — the no-trade condition is sharp (docs/research/CEILING_THEORY.md, Thm 2.5 (ii), "⇒").

If, in a state `x` of positive probability, the likelihood ratio `p(·|x)/β` takes two values that differ by more
than the cost `c`, then moving a small amount `t` of wealth from the horse with the low ratio to the horse with
the high ratio has a strictly positive net extracted information: `Γ(c) > 0`. Together with
`Market.gamma_eq_zero_of_osc_le` this gives: not trading is optimal if and only if the cost is at least the
oscillation of every likelihood ratio.
-/
import Ceiling.InfoTurnover

namespace Ceiling

open Finset

variable {X Y : Type*} [Fintype X] [Fintype Y]

namespace Market

variable (M : Market X Y)

theorem cond_le_one (x : X) (y : Y) : M.cond x y ≤ 1 := by
  have h := Finset.single_le_sum (f := fun y' => M.cond x y') (fun y' _ => (M.cond_law x).nonneg y')
    (Finset.mem_univ y)
  rw [(M.cond_law x).sum_one] at h
  exact h

theorem beta_le_one (y : Y) : M.beta y ≤ 1 := by
  have h := Finset.single_le_sum (f := fun y' => M.beta y') (fun y' _ => (M.beta_pos y').le)
    (Finset.mem_univ y)
  rw [M.beta_law.sum_one] at h
  exact h

/-- Move `t` of wealth from horse `ym` to horse `yp` when the side information is `x`; hold otherwise. -/
noncomputable def tilt [DecidableEq X] [DecidableEq Y] (x : X) (yp ym : Y) (t : ℝ) : X → Y → ℝ :=
  fun x' y => M.beta y + (if x' = x then t * ((if y = yp then 1 else 0) - (if y = ym then 1 else 0)) else 0)

theorem tilt_isStrategy [DecidableEq X] [DecidableEq Y] (x : X) (yp ym : Y) {t : ℝ} (ht0 : 0 ≤ t)
    (ht : t < M.beta ym) : IsStrategy (M.tilt x yp ym t) := by
  constructor
  · intro x' y
    have hβ := M.beta_pos y
    unfold tilt
    split_ifs with h1 h2 h3 h3
    · linarith
    · linarith
    · subst h3
      linarith
    · linarith
    · linarith
  · intro x'
    unfold tilt
    rw [Finset.sum_add_distrib, M.beta_law.sum_one]
    by_cases h : x' = x
    · simp only [ite_eq_left h]
      rw [← Finset.mul_sum, Finset.sum_sub_distrib, Finset.sum_ite_eq', Finset.sum_ite_eq']
      simp
    · simp only [ite_eq_right h]
      simp

theorem tilt_of_ne [DecidableEq X] [DecidableEq Y] (x : X) (yp ym : Y) (t : ℝ) {x' : X} (hx' : x' ≠ x) :
    M.tilt x yp ym t x' = M.beta := by
  funext y
  unfold tilt
  rw [ite_eq_right hx', add_zero]

/-- The extracted information of the tilted strategy: two terms only. -/
theorem info_tilt [DecidableEq X] [DecidableEq Y] (x : X) {yp ym : Y} (hne : yp ≠ ym) (t : ℝ) :
    M.info (M.tilt x yp ym t) = M.pX x * (M.cond x yp * Real.log ((M.beta yp + t) / M.beta yp)
      + M.cond x ym * Real.log ((M.beta ym - t) / M.beta ym)) := by
  unfold info
  rw [Finset.sum_eq_single x]
  · congr 1
    rw [Finset.sum_eq_add yp ym hne]
    · have e1 : M.tilt x yp ym t x yp = M.beta yp + t := by
        unfold tilt
        rw [ite_eq_left rfl, ite_eq_left rfl, ite_eq_right hne]
        ring
      have e2 : M.tilt x yp ym t x ym = M.beta ym - t := by
        unfold tilt
        rw [ite_eq_left rfl, ite_eq_right hne.symm, ite_eq_left rfl]
        ring
      rw [e1, e2]
    · intro y _ hy
      have e : M.tilt x yp ym t x y = M.beta y := by
        unfold tilt
        rw [ite_eq_left rfl, ite_eq_right hy.1, ite_eq_right hy.2]
        ring
      rw [e, div_self (M.beta_pos y).ne', Real.log_one, mul_zero]
    · intro h
      exact absurd (Finset.mem_univ yp) h
    · intro h
      exact absurd (Finset.mem_univ ym) h
  · intro x' _ hx'
    have hz : ∑ y, M.cond x' y * Real.log (M.tilt x yp ym t x' y / M.beta y) = 0 := by
      apply Finset.sum_eq_zero
      intro y _
      rw [M.tilt_of_ne x yp ym t hx', div_self (M.beta_pos y).ne', Real.log_one, mul_zero]
    rw [hz, mul_zero]
  · intro h
    exact absurd (Finset.mem_univ x) h

/-- The tilted strategy turns over at most `p_X(x) · t`. -/
theorem turnover_tilt_le [DecidableEq X] [DecidableEq Y] (x : X) (yp ym : Y) {t : ℝ} (ht0 : 0 ≤ t) :
    M.turnover (M.tilt x yp ym t) ≤ M.pX x * t := by
  unfold turnover
  rw [Finset.sum_eq_single x]
  · apply mul_le_mul_of_nonneg_left _ (M.pX_law.nonneg x)
    unfold tv
    have hterm : ∀ y ∈ (Finset.univ : Finset Y), |M.tilt x yp ym t x y - M.beta y|
        ≤ t * ((if y = yp then 1 else 0) + (if y = ym then 1 else 0)) := by
      intro y _
      have e : M.tilt x yp ym t x y - M.beta y
          = t * ((if y = yp then 1 else 0) - (if y = ym then 1 else 0)) := by
        unfold tilt
        rw [ite_eq_left rfl]
        ring
      rw [e, abs_mul, abs_of_nonneg ht0]
      apply mul_le_mul_of_nonneg_left _ ht0
      split_ifs <;> norm_num
    have hsum := Finset.sum_le_sum hterm
    rw [← Finset.mul_sum, Finset.sum_add_distrib, Finset.sum_ite_eq', Finset.sum_ite_eq'] at hsum
    simp only [Finset.mem_univ, ite_true] at hsum
    linarith
  · intro x' _ hx'
    rw [M.tilt_of_ne x yp ym t hx', tv_self, mul_zero]
  · intro h
    exact absurd (Finset.mem_univ x) h

/-- **Theorem 2.5 (ii), "⇒".** If in a state of positive probability two values of the likelihood ratio differ
by more than the cost, some strategy has a strictly positive net extracted information. -/
theorem exists_net_info_pos {c : ℝ} (hc : 0 ≤ c) {x : X} (hx : 0 < M.pX x) {yp ym : Y}
    (hosc : c < M.cond x yp / M.beta yp - M.cond x ym / M.beta ym) :
    ∃ b : X → Y → ℝ, IsStrategy b ∧ 0 < M.info b - c * M.turnover b := by
  classical
  have hne : yp ≠ ym := by
    rintro rfl
    rw [sub_self] at hosc
    linarith
  have hβp := M.beta_pos yp
  have hβm := M.beta_pos ym
  have hcp0 := (M.cond_law x).nonneg yp
  have hcm0 := (M.cond_law x).nonneg ym
  have hcp1 := M.cond_le_one x yp
  have hcm1 := M.cond_le_one x ym
  have hβm1 := M.beta_le_one ym
  obtain ⟨K, hKdef⟩ : ∃ K, K = M.cond x yp * M.beta ym - M.cond x ym * M.beta yp
      - c * (M.beta yp * M.beta ym) := ⟨_, rfl⟩
  have hK : 0 < K := by
    have h1 := mul_lt_mul_of_pos_right hosc (mul_pos hβp hβm)
    have e : (M.cond x yp / M.beta yp - M.cond x ym / M.beta ym) * (M.beta yp * M.beta ym)
        = M.cond x yp * M.beta ym - M.cond x ym * M.beta yp := by
      field_simp
    rw [e] at h1
    rw [hKdef]
    linarith
  obtain ⟨t, htdef⟩ : ∃ t, t = min (M.beta ym / 2) (K / (2 * (2 + c))) := ⟨_, rfl⟩
  have h2c : (0 : ℝ) < 2 * (2 + c) := by linarith
  have ht0 : 0 < t := by
    rw [htdef]
    exact lt_min (by linarith) (div_pos hK h2c)
  have ht1 : t ≤ M.beta ym / 2 := by
    rw [htdef]
    exact min_le_left _ _
  have ht2 : t * (2 * (2 + c)) ≤ K := by
    have h := min_le_right (M.beta ym / 2) (K / (2 * (2 + c)))
    rw [← htdef] at h
    rwa [le_div_iff₀ h2c] at h
  have hA : 0 < M.beta yp + t := by linarith
  have hB : 0 < M.beta ym - t := by linarith
  refine ⟨M.tilt x yp ym t, M.tilt_isStrategy x yp ym ht0.le (by linarith), ?_⟩
  rw [M.info_tilt x hne t]
  have hturn := M.turnover_tilt_le x yp ym ht0.le
  -- `log u ≥ 1 − 1/u` on both terms
  have hlogp : t / (M.beta yp + t) ≤ Real.log ((M.beta yp + t) / M.beta yp) := by
    have h := Real.one_sub_inv_le_log_of_pos (div_pos hA hβp)
    have e : 1 - ((M.beta yp + t) / M.beta yp)⁻¹ = t / (M.beta yp + t) := by
      field_simp
      ring
    rwa [e] at h
  have hlogm : -t / (M.beta ym - t) ≤ Real.log ((M.beta ym - t) / M.beta ym) := by
    have h := Real.one_sub_inv_le_log_of_pos (div_pos hB hβm)
    have e : 1 - ((M.beta ym - t) / M.beta ym)⁻¹ = -t / (M.beta ym - t) := by
      field_simp
      ring
    rwa [e] at h
  -- the polynomial inequality `F(t) > 0`
  have ha : 0 ≤ t * (2 - M.cond x yp - M.cond x ym) := mul_nonneg ht0.le (by linarith)
  have hb : 0 ≤ c * t * (1 - M.beta ym + M.beta yp) := mul_nonneg (mul_nonneg hc ht0.le) (by linarith)
  have hcc : 0 ≤ c * t ^ 2 := mul_nonneg hc (sq_nonneg t)
  have hF : 0 < M.cond x yp * (M.beta ym - t) - M.cond x ym * (M.beta yp + t)
      - c * ((M.beta yp + t) * (M.beta ym - t)) := by
    nlinarith [ha, hb, hcc, ht2, hK, hKdef]
  -- assemble
  have hG : 0 < M.cond x yp * (t / (M.beta yp + t)) + M.cond x ym * (-t / (M.beta ym - t)) - c * t := by
    have e : M.cond x yp * (t / (M.beta yp + t)) + M.cond x ym * (-t / (M.beta ym - t)) - c * t
        = t * (M.cond x yp * (M.beta ym - t) - M.cond x ym * (M.beta yp + t)
            - c * ((M.beta yp + t) * (M.beta ym - t))) / ((M.beta yp + t) * (M.beta ym - t)) := by
      field_simp
      ring
    rw [e]
    exact div_pos (mul_pos ht0 hF) (mul_pos hA hB)
  have h1 := mul_le_mul_of_nonneg_left hlogp hcp0
  have h2 := mul_le_mul_of_nonneg_left hlogm hcm0
  have h3 := mul_le_mul_of_nonneg_left hturn hc
  have h4 := mul_pos hx hG
  nlinarith [h1, h2, h3, h4, mul_le_mul_of_nonneg_left (add_le_add h1 h2) hx.le]

/-- **Theorem 2.5 (ii), "⇒".** `Γ(c) > 0` as soon as a likelihood ratio oscillates by more than the cost. -/
theorem gamma_pos_of_osc_gt {c : ℝ} (hc : 0 ≤ c) {x : X} (hx : 0 < M.pX x) {yp ym : Y}
    (hosc : c < M.cond x yp / M.beta yp - M.cond x ym / M.beta ym) : 0 < M.gamma c := by
  obtain ⟨b, hb, hpos⟩ := M.exists_net_info_pos hc hx hosc
  exact lt_of_lt_of_le hpos (M.le_gamma hc hb)

/-- **Theorem 2.5 (ii): not trading is optimal if and only if the cost is at least the oscillation of every
likelihood ratio.** (All states have positive probability.) -/
theorem gamma_eq_zero_iff (hpX : ∀ x, 0 < M.pX x) {c : ℝ} (hc : 0 ≤ c) :
    M.gamma c = 0 ↔ ∀ x y y', M.cond x y / M.beta y - M.cond x y' / M.beta y' ≤ c := by
  constructor
  · intro h x y y'
    by_contra hgt
    have hpos := M.gamma_pos_of_osc_gt hc (hpX x) (not_le.mp hgt)
    linarith
  · intro h
    exact M.gamma_eq_zero_of_osc_le hc h (le_refl c)

/-! ### Two complements to Proposition 2.4 -/

include M in
theorem univ_nonempty_Y : (Finset.univ : Finset Y).Nonempty := by
  rw [Finset.univ_nonempty_iff]
  by_contra h
  rw [not_nonempty_iff] at h
  have hsum := M.beta_law.sum_one
  simp at hsum

/-- A crude bound of the oscillation of every likelihood ratio: `∑_y 1/β(y)`. -/
noncomputable def oscBound : ℝ := ∑ y, (M.beta y)⁻¹

theorem oscBound_pos : 0 < M.oscBound :=
  Finset.sum_pos (fun y _ => inv_pos.mpr (M.beta_pos y)) M.univ_nonempty_Y

theorem osc_le_oscBound (x : X) (y y' : Y) :
    M.cond x y / M.beta y - M.cond x y' / M.beta y' ≤ M.oscBound := by
  have h1 : M.cond x y / M.beta y ≤ (M.beta y)⁻¹ := by
    rw [div_eq_mul_inv]
    exact mul_le_of_le_one_left (inv_nonneg.mpr (M.beta_pos y).le) (M.cond_le_one x y)
  have h2 : (M.beta y)⁻¹ ≤ M.oscBound :=
    Finset.single_le_sum (f := fun y => (M.beta y)⁻¹) (fun y _ => inv_nonneg.mpr (M.beta_pos y).le)
      (Finset.mem_univ y)
  have h3 : 0 ≤ M.cond x y' / M.beta y' := div_nonneg ((M.cond_law x).nonneg y') (M.beta_pos y').le
  linarith

/-- **Proposition 2.4 (b).** Extracting a positive amount of information needs a positive turnover. -/
theorem minTurnover_pos {j : ℝ} (hj : 0 < j) (hne : (M.feasible j).Nonempty) : 0 < M.minTurnover j :=
  lt_of_lt_of_le (div_pos hj M.oscBound_pos)
    (M.minTurnover_ge_linear M.oscBound_pos M.osc_le_oscBound hne)

/-- **Proposition 2.4 (a).** Extracting all the information needs exactly Kelly's turnover: `𝒯(I_β) = T_K`
(strictly positive conditional laws). -/
theorem minTurnover_infoMax (hpos : ∀ x y, 0 < M.cond x y) : M.minTurnover M.infoMax = M.kellyTurnover := by
  have hle := M.minTurnover_infoMax_le hpos
  have hs := M.kelly_isStrategy hpos
  have hres : M.residual M.cond = 0 := by
    unfold residual
    apply Finset.sum_eq_zero
    intro x _
    rw [kl_self, mul_zero]
  have hJ : M.infoMax ≤ M.info M.cond := by
    rw [M.info_eq hs, hres]
    linarith
  have hne : (M.feasible M.infoMax).Nonempty := M.feasible_nonempty_of_le hs hJ
  have hsq := M.minTurnover_ge_pinsker_sq hne hle
  apply le_antisymm hle
  by_contra hlt
  have hpos' : 0 < M.kellyTurnover - M.minTurnover M.infoMax := by linarith [not_le.mp hlt]
  nlinarith [hsq, mul_pos hpos' hpos']

end Market

end Ceiling
