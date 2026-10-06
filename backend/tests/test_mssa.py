"""
Mathematical tests of the M-SSA package (models/mssa), numbered as in the
specification (docs/mssa/MSSA_NOTES.md, section "Validation"):

 1 block-Hankel structure        7 finite-rank series
 2 orthogonality                 8 separability and classification
 3 lag-covariance consistency    9 Monte Carlo SSA
 4 determinism                  10 structural break
 5 Hankelization                11 shares and feature vector
 6 completeness                 12 degenerate inputs

Tolerances are expressed through eps; rank and separability tests use
transform="level", standardize="none" (centring would add a constant and
raise the rank by one).
"""

import numpy as np
import pytest

from models.mssa.decomposition import decompose, lag_covariance
from models.mssa.embedding import (block_energy, hankel_weights,
                                   trajectory_matrix, trajectory_stack)
from models.mssa.types import (MSSAInputError, MSSAParamError,
                               MSSAResourceError)

EPS = np.finfo(np.float64).eps


def tol_orth(ML, K):
    return 100 * EPS * max(ML, K)


def naive_trajectory(x, L):
    N, M = x.shape
    K = N - L + 1
    T = np.empty((M * L, K))
    for m in range(M):
        for i in range(L):
            for j in range(K):
                T[m * L + i, j] = x[i + j, m]
    return T


def naive_hankelize(Y, M, L):
    """Diagonal averaging by explicit double loop (reference only)."""
    K = Y.shape[1]
    N = L + K - 1
    out = np.zeros((M, N))
    cnt = np.zeros(N)
    for i in range(L):
        for j in range(K):
            cnt[i + j] += 1
    for m in range(M):
        B = Y[m * L:(m + 1) * L]
        for i in range(L):
            for j in range(K):
                out[m, i + j] += B[i, j]
    return out / cnt


def rng(seed=12345):
    return np.random.default_rng(seed)


# ------------------------------------------------------------------ 1 ------

@pytest.mark.parametrize("N,M,L", [(40, 1, 7), (60, 3, 12), (50, 4, 30)])
def test_01_block_hankel_structure(N, M, L):
    x = rng().standard_normal((N, M))
    T = trajectory_matrix(x, L)
    K = N - L + 1
    assert T.shape == (M * L, K)
    assert T.dtype == np.float64 and T.flags.c_contiguous
    np.testing.assert_array_equal(T, naive_trajectory(x, L))
    for m in range(M):
        flipped = T[m * L:(m + 1) * L][::-1]    # anti-diagonals -> diagonals
        for off in range(-(L - 1), K):          # i + j = off + L - 1
            d = np.diagonal(flipped, offset=off)
            assert np.all(d == x[off + L - 1, m])
    # the batched stack equals the single construction
    xs = rng(7).standard_normal((3, N, M))
    S = trajectory_stack(xs, L)
    for b in range(3):
        np.testing.assert_array_equal(S[b], trajectory_matrix(xs[b], L))


def test_01_weights_and_block_energy():
    N, L = 23, 6
    K = N - L + 1
    w = hankel_weights(N, L)
    ref = np.zeros(N)
    for i in range(L):
        for j in range(K):
            ref[i + j] += 1
    np.testing.assert_array_equal(w, ref)
    np.testing.assert_array_equal(hankel_weights(N, 18), hankel_weights(N, 6))
    x = rng(3).standard_normal((N, 2))
    T = trajectory_matrix(x, L)
    e = block_energy(x, L)
    for m in range(2):
        B = T[m * L:(m + 1) * L]
        assert np.isclose(e[m], np.sum(B * B), rtol=1e-13)


def test_01_memory_guard():
    x = rng().standard_normal((400, 50))
    with pytest.raises(MSSAResourceError):
        trajectory_matrix(x, 100, max_bytes=2**20)


# ------------------------------------------------------------------ 2 ------

@pytest.mark.parametrize("N,M,L", [(120, 3, 30), (80, 5, 60), (200, 1, 50)])
def test_02_orthogonality(N, M, L):
    x = rng(N).standard_normal((N, M))
    T = trajectory_matrix(x, L)
    dec = decompose(T, M, L)
    ML, K = T.shape
    d = min(ML, K)
    U, V, s = dec.U, dec.V, dec.singular_values
    assert U.shape == (ML, d) and V.shape == (K, d) and s.shape == (d,)
    t = tol_orth(ML, K)
    assert np.max(np.abs(U.T @ U - np.eye(d))) <= t
    assert np.max(np.abs(V.T @ V - np.eye(d))) <= t
    assert np.all(s >= 0) and np.all(np.diff(s) <= 0)
    rel = np.linalg.norm(U @ np.diag(s) @ V.T - T) / np.linalg.norm(T)
    assert rel <= 1e-12
    # principal components: T^T U_k = sigma_k V_k
    np.testing.assert_allclose(T.T @ U, V * s, atol=1e-10 * s[0])
    assert np.isclose(np.sum(dec.energy_share), 1.0, rtol=1e-14)


