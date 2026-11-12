/-
Ceiling/Dynamic.lean — bets carried from one round to the next: the pathwise Pinsker–Huber inequality
(docs/research/CEILING_THEORY.md, Thm 2.9 (d)).

Along ANY sequence of Kelly bets `π t` (the conditional laws of the outcome given the past: no independence, no
stationarity) and ANY sequence of strictly positive bets `b t` starting from `b 0 = π 0`, the cumulative loss
`∑ [D(π_{t+1} ‖ b_{t+1}) + c · TV(b_{t+1}, b_t)]` of the bettor who pays `c` per unit of turnover, relative to the
frictionless Kelly bettor, is at least `n · H_c(T̄)`, where `T̄` is the average turnover of the Kelly bets and
`H_c(T) = max_{0 ≤ ℓ ≤ c} [ℓ T − ℓ²/2]`. The statement is deterministic (pathwise): taking expectations gives the
bound on the growth rate.
-/
import Ceiling.Pinsker

namespace Ceiling

open Finset

/-- If `e 0 = 0` and `e ≥ 0` then `∑_{t<n} e t ≤ ∑_{t<n} e (t+1)`. -/
theorem sum_range_le_sum_range_succ {e : ℕ → ℝ} (he : ∀ t, 0 ≤ e t) (h0 : e 0 = 0) (n : ℕ) :
    ∑ t ∈ range n, e t ≤ ∑ t ∈ range n, e (t + 1) := by
  have h1 := Finset.sum_range_succ e n
  have h2 := Finset.sum_range_succ' e n
  linarith [he n]

/-- The algebra of Theorem 2.9 (d): with `e 0 = 0`, `e ≥ 0`, `ℓ ≥ 0`,
`ℓ ∑ τ_t − n ℓ²/2 ≤ ∑ [2 e_{t+1}² + ℓ (τ_t − e_{t+1} − e_t)]`. -/
theorem path_huber_algebra {e τ : ℕ → ℝ} (he : ∀ t, 0 ≤ e t) (h0 : e 0 = 0) {ℓ : ℝ} (hℓ : 0 ≤ ℓ) (n : ℕ) :
    ℓ * ∑ t ∈ range n, τ t - n * (ℓ ^ 2 / 2)
      ≤ ∑ t ∈ range n, (2 * e (t + 1) ^ 2 + ℓ * (τ t - e (t + 1) - e t)) := by
  have hshift := sum_range_le_sum_range_succ he h0 n
  have hsq : ∀ t ∈ range n, -(ℓ ^ 2 / 2) ≤ 2 * e (t + 1) ^ 2 - 2 * ℓ * e (t + 1) := by
    intro t _
    nlinarith [sq_nonneg (e (t + 1) - ℓ / 2)]
  have hsum := Finset.sum_le_sum hsq
  rw [Finset.sum_const, Finset.card_range, nsmul_eq_mul] at hsum
  have hexp : ∑ t ∈ range n, (2 * e (t + 1) ^ 2 + ℓ * (τ t - e (t + 1) - e t))
      = ∑ t ∈ range n, (2 * e (t + 1) ^ 2 - 2 * ℓ * e (t + 1)) + ℓ * ∑ t ∈ range n, τ t
        + ℓ * (∑ t ∈ range n, e (t + 1) - ∑ t ∈ range n, e t) := by
    rw [mul_sub, Finset.mul_sum, Finset.mul_sum, Finset.mul_sum, ← Finset.sum_add_distrib,
      ← Finset.sum_sub_distrib, ← Finset.sum_add_distrib]
    apply Finset.sum_congr rfl
    intro t _
    ring
  rw [hexp]
  have h3 := mul_nonneg hℓ (sub_nonneg.mpr hshift)
  linarith

/-- Dynamic Huber function `H_c(T) = max_{0 ≤ ℓ ≤ c} [ℓ T − ℓ²/2]`. -/
noncomputable def huberDyn (c T : ℝ) : ℝ := if T ≤ c then T ^ 2 / 2 else c * T - c ^ 2 / 2

variable {α : Type*} [Fintype α]

