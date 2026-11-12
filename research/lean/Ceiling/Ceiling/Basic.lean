/-
Ceiling/Basic.lean — finite alphabets: laws, Kullback–Leibler divergence, total variation, Gibbs and log-sum.

Conventions. A law on a finite type is a real-valued function with non-negative values summing to one
(`IsLaw`). Lean's `Real.log 0 = 0` gives the usual `0 log 0 = 0` for free in `p a * log (p a / q a)`; the second
argument of `kl` is always assumed strictly positive, so no `log 0` is ever used with a positive weight.

Reference: docs/research/CEILING_THEORY.md §2 (notation).
-/
import Mathlib.Analysis.SpecialFunctions.Log.Deriv
import Mathlib.Algebra.Order.BigOperators.Ring.Finset
import Mathlib.Algebra.BigOperators.Field
import Mathlib.Tactic.Linarith
import Mathlib.Tactic.Positivity
import Mathlib.Tactic.FieldSimp
import Mathlib.Tactic.Ring
import Mathlib.Tactic.GCongr
import Mathlib.Tactic.NormNum

namespace Ceiling

open Finset

variable {α : Type*} [Fintype α]

/-- A probability law on a finite type. -/
structure IsLaw (p : α → ℝ) : Prop where
  nonneg : ∀ a, 0 ≤ p a
  sum_one : ∑ a, p a = 1

/-- Kullback–Leibler divergence `D(p ‖ q) = ∑ p log (p / q)` (natural logarithm). -/
noncomputable def kl (p q : α → ℝ) : ℝ := ∑ a, p a * Real.log (p a / q a)

/-- Total variation `TV(p, q) = ½ ∑ |p − q|`: the fraction of wealth moved to go from `q` to `p`. -/
noncomputable def tv (p q : α → ℝ) : ℝ := (1 / 2) * ∑ a, |p a - q a|

/-- The pointwise inequality behind Gibbs: `p − q ≤ p log (p / q)` for `p ≥ 0`, `q > 0`. -/
theorem sub_le_mul_log_div {p q : ℝ} (hp : 0 ≤ p) (hq : 0 < q) : p - q ≤ p * Real.log (p / q) := by
  rcases hp.eq_or_lt with h | h
  · subst h
    simp
    exact hq.le
  · have h1 : Real.log (q / p) ≤ q / p - 1 := Real.log_le_sub_one_of_pos (div_pos hq h)
    have h2 : Real.log (p / q) = -Real.log (q / p) := by
      rw [← Real.log_inv, inv_div]
    rw [h2]
    have h3 : p * (q / p - 1) = q - p := by
      field_simp
    nlinarith [mul_le_mul_of_nonneg_left h1 h.le]

theorem tv_nonneg (p q : α → ℝ) : 0 ≤ tv p q := by
  unfold tv
  have : 0 ≤ ∑ a, |p a - q a| := Finset.sum_nonneg (fun a _ => abs_nonneg _)
  linarith

theorem tv_self (p : α → ℝ) : tv p p = 0 := by
  simp [tv]

theorem tv_comm (p q : α → ℝ) : tv p q = tv q p := by
  unfold tv
  congr 1
  exact Finset.sum_congr rfl (fun a _ => abs_sub_comm _ _)

/-- Triangle inequality for the total variation. -/
theorem tv_triangle (p q r : α → ℝ) : tv p r ≤ tv p q + tv q r := by
  unfold tv
  have h : ∑ a, |p a - r a| ≤ ∑ a, (|p a - q a| + |q a - r a|) :=
    Finset.sum_le_sum (fun a _ => abs_sub_le _ _ _)
  rw [Finset.sum_add_distrib] at h
  linarith

/-- Gibbs' inequality: `D(p ‖ q) ≥ 0` for a law `p` and a strictly positive `q` of total mass at most one. -/
theorem kl_nonneg {p q : α → ℝ} (hp : IsLaw p) (hq : ∀ a, 0 < q a) (hqs : ∑ a, q a ≤ 1) :
    0 ≤ kl p q := by
  have h : ∑ a, (p a - q a) ≤ kl p q :=
    Finset.sum_le_sum (fun a _ => sub_le_mul_log_div (hp.nonneg a) (hq a))
  rw [Finset.sum_sub_distrib, hp.sum_one] at h
  linarith

theorem kl_self (p : α → ℝ) : kl p p = 0 := by
  unfold kl
  apply Finset.sum_eq_zero
  intro a _
  by_cases h : p a = 0
  · simp [h]
  · simp [div_self h]