# ------------------------------------------------------------------ 3 ------

def test_03_lag_covariance_consistency():
    N, M, L = 90, 3, 15
    x = rng(4).standard_normal((N, M))
    T = trajectory_matrix(x, L)
    dec = decompose(T, M, L)
    K = T.shape[1]
    C = lag_covariance(T)
    assert np.array_equal(C, C.T) or np.max(np.abs(C - C.T)) <= 1e-15
    ev, Q = np.linalg.eigh(C)
    assert ev.min() >= -1e-12 * ev.max()                     # PSD
    ev_desc = ev[::-1][:dec.d]
    lam = dec.eigenvalues
    nz = lam > 1e-12 * lam[0]
    np.testing.assert_allclose(ev_desc[nz], lam[nz], rtol=1e-10)
    np.testing.assert_allclose(lam, dec.singular_values ** 2 / K,
                               rtol=1e-15)
    CU = C @ dec.U
    np.testing.assert_allclose(CU, dec.U * lam, atol=1e-10 * lam[0])
    assert np.isclose(np.trace(C), np.sum(T * T) / K, rtol=1e-12)
    assert np.isclose(np.trace(C), np.sum(lam), rtol=1e-12)
    assert np.max(np.abs(Q.T @ Q - np.eye(Q.shape[0]))) <= tol_orth(*C.shape)
    Qd = Q[:, ::-1][:, :dec.d]
    gaps = np.abs(np.diff(lam)) / lam[0]
    simple = np.ones(dec.d, dtype=bool)
    simple[:-1] &= gaps > 1e-6
    simple[1:] &= gaps > 1e-6
    simple &= nz
    inner = np.abs(np.sum(Qd * dec.U, axis=0))
    np.testing.assert_allclose(inner[simple], 1.0, atol=1e-8)


# ------------------------------------------------------------------ 4 ------

def test_04_sign_convention_and_determinism():
    N, M, L = 100, 4, 20
    x = rng(5).standard_normal((N, M))
    T = trajectory_matrix(x, L)
    a = decompose(T, M, L)
    b = decompose(T.copy(), M, L)
    for name in ("U", "V", "singular_values", "eigenvalues"):
        assert np.array_equal(getattr(a, name), getattr(b, name))
    idx = np.argmax(np.abs(a.U), axis=0)
    assert np.all(a.U[idx, np.arange(a.d)] > 0)
    assert a.svd_driver in ("gesdd", "gesvd")
    assert not a.U.flags.writeable and not a.V.flags.writeable


# ------------------------------------------------------------------ 7 ------

def _rank_ratio(x, L):
    M = x.shape[1]
    dec = decompose(trajectory_matrix(x, L), M, L)
    return dec.singular_values / dec.singular_values[0]


def test_07_common_sinusoid_has_rank_two_and_equal_pair():
    P, L, K, M = 12, 48, 192, 4
    N = L + K - 1
    n = np.arange(N)
    r = rng(8)
    amp = r.uniform(0.5, 2.0, M)
    ph = r.uniform(0, 2 * np.pi, M)
    x = amp * np.cos(2 * np.pi * n[:, None] / P + ph)
    s = _rank_ratio(x, L)
    assert s[2] < 1e-12
    assert abs(s[0] - s[1]) / s[0] < 1e-10
    # univariate case as well
    s1 = _rank_ratio(x[:, :1], L)
    assert s1[2] < 1e-12 and abs(s1[0] - s1[1]) < 1e-10


def test_07_two_frequencies_rank_four():
    N, L = 240, 60
    n = np.arange(N)[:, None]
    x = np.hstack([np.cos(2 * np.pi * n / 12 + 0.3),
                   2 * np.sin(2 * np.pi * n / 12),
                   np.cos(2 * np.pi * n / 31 + 1.0)])
    s = _rank_ratio(x, L)
    assert s[3] > 1e-6 and s[4] < 1e-12


