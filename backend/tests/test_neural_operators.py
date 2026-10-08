"""
Mathematical tests of models.neural_operator_gp (master prompt §5).

Numbering follows the prompt: 1-7 Laplacian, 9-13 spectral filter / GFT,
14-17 kernel, 18 non-linear Sigma(x), 19-20 GP, 21-24 training, 25-27
evaluation / directions. Fixed seeds; float64 everywhere. The ML extra is
required here: ``pytest.importorskip`` is only a guard for environments
without ``backend/requirements-ml.txt`` (the verification run has 0 skips).
"""

from __future__ import annotations

import numpy as np
import pytest

torch = pytest.importorskip("torch")
gpytorch = pytest.importorskip("gpytorch")

from models.neural_operator_gp.graph import (  # noqa: E402
    HybridGraphLaplacian, is_connected, knn_edges, mst_edges,
    normalized_laplacian, normalized_laplacian_np, static_graph)
from models.neural_operator_gp.preprocessing import (  # noqa: E402
    build_dataset, ewma_scale, log_returns)
from models.neural_operator_gp.spectral import (  # noqa: E402
    ChebyshevGraphFilter, band_energy_shares, chebyshev_apply,
    graph_fourier_basis, gft, igft, spectral_apply, spectral_apply_basis)
from models.neural_operator_gp.types import NOGPParams  # noqa: E402
from models.rough_volatility.proxies import ewma_standardize  # noqa: E402

DT = torch.float64


# ------------------------------------------------------------------ helpers --

def factor_returns(T, N, seed, n_factors=2, idio=0.8):
    r = np.random.default_rng(seed)
    f = r.standard_normal((T, n_factors))
    B = r.uniform(0.2, 1.0, (n_factors, N))
    return f @ B + idio * r.standard_normal((T, N))


def random_connected_adjacency(N, seed, p=0.3):
    """Random weighted graph forced connected by a random spanning path."""
    r = np.random.default_rng(seed)
    A = np.where(r.uniform(size=(N, N)) < p, r.uniform(0.1, 1.0, (N, N)), 0)
    A = np.triu(A, 1)
    perm = r.permutation(N)
    A[perm[:-1], perm[1:]] = r.uniform(0.1, 1.0, N - 1)
    A = A + A.T
    A = np.maximum(A, A.T)
    np.fill_diagonal(A, 0.0)
    return A


def eigs(L):
    return np.linalg.eigvalsh(np.asarray(L))


def hybrid(n_feat=6, seed=0, gamma=0.3):
    torch.manual_seed(seed)
    return HybridGraphLaplacian(n_feat, embed_dim=8, hidden=16,
                                gamma_init=gamma)


# ----------------------------------------------------- preprocessing (3.1) --

def test_ewma_matches_ewma_standardize_bit_for_bit():
    rng = np.random.default_rng(1)
    r = rng.standard_normal((400, 7)) * rng.uniform(0.005, 0.03, 7)
    r[50:60, 3] = 0.0
    y, sigma = ewma_scale(r, 0.94, 20)
    for j in range(r.shape[1]):
        ref = ewma_standardize(r[:, j], 0.94, 20)
        assert np.array_equal(y[:, j], ref, equal_nan=True)
    # sigma_{t-1} is the scale of y_t and sigma_t follows the recursion
    t = np.arange(20, 400)
    assert np.allclose(y[t] * sigma[t - 1], r[t], rtol=1e-14, atol=0)
    v = sigma ** 2
    assert np.allclose(v[21:], 0.94 * v[20:-1] + 0.06 * r[21:] ** 2,
                       rtol=1e-13, atol=0)


def test_dataset_windows_targets_and_scale():
    P = NOGPParams(window=5, graph_window=30, ewma_burn_in=10)
    rng = np.random.default_rng(2)
    closes = 100 * np.exp(np.cumsum(0.01 * rng.standard_normal((80, 4)),
                                    axis=0))
    ds = build_dataset(closes, P)
    r = log_returns(closes)
    assert ds.sample_index[0] == 10 + 30
    t = int(ds.sample_index[3])
    assert np.array_equal(ds.X[3, :, 0, :], ds.y[t - 4:t + 1].T)
    ls = np.log(ds.sigma[9:t + 1])
    z = (np.log(ds.sigma[t - 4:t + 1]) - ls.mean(0)) / ls.std(0, ddof=1)
    assert np.allclose(ds.X[3, :, 1, :], z.T, rtol=1e-12, atol=1e-12)
    assert np.array_equal(ds.target[3], ds.y[t + 1])
    assert np.array_equal(ds.scale[3], ds.sigma[t])
    assert np.allclose(ds.target[3] * ds.scale[3], r[t + 1], rtol=1e-14)
    assert np.all(np.isnan(ds.target[-1])) and ds.has_target()[:-1].all()


