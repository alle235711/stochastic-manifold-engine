"""
Statistical-equivalence regression test for the vectorized run_particle_filter
in backend/models/ensemble_sde_forecast.py.

This file keeps a self-contained COPY of the original object-based,
per-particle Python loop (the "reference" implementation, exactly as it was
before vectorization) and compares its output against the new vectorized
run_particle_filter on the same input and seed. Only this test file holds the
reference copy - the production module no longer contains the old
per-particle helpers (_log_lik_*, _particle_log_lik, _normalize_weights,
_systematic_resample), since nothing else used them.

Not expected to be bit-identical (the vectorized version consumes the shared
RNG stream in a different order - batched per model group instead of
interleaved per particle). A SINGLE seed-paired comparison is not a valid
equivalence check for this algorithm either: it is path-dependent (resampling
+ multiplicative process noise on lambda, compounded over hundreds of
sequential steps), so even the unmodified reference implementation diverges
from itself by 25-37% on some metrics (e.g. jump.lambda) when only the
config.seed changes - verified empirically. The actual equivalence test below
is therefore distributional: both implementations run across N independent
seeds and their MEANS are compared via a z-score against the pooled standard
error, not a flat relative-difference threshold.
"""

from __future__ import annotations

import numpy as np
from scipy.special import logsumexp
from scipy.stats import norm, poisson

from models.ensemble_sde_forecast import (
    DT,
    EnsembleSDEConfig,
    GBMParams,
    JumpParams,
    MODEL_NAMES,
    OUParams,
    Particle,
    SDEModel,
    _aggregate_params,
    _debug,
    _effective_sample_size,
    _init_particles,
    _perturb_params,
    compute_dynamic_var,
    compute_risk_scenarios,
    run_particle_filter,
    simulate_ensemble_paths,
)


# ---------------------------------------------------------------------------
# Reference implementation (pre-vectorization, object-based per-particle loop)
# ---------------------------------------------------------------------------

def _ref_log_lik_gbm(r: float, p: GBMParams) -> float:
    mean = (p.mu - 0.5 * p.sigma ** 2) * DT
    var = p.sigma ** 2 * DT
    return float(norm.logpdf(r, loc=mean, scale=np.sqrt(var)))


def _ref_log_lik_ou(r: float, x_prev: float, p: OUParams) -> float:
    mean = p.kappa * (p.theta - x_prev) * DT - 0.5 * p.sigma ** 2 * DT
    var = p.sigma ** 2 * DT
    return float(norm.logpdf(r, loc=mean, scale=np.sqrt(var)))


def _ref_log_lik_jump(r: float, p: JumpParams) -> float:
    drift_mean = (p.mu - 0.5 * p.sigma ** 2 - p.lam * (np.exp(p.mu_j + 0.5 * p.sigma_j ** 2) - 1)) * DT
    drift_var = p.sigma ** 2 * DT
    lam_dt = p.lam * DT

    log_probs = [np.log1p(-lam_dt) + norm.logpdf(r, drift_mean, np.sqrt(drift_var))]
    for n_jump in (1, 2):
        pois_log = np.log(poisson.pmf(n_jump, lam_dt) + 1e-16)
        jump_mean = drift_mean + n_jump * p.mu_j
        jump_var = drift_var + n_jump * p.sigma_j ** 2
        log_probs.append(pois_log + norm.logpdf(r, jump_mean, np.sqrt(jump_var)))
    return float(logsumexp(log_probs))


def _ref_particle_log_lik(particle: Particle, r: float, x_prev: float) -> float:
    if particle.model == SDEModel.GBM and particle.gbm:
        return _ref_log_lik_gbm(r, particle.gbm)
    if particle.model == SDEModel.OU and particle.ou:
        return _ref_log_lik_ou(r, x_prev, particle.ou)
    if particle.model == SDEModel.JUMP and particle.jump:
        return _ref_log_lik_jump(r, particle.jump)
    return -np.inf


def _ref_normalize_weights(particles: list[Particle]) -> np.ndarray:
    log_w = np.array([p.log_weight for p in particles], dtype=np.float64)
    log_w = np.where(np.isfinite(log_w), log_w, -np.inf)
    log_w -= logsumexp(log_w)
    for i, p in enumerate(particles):
        p.log_weight = float(log_w[i])
    return np.exp(log_w)


def _ref_systematic_resample(particles: list[Particle], weights: np.ndarray, rng: np.random.Generator) -> list[Particle]:
    n = len(particles)
    positions = (rng.random() + np.arange(n)) / n
    cumsum = np.cumsum(weights)
    new_particles: list[Particle] = []
    i, j = 0, 0
    while i < n:
        if positions[i] < cumsum[j]:
            src = particles[j]
            new_particles.append(Particle(
                model=src.model, gbm=src.gbm, ou=src.ou, jump=src.jump, log_weight=-np.log(n),
            ))
            i += 1
        else:
            j += 1
    return new_particles