def test_07_polynomial_and_exponential_ranks():
    N, L = 150, 40
    n = np.arange(N, dtype=float)[:, None]
    lin = np.hstack([0.5 + 0.01 * n, -2.0 + 0.03 * n])
    s = _rank_ratio(lin, L)
    assert s[1] > 1e-8 and s[2] < 1e-12
    quad = np.hstack([1 + 0.1 * n + 0.002 * n ** 2, 3 - 0.05 * n ** 2 / 100])
    s = _rank_ratio(quad, L)
    assert s[2] > 1e-10 and s[3] < 1e-12
    a = 1.01
    expo = np.hstack([2.0 * a ** n, -0.7 * a ** n, 0.1 * a ** n])
    s = _rank_ratio(expo, L)
    assert s[1] < 1e-12


# ------------------------------------------------------- 9 (parameters) ----

def test_09_params_reject_untestable_monte_carlo():
    from models.mssa.types import MSSAParams
    with pytest.raises(MSSAParamError):
        MSSAParams(n_surrogates=10, alpha=0.05)          # 1/11 > 0.05
    MSSAParams(n_surrogates=19, alpha=0.05)              # 1/20 == alpha
    MSSAParams(noise_method="cumulative_energy", n_surrogates=0)
    with pytest.raises(MSSAParamError):
        MSSAParams(transform="price")
    p = MSSAParams()
    assert p.params_hash() == MSSAParams().params_hash()
    assert p.params_hash() != MSSAParams(window_length=64).params_hash()


def test_12_window_validation():
    x = rng().standard_normal((10, 2))
    for L in (1, 10, 11):
        with pytest.raises(MSSAInputError):
            trajectory_matrix(x, L)


# ------------------------------------------------------------------ 5 ------

from models.mssa.reconstruction import (  # noqa: E402
    elementary_reconstruction, group_reconstruction, hankelize, w_inner)


def _dec(x, L):
    return decompose(trajectory_matrix(x, L), x.shape[1], L)


@pytest.mark.parametrize("N,M,L", [(60, 2, 15), (45, 3, 30)])
def test_05_fft_hankelization_matches_naive(N, M, L):
    x = rng(11).standard_normal((N, M))
    dec = _dec(x, L)
    idx = [0, 2, 3]
    Y = (dec.U[:, idx] * dec.singular_values[idx]) @ dec.V[:, idx].T
    ref = naive_hankelize(Y, M, L)
    got = group_reconstruction(dec, idx)
    scale = np.max(np.abs(ref))
    assert np.max(np.abs(got - ref)) <= 1e-12 * scale
    ele = elementary_reconstruction(dec, idx)
    assert np.max(np.abs(ele.sum(axis=2) - ref)) <= 1e-12 * scale
    assert np.max(np.abs(hankelize(Y, M, L) - ref)) <= 1e-12 * scale
    # chunked computation (tiny budget) is identical in value
    ele_small = elementary_reconstruction(dec, idx, max_bytes=2**20)
    assert np.max(np.abs(ele_small - ele)) <= 1e-14 * scale


def test_05_hankel_operator_identities():
    N, M, L = 50, 3, 12
    K = N - L + 1
    r = rng(12)
    x = r.standard_normal((N, M))
    # H(T(x)) = x
    np.testing.assert_allclose(hankelize(trajectory_matrix(x, L), M, L),
                               x.T, rtol=0, atol=1e-14)
    # idempotency H(T(H(Y))) = H(Y)
    Y = r.standard_normal((M * L, K))
    h = hankelize(Y, M, L)
    h2 = hankelize(trajectory_matrix(h.T, L), M, L)
    np.testing.assert_allclose(h2, h, rtol=0, atol=1e-13)
    # adjoint: <Y, T(x)>_F = <H(Y), x>_w
    w = hankel_weights(N, L)
    lhs = float(np.sum(Y * trajectory_matrix(x, L)))
    rhs = w_inner(h, x.T, w)
    assert np.isclose(lhs, rhs, rtol=1e-12)
    np.testing.assert_allclose(naive_hankelize(Y, M, L), h, atol=1e-13)


# ------------------------------------------------------------------ 6 ------

@pytest.mark.parametrize("M", [1, 3, 7])
@pytest.mark.parametrize("N,L", [(80, 20), (80, 60)])     # L <= K, L > K
def test_06_completeness(M, N, L):
    x = rng(M * 100 + L).standard_normal((N, M)) * rng(1).uniform(
        0.5, 3, M)
    dec = _dec(x, L)
    rc = elementary_reconstruction(dec, range(dec.d))
    scale = np.linalg.norm(x)
    assert np.linalg.norm(rc.sum(axis=2) - x.T) <= 1e-10 * scale
    g = group_reconstruction(dec, range(dec.d))
    assert np.linalg.norm(g - x.T) <= 1e-10 * scale