# -------------------------------------------------------- static graph 3.2 --

def test_static_graph_knn_union_mst_connected():
    y = factor_returns(252, 40, seed=3)
    g = static_graph(y, knn_k=5)
    A = g.adjacency
    assert np.array_equal(A, A.T) and np.all(np.diag(A) == 0)
    assert np.all(A >= 0) and is_connected(A)
    from models.metric_graph.graph import correlation_distance
    d = correlation_distance(g.corr_clipped)
    knn = knn_edges(d, 5)
    mst = mst_edges(d)
    assert np.array_equal(g.edges, knn | mst)
    assert np.all(knn.sum(1) >= 5) and int(np.triu(mst, 1).sum()) == 39
    assert g.tau == pytest.approx(np.median(d[np.triu(g.edges, 1)]))
    w = np.exp(-(d / g.tau) ** 2)
    assert np.allclose(A[g.edges], w[g.edges], rtol=1e-15, atol=0)
    assert np.all(A[~g.edges] == 0)


# ------------------------------------------------------- Laplacian 1 - 7 --

def test_01_symmetry_spectrum_and_null_vector():
    y = factor_returns(300, 25, seed=4)
    A_s = static_graph(y).adjacency
    m = hybrid(n_feat=6, seed=4)
    x = torch.randn(3, 25, 6, dtype=DT)
    with torch.no_grad():
        L, A = m(x, torch.tensor(A_s))
    Ls = normalized_laplacian(torch.tensor(A_s)).unsqueeze(0)
    for LL, AA in ((L, A), (Ls, torch.tensor(A_s).unsqueeze(0))):
        assert torch.equal(LL, LL.transpose(-1, -2))
        lam = torch.linalg.eigvalsh(LL)
        assert lam.min() >= -1e-12 and lam.max() <= 2 + 1e-12
        assert torch.all(lam[..., 0].abs() <= 1e-12)
        v = AA.sum(-1).sqrt()
        res = (LL @ v.unsqueeze(-1)).squeeze(-1).norm(dim=-1)
        assert torch.all(res <= 1e-12 * v.norm(dim=-1))
        # lambda_1 is simple: lambda_2 bounded away from 0 (connected)
        assert torch.all(lam[..., 1] > 1e-6)


@pytest.mark.parametrize("sizes", [(6, 9), (5, 7, 4), (4, 6, 5, 8)])
def test_02_zero_multiplicity_equals_components(sizes):
    rng = np.random.default_rng(len(sizes))
    n = sum(sizes)
    A = np.zeros((n, n))
    off = np.cumsum((0,) + sizes)
    for c, s in enumerate(sizes):
        A[off[c]:off[c + 1], off[c]:off[c + 1]] = \
            random_connected_adjacency(s, seed=c)
    lam = eigs(normalized_laplacian_np(A))
    assert int(np.sum(np.abs(lam) < 1e-10)) == len(sizes)
    for c in range(len(sizes) - 1):        # bridges until connected
        i, j = off[c], off[c + 1]
        A[i, j] = A[j, i] = rng.uniform(0.1, 1.0)
        lam = eigs(normalized_laplacian_np(A))
        assert int(np.sum(np.abs(lam) < 1e-10)) == len(sizes) - 1 - c
    assert int(np.sum(np.abs(lam) < 1e-10)) == 1


