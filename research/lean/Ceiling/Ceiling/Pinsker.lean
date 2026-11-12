/-
Ceiling/Pinsker.lean — Pinsker's inequality on a finite alphabet, `2 TV(p, q)² ≤ D(p ‖ q)`, proved from scratch
(Mathlib v4.35.0 has no Pinsker inequality).

Route: (1) the binary inequality by monotonicity of an auxiliary function (one derivative);
(2) reduction of the general case to the binary one with the log-sum inequality on the two-set partition
`{q ≤ p}`, `{p < q}` (data processing for a two-cell partition).

Reference: docs/research/CEILING_THEORY.md, Prop. 2.4 (d), Thm 2.5 (iii), Thm 2.9 (d).
-/
import Ceiling.Basic

namespace Ceiling

open Finset

/-- Binary Pinsker, boundary case `a = 1`: `2 (1 − b)² ≤ log (1 / b)`. Uses `2x/(x+2) ≤ log (1 + x)`. -/
theorem binary_pinsker_one {b : ℝ} (hb0 : 0 < b) (hb1 : b ≤ 1) :
    2 * (1 - b) ^ 2 ≤ Real.log (1 / b) := by
  have hx : 0 ≤ (1 - b) / b := div_nonneg (by linarith) hb0.le
  have h := Real.le_log_one_add_of_nonneg hx
  have h1 : 1 + (1 - b) / b = 1 / b := by
    field_simp
    ring
  rw [h1] at h
  have h2 : 2 * ((1 - b) / b) / ((1 - b) / b + 2) = 2 * (1 - b) / (1 + b) := by
    field_simp
    ring
  rw [h2] at h
  have h3 : 2 * (1 - b) ^ 2 ≤ 2 * (1 - b) / (1 + b) := by
    rw [le_div_iff₀ (by linarith)]
    nlinarith [sq_nonneg b, mul_nonneg (by linarith : (0 : ℝ) ≤ 1 - b) (sq_nonneg b)]
  linarith

/-- Auxiliary function: `q ↦ −a log q − (1 − a) log (1 − q) − 2 (a − q)²`. -/
noncomputable def pinskerAux (a q : ℝ) : ℝ :=
  -(a * Real.log q) - (1 - a) * Real.log (1 - q) - 2 * (a - q) ^ 2