# ------------------------------------------------------------------ 8 ------

from models.mssa.analysis import analyze  # noqa: E402
from models.mssa.types import MSSAParams  # noqa: E402


def _trend_plus_cycle(N=239, M=3, P=12, noise=0.05, seed=21):
    n = np.arange(N, dtype=float)[:, None]
    r = rng(seed)
    a = r.uniform(0.5, 1.5, M)
    b = r.uniform(-0.02, 0.02, M)
    amp = r.uniform(0.8, 1.6, M)
    ph = r.uniform(0, 2 * np.pi, M)
    trend = a + b * n
    cyc = amp * np.cos(2 * np.pi * n / P + ph)
    return trend, cyc, noise * r.standard_normal((N, M))


def test_08_separability_and_classification():
    L = 48
    trend, cyc, eps = _trend_plus_cycle()
    x = trend + cyc + eps
    p = MSSAParams(window_length=L, transform="level", standardize="none",
                   noise_method="cumulative_energy", energy_threshold=0.995)
    res = analyze(x, p)
    kinds = res.spectrum.kind
    S = res.signal_set
    assert any(kinds[k] == "trend" for k in S)
    osc_pairs = [pr for pr in res.spectrum.pairs if pr[0] in S]
    assert osc_pairs
    P_hat = res.spectrum.period[osc_pairs[0][0]]
    assert abs(P_hat - 12.0) <= 0.5
    N = x.shape[0]
    rec = res.reconstruction
    inner = slice(L, N - L)
    err = rec.oscillatory[:, inner] - cyc.T[:, inner]
    ref = cyc.T[:, inner]
    rmse = np.sqrt(np.mean(err ** 2)) / np.sqrt(np.mean(ref ** 2))
    assert rmse < 0.05
    w = hankel_weights(N, L)
    num = w_inner(rec.trend, rec.oscillatory, w)
    den = np.sqrt(w_inner(rec.trend, rec.trend, w)
                  * w_inner(rec.oscillatory, rec.oscillatory, w))
    assert abs(num / den) < 0.05
    # signal + noise = x exactly; energy shares close to one
    np.testing.assert_allclose(rec.signal + rec.noise, x.T, atol=1e-12)
    assert np.isclose(res.energy["eta_signal"] + res.energy["eta_noise"],
                      1.0, atol=1e-12)


# ------------------------------------------------------------------ 9 ------

from models.mssa.filterbank import FilterBank  # noqa: E402
from models.mssa.spectrum import fit_null, monte_carlo_ssa  # noqa: E402


def _ar1(n, M, phi, r):
    e = r.standard_normal((n, M))
    out = np.empty_like(e)
    out[0] = e[0] / np.sqrt(1 - phi ** 2)
    for t in range(1, n):
        out[t] = phi * out[t - 1] + e[t]
    return out


def test_09_filterbank_matches_explicit_projection():
    N, M, L = 90, 4, 18
    x = rng(31).standard_normal((N, M))
    T = trajectory_matrix(x, L)
    dec = decompose(T, M, L)
    r = 6
    fb = FilterBank(dec.U_blocks()[:, :, :r], N)
    proj = fb.project(x)
    ref = dec.U[:, :r].T @ T
    assert np.max(np.abs(proj - ref.T)) <= 1e-10 * np.max(np.abs(ref))
    pcs = dec.V[:, :r] * dec.singular_values[:r]
    assert np.max(np.abs(proj - pcs)) <= 1e-10 * dec.singular_values[0]
    xs = rng(32).standard_normal((5, N, M))
    pb = fb.project(xs)
    for b in range(5):
        Tb = trajectory_matrix(xs[b], L)
        assert np.max(np.abs(pb[b] - (dec.U[:, :r].T @ Tb).T)) <= 1e-10 * \
            np.max(np.abs(Tb)) * L


def _mc_inputs(seed, N=200, M=3, L=40, sine=0.0):
    r = rng(seed)
    y = 0.01 * _ar1(N, M, 0.5, r)
    if sine:
        n = np.arange(N)[:, None]
        y = y + sine * 0.01 * np.cos(2 * np.pi * n / 10 + r.uniform(0, 6, M))
    prices = 100 * np.exp(np.vstack([np.zeros((1, M)), np.cumsum(y, 0)]))
    return prices


