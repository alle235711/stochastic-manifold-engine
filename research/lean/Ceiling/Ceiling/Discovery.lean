/-
Ceiling/Discovery.lean — the discovery frontier, finite core
(docs/research/DISCOVERY_FRONTIER.md §2–§4).

Setting. `Ω` is the finite set of outcomes of the whole data set. `q` is the null law ("no edge"), strictly
positive. A strategy is represented by its wealth ratio against the benchmark, `R : Ω → ℝ`, strictly positive,
with `∑ q R ≤ 1` (the benchmark is the numéraire under the null: costs can only lower `R`). Hypotheses `P k`
(`k` in a finite type `K`) with prior weights `w`; `mix w P` is the mixture.

    growth_le_kl                 E_p log R ≤ D(p ‖ q)                                   (Thm 2.1 a)
    kl_mix_identity              ∑ w_k D(P_k ‖ q) = D(M ‖ q) + ∑ w_k D(P_k ‖ M)          (Thm 2.1 b, identity)
    learner_growth_le            ∑ w_k E_k log R ≤ ∑ w_k D(P_k ‖ q) − ∑ w_k D(P_k ‖ M)  (Thm 2.1 b)
    learnable_ge, _uniform       D(M ‖ q) ≥ ∑ w_k D(P_k ‖ q) − H(w)   (≥ G − log K)     (Thm 3.1, left)
    needle_upper_core            conditional Jensen over the other candidates          (Thm 3.1, right: core)
    test_error_ge_one_sub_tv     q(A) + p(Aᶜ) ≥ 1 − TV(p, q)                            (Thm 2.3)
    test_error_ge_pinsker        … ≥ 1 − √(D/2)
    bretagnolle_huber            1 − TV(p, q) ≥ ½ exp(−D(p ‖ q))
    test_error_ge_exp            q(A) + p(Aᶜ) ≥ ½ exp(−D(p ‖ q))
    kl_ge_binary_test            D(p ‖ q) ≥ d(p(A) ‖ q(A)) for every rejection region    (Thm 2.3 c)
    null_prob_le_of_lr_ge        q(likelihood ratio ≥ a) ≤ 1/a                          (Thm 4.4, one-shot Ville)
    discovery_frontier           growth ceiling + test bound + compensation identity in one theorem
    needle_threshold             no candidate is traded before L ≥ K e^d                (Thm 4.5 ii, algebra)
    soft_threshold_bound, no_trade_in_dead_zone, learner rates, bayes_consistency       (Thm 4.2, algebra)

Not formalised here: the Gaussian bounds of Cor. 3.2, the Green-function integrals of Thm 4.3, the first-passage
laws of Thm 4.4, §5–§7 (on paper, with numerical checks in backend/tests/test_frontier_*.py).
-/
import Ceiling.Pinsker
import Mathlib.Analysis.SpecialFunctions.Exp
import Mathlib.Analysis.SpecialFunctions.Sqrt
import Mathlib.Analysis.SpecialFunctions.Pow.Real

namespace Ceiling

open Finset

variable {Ω : Type*} [Fintype Ω]

/-! ### Jensen for the logarithm on a finite law -/

