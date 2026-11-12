/-
Ceiling/InfoTurnover.lean — the information–turnover function and the ceiling in its two forms
(docs/research/CEILING_THEORY.md, Def. 2.3, Prop. 2.4, Thm 2.5).

* `minTurnover j` = `𝒯(j)`: the infimum of the turnover over the strategies that extract at least `j` nats.
  (An infimum, not a minimum: strategies are strictly positive, an open condition.)
* `gamma c` = `Γ(c)`: the supremum over the strategies of the net extracted information `J(b) − c T(b)`,
  so that the optimal net growth is `baseline + gamma c`.

Proved here: `𝒯` is non-negative, non-decreasing and convex, vanishes for `j ≤ 0`, and satisfies the linear and
the Pinsker lower bounds; `Γ` is non-negative, non-increasing and convex in the cost, with
`I_β − c T_K ≤ Γ(c) ≤ I_β − c T_K + c²/8`, `Γ(c) = 0` when the cost exceeds the oscillation of the likelihood
ratio; and the duality `Γ(c) = sup_b [J(b) − c 𝒯(J(b))]`.
-/
import Ceiling.HorseRace

namespace Ceiling

open Finset

/-- If `m ≤ a s + b t` for all `s ∈ S`, `t ∈ T` (`a, b ≥ 0`), then `m ≤ a inf S + b inf T`. -/
theorem le_mix_csInf {S T : Set ℝ} (hS : S.Nonempty) (hT : T.Nonempty) {m a b : ℝ} (ha : 0 ≤ a) (hb : 0 ≤ b)
    (h : ∀ s ∈ S, ∀ t ∈ T, m ≤ a * s + b * t) : m ≤ a * sInf S + b * sInf T := by
  have h1 : ∀ t ∈ T, m ≤ a * sInf S + b * t := by
    intro t ht
    rcases ha.eq_or_lt with ha0 | hapos
    · obtain ⟨s, hs⟩ := hS
      have hst := h s hs t ht
      rw [← ha0] at hst ⊢
      simpa using hst
    · have hdiv : (m - b * t) / a ≤ sInf S := by
        apply le_csInf hS
        intro s hs
        rw [div_le_iff₀ hapos]
        have hst := h s hs t ht
        linarith
      rw [div_le_iff₀ hapos] at hdiv
      linarith
  rcases hb.eq_or_lt with hb0 | hbpos
  · obtain ⟨t, ht⟩ := hT
    have hst := h1 t ht
    rw [← hb0] at hst ⊢
    simpa using hst
  · have hdiv : (m - a * sInf S) / b ≤ sInf T := by
      apply le_csInf hT
      intro t ht
      rw [div_le_iff₀ hbpos]
      have hst := h1 t ht
      linarith
    rw [div_le_iff₀ hbpos] at hdiv
    linarith

variable {X Y : Type*} [Fintype X] [Fintype Y]

namespace Market

variable (M : Market X Y)

/-! ### Concavity of the extracted information, convexity of the turnover -/

/-- `J` is concave: `θ J(b₁) + (1 − θ) J(b₂) ≤ J(θ b₁ + (1 − θ) b₂)`. -/
theorem info_mix_ge {b₁ b₂ : X → Y → ℝ} (h₁ : IsStrategy b₁) (h₂ : IsStrategy b₂) {θ : ℝ}
    (h0 : 0 ≤ θ) (h1 : θ ≤ 1) :
    θ * M.info b₁ + (1 - θ) * M.info b₂ ≤ M.info (fun x y => θ * b₁ x y + (1 - θ) * b₂ x y) := by
  unfold info
  rw [Finset.mul_sum, Finset.mul_sum, ← Finset.sum_add_distrib]
  apply Finset.sum_le_sum
  intro x _
  have hpx := M.pX_law.nonneg x
  have hinner : θ * ∑ y, M.cond x y * Real.log (b₁ x y / M.beta y)
      + (1 - θ) * ∑ y, M.cond x y * Real.log (b₂ x y / M.beta y)
      ≤ ∑ y, M.cond x y * Real.log ((θ * b₁ x y + (1 - θ) * b₂ x y) / M.beta y) := by
    rw [Finset.mul_sum, Finset.mul_sum, ← Finset.sum_add_distrib]
    apply Finset.sum_le_sum
    intro y _
    have hc := (M.cond_law x).nonneg y
    have hβ := M.beta_pos y
    have p1 := h₁.pos x y
    have p2 := h₂.pos x y
    have hmix := log_mix_ge (div_pos p1 hβ) (div_pos p2 hβ) h0 h1
    have e : θ * (b₁ x y / M.beta y) + (1 - θ) * (b₂ x y / M.beta y)
        = (θ * b₁ x y + (1 - θ) * b₂ x y) / M.beta y := by
      field_simp
    rw [e] at hmix
    nlinarith [mul_le_mul_of_nonneg_left hmix hc]
  nlinarith [mul_le_mul_of_nonneg_left hinner hpx]