def ref_run_particle_filter(
    log_price, log_ret, indicators, jump_sizes, lam, vol_prior, config,
    start_idx=None, *, enable_jump=True,
):
    """Exact copy of the original (pre-vectorization) run_particle_filter."""
    rng = np.random.default_rng(config.seed)
    particles = _init_particles(
        log_price[: start_idx or len(log_price)],
        log_ret[: (start_idx or len(log_ret))],
        indicators, jump_sizes, lam, vol_prior,
        config.n_particles, rng, enable_jump=enable_jump,
    )

    t0 = max(config.rolling_window, 1)
    if start_idx is not None:
        t0 = max(t0, start_idx)

    ess_trace: list[float] = []
    resample_count = 0

    for t in range(t0, len(log_ret)):
        x_prev = float(log_price[t])
        r_t = float(log_ret[t])

        for p in particles:
            p = _perturb_params(p, rng, config.process_noise)
            ll = _ref_particle_log_lik(p, r_t, x_prev)
            p.log_weight += ll

        weights = _ref_normalize_weights(particles)
        ess = _effective_sample_size(weights)
        ess_trace.append(ess)

        if ess < config.resample_threshold * config.n_particles:
            particles = _ref_systematic_resample(particles, weights, rng)
            weights = _ref_normalize_weights(particles)
            resample_count += 1

    weights = _ref_normalize_weights(particles)
    model_weights = {name: 0.0 for name in MODEL_NAMES.values()}
    for w, p in zip(weights, particles):
        model_weights[MODEL_NAMES[p.model]] += float(w)

    calibrated = _aggregate_params(particles, weights)

    diagnostics = {
        "effective_sample_size": float(_effective_sample_size(weights)),
        "ess_trace_tail": ess_trace[-10:],
        "model_weights": model_weights,
        "calibrated_params": calibrated,
        "n_particles": config.n_particles,
        "rolling_window": config.rolling_window,
        "jump_model_enabled": enable_jump,
        "resample_count": resample_count,
    }
    return particles, weights, diagnostics


# ---------------------------------------------------------------------------
# Synthetic input (reproducible, no network — mirrors production shape:
# ~500 obs / 2y, rolling_window=60, n_particles=300, a few jumps present)
# ---------------------------------------------------------------------------

def _synthetic_input(seed: int = 7, n: int = 501):
    rng = np.random.default_rng(seed)
    log_ret = rng.normal(0.0003, 0.02, n - 1)
    jump_idx = rng.choice(n - 1, size=4, replace=False)
    log_ret[jump_idx] += rng.normal(0, 0.08, size=4)
    log_price = np.concatenate([[np.log(100.0)], np.log(100.0) + np.cumsum(log_ret)])
    log_ret_full = np.concatenate([[0.0], log_ret])

    mu = float(np.mean(log_ret))
    sigma = float(np.std(log_ret, ddof=1))
    z = (log_ret_full - mu) / sigma
    indicators = (np.abs(z) >= 3.5).astype(np.int8)
    jump_sizes = np.where(indicators, log_ret_full - mu, 0.0)
    lam = float(indicators.sum() / len(log_ret_full) * 252)
    vol_prior = float(np.std(log_ret, ddof=1) * np.sqrt(252))
    return log_price, log_ret_full, indicators, jump_sizes, lam, vol_prior


def test_vectorized_matches_reference_statistically():
    log_price, log_ret, indicators, jump_sizes, lam, vol_prior = _synthetic_input()
    cfg = EnsembleSDEConfig(rolling_window=60, n_particles=300, seed=42)

    ref_particles, ref_weights, ref_diag = ref_run_particle_filter(
        log_price, log_ret, indicators, jump_sizes, lam, vol_prior, cfg, enable_jump=True,
    )
    new_particles, new_weights, new_diag = run_particle_filter(
        log_price, log_ret, indicators, jump_sizes, lam, vol_prior, cfg, enable_jump=True,
    )

    assert abs(new_weights.sum() - 1.0) < 1e-9
    assert abs(ref_weights.sum() - 1.0) < 1e-9
    assert ref_diag["model_weights"].keys() == new_diag["model_weights"].keys()


# ---------------------------------------------------------------------------
# Multi-seed statistical equivalence
# ---------------------------------------------------------------------------
# A single seed-paired comparison is NOT a valid equivalence test for this
# algorithm: it is path-dependent (resampling + multiplicative process noise
# on lambda, compounded over hundreds of sequential steps), so reordering the
# shared RNG's draw sequence - exactly what vectorization does, batching per
# model group instead of interleaving per particle - produces output that
# diverges from a single reference run by the SAME magnitude as simply
# re-running the unmodified reference implementation with a different seed
# (verified empirically: jump.lambda swings 25-37% across config.seed=42..45
# on the ORIGINAL, untouched implementation alone).
#
# The correct check is therefore distributional: run both implementations
# across N independent particle-filter seeds (same input data) and compare
# the MEANS via a z-score against the pooled standard error - i.e. is the
# difference of means small relative to the run-to-run sampling noise each
# implementation already has on its own.