/-- A law gives positive weight to some point. -/
theorem IsLaw.exists_pos {r : Ω → ℝ} (hr : IsLaw r) : ∃ ω, 0 < r ω := by
  by_contra h
  have h' : ∀ ω, r ω ≤ 0 := fun ω => not_lt.mp (fun hpos => h ⟨ω, hpos⟩)
  have hz : ∀ ω ∈ (Finset.univ : Finset Ω), r ω = 0 := fun ω _ => le_antisymm (h' ω) (hr.nonneg ω)
  have : ∑ ω, r ω = 0 := Finset.sum_eq_zero hz
  rw [hr.sum_one] at this
  exact one_ne_zero this

/-- Jensen's inequality for `log` and a finite law: `∑ r log f ≤ log (∑ r f)`. -/
theorem sum_mul_log_le_log_sum {r f : Ω → ℝ} (hr : IsLaw r) (hf : ∀ ω, 0 < f ω) :
    ∑ ω, r ω * Real.log (f ω) ≤ Real.log (∑ ω, r ω * f ω) := by
  obtain ⟨ω0, hω0⟩ := hr.exists_pos
  have hSpos : 0 < ∑ ω, r ω * f ω :=
    Finset.sum_pos' (fun ω _ => mul_nonneg (hr.nonneg ω) (hf ω).le)
      ⟨ω0, Finset.mem_univ _, mul_pos hω0 (hf ω0)⟩
  set S := ∑ ω, r ω * f ω with hS
  have key : ∀ ω ∈ (Finset.univ : Finset Ω),
      r ω * Real.log (f ω) ≤ r ω * Real.log S + (r ω * f ω / S - r ω) := by
    intro ω _
    have h1 : Real.log (f ω / S) ≤ f ω / S - 1 := Real.log_le_sub_one_of_pos (div_pos (hf ω) hSpos)
    rw [Real.log_div (hf ω).ne' hSpos.ne'] at h1
    have h2 := mul_le_mul_of_nonneg_left h1 (hr.nonneg ω)
    have h3 : r ω * (f ω / S - 1) = r ω * f ω / S - r ω := by ring
    rw [h3] at h2
    linarith
  have hsum := Finset.sum_le_sum key
  rw [Finset.sum_add_distrib, Finset.sum_sub_distrib, ← Finset.sum_mul, ← Finset.sum_div, hr.sum_one, ← hS,
    div_self hSpos.ne'] at hsum
  linarith

/-! ### Growth is bounded by the evidence (Thm 2.1) -/

/-- **No strategy grows faster than the evidence against the null.** If the wealth ratio `R` against the benchmark
has `E_q R ≤ 1` (the benchmark is the numéraire under the null `q`), then under any law `p` its expected
log-growth is at most `D(p ‖ q)`. -/
theorem growth_le_kl {p q R : Ω → ℝ} (hp : IsLaw p) (hq : ∀ ω, 0 < q ω) (hR : ∀ ω, 0 < R ω)
    (hsuper : ∑ ω, q ω * R ω ≤ 1) :
    ∑ ω, p ω * Real.log (R ω) ≤ kl p q := by
  have h0 : 0 ≤ kl p (fun ω => q ω * R ω) := kl_nonneg hp (fun ω => mul_pos (hq ω) (hR ω)) hsuper
  have hsplit : kl p (fun ω => q ω * R ω) = kl p q - ∑ ω, p ω * Real.log (R ω) := by
    unfold kl
    rw [← Finset.sum_sub_distrib]
    apply Finset.sum_congr rfl
    intro ω _
    rcases (hp.nonneg ω).eq_or_lt with h | h
    · rw [← h]
      simp
    · rw [← div_div, Real.log_div (div_pos h (hq ω)).ne' (hR ω).ne']
      ring
  linarith

variable {K : Type*} [Fintype K]

/-- The mixture of the hypotheses `P k` with prior weights `w k`. -/
def mix (w : K → ℝ) (P : K → Ω → ℝ) : Ω → ℝ := fun ω => ∑ k, w k * P k ω

theorem mix_isLaw {w : K → ℝ} {P : K → Ω → ℝ} (hw : IsLaw w) (hP : ∀ k, IsLaw (P k)) : IsLaw (mix w P) where
  nonneg ω := Finset.sum_nonneg (fun k _ => mul_nonneg (hw.nonneg k) ((hP k).nonneg ω))
  sum_one := by
    unfold mix
    rw [Finset.sum_comm]
    have : ∀ k ∈ (Finset.univ : Finset K), ∑ ω, w k * P k ω = w k := fun k _ => by
      rw [← Finset.mul_sum, (hP k).sum_one, mul_one]
    rw [Finset.sum_congr rfl this, hw.sum_one]

theorem weight_mul_le_mix {w : K → ℝ} {P : K → Ω → ℝ} (hw : IsLaw w) (hP : ∀ k, IsLaw (P k)) (k : K) (ω : Ω) :
    w k * P k ω ≤ mix w P ω :=
  Finset.single_le_sum (f := fun j => w j * P j ω)
    (fun j _ => mul_nonneg (hw.nonneg j) ((hP j).nonneg ω)) (Finset.mem_univ k)

/-- **Compensation identity**: mean oracle information = learnable information + identification information,
`∑ w_k D(P_k ‖ q) = D(M ‖ q) + ∑ w_k D(P_k ‖ M)`. -/
theorem kl_mix_identity {w : K → ℝ} {P : K → Ω → ℝ} {q : Ω → ℝ} (hw : IsLaw w) (hP : ∀ k, IsLaw (P k))
    (hq : ∀ ω, 0 < q ω) :
    ∑ k, w k * kl (P k) q = kl (mix w P) q + ∑ k, w k * kl (P k) (mix w P) := by
  have point : ∀ k ω, w k * (P k ω * Real.log (P k ω / q ω)) =
      w k * (P k ω * Real.log (P k ω / mix w P ω)) + (w k * P k ω) * Real.log (mix w P ω / q ω) := by
    intro k ω
    rcases (hw.nonneg k).eq_or_lt with hk | hk
    · rw [← hk]
      simp
    rcases ((hP k).nonneg ω).eq_or_lt with hpk | hpk
    · rw [← hpk]
      simp
    have hM : 0 < mix w P ω := lt_of_lt_of_le (mul_pos hk hpk) (weight_mul_le_mix hw hP k ω)
    have e : P k ω / q ω = (P k ω / mix w P ω) * (mix w P ω / q ω) := by
      field_simp
    rw [e, Real.log_mul (div_pos hpk hM).ne' (div_pos hM (hq ω)).ne']
    ring
  have hL : ∑ k, w k * kl (P k) q = ∑ k, ∑ ω, w k * (P k ω * Real.log (P k ω / q ω)) := by
    apply Finset.sum_congr rfl
    intro k _
    unfold kl
    rw [Finset.mul_sum]
  have hR : ∑ k, w k * kl (P k) (mix w P) = ∑ k, ∑ ω, w k * (P k ω * Real.log (P k ω / mix w P ω)) := by
    apply Finset.sum_congr rfl
    intro k _
    unfold kl
    rw [Finset.mul_sum]
  have hMq : kl (mix w P) q = ∑ k, ∑ ω, (w k * P k ω) * Real.log (mix w P ω / q ω) := by
    rw [Finset.sum_comm]
    unfold kl
    apply Finset.sum_congr rfl
    intro ω _
    rw [← Finset.sum_mul]
    rfl
  rw [hL, hR, hMq, ← Finset.sum_add_distrib]
  apply Finset.sum_congr rfl
  intro k _
  rw [← Finset.sum_add_distrib]
  apply Finset.sum_congr rfl
  intro ω _
  rw [point k ω]
  ring

/-- **The learner's ceiling.** Whatever the strategy (wealth ratio `R` with `E_q R ≤ 1`), its prior-averaged
expected log-growth is at most the learnable information `D(M ‖ q)`. -/
theorem learner_growth_le_kl_mix {w : K → ℝ} {P : K → Ω → ℝ} {q R : Ω → ℝ} (hw : IsLaw w)
    (hP : ∀ k, IsLaw (P k)) (hq : ∀ ω, 0 < q ω) (hR : ∀ ω, 0 < R ω) (hsuper : ∑ ω, q ω * R ω ≤ 1) :
    ∑ k, w k * ∑ ω, P k ω * Real.log (R ω) ≤ kl (mix w P) q := by
  have h := growth_le_kl (mix_isLaw hw hP) hq hR hsuper
  have e : ∑ k, w k * ∑ ω, P k ω * Real.log (R ω) = ∑ ω, mix w P ω * Real.log (R ω) := by
    have e1 : ∀ k ∈ (Finset.univ : Finset K),
        w k * ∑ ω, P k ω * Real.log (R ω) = ∑ ω, w k * P k ω * Real.log (R ω) := fun k _ => by
      rw [Finset.mul_sum]
      exact Finset.sum_congr rfl (fun ω _ => by ring)
    rw [Finset.sum_congr rfl e1, Finset.sum_comm]
    apply Finset.sum_congr rfl
    intro ω _
    rw [← Finset.sum_mul]
    rfl
  rw [e]
  exact h

/-- The same ceiling in the form "oracle information minus identification information". -/
theorem learner_growth_le {w : K → ℝ} {P : K → Ω → ℝ} {q R : Ω → ℝ} (hw : IsLaw w) (hP : ∀ k, IsLaw (P k))
    (hq : ∀ ω, 0 < q ω) (hR : ∀ ω, 0 < R ω) (hsuper : ∑ ω, q ω * R ω ≤ 1) :
    ∑ k, w k * ∑ ω, P k ω * Real.log (R ω) ≤
      ∑ k, w k * kl (P k) q - ∑ k, w k * kl (P k) (mix w P) := by
  have h1 := learner_growth_le_kl_mix hw hP hq hR hsuper
  have h2 := kl_mix_identity hw hP hq
  linarith

/-! ### One real edge among `K` candidates: the left side of Thm 3.1 -/

/-- Identifying hypothesis `k` costs at most `log (1 / w k)` nats. -/
theorem kl_le_log_inv_weight {w : K → ℝ} {P : K → Ω → ℝ} (hw : IsLaw w) (hP : ∀ k, IsLaw (P k)) (k : K)
    (hk : 0 < w k) : kl (P k) (mix w P) ≤ Real.log (1 / w k) := by
  have point : ∀ ω ∈ (Finset.univ : Finset Ω),
      P k ω * Real.log (P k ω / mix w P ω) ≤ P k ω * Real.log (1 / w k) := by
    intro ω _
    rcases ((hP k).nonneg ω).eq_or_lt with hpk | hpk
    · rw [← hpk]
      simp
    · have hle := weight_mul_le_mix hw hP k ω
      have hM : 0 < mix w P ω := lt_of_lt_of_le (mul_pos hk hpk) hle
      have hratio : P k ω / mix w P ω ≤ 1 / w k := by
        rw [div_le_div_iff₀ hM hk]
        linarith
      exact mul_le_mul_of_nonneg_left (Real.log_le_log (div_pos hpk hM) hratio) hpk.le
  have h := Finset.sum_le_sum point
  rw [← Finset.sum_mul, (hP k).sum_one, one_mul] at h
  exact h

/-- The learnable information is at least the mean oracle information minus the entropy of the prior. -/
theorem learnable_ge {w : K → ℝ} {P : K → Ω → ℝ} {q : Ω → ℝ} (hw : IsLaw w) (hP : ∀ k, IsLaw (P k))
    (hq : ∀ ω, 0 < q ω) (hwpos : ∀ k, 0 < w k) :
    ∑ k, w k * kl (P k) q - ∑ k, w k * Real.log (1 / w k) ≤ kl (mix w P) q := by
  have h := kl_mix_identity hw hP hq
  have hb : ∑ k, w k * kl (P k) (mix w P) ≤ ∑ k, w k * Real.log (1 / w k) :=
    Finset.sum_le_sum (fun k _ => mul_le_mul_of_nonneg_left (kl_le_log_inv_weight hw hP k (hwpos k)) (hwpos k).le)
  linarith

/-- **Uniform prior on `K` candidates**: `D(M ‖ q) ≥ (mean oracle information) − log K`. -/
theorem learnable_ge_uniform {w : K → ℝ} {P : K → Ω → ℝ} {q : Ω → ℝ} (hw : IsLaw w) (hP : ∀ k, IsLaw (P k))
    (hq : ∀ ω, 0 < q ω) (hunif : ∀ k, w k = 1 / (Fintype.card K : ℝ)) :
    ∑ k, w k * kl (P k) q - Real.log (Fintype.card K) ≤ kl (mix w P) q := by
  obtain ⟨k0, hk0⟩ := hw.exists_pos
  have hcard : (0 : ℝ) < Fintype.card K := by
    have : 0 < Fintype.card K := Fintype.card_pos_iff.mpr ⟨k0⟩
    exact_mod_cast this
  have hwpos : ∀ k, 0 < w k := fun k => by
    rw [hunif k]
    positivity
  have h := learnable_ge hw hP hq hwpos
  have hent : ∑ k, w k * Real.log (1 / w k) = Real.log (Fintype.card K) := by
    have e : ∀ k ∈ (Finset.univ : Finset K),
        w k * Real.log (1 / w k) = 1 / (Fintype.card K : ℝ) * Real.log (Fintype.card K) := fun k _ => by
      rw [hunif k, one_div_one_div]
    rw [Finset.sum_congr rfl e, Finset.sum_const, Finset.card_univ, nsmul_eq_mul]
    field_simp
  rw [hent] at h
  exact h

/-! ### The right side of Thm 3.1: conditional Jensen over the other candidates -/

/-- **Core of the needle upper bound.** The data split into the true candidate's coordinate `a` (law `p`) and the
other candidates' coordinates `b` (law `r`, independent of `a` under the truth). If the mixture likelihood ratio is
`u a + v b` (`u a` = own likelihood ratio over `K`, `v b` = average of the others'), then
`E log (u + v) ≤ E_a log (u a + E_b v)`: the others can be replaced by their mean. With `E_b v = 1 − 1/K` this is
`D ≤ E log (1 − 1/K + L_J / K)`. -/
theorem needle_upper_core {A B : Type*} [Fintype A] [Fintype B] {p u : A → ℝ} {r v : B → ℝ}
    (hp : IsLaw p) (hr : IsLaw r) (hu : ∀ a, 0 ≤ u a) (hv : ∀ b, 0 < v b) :
    ∑ a, ∑ b, p a * r b * Real.log (u a + v b) ≤ ∑ a, p a * Real.log (u a + ∑ b, r b * v b) := by
  apply Finset.sum_le_sum
  intro a _
  have hj := sum_mul_log_le_log_sum hr (f := fun b => u a + v b)
    (fun b => add_pos_of_nonneg_of_pos (hu a) (hv b))
  have e1 : ∑ b, r b * (u a + v b) = u a + ∑ b, r b * v b := by
    have : ∀ b ∈ (Finset.univ : Finset B), r b * (u a + v b) = r b * u a + r b * v b := fun b _ => by ring
    rw [Finset.sum_congr rfl this, Finset.sum_add_distrib, ← Finset.sum_mul, hr.sum_one, one_mul]
  rw [e1] at hj
  have e2 : ∑ b, p a * r b * Real.log (u a + v b) = p a * ∑ b, r b * Real.log (u a + v b) := by
    rw [Finset.mul_sum]
    exact Finset.sum_congr rfl (fun b _ => by ring)
  rw [e2]
  exact mul_le_mul_of_nonneg_left hj (hp.nonneg a)

/-! ### No test beats the evidence (Thm 2.3) -/

/-- For a test with rejection region `A`: type-I error under `q` plus type-II error under `p` is at least
`1 − TV(p, q)`. -/
theorem test_error_ge_one_sub_tv [DecidableEq Ω] {p q : Ω → ℝ} (hp : IsLaw p) (hq : IsLaw q) (A : Finset Ω) :
    1 - tv p q ≤ ∑ ω ∈ A, q ω + ∑ ω ∈ Aᶜ, p ω := by
  have hpA : ∑ ω ∈ A, p ω + ∑ ω ∈ Aᶜ, p ω = 1 := by
    rw [Finset.sum_add_sum_compl, hp.sum_one]
  have hqA : ∑ ω ∈ A, q ω + ∑ ω ∈ Aᶜ, q ω = 1 := by
    rw [Finset.sum_add_sum_compl, hq.sum_one]
  have habs : ∑ ω ∈ A, |p ω - q ω| + ∑ ω ∈ Aᶜ, |p ω - q ω| = ∑ ω, |p ω - q ω| :=
    Finset.sum_add_sum_compl A _
  have h1 : ∑ ω ∈ A, (p ω - q ω) ≤ ∑ ω ∈ A, |p ω - q ω| :=
    Finset.sum_le_sum (fun ω _ => le_abs_self _)
  have h2 : ∑ ω ∈ Aᶜ, (q ω - p ω) ≤ ∑ ω ∈ Aᶜ, |p ω - q ω| :=
    Finset.sum_le_sum (fun ω _ => by
      rw [abs_sub_comm]
      exact le_abs_self _)
  rw [Finset.sum_sub_distrib] at h1 h2
  unfold tv
  linarith

/-- Pinsker form: type-I + type-II error `≥ 1 − √(D(p ‖ q) / 2)`. -/
theorem test_error_ge_pinsker [DecidableEq Ω] {p q : Ω → ℝ} (hp : IsLaw p) (hq : IsLaw q)
    (hqpos : ∀ ω, 0 < q ω) (A : Finset Ω) :
    1 - Real.sqrt (kl p q / 2) ≤ ∑ ω ∈ A, q ω + ∑ ω ∈ Aᶜ, p ω := by
  have h := test_error_ge_one_sub_tv hp hq A
  have hpin := pinsker hp hq hqpos
  have htv : tv p q ≤ Real.sqrt (kl p q / 2) := by
    have hsq : tv p q ^ 2 ≤ kl p q / 2 := by linarith
    calc tv p q = Real.sqrt (tv p q ^ 2) := (Real.sqrt_sq (tv_nonneg p q)).symm
      _ ≤ Real.sqrt (kl p q / 2) := Real.sqrt_le_sqrt hsq
  linarith

/-- `∑ min(p, q) = 1 − TV(p, q)` and `∑ max(p, q) = 1 + TV(p, q)`. -/
theorem sum_min_max {p q : Ω → ℝ} (hp : IsLaw p) (hq : IsLaw q) :
    ∑ ω, min (p ω) (q ω) = 1 - tv p q ∧ ∑ ω, max (p ω) (q ω) = 1 + tv p q := by
  have hadd : ∑ ω, min (p ω) (q ω) + ∑ ω, max (p ω) (q ω) = 2 := by
    rw [← Finset.sum_add_distrib]
    have : ∀ ω ∈ (Finset.univ : Finset Ω), min (p ω) (q ω) + max (p ω) (q ω) = p ω + q ω :=
      fun ω _ => min_add_max _ _
    rw [Finset.sum_congr rfl this, Finset.sum_add_distrib, hp.sum_one, hq.sum_one]
    norm_num
  have hsub : ∑ ω, max (p ω) (q ω) - ∑ ω, min (p ω) (q ω) = ∑ ω, |p ω - q ω| := by
    rw [← Finset.sum_sub_distrib]
    exact Finset.sum_congr rfl (fun ω _ => by rw [max_sub_min_eq_abs, abs_sub_comm])
  unfold tv
  constructor <;> linarith

/-- **Bretagnolle–Huber**: `1 − TV(p, q) ≥ ½ exp(−D(p ‖ q))`. -/
theorem bretagnolle_huber {p q : Ω → ℝ} (hp : IsLaw p) (hq : IsLaw q) (hqpos : ∀ ω, 0 < q ω) :
    (1 / 2) * Real.exp (-(kl p q)) ≤ 1 - tv p q := by
  classical
  -- Bhattacharyya coefficient
  set BC := ∑ ω, Real.sqrt (p ω) * Real.sqrt (q ω) with hBC
  -- (a) Jensen: exp(−D/2) ≤ BC
  let f : Ω → ℝ := fun ω => if 0 < p ω then Real.sqrt (q ω) / Real.sqrt (p ω) else 1
  have hf : ∀ ω, 0 < f ω := by
    intro ω
    by_cases h : 0 < p ω
    · simp only [f, h, ↓reduceIte]
      exact div_pos (Real.sqrt_pos.mpr (hqpos ω)) (Real.sqrt_pos.mpr h)
    · simp only [f, h, ↓reduceIte]
      exact one_pos
  have hj := sum_mul_log_le_log_sum hp hf
  have e1 : ∑ ω, p ω * f ω = BC := by
    apply Finset.sum_congr rfl
    intro ω _
    by_cases h : 0 < p ω
    · simp only [f, h, ↓reduceIte]
      have hs : Real.sqrt (p ω) * Real.sqrt (p ω) = p ω := Real.mul_self_sqrt h.le
      have hne : Real.sqrt (p ω) ≠ 0 := (Real.sqrt_pos.mpr h).ne'
      calc p ω * (Real.sqrt (q ω) / Real.sqrt (p ω))
          = (Real.sqrt (p ω) * Real.sqrt (p ω)) * (Real.sqrt (q ω) / Real.sqrt (p ω)) := by rw [hs]
        _ = Real.sqrt (p ω) * Real.sqrt (q ω) := by field_simp
    · have h0 : p ω = 0 := le_antisymm (not_lt.mp h) (hp.nonneg ω)
      simp [h0]
  have e2 : ∑ ω, p ω * Real.log (f ω) = -(kl p q) / 2 := by
    unfold kl
    rw [neg_div, Finset.sum_div, ← Finset.sum_neg_distrib]
    apply Finset.sum_congr rfl
    intro ω _
    by_cases h : 0 < p ω
    · simp only [f, h, ↓reduceIte]
      rw [Real.log_div (Real.sqrt_pos.mpr (hqpos ω)).ne' (Real.sqrt_pos.mpr h).ne',
        Real.log_sqrt (hqpos ω).le, Real.log_sqrt h.le, Real.log_div h.ne' (hqpos ω).ne']
      ring
    · have h0 : p ω = 0 := le_antisymm (not_lt.mp h) (hp.nonneg ω)
      simp [h0]
  rw [e1, e2] at hj
  have hBCpos : 0 < BC := by
    obtain ⟨ω0, hω0⟩ := hp.exists_pos
    exact Finset.sum_pos' (fun ω _ => mul_nonneg (Real.sqrt_nonneg _) (Real.sqrt_nonneg _))
      ⟨ω0, Finset.mem_univ _, mul_pos (Real.sqrt_pos.mpr hω0) (Real.sqrt_pos.mpr (hqpos ω0))⟩
  have hexp : Real.exp (-(kl p q) / 2) ≤ BC := by
    have := Real.exp_le_exp.mpr hj
    rwa [Real.exp_log hBCpos] at this
  -- (b) Cauchy–Schwarz: BC² ≤ (∑ min)(∑ max)
  have hcs : BC ^ 2 ≤ (∑ ω, min (p ω) (q ω)) * (∑ ω, max (p ω) (q ω)) := by
    have hterm : ∀ ω ∈ (Finset.univ : Finset Ω), Real.sqrt (p ω) * Real.sqrt (q ω) =
        Real.sqrt (min (p ω) (q ω)) * Real.sqrt (max (p ω) (q ω)) := by
      intro ω _
      rcases le_total (p ω) (q ω) with h | h
      · rw [min_eq_left h, max_eq_right h]
      · rw [min_eq_right h, max_eq_left h, mul_comm]
    have hBC' : BC = ∑ ω, Real.sqrt (min (p ω) (q ω)) * Real.sqrt (max (p ω) (q ω)) :=
      Finset.sum_congr rfl hterm
    have hcs0 := Finset.sum_mul_sq_le_sq_mul_sq (Finset.univ : Finset Ω)
      (fun ω => Real.sqrt (min (p ω) (q ω))) (fun ω => Real.sqrt (max (p ω) (q ω)))
    have hmin : ∀ ω ∈ (Finset.univ : Finset Ω), Real.sqrt (min (p ω) (q ω)) ^ 2 = min (p ω) (q ω) :=
      fun ω _ => Real.sq_sqrt (le_min (hp.nonneg ω) (hq.nonneg ω))
    have hmax : ∀ ω ∈ (Finset.univ : Finset Ω), Real.sqrt (max (p ω) (q ω)) ^ 2 = max (p ω) (q ω) :=
      fun ω _ => Real.sq_sqrt (le_trans (hp.nonneg ω) (le_max_left _ _))
    rw [Finset.sum_congr rfl hmin, Finset.sum_congr rfl hmax, ← hBC'] at hcs0
    exact hcs0
  -- (c) put together
  obtain ⟨hmin, hmax⟩ := sum_min_max hp hq
  rw [hmin, hmax] at hcs
  have htv0 : 0 ≤ tv p q := tv_nonneg p q
  have htv1 : 0 ≤ 1 - tv p q := by
    rw [← hmin]
    exact Finset.sum_nonneg (fun ω _ => le_min (hp.nonneg ω) (hq.nonneg ω))
  have hsq : Real.exp (-(kl p q)) = Real.exp (-(kl p q) / 2) ^ 2 := by
    rw [← Real.exp_nat_mul]
    congr 1
    push_cast
    ring
  have hle : Real.exp (-(kl p q) / 2) ^ 2 ≤ BC ^ 2 :=
    pow_le_pow_left₀ (Real.exp_pos _).le hexp 2
  nlinarith [hle, hcs, htv0, htv1, mul_nonneg htv0 htv1]

/-- **No test beats the evidence**: type-I error under the null `q` plus type-II error under `p` is at least
`½ exp(−D(p ‖ q))`, for every rejection region. With `p` the mixture of the candidate edges, `D` is the learnable
information that also bounds every learner's growth (`learner_growth_le_kl_mix`). -/
theorem test_error_ge_exp [DecidableEq Ω] {p q : Ω → ℝ} (hp : IsLaw p) (hq : IsLaw q) (hqpos : ∀ ω, 0 < q ω)
    (A : Finset Ω) :
    (1 / 2) * Real.exp (-(kl p q)) ≤ ∑ ω ∈ A, q ω + ∑ ω ∈ Aᶜ, p ω :=
  le_trans (bretagnolle_huber hp hq hqpos) (test_error_ge_one_sub_tv hp hq A)

/-- **Evidence needed by a test** (data processing on the two-cell partition `{A, Aᶜ}`): for every rejection
region `A`, `D(p ‖ q) ≥ p(A) log (p(A)/q(A)) + p(Aᶜ) log (p(Aᶜ)/q(Aᶜ))`. With `p(A) = 1 − β` (power) and
`q(A) = α` (size) the right side is the binary divergence `d(1 − β ‖ α)`. -/
theorem kl_ge_binary_test [DecidableEq Ω] {p q : Ω → ℝ} (hp : IsLaw p) (hq : ∀ ω, 0 < q ω) (A : Finset Ω) :
    (∑ ω ∈ A, p ω) * Real.log ((∑ ω ∈ A, p ω) / (∑ ω ∈ A, q ω)) +
      (∑ ω ∈ Aᶜ, p ω) * Real.log ((∑ ω ∈ Aᶜ, p ω) / (∑ ω ∈ Aᶜ, q ω)) ≤ kl p q := by
  have h1 := log_sum_inequality A (p := p) (q := q) (fun a _ => hp.nonneg a) (fun a _ => hq a)
  have h2 := log_sum_inequality Aᶜ (p := p) (q := q) (fun a _ => hp.nonneg a) (fun a _ => hq a)
  have hsplit : kl p q = ∑ ω ∈ A, p ω * Real.log (p ω / q ω) + ∑ ω ∈ Aᶜ, p ω * Real.log (p ω / q ω) := by
    unfold kl
    exact (Finset.sum_add_sum_compl A _).symm
  linarith

/-- **Type-I error of a likelihood-ratio threshold** (Markov; the one-shot form of Ville's inequality): on any
event where the likelihood ratio `p/q` is at least `a > 0`, the null probability is at most `1/a`. -/
theorem null_prob_le_of_lr_ge {p q : Ω → ℝ} (hp : IsLaw p) {a : ℝ} (ha : 0 < a) (A : Finset Ω)
    (hA : ∀ ω ∈ A, a * q ω ≤ p ω) : ∑ ω ∈ A, q ω ≤ 1 / a := by
  have h1 : ∑ ω ∈ A, a * q ω ≤ ∑ ω ∈ A, p ω := Finset.sum_le_sum hA
  have h2 : ∑ ω ∈ A, p ω ≤ ∑ ω, p ω :=
    Finset.sum_le_sum_of_subset_of_nonneg (Finset.subset_univ A) (fun ω _ _ => hp.nonneg ω)
  rw [hp.sum_one] at h2
  rw [← Finset.mul_sum] at h1
  rw [le_div_iff₀ ha]
  linarith [mul_comm a (∑ ω ∈ A, q ω)]

/-- **The discovery frontier (finite form).** One number, the learnable information `D = D(M ‖ q)` of the mixture
`M` of the candidate edges against the null `q`:
1. bounds the prior-averaged expected log-growth of every strategy (any wealth ratio `R` with `E_q R ≤ 1`, costs
   included);
2. bounds from below the errors of every test: type-I under `q` plus type-II under `M` is at least `½ exp(−D)`;
3. equals the mean oracle information minus the identification information. -/
theorem discovery_frontier [DecidableEq Ω] {w : K → ℝ} {P : K → Ω → ℝ} {q R : Ω → ℝ} (hw : IsLaw w)
    (hP : ∀ k, IsLaw (P k)) (hq : IsLaw q) (hqpos : ∀ ω, 0 < q ω) (hR : ∀ ω, 0 < R ω)
    (hsuper : ∑ ω, q ω * R ω ≤ 1) (A : Finset Ω) :
    (∑ k, w k * ∑ ω, P k ω * Real.log (R ω) ≤ kl (mix w P) q) ∧
    ((1 / 2) * Real.exp (-(kl (mix w P) q)) ≤ ∑ ω ∈ A, q ω + ∑ ω ∈ Aᶜ, mix w P ω) ∧
    (kl (mix w P) q = ∑ k, w k * kl (P k) q - ∑ k, w k * kl (P k) (mix w P)) :=
  ⟨learner_growth_le_kl_mix hw hP hqpos hR hsuper,
    test_error_ge_exp (mix_isLaw hw hP) hq hqpos A,
    by have := kl_mix_identity hw hP hqpos; linarith⟩

/-! ### The learner with a cost per bet: algebra of Thm 4.2

Growth rate of a position `π` when the predictive mean is `m`, the cost per unit of leverage `c` and the variance
`s2` (quadratic regime): `π m − c |π| − π² s2 / 2`. In units of `θ²/σ²`, with posterior `w` and `κ = c/θ`. -/

/-- The soft threshold is optimal: no position earns more than `(|m| − c)⁺² / (2 s2)`. -/
theorem soft_threshold_bound {m c s2 : ℝ} (hs : 0 < s2) (π : ℝ) :
    π * m - c * |π| - π ^ 2 * s2 / 2 ≤ (max (|m| - c) 0) ^ 2 / (2 * s2) := by
  set a := max (|m| - c) 0 with ha
  have ha0 : 0 ≤ a := le_max_right _ _
  have ha1 : |m| - c ≤ a := le_max_left _ _
  have h1 : π * m ≤ |π| * |m| := by
    rw [← abs_mul]
    exact le_abs_self _
  have h2 := mul_le_mul_of_nonneg_left ha1 (abs_nonneg π)
  have hX : π * m - c * |π| ≤ |π| * a := by nlinarith
  have h3 : π ^ 2 = |π| ^ 2 := (sq_abs π).symm
  rw [le_div_iff₀ (by positivity : (0 : ℝ) < 2 * s2), h3]
  have h4 := mul_le_mul_of_nonneg_right hX (by positivity : (0 : ℝ) ≤ 2 * s2)
  nlinarith [sq_nonneg (|π| * s2 - a), h4]

/-- **Dead zone**: while the predictive mean is inside the cost band, every position loses. -/
theorem no_trade_in_dead_zone {m c s2 : ℝ} (hs : 0 ≤ s2) (h : |m| ≤ c) (π : ℝ) :
    π * m - c * |π| - π ^ 2 * s2 / 2 ≤ 0 := by
  have h1 : π * m ≤ |π| * |m| := by
    rw [← abs_mul]
    exact le_abs_self _
  nlinarith [abs_nonneg π, sq_nonneg π, mul_le_mul_of_nonneg_left h (abs_nonneg π)]

/-- The threshold position attains the bound. -/
theorem soft_threshold_attained {m c s2 : ℝ} (hs : 0 < s2) (hm : c ≤ m) :
    ((m - c) / s2) * m - c * |(m - c) / s2| - ((m - c) / s2) ^ 2 * s2 / 2 = (m - c) ^ 2 / (2 * s2) := by
  have h0 : 0 ≤ (m - c) / s2 := div_nonneg (by linarith) hs.le
  rw [abs_of_nonneg h0]
  field_simp
  ring

/-- Growth rate of the optimal learner when the edge is real (units `θ²/(2σ²)`), posterior `w ≥ κ`. -/
theorem learner_rate_real (w κ : ℝ) :
    2 * ((w - κ) * 1 - κ * (w - κ) - (w - κ) ^ 2 / 2) = (w - κ) * (2 - κ - w) := by ring

/-- … and when it is not real: a loss. -/
theorem learner_rate_null (w κ : ℝ) :
    2 * ((w - κ) * 0 - κ * (w - κ) - (w - κ) ^ 2 / 2) = -((w - κ) * (w + κ)) := by ring

/-- **K candidates with a cost per bet (Thm 4.5 ii, algebra).** If the posterior weight of a candidate,
`(p0/K) L / (1 − p0 + (p0/K) S)` with `S ≥ L` the sum of all the likelihood ratios, is at least the cost ratio `κ`,
then its own likelihood ratio satisfies `L ≥ K · (κ/(1 − κ)) · ((1 − p0)/p0)` (division-free form): no candidate
is traded before its log-likelihood ratio reaches `log K + logit κ − logit p0`. -/
theorem needle_threshold {κ p0 Kc L S : ℝ} (hκ0 : 0 ≤ κ) (hp0 : 0 ≤ p0) (hK : 0 < Kc) (hLS : L ≤ S)
    (hpost : κ * (1 - p0 + p0 / Kc * S) ≤ p0 / Kc * L) :
    Kc * (κ * (1 - p0)) ≤ p0 * (1 - κ) * L := by
  have h0 : p0 / Kc * L ≤ p0 / Kc * S := mul_le_mul_of_nonneg_left hLS (div_nonneg hp0 hK.le)
  have h1 : κ * (p0 / Kc * L) ≤ κ * (p0 / Kc * S) := mul_le_mul_of_nonneg_left h0 hκ0
  have h2 : κ * (1 - p0) ≤ p0 / Kc * L * (1 - κ) := by nlinarith
  have h3 := mul_le_mul_of_nonneg_left h2 hK.le
  have h4 : Kc * (p0 / Kc * L * (1 - κ)) = p0 * (1 - κ) * L := by
    field_simp
  linarith

/-- The real-edge rate is the oracle's rate minus `(1 − w)²`. -/
theorem learner_rate_real_eq (w κ : ℝ) : (w - κ) * (2 - κ - w) = (1 - κ) ^ 2 - (1 - w) ^ 2 := by ring

/-- **Bayes consistency**: averaged with the posterior, the two rates give the perceived rate `(w − κ)²`. -/
theorem bayes_consistency (w κ : ℝ) :
    w * ((w - κ) * (2 - κ - w)) - (1 - w) * ((w - κ) * (w + κ)) = (w - κ) ^ 2 := by ring

/-- Integrand identities behind the closed forms of Thm 4.3 (after the change of variable `w = sigmoid x`). -/
theorem tuition_integrand (w κ : ℝ) : (1 - κ) ^ 2 - (w - κ) * (2 - κ - w) = (1 - w) ^ 2 := by ring

theorem loss_integrand (w κ : ℝ) : (w - κ) * (w + κ) = w ^ 2 - κ ^ 2 := by ring

end Ceiling