def test_09_monte_carlo_batch_invariance_and_pvalues():
    P = _mc_inputs(41)
    p = MSSAParams(window_length=40, transform="log_return",
                   n_surrogates=59, mc_components=8)
    res = analyze(P, p)
    y = res.preprocessed.y
    a = monte_carlo_ssa(y, res.decomposition, p, batch_size=7)
    b = monte_carlo_ssa(y, res.decomposition, p, batch_size=50)
    for name in ("lambda_null_own", "lambda_null_data", "p_value_own",
                 "p_value_data"):
        assert np.array_equal(getattr(a, name), getattr(b, name)), name
    assert a.k_signal == b.k_signal
    cnt = np.sum(a.lambda_null_own >= a.lambda_data[None, :], axis=0)
    np.testing.assert_array_equal(a.p_value_own, (1 + cnt) / (1 + 59))
    above = np.flatnonzero(a.p_value_own > p.alpha)
    assert a.k_signal == (above[0] if above.size else a.lambda_data.size)
    fit = fit_null(y, False, 0.99)
    assert np.all(np.abs(fit.phi) <= 0.99)
    np.testing.assert_allclose(np.diag(fit.corr), 1.0, atol=1e-12)
    assert np.all(np.linalg.eigvalsh(fit.corr) > 0)


def test_09_strong_sinusoid_is_significant():
    P = _mc_inputs(42, N=300, sine=6.0)
    p = MSSAParams(window_length=40, transform="log_return",
                   n_surrogates=99, mc_components=10)
    res = analyze(P, p)
    assert res.monte_carlo.k_signal >= 2
    pairs = [pr for pr in res.spectrum.pairs if set(pr) <= set(
        res.signal_set)]
    assert pairs, (res.spectrum.pairs, res.signal_set)
    assert abs(res.spectrum.period[pairs[0][0]] - 10) <= 1.0


def test_09_null_false_positive_rate():
    reps, alpha = 40, 0.05
    hits = 0
    for i in range(reps):
        P = _mc_inputs(1000 + i)
        p = MSSAParams(window_length=40, transform="log_return",
                       n_surrogates=99, mc_components=5, seed=500 + i)
        res = analyze(P, p)
        hits += int(res.monte_carlo.k_signal >= 1)
    se = np.sqrt(alpha * (1 - alpha) / reps)
    assert hits / reps <= alpha + 3 * se


def test_09_null_false_positive_rate_random_walk():
    """log_price input: random-walk null with AR(1) increments and drift."""
    reps, alpha = 40, 0.05
    hits = 0
    for i in range(reps):
        P = _mc_inputs(2000 + i)
        p = MSSAParams(window_length=40, transform="log_price",
                       n_surrogates=99, mc_components=5, seed=700 + i)
        hits += int(analyze(P, p).monte_carlo.k_signal >= 1)
    se = np.sqrt(alpha * (1 - alpha) / reps)
    assert hits / reps <= alpha + 3 * se


# ----------------------------------------------------------------- 10 ------

from models.mssa.breaks import (break_reference, break_series,  # noqa: E402
                                calibrate_break_alarm, projection_distance,
                                robust_z, z_from_reference)
from models.mssa.types import MSSABreakParams  # noqa: E402

BP_SMALL = dict(base_length=48, test_length=24, gap=0, break_rank=2,
                z_window=60, z_min_obs=20, z_in=2.0, z_out=1.0, m=3)


def _cycle_series(N, M=3, P=12, switch=None, P2=30, noise=0.3, seed=51):
    r = rng(seed)
    n = np.arange(N)
    ph = r.uniform(0, 2 * np.pi, M)
    per = np.full(N, float(P))
    if switch is not None:
        per[switch:] = P2
    # phase-continuous frequency switch
    phase = np.cumsum(2 * np.pi / per)
    y = np.cos(phase[:, None] + ph) + noise * r.standard_normal((N, M))
    return y, n


def _bp(**kw):
    d = dict(BP_SMALL)
    d.update(kw)
    return MSSABreakParams(**d)


def test_10_homogeneous_statistic_near_one():
    y, _ = _cycle_series(400)
    p = MSSAParams(window_length=12, transform="level",
                   noise_method="cumulative_energy")
    bs = break_series(y, p, _bp())
    assert 0.8 <= np.nanmedian(bs.S) <= 1.5
    np.testing.assert_allclose(np.nansum(bs.channel_contrib, axis=1), 1.0,
                               atol=1e-12)
    assert np.all(bs.identifiable)
    np.testing.assert_allclose(bs.delta_explained, bs.e_in - bs.e_out)