def test_03_sbm_lambda2_decreases_with_p_out():
    N, p_in = 100, 0.5
    p_outs = [0.4, 0.2, 0.1, 0.05, 0.025]
    block = np.repeat([0, 1], N // 2)
    same = block[:, None] == block[None, :]
    means = []
    for p_out in p_outs:
        lam2 = []
        for seed in range(20):
            r = np.random.default_rng(1000 + seed)
            prob = np.where(same, p_in, p_out)
            A = np.triu((r.uniform(size=(N, N)) < prob).astype(float), 1)
            A = A + A.T
            assert is_connected(A)
            lam2.append(eigs(normalized_laplacian_np(A))[1])
        means.append(np.mean(lam2))
    assert np.all(np.diff(means) < 0), means


@pytest.mark.parametrize("N,seed", [(6, 0), (9, 1), (12, 2), (14, 3)])
def test_04_cheeger_inequality_exact_conductance(N, seed):
    A = random_connected_adjacency(N, seed, p=0.35)
    d = A.sum(1)
    masks = ((np.arange(1, 2 ** N - 1)[:, None] >> np.arange(N)) & 1)
    S = masks.astype(float)
    cut = ((S @ A) * (1.0 - S)).sum(1)
    vol = S @ d
    h = np.min(cut / np.minimum(vol, d.sum() - vol))
    lam2 = eigs(normalized_laplacian_np(A))[1]
    assert lam2 / 2 <= h + 1e-12
    assert h <= np.sqrt(2 * lam2) + 1e-12


def test_05_weyl_perturbation_bound():
    for seed in range(5):
        r = np.random.default_rng(seed)
        A = random_connected_adjacency(30, seed)
        E = np.triu(r.uniform(-0.3, 0.3, A.shape), 1)
        E = E + E.T
        A2 = np.where(A > 0, A * (1 + E), 0.0)
        L, L2 = normalized_laplacian_np(A), normalized_laplacian_np(A2)
        gap = np.max(np.abs(eigs(L2) - eigs(L)))
        assert gap <= np.linalg.norm(L2 - L, 2) + 1e-12


def test_06_connected_bipartite_has_lambda_max_two():
    for seed, (a, b) in enumerate([(3, 4), (5, 9), (10, 10)]):
        r = np.random.default_rng(seed)
        n = a + b
        A = np.zeros((n, n))
        blk = np.where(r.uniform(size=(a, b)) < 0.6,
                       r.uniform(0.1, 1.0, (a, b)), 0.0)
        blk[np.arange(a), np.arange(a) % b] = 0.5      # connectivity
        blk[np.arange(b) % a, np.arange(b)] = 0.7
        A[:a, a:] = blk
        A[a:, :a] = blk.T
        assert is_connected(A)
        assert eigs(normalized_laplacian_np(A))[-1] == pytest.approx(
            2.0, abs=1e-12)


def test_07_adaptive_part_and_gamma_zero_gives_static_laplacian():
    y = factor_returns(300, 20, seed=7)
    A_s = torch.tensor(static_graph(y).adjacency)
    m = hybrid(n_feat=6, seed=7)
    x = torch.randn(4, 20, 6, dtype=DT)
    with torch.no_grad():
        At = m.adaptive_adjacency(x)
        assert torch.equal(At, At.transpose(-1, -2))
        assert torch.all(At >= 0)
        assert torch.all(torch.diagonal(At, dim1=-2, dim2=-1) == 0)
        m.gamma_raw.fill_(-1e4)                    # softplus -> exactly 0
        assert m.gamma.item() == 0.0
        L, _ = m(x, A_s)
        Ls = normalized_laplacian(A_s)
        assert torch.equal(L, Ls.expand_as(L))


# ------------------------------------------------- spectral filter 9 - 13 --

def _theta(c_out, c_in, K=6, seed=0):
    g = torch.Generator().manual_seed(seed)
    return torch.randn(K + 1, c_out, c_in, generator=g, dtype=DT)


def cycle_adjacency(n):
    A = np.zeros((n, n))
    i = np.arange(n)
    A[i, (i + 1) % n] = A[(i + 1) % n, i] = 1.0
    return A


def test_09_chebyshev_equals_eigh_evaluation():
    y = factor_returns(300, 20, seed=9)
    A_s = torch.tensor(static_graph(y).adjacency)
    m = hybrid(n_feat=6, seed=9)
    with torch.no_grad():
        L, _ = m(torch.randn(3, 20, 6, dtype=DT), A_s)
    X = torch.randn(3, 20, 5, dtype=DT)
    th = _theta(4, 5)
    Ys = chebyshev_apply(L, X, th)
    Ye = spectral_apply(L, X, th)
    assert torch.allclose(Ys, Ye, rtol=0, atol=1e-10)


def test_10_rotation_invariance_in_degenerate_eigenspaces():
    n = 12
    L = torch.tensor(normalized_laplacian_np(cycle_adjacency(n)))
    lam, U = graph_fourier_basis(L)
    gaps = torch.diff(lam)
    assert int((gaps.abs() < 1e-9).sum()) >= 4          # degenerate pairs
    gen = torch.Generator().manual_seed(10)
    U2 = U.clone()
    start = 0
    while start < n:
        stop = start + 1
        while stop < n and abs(lam[stop] - lam[start]) < 1e-9:
            stop += 1
        k = stop - start
        Q, _ = torch.linalg.qr(torch.randn(k, k, generator=gen, dtype=DT))
        U2[:, start:stop] = U[:, start:stop] @ Q
        start = stop
    U2 = U2 * torch.where(torch.rand(n, generator=gen) < 0.5, -1.0, 1.0
                          ).to(DT)
    assert torch.allclose(U2 @ torch.diag(lam) @ U2.T, L, atol=1e-12)
    X = torch.randn(n, 3, dtype=DT)
    th = _theta(2, 3, seed=11)
    Y1 = spectral_apply_basis(lam, U, X, th)
    Y2 = spectral_apply_basis(lam, U2, X, th)
    assert torch.allclose(Y1, Y2, rtol=0, atol=1e-10)
    assert torch.allclose(Y1, chebyshev_apply(L, X, th), rtol=0, atol=1e-10)


def test_11_permutation_equivariance_filter_and_laplacian():
    N = 18
    y = factor_returns(300, N, seed=11)
    A_s = torch.tensor(static_graph(y).adjacency)
    perm = torch.tensor(np.random.default_rng(11).permutation(N))
    m = hybrid(n_feat=6, seed=11)
    x = torch.randn(2, N, 6, dtype=DT)
    with torch.no_grad():
        L, _ = m(x, A_s)
        Lp, _ = m(x[:, perm], A_s[perm][:, perm])
    assert torch.allclose(Lp, L[:, perm][:, :, perm], rtol=0, atol=1e-12)
    flt = ChebyshevGraphFilter(5, 4, order=6)
    X = torch.randn(2, N, 5, dtype=DT)
    with torch.no_grad():
        Y = flt(L, X)
        Yp = flt(Lp, X[:, perm])
    assert torch.allclose(Yp, Y[:, perm], rtol=0, atol=1e-12)


def test_12_parseval_inverse_gft_and_band_shares():
    y = factor_returns(300, 22, seed=12)
    L = torch.tensor(normalized_laplacian_np(static_graph(y).adjacency))
    lam, U = graph_fourier_basis(L)
    x = torch.randn(5, 22, dtype=DT)
    xh = gft(U, x)
    assert torch.allclose(xh.norm(dim=-1), x.norm(dim=-1), rtol=1e-13)
    assert torch.allclose(igft(U, xh), x, rtol=0, atol=1e-12)
    sh = band_energy_shares(lam, U, x)
    assert torch.allclose(sh.sum(-1), torch.ones(5, dtype=DT), atol=1e-12)
    # the constant-degree direction D^{1/2} 1 is pure low frequency
    v = torch.tensor(static_graph(y).degree()).sqrt()
    assert band_energy_shares(lam, U, v)[0] == pytest.approx(1.0, abs=1e-12)


def test_13_gradcheck_filter_and_hybrid_laplacian():
    n = 8
    Lc = torch.tensor(normalized_laplacian_np(cycle_adjacency(n)))
    X = torch.randn(n, 3, dtype=DT, requires_grad=True)
    th = _theta(2, 3, K=4).requires_grad_(True)
    assert torch.autograd.gradcheck(
        lambda X_, t_: chebyshev_apply(Lc, X_, t_), (X, th))
    # degenerate spectrum: the Chebyshev path has finite gradients
    out = chebyshev_apply(Lc, X, th).pow(2).sum()
    gX, gt = torch.autograd.grad(out, (X, th))
    assert torch.isfinite(gX).all() and torch.isfinite(gt).all()
    A_s = torch.tensor(random_connected_adjacency(n, 13))
    m = hybrid(n_feat=4, seed=13)
    x = torch.randn(n, 4, dtype=DT, requires_grad=True)
    assert torch.autograd.gradcheck(lambda x_: m(x_, A_s)[0], (x,))
    assert torch.autograd.gradcheck(
        lambda x_, t_: chebyshev_apply(m(x_, A_s)[0], X.detach(), t_),
        (x, th))