/-- `T` is convex: `T(θ b₁ + (1 − θ) b₂) ≤ θ T(b₁) + (1 − θ) T(b₂)`. -/
theorem turnover_mix_le (b₁ b₂ : X → Y → ℝ) {θ : ℝ} (h0 : 0 ≤ θ) (h1 : θ ≤ 1) :
    M.turnover (fun x y => θ * b₁ x y + (1 - θ) * b₂ x y) ≤ θ * M.turnover b₁ + (1 - θ) * M.turnover b₂ := by
  unfold turnover
  rw [Finset.mul_sum, Finset.mul_sum, ← Finset.sum_add_distrib]
  apply Finset.sum_le_sum
  intro x _
  have hpx := M.pX_law.nonneg x
  have htv : tv (fun y => θ * b₁ x y + (1 - θ) * b₂ x y) M.beta
      ≤ θ * tv (b₁ x) M.beta + (1 - θ) * tv (b₂ x) M.beta := by
    unfold tv
    have hsum : ∑ y, |θ * b₁ x y + (1 - θ) * b₂ x y - M.beta y|
        ≤ ∑ y, (θ * |b₁ x y - M.beta y| + (1 - θ) * |b₂ x y - M.beta y|) := by
      apply Finset.sum_le_sum
      intro y _
      have e : θ * b₁ x y + (1 - θ) * b₂ x y - M.beta y
          = θ * (b₁ x y - M.beta y) + (1 - θ) * (b₂ x y - M.beta y) := by ring
      rw [e]
      calc |θ * (b₁ x y - M.beta y) + (1 - θ) * (b₂ x y - M.beta y)|
          ≤ |θ * (b₁ x y - M.beta y)| + |(1 - θ) * (b₂ x y - M.beta y)| := abs_add_le _ _
        _ = θ * |b₁ x y - M.beta y| + (1 - θ) * |b₂ x y - M.beta y| := by
            rw [abs_mul, abs_mul, abs_of_nonneg h0, abs_of_nonneg (sub_nonneg.mpr h1)]
    rw [Finset.sum_add_distrib, ← Finset.mul_sum, ← Finset.mul_sum] at hsum
    linarith
  nlinarith [mul_le_mul_of_nonneg_left htv hpx]

/-! ### The information–turnover function -/

/-- Turnovers of the strategies that extract at least `j` nats. -/
def feasible (j : ℝ) : Set ℝ := {t | ∃ b : X → Y → ℝ, IsStrategy b ∧ j ≤ M.info b ∧ M.turnover b = t}

/-- **Definition 2.3.** `𝒯(j)`: the least turnover compatible with extracting information `j`. -/
noncomputable def minTurnover (j : ℝ) : ℝ := sInf (M.feasible j)

theorem feasible_bddBelow (j : ℝ) : BddBelow (M.feasible j) :=
  ⟨0, by
    rintro t ⟨b, -, -, rfl⟩
    exact M.turnover_nonneg b⟩

theorem feasible_nonempty_of_le {b : X → Y → ℝ} (hb : IsStrategy b) {j : ℝ} (hj : j ≤ M.info b) :
    (M.feasible j).Nonempty := ⟨_, b, hb, hj, rfl⟩

/-- Every strategy turns over at least `𝒯` of the information it extracts. -/
theorem minTurnover_le {b : X → Y → ℝ} (hb : IsStrategy b) {j : ℝ} (hj : j ≤ M.info b) :
    M.minTurnover j ≤ M.turnover b :=
  csInf_le (M.feasible_bddBelow j) ⟨b, hb, hj, rfl⟩