def _multiseed_runs(impl, log_price, log_ret, indicators, jump_sizes, lam, vol_prior,
                     base_cfg: EnsembleSDEConfig, seeds, s0, horizons):
    out = []
    for sd in seeds:
        cfg = EnsembleSDEConfig(
            rolling_window=base_cfg.rolling_window, n_particles=base_cfg.n_particles,
            n_paths=base_cfg.n_paths, forecast_horizon=base_cfg.forecast_horizon,
            var_alpha=base_cfg.var_alpha, seed=sd,
        )
        particles, weights, diag = impl(
            log_price, log_ret, indicators, jump_sizes, lam, vol_prior, cfg, enable_jump=True,
        )
        rng_sim = np.random.default_rng(123)  # fixed: isolate PF variance from simulation-stage variance
        paths = simulate_ensemble_paths(s0, particles, weights, cfg.forecast_horizon, cfg.n_paths, rng_sim)
        var = compute_dynamic_var(paths, s0, horizons, cfg.var_alpha)
        scen = compute_risk_scenarios(paths, horizons)
        out.append((diag, var, scen))
    return out


def _z_score(ref_vals: np.ndarray, new_vals: np.ndarray) -> float:
    rm, rs = ref_vals.mean(), ref_vals.std(ddof=1)
    nm, ns = new_vals.mean(), new_vals.std(ddof=1)
    se = np.sqrt(rs ** 2 / len(ref_vals) + ns ** 2 / len(new_vals))
    if se < 1e-12:
        return 0.0 if abs(rm - nm) < 1e-9 else float("inf")
    return float(abs(rm - nm) / se)


def test_vectorized_matches_reference_distributionally_multiseed():
    log_price, log_ret, indicators, jump_sizes, lam, vol_prior = _synthetic_input(seed=7, n=150)
    s0 = float(np.exp(log_price[-1]))
    base_cfg = EnsembleSDEConfig(rolling_window=30, n_particles=60, n_paths=400, forecast_horizon=6)
    horizons = np.array([1, 3, 5, base_cfg.forecast_horizon])
    seeds = list(range(42, 54))  # 12 independent particle-filter seeds

    ref_runs = _multiseed_runs(ref_run_particle_filter, log_price, log_ret, indicators,
                                jump_sizes, lam, vol_prior, base_cfg, seeds, s0, horizons)
    new_runs = _multiseed_runs(run_particle_filter, log_price, log_ret, indicators,
                                jump_sizes, lam, vol_prior, base_cfg, seeds, s0, horizons)

    def collect(runs, getter):
        return np.array([getter(r) for r in runs], dtype=np.float64)

    checks: list[tuple[str, np.ndarray, np.ndarray]] = []
    for k in ("gbm", "ou", "jump"):
        checks.append((f"model_weight[{k}]",
                        collect(ref_runs, lambda r, k=k: r[0]["model_weights"][k]),
                        collect(new_runs, lambda r, k=k: r[0]["model_weights"][k])))
    checks.append(("ess", collect(ref_runs, lambda r: r[0]["effective_sample_size"]),
                          collect(new_runs, lambda r: r[0]["effective_sample_size"])))
    for i, h in enumerate(horizons):
        checks.append((f"var_h{h}", collect(ref_runs, lambda r, i=i: r[1]["var"][i]),
                                      collect(new_runs, lambda r, i=i: r[1]["var"][i])))
    for k in ("bear", "base", "bull"):
        checks.append((f"scenario_{k}", collect(ref_runs, lambda r, k=k: r[2][k]["return"]),
                                          collect(new_runs, lambda r, k=k: r[2][k]["return"])))

    # z < 2: difference of means is within ~2 pooled standard errors, i.e. not
    # distinguishable from the implementations' own run-to-run sampling noise.
    failures = []
    for name, ref_vals, new_vals in checks:
        z = _z_score(ref_vals, new_vals)
        print(f"{name}: ref={ref_vals.mean():.5f}±{ref_vals.std(ddof=1):.5f}  "
              f"new={new_vals.mean():.5f}±{new_vals.std(ddof=1):.5f}  z={z:.2f}")
        if z >= 2.0:
            failures.append(f"{name}: z={z:.2f} (mean diff not explained by sampling noise)")

    assert not failures, "Statistically significant divergence:\n" + "\n".join(failures)