omit [Fintype α] in
/-- Log-sum inequality on a finite set: `(∑ p) log (∑ p / ∑ q) ≤ ∑ p log (p / q)`. -/
theorem log_sum_inequality (s : Finset α) {p q : α → ℝ} (hp : ∀ a ∈ s, 0 ≤ p a) (hq : ∀ a ∈ s, 0 < q a) :
    (∑ a ∈ s, p a) * Real.log ((∑ a ∈ s, p a) / (∑ a ∈ s, q a)) ≤ ∑ a ∈ s, p a * Real.log (p a / q a) := by
  set Ps := ∑ a ∈ s, p a with hPs
  set Qs := ∑ a ∈ s, q a with hQs
  have hPs0 : 0 ≤ Ps := Finset.sum_nonneg hp
  rcases hPs0.eq_or_lt with h0 | hpos
  · -- all the `p a` vanish on `s`
    have hz : ∀ a ∈ s, p a = 0 := (Finset.sum_eq_zero_iff_of_nonneg hp).mp h0.symm
    have : ∑ a ∈ s, p a * Real.log (p a / q a) = 0 :=
      Finset.sum_eq_zero (fun a ha => by simp [hz a ha])
    rw [this, ← h0]
    simp
  · have hne : s.Nonempty := by
      by_contra hne
      rw [Finset.not_nonempty_iff_eq_empty] at hne
      rw [hPs, hne] at hpos
      simp at hpos
    have hQpos : 0 < Qs := Finset.sum_pos hq hne
    have key : ∀ a ∈ s, p a * Real.log (Ps / Qs) + (p a - q a * (Ps / Qs)) ≤ p a * Real.log (p a / q a) := by
      intro a ha
      have hqa := hq a ha
      have hratio : 0 < Ps / Qs := div_pos hpos hQpos
      rcases (hp a ha).eq_or_lt with h | h
      · rw [← h]
        simp
        positivity
      · have h1 := sub_le_mul_log_div h.le (mul_pos hqa hratio)
        have h2 : Real.log (p a / (q a * (Ps / Qs))) = Real.log (p a / q a) - Real.log (Ps / Qs) := by
          rw [← div_div, Real.log_div (div_pos h hqa).ne' hratio.ne']
        rw [h2] at h1
        nlinarith [h1]
    have hsum := Finset.sum_le_sum key
    rw [Finset.sum_add_distrib, Finset.sum_sub_distrib, ← Finset.sum_mul, ← Finset.sum_mul] at hsum
    have hcancel : Qs * (Ps / Qs) = Ps := by
      field_simp
    rw [← hPs, ← hQs, hcancel] at hsum
    linarith

/-- Equality case of Gibbs' inequality: `D(p ‖ q) = 0` if and only if `p = q` (laws, `q > 0`). -/
theorem kl_eq_zero_iff {p q : α → ℝ} (hp : IsLaw p) (hq : IsLaw q) (hqpos : ∀ a, 0 < q a) :
    kl p q = 0 ↔ p = q := by
  constructor
  · intro h
    have hterm : ∀ a ∈ (Finset.univ : Finset α), 0 ≤ p a * Real.log (p a / q a) - (p a - q a) := fun a _ => by
      linarith [sub_le_mul_log_div (hp.nonneg a) (hqpos a)]
    have hsum : ∑ a, (p a * Real.log (p a / q a) - (p a - q a)) = 0 := by
      rw [Finset.sum_sub_distrib, Finset.sum_sub_distrib, hp.sum_one, hq.sum_one]
      unfold kl at h
      linarith
    have hzero := (Finset.sum_eq_zero_iff_of_nonneg hterm).mp hsum
    funext a
    have ha := hzero a (Finset.mem_univ a)
    by_contra hne
    rcases (hp.nonneg a).eq_or_lt with h0 | hpos
    · rw [← h0] at ha
      have hq0 : q a = 0 := by linarith [ha]
      exact absurd hq0 (hqpos a).ne'
    · have hne1 : q a / p a ≠ 1 := by
        intro h1
        exact hne ((div_eq_one_iff_eq hpos.ne').mp h1).symm
      have hlt : Real.log (q a / p a) < q a / p a - 1 :=
        Real.log_lt_sub_one_of_pos (div_pos (hqpos a) hpos) hne1
      have h2 : Real.log (p a / q a) = -Real.log (q a / p a) := by
        rw [← Real.log_inv, inv_div]
      rw [h2] at ha
      have h3 : p a * (q a / p a - 1) = q a - p a := by
        field_simp
      nlinarith [mul_lt_mul_of_pos_left hlt hpos]
  · intro h
    rw [h]
    exact kl_self q

/-- Two-point concavity of the logarithm, from `log t ≤ t − 1`:
`θ log u + (1 − θ) log v ≤ log (θ u + (1 − θ) v)` for `u, v > 0`, `0 ≤ θ ≤ 1`. -/
theorem log_mix_ge {u v θ : ℝ} (hu : 0 < u) (hv : 0 < v) (h0 : 0 ≤ θ) (h1 : θ ≤ 1) :
    θ * Real.log u + (1 - θ) * Real.log v ≤ Real.log (θ * u + (1 - θ) * v) := by
  obtain ⟨w, hwdef⟩ : ∃ w, w = θ * u + (1 - θ) * v := ⟨_, rfl⟩
  have hw : 0 < w := by
    rw [hwdef]
    rcases h0.eq_or_lt with h | h
    · rw [← h]
      simpa using hv
    · have ha := mul_pos h hu
      have hb := mul_nonneg (sub_nonneg.mpr h1) hv.le
      linarith
  rw [← hwdef]
  have e1 : Real.log (u / w) ≤ u / w - 1 := Real.log_le_sub_one_of_pos (div_pos hu hw)
  have e2 : Real.log (v / w) ≤ v / w - 1 := Real.log_le_sub_one_of_pos (div_pos hv hw)
  rw [Real.log_div hu.ne' hw.ne'] at e1
  rw [Real.log_div hv.ne' hw.ne'] at e2
  have e3 : θ * (u / w - 1) + (1 - θ) * (v / w - 1) = 0 := by
    have e4 : θ * (u / w - 1) + (1 - θ) * (v / w - 1) = (θ * u + (1 - θ) * v) / w - 1 := by
      field_simp
      ring
    rw [e4, ← hwdef, div_self hw.ne']
    ring
  nlinarith [mul_le_mul_of_nonneg_left e1 h0, mul_le_mul_of_nonneg_left e2 (sub_nonneg.mpr h1)]

end Ceiling