theorem minTurnover_nonneg (j : ℝ) : 0 ≤ M.minTurnover j := by
  unfold minTurnover
  rcases (M.feasible j).eq_empty_or_nonempty with h | h
  · rw [h, Real.sInf_empty]
  · apply le_csInf h
    rintro t ⟨b, -, -, rfl⟩
    exact M.turnover_nonneg b

/-- **Proposition 2.4 (a).** `𝒯` is non-decreasing (on the levels that some strategy reaches). -/
theorem minTurnover_mono {j j' : ℝ} (hjj : j ≤ j') (hne : (M.feasible j').Nonempty) :
    M.minTurnover j ≤ M.minTurnover j' := by
  apply csInf_le_csInf (M.feasible_bddBelow j) hne
  rintro t ⟨b, hb, hj, rfl⟩
  exact ⟨b, hb, le_trans hjj hj, rfl⟩

/-- **Proposition 2.4 (a).** Extracting nothing needs no turnover: `𝒯(j) = 0` for `j ≤ 0`. -/
theorem minTurnover_of_nonpos {j : ℝ} (hj : j ≤ 0) : M.minTurnover j = 0 := by
  apply le_antisymm
  · have h := M.minTurnover_le M.hold_isStrategy (j := j) (by rw [M.info_hold]; exact hj)
    rwa [M.turnover_hold] at h
  · exact M.minTurnover_nonneg j

/-- **Proposition 2.4 (a).** `𝒯` is convex. -/
theorem minTurnover_convex {j₁ j₂ : ℝ} (hne₁ : (M.feasible j₁).Nonempty) (hne₂ : (M.feasible j₂).Nonempty)
    {θ : ℝ} (h0 : 0 ≤ θ) (h1 : θ ≤ 1) :
    M.minTurnover (θ * j₁ + (1 - θ) * j₂) ≤ θ * M.minTurnover j₁ + (1 - θ) * M.minTurnover j₂ := by
  have key : ∀ t₁ ∈ M.feasible j₁, ∀ t₂ ∈ M.feasible j₂,
      M.minTurnover (θ * j₁ + (1 - θ) * j₂) ≤ θ * t₁ + (1 - θ) * t₂ := by
    rintro t₁ ⟨b₁, hb₁, hj₁, rfl⟩ t₂ ⟨b₂, hb₂, hj₂, rfl⟩
    have hmix := hb₁.mix hb₂ h0 h1
    have hinfo := M.info_mix_ge hb₁ hb₂ h0 h1
    have hturn := M.turnover_mix_le b₁ b₂ h0 h1
    have hj : θ * j₁ + (1 - θ) * j₂ ≤ M.info (fun x y => θ * b₁ x y + (1 - θ) * b₂ x y) := by
      have a1 := mul_le_mul_of_nonneg_left hj₁ h0
      have a2 := mul_le_mul_of_nonneg_left hj₂ (sub_nonneg.mpr h1)
      linarith
    exact le_trans (M.minTurnover_le hmix hj) hturn
  exact le_mix_csInf hne₁ hne₂ h0 (sub_nonneg.mpr h1) key

/-- **Proposition 2.4 (c).** `𝒯(j) ≥ j / ρ`: one unit of turnover buys at most `ρ` nats. -/
theorem minTurnover_ge_linear {ρ : ℝ} (hρ0 : 0 < ρ)
    (hρ : ∀ x y y', M.cond x y / M.beta y - M.cond x y' / M.beta y' ≤ ρ)
    {j : ℝ} (hne : (M.feasible j).Nonempty) : j / ρ ≤ M.minTurnover j := by
  apply le_csInf hne
  rintro t ⟨b, hb, hj, rfl⟩
  rw [div_le_iff₀ hρ0]
  have h := M.info_le_osc_mul_turnover hb hρ
  linarith

/-- **Proposition 2.4 (d)**, parametric form: `ℓ T_K − ℓ²/8 − (I_β − j) ≤ ℓ 𝒯(j)` for every `ℓ ≥ 0`. -/
theorem minTurnover_ge_pinsker {j : ℝ} (hne : (M.feasible j).Nonempty) {ℓ : ℝ} (hℓ : 0 ≤ ℓ) :
    ℓ * M.kellyTurnover - ℓ ^ 2 / 8 - (M.infoMax - j) ≤ ℓ * M.minTurnover j := by
  rcases hℓ.eq_or_lt with h0 | hpos
  · obtain ⟨t, b, hb, hj, -⟩ := hne
    have hJ := M.info_le_infoMax hb
    rw [← h0]
    simp
    linarith
  · have hdiv : (ℓ * M.kellyTurnover - ℓ ^ 2 / 8 - (M.infoMax - j)) / ℓ ≤ M.minTurnover j := by
      apply le_csInf hne
      rintro t ⟨b, hb, hj, rfl⟩
      rw [div_le_iff₀ hpos]
      have h := M.net_info_le_pinsker hb hℓ
      linarith
    rw [div_le_iff₀ hpos] at hdiv
    linarith

/-- **Proposition 2.4 (d).** `𝒯(j) ≥ T_K − √((I_β − j)/2)`, in squared form. -/
theorem minTurnover_ge_pinsker_sq {j : ℝ} (hne : (M.feasible j).Nonempty)
    (hle : M.minTurnover j ≤ M.kellyTurnover) :
    2 * (M.kellyTurnover - M.minTurnover j) ^ 2 ≤ M.infoMax - j := by
  have h := M.minTurnover_ge_pinsker hne (ℓ := 4 * (M.kellyTurnover - M.minTurnover j)) (by linarith)
  nlinarith [h]

/-- With strictly positive conditional laws, `𝒯(I_β) ≤ T_K` (Kelly's bets extract everything). -/
theorem minTurnover_infoMax_le (hpos : ∀ x y, 0 < M.cond x y) : M.minTurnover M.infoMax ≤ M.kellyTurnover := by
  have hs := M.kelly_isStrategy hpos
  have hres : M.residual M.cond = 0 := by
    unfold residual
    apply Finset.sum_eq_zero
    intro x _
    rw [kl_self, mul_zero]
  have hJ : M.infoMax ≤ M.info M.cond := by
    rw [M.info_eq hs, hres]
    linarith
  exact M.minTurnover_le hs hJ

/-! ### The ceiling -/

/-- Values of the net extracted information `J(b) − c T(b)`. -/
def netValues (c : ℝ) : Set ℝ := {v | ∃ b : X → Y → ℝ, IsStrategy b ∧ M.info b - c * M.turnover b = v}

/-- `Γ(c) = sup_b [J(b) − c T(b)]`: the optimal net growth is `baseline + Γ(c)`. -/
noncomputable def gamma (c : ℝ) : ℝ := sSup (M.netValues c)

theorem netValues_nonempty (c : ℝ) : (M.netValues c).Nonempty :=
  ⟨_, M.hold, M.hold_isStrategy, rfl⟩

theorem netValues_bddAbove {c : ℝ} (hc : 0 ≤ c) : BddAbove (M.netValues c) :=
  ⟨M.infoMax, by
    rintro v ⟨b, hb, rfl⟩
    have h1 := M.info_le_infoMax hb
    have h2 := mul_nonneg hc (M.turnover_nonneg b)
    linarith⟩

theorem le_gamma {c : ℝ} (hc : 0 ≤ c) {b : X → Y → ℝ} (hb : IsStrategy b) :
    M.info b - c * M.turnover b ≤ M.gamma c :=
  le_csSup (M.netValues_bddAbove hc) ⟨b, hb, rfl⟩

/-- No strategy grows faster than `baseline + Γ(c)`. -/
theorem growth_le_baseline_add_gamma {c : ℝ} (hc : 0 ≤ c) {b : X → Y → ℝ} (hb : IsStrategy b) :
    M.growth c b ≤ M.baseline + M.gamma c := by
  rw [M.growth_eq c hb]
  linarith [M.le_gamma hc hb]

/-- `baseline + Γ(c)` is the least upper bound of the growth rates. -/
theorem baseline_add_gamma_le {c g : ℝ} (h : ∀ b : X → Y → ℝ, IsStrategy b → M.growth c b ≤ g) :
    M.baseline + M.gamma c ≤ g := by
  have hsup : M.gamma c ≤ g - M.baseline := by
    apply csSup_le (M.netValues_nonempty c)
    rintro v ⟨b, hb, rfl⟩
    have hb' := h b hb
    rw [M.growth_eq c hb] at hb'
    linarith
  linarith

theorem gamma_nonneg {c : ℝ} (hc : 0 ≤ c) : 0 ≤ M.gamma c := by
  have h := M.le_gamma hc M.hold_isStrategy
  rwa [M.info_hold, M.turnover_hold, mul_zero, sub_zero] at h

theorem gamma_le_infoMax {c : ℝ} (hc : 0 ≤ c) : M.gamma c ≤ M.infoMax := by
  apply csSup_le (M.netValues_nonempty c)
  rintro v ⟨b, hb, rfl⟩
  have h1 := M.info_le_infoMax hb
  have h2 := mul_nonneg hc (M.turnover_nonneg b)
  linarith

/-- **Theorem 2.5 (iii), upper bound (Huber form).** -/
theorem gamma_le_huber {c : ℝ} (hc : 0 ≤ c) :
    M.gamma c ≤ M.infoMax - ∑ x, M.pX x * huber c (tv (M.cond x) M.beta) := by
  apply csSup_le (M.netValues_nonempty c)
  rintro v ⟨b, hb, rfl⟩
  exact M.net_info_le_huber hb hc

/-- **Theorem 2.5 (iii), upper bound.** `Γ(c) ≤ I_β − c T_K + c²/8`. -/
theorem gamma_le_pinsker {c : ℝ} (hc : 0 ≤ c) : M.gamma c ≤ M.infoMax - c * M.kellyTurnover + c ^ 2 / 8 := by
  apply csSup_le (M.netValues_nonempty c)
  rintro v ⟨b, hb, rfl⟩
  exact M.net_info_le_pinsker hb hc

/-- **Theorem 2.5 (iii), lower bound.** `I_β − c T_K ≤ Γ(c)` (strictly positive conditional laws). -/
theorem kelly_le_gamma (hpos : ∀ x y, 0 < M.cond x y) {c : ℝ} (hc : 0 ≤ c) :
    M.infoMax - c * M.kellyTurnover ≤ M.gamma c := by
  have hs := M.kelly_isStrategy hpos
  have hres : M.residual M.cond = 0 := by
    unfold residual
    apply Finset.sum_eq_zero
    intro x _
    rw [kl_self, mul_zero]
  have h := M.le_gamma hc hs
  have hturn : M.turnover M.cond = M.kellyTurnover := rfl
  rw [M.info_eq hs, hres, hturn] at h
  linarith

/-- Without costs the ceiling is the information: `Γ(0) = I_β` (Cover–Thomas). -/
theorem gamma_zero (hpos : ∀ x y, 0 < M.cond x y) : M.gamma 0 = M.infoMax := by
  apply le_antisymm (M.gamma_le_infoMax (le_refl 0))
  have h := M.kelly_le_gamma hpos (le_refl (0 : ℝ))
  linarith

/-- **Theorem 2.5 (iv).** `Γ(c) ≤ I_β · (1 − c/ρ)⁺`. -/
theorem gamma_le_linear {c ρ : ℝ} (hc : 0 ≤ c) (hρ0 : 0 < ρ)
    (hρ : ∀ x y y', M.cond x y / M.beta y - M.cond x y' / M.beta y' ≤ ρ) :
    M.gamma c ≤ M.infoMax * max (1 - c / ρ) 0 := by
  apply csSup_le (M.netValues_nonempty c)
  rintro v ⟨b, hb, rfl⟩
  exact M.net_info_le_linear hb hc hρ0 hρ

/-- **Theorem 2.5 (ii), "⇐".** If the cost is at least the oscillation of every likelihood ratio, then
`Γ(c) = 0`: not trading is optimal. -/
theorem gamma_eq_zero_of_osc_le {c ρ : ℝ} (hc : 0 ≤ c)
    (hρ : ∀ x y y', M.cond x y / M.beta y - M.cond x y' / M.beta y' ≤ ρ) (hρc : ρ ≤ c) :
    M.gamma c = 0 := by
  apply le_antisymm
  · apply csSup_le (M.netValues_nonempty c)
    rintro v ⟨b, hb, rfl⟩
    exact M.net_info_nonpos_of_osc_le hb hρ hρc
  · exact M.gamma_nonneg hc

/-- **Theorem 2.5 (ii).** `Γ` is non-increasing in the cost. -/
theorem gamma_antitone {c c' : ℝ} (hc : 0 ≤ c) (hcc : c ≤ c') : M.gamma c' ≤ M.gamma c := by
  apply csSup_le (M.netValues_nonempty c')
  rintro v ⟨b, hb, rfl⟩
  have h1 := M.le_gamma hc hb
  have h2 := mul_le_mul_of_nonneg_right hcc (M.turnover_nonneg b)
  linarith

/-- **Theorem 2.5 (ii).** `Γ` is convex in the cost. -/
theorem gamma_convex {c₁ c₂ : ℝ} (hc₁ : 0 ≤ c₁) (hc₂ : 0 ≤ c₂) {θ : ℝ} (h0 : 0 ≤ θ) (h1 : θ ≤ 1) :
    M.gamma (θ * c₁ + (1 - θ) * c₂) ≤ θ * M.gamma c₁ + (1 - θ) * M.gamma c₂ := by
  apply csSup_le (M.netValues_nonempty _)
  rintro v ⟨b, hb, rfl⟩
  have a1 := mul_le_mul_of_nonneg_left (M.le_gamma hc₁ hb) h0
  have a2 := mul_le_mul_of_nonneg_left (M.le_gamma hc₂ hb) (sub_nonneg.mpr h1)
  nlinarith [a1, a2]

/-- Values of `J(b) − c 𝒯(J(b))`: the information–turnover form of the net extracted information. -/
def dualValues (c : ℝ) : Set ℝ :=
  {v | ∃ b : X → Y → ℝ, IsStrategy b ∧ M.info b - c * M.minTurnover (M.info b) = v}

theorem dualValues_bddAbove {c : ℝ} (hc : 0 ≤ c) : BddAbove (M.dualValues c) :=
  ⟨M.infoMax, by
    rintro v ⟨b, hb, rfl⟩
    have h1 := M.info_le_infoMax hb
    have h2 := mul_nonneg hc (M.minTurnover_nonneg (M.info b))
    linarith⟩

/-- **Theorem 2.5 (i), duality.** `Γ(c) = sup_J [J − c 𝒯(J)]`, the supremum over the information levels `J`
that a strategy can extract: the cost is the Lagrange multiplier of the information–turnover trade-off. -/
theorem gamma_eq_sSup_dual {c : ℝ} (hc : 0 ≤ c) : M.gamma c = sSup (M.dualValues c) := by
  apply le_antisymm
  · apply csSup_le (M.netValues_nonempty c)
    rintro v ⟨b, hb, rfl⟩
    have hT := M.minTurnover_le hb (le_refl (M.info b))
    have h1 : M.info b - c * M.turnover b ≤ M.info b - c * M.minTurnover (M.info b) := by
      have h2 := mul_le_mul_of_nonneg_left hT hc
      linarith
    exact le_trans h1 (le_csSup (M.dualValues_bddAbove hc) ⟨b, hb, rfl⟩)
  · have hne' : (M.dualValues c).Nonempty := ⟨_, M.hold, M.hold_isStrategy, rfl⟩
    apply csSup_le hne'
    rintro v ⟨b, hb, rfl⟩
    rcases hc.eq_or_lt with h0 | hpos
    · have h := M.le_gamma hc hb
      rw [← h0] at h ⊢
      simpa using h
    · have hne : (M.feasible (M.info b)).Nonempty := M.feasible_nonempty_of_le hb (le_refl _)
      have hdiv : (M.info b - M.gamma c) / c ≤ M.minTurnover (M.info b) := by
        apply le_csInf hne
        rintro t ⟨b', hb', hj, rfl⟩
        rw [div_le_iff₀ hpos]
        have h := M.le_gamma hc hb'
        linarith
      rw [div_le_iff₀ hpos] at hdiv
      linarith

end Market

end Ceiling