/-- Its derivative on `(0, 1)` is `(q − a)(1 − 2q)² / (q (1 − q))`: the sign of `q − a`. -/
theorem hasDerivAt_pinskerAux (a : ℝ) {q : ℝ} (hq0 : 0 < q) (hq1 : q < 1) :
    HasDerivAt (pinskerAux a) ((q - a) * (1 - 2 * q) ^ 2 / (q * (1 - q))) q := by
  have hq' : (1 : ℝ) - q ≠ 0 := (sub_pos.mpr hq1).ne'
  have h1 : HasDerivAt (fun x : ℝ => Real.log x) q⁻¹ q := Real.hasDerivAt_log hq0.ne'
  have h2 : HasDerivAt (fun x : ℝ => Real.log (1 - x)) (-1 / (1 - q)) q :=
    ((hasDerivAt_id' q).const_sub 1).log hq'
  have h3 : HasDerivAt (fun x : ℝ => (a - x) ^ 2) (2 * (a - q) * (-1)) q := by
    have h := ((hasDerivAt_id' q).const_sub a).pow 2
    have e : ((2 : ℕ) : ℝ) * (a - q) ^ (2 - 1) * (-1) = 2 * (a - q) * (-1) := by norm_num
    rw [← e]
    exact h
  have h4 : HasDerivAt (fun x : ℝ => -(a * Real.log x)) (-(a * q⁻¹)) q := (h1.const_mul a).neg
  have h5 : HasDerivAt (fun x : ℝ => (1 - a) * Real.log (1 - x)) ((1 - a) * (-1 / (1 - q))) q :=
    h2.const_mul (1 - a)
  have h6 : HasDerivAt (fun x : ℝ => 2 * (a - x) ^ 2) (2 * (2 * (a - q) * (-1))) q := h3.const_mul 2
  have h : HasDerivAt (pinskerAux a)
      (-(a * q⁻¹) - (1 - a) * (-1 / (1 - q)) - 2 * (2 * (a - q) * (-1))) q := (h4.sub h5).sub h6
  convert h using 1
  field_simp
  ring

/-- `pinskerAux a` is non-increasing on `[b, a] ⊆ (0, 1)`. -/
theorem pinskerAux_antitoneOn {a b : ℝ} (hb0 : 0 < b) (ha1 : a < 1) :
    AntitoneOn (pinskerAux a) (Set.Icc b a) := by
  apply antitoneOn_of_deriv_nonpos (convex_Icc b a)
  · intro q hq
    have hq0 : 0 < q := lt_of_lt_of_le hb0 hq.1
    have hq1 : q < 1 := lt_of_le_of_lt hq.2 ha1
    exact (hasDerivAt_pinskerAux a hq0 hq1).continuousAt.continuousWithinAt
  · intro q hq
    rw [interior_Icc] at hq
    have hq0 : 0 < q := lt_trans hb0 hq.1
    have hq1 : q < 1 := lt_trans hq.2 ha1
    exact (hasDerivAt_pinskerAux a hq0 hq1).differentiableAt.differentiableWithinAt
  · intro q hq
    rw [interior_Icc] at hq
    have hq0 : 0 < q := lt_trans hb0 hq.1
    have hq1 : q < 1 := lt_trans hq.2 ha1
    rw [(hasDerivAt_pinskerAux a hq0 hq1).deriv]
    apply div_nonpos_of_nonpos_of_nonneg
    · exact mul_nonpos_of_nonpos_of_nonneg (by linarith [hq.2]) (sq_nonneg _)
    · exact (mul_pos hq0 (by linarith)).le

/-- **Binary Pinsker inequality**: for `0 < b < 1` and `b ≤ a ≤ 1`,
`2 (a − b)² ≤ a log (a / b) + (1 − a) log ((1 − a) / (1 − b))`. -/
theorem binary_pinsker {a b : ℝ} (hb0 : 0 < b) (hb1 : b < 1) (hab : b ≤ a) (ha1 : a ≤ 1) :
    2 * (a - b) ^ 2 ≤ a * Real.log (a / b) + (1 - a) * Real.log ((1 - a) / (1 - b)) := by
  rcases ha1.eq_or_lt with h | h
  · subst h
    have h0 := binary_pinsker_one hb0 hb1.le
    simp only [sub_self, zero_mul, add_zero, one_mul]
    exact h0
  · have ha0 : 0 < a := lt_of_lt_of_le hb0 hab
    have hmono : pinskerAux a a ≤ pinskerAux a b :=
      pinskerAux_antitoneOn hb0 h (Set.left_mem_Icc.mpr hab) (Set.right_mem_Icc.mpr hab) hab
    have e1 : Real.log (a / b) = Real.log a - Real.log b := Real.log_div ha0.ne' hb0.ne'
    have e2 : Real.log ((1 - a) / (1 - b)) = Real.log (1 - a) - Real.log (1 - b) :=
      Real.log_div (by linarith) (by linarith)
    rw [e1, e2]
    unfold pinskerAux at hmono
    nlinarith [hmono]

variable {α : Type*} [Fintype α]

/-- **Pinsker's inequality** on a finite alphabet: `2 TV(p, q)² ≤ D(p ‖ q)` for laws `p`, `q` with `q > 0`. -/
theorem pinsker {p q : α → ℝ} (hp : IsLaw p) (hq : IsLaw q) (hqpos : ∀ a, 0 < q a) :
    2 * tv p q ^ 2 ≤ kl p q := by
  classical
  have hsplit : ∀ f : α → ℝ,
      ∑ a, f a = ∑ a ∈ univ.filter (fun a => q a ≤ p a), f a + ∑ a ∈ univ.filter (fun a => ¬ q a ≤ p a), f a :=
    fun f => (Finset.sum_filter_add_sum_filter_not univ (fun a => q a ≤ p a) f).symm
  obtain ⟨PA, hPA⟩ : ∃ PA, PA = ∑ a ∈ univ.filter (fun a => q a ≤ p a), p a := ⟨_, rfl⟩
  obtain ⟨QA, hQA⟩ : ∃ QA, QA = ∑ a ∈ univ.filter (fun a => q a ≤ p a), q a := ⟨_, rfl⟩
  obtain ⟨PB, hPB⟩ : ∃ PB, PB = ∑ a ∈ univ.filter (fun a => ¬ q a ≤ p a), p a := ⟨_, rfl⟩
  obtain ⟨QB, hQB⟩ : ∃ QB, QB = ∑ a ∈ univ.filter (fun a => ¬ q a ≤ p a), q a := ⟨_, rfl⟩
  have hP : PA + PB = 1 := by rw [hPA, hPB, ← hsplit p]; exact hp.sum_one
  have hQ : QA + QB = 1 := by rw [hQA, hQB, ← hsplit q]; exact hq.sum_one
  -- the total variation is the excess mass on `{q ≤ p}`
  have htv : tv p q = PA - QA := by
    have h1 : ∑ a ∈ univ.filter (fun a => q a ≤ p a), |p a - q a| = PA - QA := by
      rw [hPA, hQA, ← Finset.sum_sub_distrib]
      apply Finset.sum_congr rfl
      intro a ha
      have hle : q a ≤ p a := (Finset.mem_filter.mp ha).2
      rw [abs_of_nonneg (by linarith)]
    have h2 : ∑ a ∈ univ.filter (fun a => ¬ q a ≤ p a), |p a - q a| = QB - PB := by
      rw [hPB, hQB, ← Finset.sum_sub_distrib]
      apply Finset.sum_congr rfl
      intro a ha
      have hlt : ¬ q a ≤ p a := (Finset.mem_filter.mp ha).2
      rw [abs_of_neg (by linarith [not_le.mp hlt])]
      ring
    unfold tv
    rw [hsplit (fun a => |p a - q a|), h1, h2]
    linarith
  -- log-sum inequality on the two cells
  have hkl : PA * Real.log (PA / QA) + PB * Real.log (PB / QB) ≤ kl p q := by
    unfold kl
    rw [hsplit (fun a => p a * Real.log (p a / q a)), hPA, hQA, hPB, hQB]
    exact add_le_add
      (log_sum_inequality _ (fun a _ => hp.nonneg a) (fun a _ => hqpos a))
      (log_sum_inequality _ (fun a _ => hp.nonneg a) (fun a _ => hqpos a))
  have hQA0 : 0 ≤ QA := by rw [hQA]; exact Finset.sum_nonneg (fun a _ => (hqpos a).le)
  have hQB0 : 0 ≤ QB := by rw [hQB]; exact Finset.sum_nonneg (fun a _ => (hqpos a).le)
  have hPB0 : 0 ≤ PB := by rw [hPB]; exact Finset.sum_nonneg (fun a _ => hp.nonneg a)
  have hPAQA : QA ≤ PA := by
    rw [hPA, hQA]
    exact Finset.sum_le_sum (fun a ha => (Finset.mem_filter.mp ha).2)
  have hklnn : 0 ≤ kl p q := kl_nonneg hp hqpos hq.sum_one.le
  rcases hQA0.eq_or_lt with hz | hQApos
  · -- `QA = 0`: the cell `{q ≤ p}` is empty, so `PA = 0` and `TV = 0`
    have hempty : univ.filter (fun a => q a ≤ p a) = ∅ := by
      by_contra hne
      have hpos : 0 < ∑ a ∈ univ.filter (fun a => q a ≤ p a), q a :=
        Finset.sum_pos (fun a _ => hqpos a) (Finset.nonempty_iff_ne_empty.mpr hne)
      rw [← hQA] at hpos
      linarith
    have hPA0 : PA = 0 := by rw [hPA, hempty, Finset.sum_empty]
    rw [htv, hPA0, ← hz]
    simpa using hklnn
  rcases hQB0.eq_or_lt with hz | hQBpos
  · -- `QB = 0`: then `QA = 1 ≤ PA ≤ 1` and `TV = 0`
    have hQA1 : QA = 1 := by linarith
    have hPA1 : PA = 1 := by linarith
    rw [htv, hPA1, hQA1]
    simpa using hklnn
  · have hb1 : QA < 1 := by linarith
    have ha1 : PA ≤ 1 := by linarith
    have hbin := binary_pinsker hQApos hb1 hPAQA ha1
    have e1 : (1 : ℝ) - PA = PB := by linarith
    have e2 : (1 : ℝ) - QA = QB := by linarith
    rw [e1, e2] at hbin
    rw [htv]
    linarith

end Ceiling