def test_10_frequency_switch_detected_and_causal():
    t_star = 300
    y, _ = _cycle_series(420, switch=t_star)
    p = MSSAParams(window_length=12, transform="level",
                   noise_method="cumulative_energy")
    bp = _bp()
    bs = break_series(y, p, bp)
    idx = bs.eval_idx
    after = (idx >= t_star) & (idx <= t_star + bp.test_length)
    assert np.nanmax(bs.z[after]) >= bp.z_in
    # causality: perturbing y[t*:] leaves every t < t* bit-identical
    y2 = y.copy()
    y2[t_star:] += rng(99).standard_normal(y2[t_star:].shape) * 5.0
    bs2 = break_series(y2, p, bp)
    before = idx < t_star
    for name in ("S", "e_in", "e_out", "energy_ratio", "subspace_dist",
                 "delta_eta", "z", "channel_contrib"):
        a = getattr(bs, name)[before]
        b = getattr(bs2, name)[before]
        assert np.array_equal(a, b, equal_nan=True), name
    assert np.array_equal(bs.alarm_state[before], bs2.alarm_state[before])


def test_10_scale_invariance_of_S_and_scale_ratio():
    y, _ = _cycle_series(200, seed=52)
    p = MSSAParams(window_length=12, transform="level", standardize="scale",
                   noise_method="cumulative_energy")
    bp = _bp()
    t = y.shape[0] - 1
    c = 3.7
    y2 = y.copy()
    y2[t - bp.test_length + 1:] *= c
    a = break_series(y, p, bp, eval_idx=[t])
    b = break_series(y2, p, bp, eval_idx=[t])
    np.testing.assert_allclose(b.S, a.S, rtol=1e-10)
    np.testing.assert_allclose(b.energy_ratio, c ** 2 * a.energy_ratio,
                               rtol=1e-10)


def test_10_projection_distance_extremes():
    Q, _ = np.linalg.qr(rng(53).standard_normal((20, 6)))
    A, B = Q[:, :3], Q[:, 3:]
    assert projection_distance(A, A) <= 1e-7
    assert abs(projection_distance(A, B) - 1.0) <= 1e-12
    R, _ = np.linalg.qr(rng(54).standard_normal((3, 3)))
    assert projection_distance(A, A @ R) <= 1e-7          # same span


@pytest.mark.parametrize("M,L", [(3, 12), (12, 12)])     # ML <= K_B, > K_B
def test_10_gram_path_matches_svd_path(M, L):
    y, _ = _cycle_series(260, M=M, seed=55)
    p = MSSAParams(window_length=L, transform="level",
                   noise_method="cumulative_energy")
    bp = _bp()
    bs = break_series(y, p, bp)
    NB, NT, r = bp.base_length, bp.test_length, bp.break_rank
    for t in bs.eval_idx[::37]:
        yb = y[t - NT - NB + 1:t - NT + 1]
        yt = y[t - NT + 1:t + 1]
        mu, s = yb.mean(0), yb.std(0, ddof=1)
        TB = trajectory_matrix((yb - mu) / s, L)
        TT = trajectory_matrix((yt - mu) / s, L)
        U, sv, _ = np.linalg.svd(TB, full_matrices=False)
        e_in = np.sum(sv[:r] ** 2) / np.sum(sv ** 2)
        A = U[:, :r].T @ TT
        e_out = np.sum(A * A) / np.sum(TT * TT)
        S = (1 - e_out) / (1 - e_in)
        i = int(np.flatnonzero(bs.eval_idx == t)[0])
        assert np.isclose(bs.e_in[i], e_in, rtol=1e-9)
        assert np.isclose(bs.e_out[i], e_out, rtol=1e-9)
        assert np.isclose(bs.S[i], S, rtol=1e-9)


def test_10_chunking_invariance():
    y, _ = _cycle_series(300, M=4, seed=56)
    big = MSSAParams(window_length=12, transform="level",
                     noise_method="cumulative_energy")
    small = MSSAParams(window_length=12, transform="level",
                       noise_method="cumulative_energy", max_bytes=2 ** 20)
    a = break_series(y, big, _bp())
    b = break_series(y, small, _bp())
    for name in ("S", "e_in", "e_out", "subspace_dist", "z",
                 "channel_contrib"):
        assert np.array_equal(getattr(a, name), getattr(b, name),
                              equal_nan=True), name


