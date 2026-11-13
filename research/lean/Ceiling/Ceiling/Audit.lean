/-
Ceiling/Audit.lean — axiom audit. `lake build` prints, for each main theorem, the axioms it depends on.
The expected output is `[propext, Classical.choice, Quot.sound]` for every line: no `sorryAx` anywhere.
-/
import Ceiling.Main
import Ceiling.Discovery

#print axioms Ceiling.ceiling_theorem
#print axioms Ceiling.ceiling_sharp
#print axioms Ceiling.no_trade_iff
#print axioms Ceiling.pinsker
#print axioms Ceiling.kl_eq_zero_iff
#print axioms Ceiling.path_pinsker_huber_avg
#print axioms Ceiling.Market.growth_eq
#print axioms Ceiling.Market.info_eq
#print axioms Ceiling.Market.info_eq_infoMax_iff
#print axioms Ceiling.Market.infoMax_eq
#print axioms Ceiling.Market.info_le_osc_mul_turnover
#print axioms Ceiling.Market.net_info_le_huber
#print axioms Ceiling.Market.net_info_le_linear
#print axioms Ceiling.Market.minTurnover_mono
#print axioms Ceiling.Market.minTurnover_convex
#print axioms Ceiling.Market.minTurnover_ge_linear
#print axioms Ceiling.Market.minTurnover_ge_pinsker_sq
#print axioms Ceiling.Market.gamma_eq_sSup_dual
#print axioms Ceiling.Market.gamma_convex
#print axioms Ceiling.Market.gamma_antitone
#print axioms Ceiling.Market.gamma_eq_zero_iff
#print axioms Ceiling.Market.minTurnover_infoMax
#print axioms Ceiling.Market.minTurnover_pos
#print axioms Ceiling.Market.minTurnover_of_nonpos
#print axioms Ceiling.Market.gamma_le_linear
#print axioms Ceiling.path_pinsker_huber
-- docs/research/DISCOVERY_FRONTIER.md (Ceiling/Discovery.lean)
#print axioms Ceiling.discovery_frontier
#print axioms Ceiling.growth_le_kl
#print axioms Ceiling.kl_mix_identity
#print axioms Ceiling.learner_growth_le
#print axioms Ceiling.learnable_ge_uniform
#print axioms Ceiling.needle_upper_core
#print axioms Ceiling.test_error_ge_pinsker
#print axioms Ceiling.bretagnolle_huber
#print axioms Ceiling.test_error_ge_exp
#print axioms Ceiling.kl_ge_binary_test
#print axioms Ceiling.null_prob_le_of_lr_ge
#print axioms Ceiling.needle_threshold
#print axioms Ceiling.soft_threshold_bound
#print axioms Ceiling.no_trade_in_dead_zone
#print axioms Ceiling.bayes_consistency
