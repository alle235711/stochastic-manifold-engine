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