def test_10_robust_z_is_strictly_causal():
    S = rng(57).standard_normal(100)
    z = robust_z(S, window=30, min_obs=10)
    assert np.all(np.isnan(z[:10])) and np.isfinite(z[10])
    i = 50
    past = S[i - 30:i]
    med = np.median(past)
    mad = np.median(np.abs(past - med))
    assert np.isclose(z[i], (S[i] - med) / (1.4826 * mad), rtol=1e-12)
    S2 = S.copy()
    S2[i] = 1e6                                   # the current value only
    assert np.array_equal(robust_z(S2, 30, 10)[:i], z[:i], equal_nan=True)


def test_10_reference_and_calibration():
    y, _ = _cycle_series(300, seed=58)
    p = MSSAParams(window_length=12, transform="level",
                   noise_method="cumulative_energy")
    bp = _bp()
    bs = break_series(y, p, bp)
    ref = break_reference(bs, p, bp, k_signal=2, pairs=[(0, 1)])
    assert ref.n_obs >= bp.z_min_obs and ref.mad > 0
    z = z_from_reference(bs.S[-1:], ref)
    tail = bs.S[-bp.z_window:]
    tail = tail[np.isfinite(tail)]
    med = np.median(tail)
    mad = np.median(np.abs(tail - med))
    assert np.isclose(z[0], (bs.S[-1] - med) / (1.4826 * mad))
    assert len(ref.reference_hash()) == 64
    cal = calibrate_break_alarm(y, p, bp, n_series=3, series_len=250,
                                seed=1)
    assert cal["arl0_days"] > 0 and cal["n_series"] == 3


# ----------------------------------------------------------------- 11 ------

from models.allocation.features import OK  # noqa: E402
from models.mssa.features import (MSSA_GLOBAL_SCHEMA,  # noqa: E402
                                  feature_vector_from_result)


def _panel(N=420, M=5, seed=61):
    r = rng(seed)
    f = r.standard_normal((N, 2)) * 0.01
    load = r.uniform(0.3, 1.0, (2, M))
    ret = f @ load + 0.006 * r.standard_normal((N, M))
    n = np.arange(N)[:, None]
    ret += 0.004 * np.cos(2 * np.pi * n / 21 + r.uniform(0, 6, M))
    return 100 * np.exp(np.cumsum(ret, axis=0))


def _small_breaks():
    return MSSABreakParams(base_length=60, test_length=30, gap=0,
                           break_rank=2, z_window=80, z_min_obs=20)


def test_11_shares_and_feature_vector():
    P = _panel()
    p = MSSAParams(window_length=25, analysis_length=200, n_surrogates=99,
                   mc_components=10)
    res = analyze(P, p, [f"T{i}" for i in range(5)], _small_breaks())
    e = res.energy
    assert np.isclose(e["eta_signal"] + e["eta_noise"], 1.0, atol=1e-12)
    for k in ("eta_trend", "eta_osc", "eta_other", "eta_signal"):
        assert 0.0 <= e[k] <= 1.0
    assert np.all((res.channel_signal_share >= 0)
                  & (res.channel_signal_share <= 1))
    assert np.isclose(np.mean(res.mode1_loading_rel), 1.0, rtol=1e-12)
    fv = feature_vector_from_result(res)
    arr, mask = fv.to_array()
    assert arr.shape == (len(MSSA_GLOBAL_SCHEMA),)
    for i, (v, s) in enumerate(zip(fv.values, fv.statuses)):
        assert (v is None) == np.isnan(arr[i]) == (not mask[i])
        assert (v is None) == (s != OK)
    assert fv.get("mssa_n_signal") == len(res.signal_set)
    feats = fv.to_features()
    assert [f.name for f in feats] == list(MSSA_GLOBAL_SCHEMA)
    assert all(f.tag == "mssa_risk_context" for f in feats)
    assert all((f.value is None) == (f.status != OK) for f in feats)
    contrib = fv.asset_matrix()[:, 2]
    assert np.isclose(np.nansum(contrib), 1.0, atol=1e-12)
    h = fv.content_hash()
    assert h == feature_vector_from_result(res).content_hash()
    res2 = analyze(P, MSSAParams(window_length=26, analysis_length=200,
                                 n_surrogates=99, mc_components=10),
                   [f"T{i}" for i in range(5)], _small_breaks())
    assert feature_vector_from_result(res2).content_hash() != h
    d = res.to_dict(max_components=10, max_breaks=30)
    import json
    json.dumps(d, allow_nan=False)
    assert len(d["spectrum"]["eigenvalues"]) == 10
    assert len(d["breaks"]["S"]) == 30


# ----------------------------------------------------------------- 12 ------