/-- **Theorem 2.9 (d), pathwise, parametric form.** For every `0 ≤ ℓ ≤ c`,
`ℓ ∑ TV(π_{t+1}, π_t) − n ℓ²/2 ≤ ∑ [D(π_{t+1} ‖ b_{t+1}) + c · TV(b_{t+1}, b_t)]`. -/
theorem path_pinsker_huber {π b : ℕ → α → ℝ} (hπ : ∀ t, IsLaw (π t)) (hb : ∀ t, IsLaw (b t))
    (hbpos : ∀ t a, 0 < b t a) (h0 : b 0 = π 0) {c ℓ : ℝ} (hℓ0 : 0 ≤ ℓ) (hℓc : ℓ ≤ c) (n : ℕ) :
    ℓ * ∑ t ∈ range n, tv (π (t + 1)) (π t) - n * (ℓ ^ 2 / 2)
      ≤ ∑ t ∈ range n, (kl (π (t + 1)) (b (t + 1)) + c * tv (b (t + 1)) (b t)) := by
  have he : ∀ t, 0 ≤ tv (π t) (b t) := fun t => tv_nonneg _ _
  have he0 : tv (π 0) (b 0) = 0 := by
    rw [h0]
    exact tv_self _
  have halg := path_huber_algebra (e := fun t => tv (π t) (b t)) (τ := fun t => tv (π (t + 1)) (π t))
    he he0 hℓ0 n
  refine le_trans halg (Finset.sum_le_sum ?_)
  intro t _
  have hpin := pinsker (hπ (t + 1)) (hb (t + 1)) (hbpos (t + 1))
  have htri1 := tv_triangle (π (t + 1)) (b (t + 1)) (π t)
  have htri2 := tv_triangle (b (t + 1)) (b t) (π t)
  have hcomm : tv (b t) (π t) = tv (π t) (b t) := tv_comm _ _
  have hmove := tv_nonneg (b (t + 1)) (b t)
  have h1 : ℓ * (tv (π (t + 1)) (π t) - tv (π (t + 1)) (b (t + 1)) - tv (π t) (b t))
      ≤ ℓ * tv (b (t + 1)) (b t) :=
    mul_le_mul_of_nonneg_left (by linarith) hℓ0
  have h2 : ℓ * tv (b (t + 1)) (b t) ≤ c * tv (b (t + 1)) (b t) := mul_le_mul_of_nonneg_right hℓc hmove
  show 2 * tv (π (t + 1)) (b (t + 1)) ^ 2
      + ℓ * (tv (π (t + 1)) (π t) - tv (π (t + 1)) (b (t + 1)) - tv (π t) (b t)) ≤ _
  linarith

/-- **Theorem 2.9 (d), pathwise.** The cumulative loss relative to the frictionless Kelly bettor is at least
`n · H_c(T̄)`, `T̄` = average turnover of the Kelly bets. -/
theorem path_pinsker_huber_avg {π b : ℕ → α → ℝ} (hπ : ∀ t, IsLaw (π t)) (hb : ∀ t, IsLaw (b t))
    (hbpos : ∀ t a, 0 < b t a) (h0 : b 0 = π 0) {c : ℝ} (hc : 0 ≤ c) (n : ℕ) :
    n * huberDyn c ((∑ t ∈ range n, tv (π (t + 1)) (π t)) / n)
      ≤ ∑ t ∈ range n, (kl (π (t + 1)) (b (t + 1)) + c * tv (b (t + 1)) (b t)) := by
  rcases Nat.eq_zero_or_pos n with hn | hn
  · subst hn
    simp
  · have hn' : (0 : ℝ) < n := Nat.cast_pos.mpr hn
    obtain ⟨S, hS⟩ : ∃ S, S = ∑ t ∈ range n, tv (π (t + 1)) (π t) := ⟨_, rfl⟩
    have hS0 : 0 ≤ S := by
      rw [hS]
      exact Finset.sum_nonneg (fun t _ => tv_nonneg _ _)
    rw [← hS]
    unfold huberDyn
    split_ifs with h
    · have hmain := path_pinsker_huber hπ hb hbpos h0 (c := c) (ℓ := S / n) (div_nonneg hS0 hn'.le) h n
      rw [← hS] at hmain
      have e : S / n * S - n * ((S / n) ^ 2 / 2) = n * ((S / n) ^ 2 / 2) := by
        field_simp
        ring
      linarith
    · have hmain := path_pinsker_huber hπ hb hbpos h0 (c := c) (ℓ := c) hc (le_refl c) n
      rw [← hS] at hmain
      have e : c * S - n * (c ^ 2 / 2) = n * (c * (S / n) - c ^ 2 / 2) := by
        field_simp
      linarith

end Ceiling