def test_12_degenerate_inputs_raise_typed_errors():
    P = _panel(N=120, M=3)
    with pytest.raises(MSSAInputError):                    # N < L + 1
        analyze(P, MSSAParams(window_length=150, n_surrogates=99))
    with pytest.raises(MSSAParamError):                    # L < 2
        MSSAParams(window_length=1)
    bad = P.copy()
    bad[5, 1] = np.nan
    with pytest.raises(MSSAInputError):
        analyze(bad, MSSAParams(window_length=20, n_surrogates=99))
    bad = P.copy()
    bad[7, 0] = -1.0
    with pytest.raises(MSSAInputError):
        analyze(bad, MSSAParams(window_length=20, n_surrogates=99))
    idx = np.arange(120)
    idx[50] = idx[49]
    with pytest.raises(MSSAInputError):
        analyze(P, MSSAParams(window_length=20, n_surrogates=99),
                index=idx)
    const = P.copy()
    const[:, 2] = 50.0
    with pytest.raises(MSSAInputError, match="zero-variance"):
        analyze(const, MSSAParams(window_length=20, n_surrogates=99),
                ["A", "B", "C"])
    with pytest.raises(MSSAParamError):                    # N_T < L
        MSSABreakParams(test_length=10).validate_against(20)
    res = analyze(P[:, :1], MSSAParams(window_length=20, n_surrogates=99))
    assert res.decomposition.M == 1 and res.decomposition.d == 20


# ----------------------------------------- regressions (independent review) --

def test_review_test_window_equal_to_L_is_valid():
    y, _ = _cycle_series(200, seed=81)
    p = MSSAParams(window_length=12, transform="level",
                   noise_method="cumulative_energy")
    bp = _bp(test_length=12)                       # N_T == L -> K_T == 1
    bp.validate_against(12)
    bs = break_series(y, p, bp)
    assert len(bs) > 0 and np.all(np.isfinite(bs.e_out))


def test_review_negative_z_out_rejected():
    with pytest.raises(MSSAParamError):
        MSSABreakParams(z_out=-0.5)
    MSSABreakParams(z_out=0.0)


def test_review_pad_length_as_specified():
    import scipy.fft as sfft
    from models.mssa.spectrum import pad_length
    for L in (12, 35, 63, 100):
        assert pad_length(L) == sfft.next_fast_len(max(8 * L, 256))
    assert pad_length(63) == 504


def test_review_constant_base_window_is_not_identifiable():
    y, _ = _cycle_series(260, seed=82)
    y[100:180, 1] = 0.7                       # flat over a whole base window
    p = MSSAParams(window_length=12, transform="level",
                   noise_method="cumulative_energy")
    bp = _bp()
    bs = break_series(y, p, bp)
    t = bs.eval_idx
    base_end = t - bp.test_length - bp.gap
    base_start = base_end - bp.base_length + 1
    flat = (base_start >= 100) & (base_end < 180)
    assert flat.any()
    names = ("S", "e_in", "e_out", "energy_ratio", "delta_explained",
             "subspace_dist")
    for name in names:
        assert np.all(np.isnan(getattr(bs, name)[flat])), name
    assert np.all(np.isnan(bs.channel_contrib[flat]))
    assert not bs.identifiable[flat].any()


def test_review_break_failure_degrades_only_the_break_block():
    P = _panel(N=150, M=3)
    bp = MSSABreakParams(base_length=200, test_length=40, break_rank=2,
                         z_window=60, z_min_obs=20)
    res = analyze(P, MSSAParams(window_length=20, n_surrogates=99), None,
                  MSSABreakParams(**{**bp.to_dict(), "base_length": 140}))
    assert res.breaks is None or len(res.breaks) == 0
    res = analyze(P, MSSAParams(window_length=20, n_surrogates=99), None,
                  MSSABreakParams(**{**bp.to_dict(), "break_rank": 500}))
    assert res.breaks is None and res.meta["breaks_error"]
    assert any("break series unavailable" in w for w in res.warnings)
    fv = feature_vector_from_result(res)
    assert fv.status("mssa_break_s") == "unavailable"
    assert fv.get("mssa_signal_share") is not None


def test_review_anonymous_id_regex_is_strict():
    res = analyze(_panel(N=150, M=2), MSSAParams(window_length=20,
                                                 n_surrogates=99),
                  ["X", "Y"])
    fv = feature_vector_from_result(res)
    fv.to_llm_payload({"X": "A001", "Y": "A002"})
    for bad in ("A001\n", "A١٢٣", "A01", "a001", "A0001"):
        with pytest.raises(MSSAParamError):
            fv.to_llm_payload({"X": bad, "Y": "A002"})
