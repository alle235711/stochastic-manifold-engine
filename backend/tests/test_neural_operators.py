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
    chebyshev_response, graph_fourier_basis, gft, igft, spectral_apply,
    spectral_apply_basis)
from models.neural_operator_gp.types import (  # noqa: E402
    NOGPInputError, NOGPParams, NOGPResourceError)
from models.rough_volatility.proxies import ewma_standardize  # noqa: E402

DT = torch.float64


# ------------------------------------------------------------------ helpers --

@pytest.fixture(autouse=True)
def _fixed_global_seed():
    """Every test starts from the same global torch / numpy RNG state, so
    draws from the global generators (and default nn.Linear inits) do not
    depend on which tests ran before."""
    torch.manual_seed(20261008)
    np.random.seed(20261008)
    yield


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
    P = NOGPParams(window=5, graph_window=30, ewma_burn_in=10,
                   logvol_window=20)
    rng = np.random.default_rng(2)
    closes = 100 * np.exp(np.cumsum(0.01 * rng.standard_normal((80, 4)),
                                    axis=0))
    ds = build_dataset(closes, P)
    r = log_returns(closes)
    assert ds.sample_index[0] == 10 + 30
    t = int(ds.sample_index[3])
    assert np.array_equal(ds.X[3, :, 0, :], ds.y[t - 4:t + 1].T)
    ls = np.log(ds.sigma[t - 19:t + 1])          # rolling 20-day window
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
        # the definition: softplus(<e_i, e_j> / sqrt(d_e)) off the diagonal
        e = m.embeddings(x)
        G = e @ e.transpose(-1, -2) / np.sqrt(8)
        ref = torch.nn.functional.softplus(G) * (1 - torch.eye(20, dtype=DT))
        assert torch.allclose(At, ref, rtol=0, atol=1e-14)
        _, A = m(x, A_s)
        assert torch.allclose(A, A_s + m.gamma * At, rtol=0, atol=1e-14)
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


def test_09_response_is_chebyshev_series_at_lambda_minus_one():
    """W(lambda) = sum_k Theta_k T_k(lambda - 1), checked against numpy."""
    from numpy.polynomial import chebyshev as C
    th = _theta(2, 3, K=6, seed=9)
    lam = torch.linspace(0.0, 2.0, 41, dtype=DT)
    W = chebyshev_response(lam, th)                  # (41, 2, 3)
    for o in range(2):
        for i in range(3):
            ref = C.chebval(lam.numpy() - 1.0, th[:, o, i].numpy())
            assert np.allclose(W[:, o, i].numpy(), ref, rtol=0, atol=1e-12)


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
    # band boundaries [0, 2/3), [2/3, 4/3), [4/3, 2] on a known spectrum,
    # for the torch and the numpy (features) implementations
    from models.neural_operator_gp.features import band_shares_np
    lam_k = torch.tensor([0.0, 0.5, 2 / 3, 1.0, 4 / 3 - 1e-12, 4 / 3, 2.0],
                         dtype=DT)
    Q, _ = torch.linalg.qr(torch.randn(7, 7, dtype=DT))
    w = torch.tensor([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0], dtype=DT)
    xk = Q @ w                                     # GFT coefficients = w
    want = torch.tensor([1 + 4, 9 + 16 + 25, 36 + 49], dtype=DT) / 140
    assert torch.allclose(band_energy_shares(lam_k, Q, xk), want,
                          rtol=0, atol=1e-14)
    assert np.allclose(band_shares_np(lam_k.numpy(), Q.numpy(), xk.numpy()),
                       want.numpy(), rtol=0, atol=1e-14)
    assert np.allclose(band_shares_np(lam.numpy(), U.numpy(), x[0].numpy()),
                       sh[0].numpy(), rtol=0, atol=1e-14)


def test_13_gradcheck_filter_and_hybrid_laplacian():
    n = 8
    Lc = torch.tensor(normalized_laplacian_np(cycle_adjacency(n)))
    X = torch.randn(n, 3, dtype=DT, requires_grad=True)
    th = _theta(2, 3, K=4).requires_grad_(True)
    assert torch.autograd.gradcheck(
        lambda X_, t_: chebyshev_apply(Lc, X_, t_), (X, th))
    # degenerate spectrum: the Chebyshev path has finite gradients
    Lg = Lc.clone().requires_grad_(True)
    out = chebyshev_apply(Lg, X, th).pow(2).sum()
    gX, gt, gL = torch.autograd.grad(out, (X, th, Lg))
    assert torch.isfinite(gX).all() and torch.isfinite(gt).all()
    assert torch.isfinite(gL).all()               # w.r.t. L too (eigh: NaN)
    assert torch.autograd.gradcheck(
        lambda L_: chebyshev_apply(L_, X.detach(), th.detach()), (Lg,))
    A_s = torch.tensor(random_connected_adjacency(n, 13))
    m = hybrid(n_feat=4, seed=13)
    x = torch.randn(n, 4, dtype=DT, requires_grad=True)
    assert torch.autograd.gradcheck(lambda x_: m(x_, A_s)[0], (x,))
    assert torch.autograd.gradcheck(
        lambda x_, t_: chebyshev_apply(m(x_, A_s)[0], X.detach(), t_),
        (x, th))


# ----------------------------------------------------------- kernel 14 - 17 --

from gpytorch.kernels import RBFKernel  # noqa: E402

from models.neural_operator_gp.gp import (  # noqa: E402
    LatentGP, exact_log_likelihood, sgpr_bound)
from models.neural_operator_gp.kernels import (  # noqa: E402
    NonStationaryPaciorekKernel, SigmaField, paciorek_matrix, small_cholesky)

U_ROUND = 2.0 ** -53


class ConstantField(torch.nn.Module):
    """Sigma(z) = Sig0, sigma(z) = s0 for every z (test 14)."""

    def __init__(self, Sig0, s0):
        super().__init__()
        self.Sig0, self.s0 = Sig0, s0

    def forward(self, z):
        shape = z.shape[:-1]
        return (self.Sig0.expand(shape + self.Sig0.shape),
                torch.full(shape, self.s0, dtype=z.dtype))


def randomize(module, seed, scale=1.0):
    g = torch.Generator().manual_seed(seed)
    with torch.no_grad():
        for p in module.parameters():
            p.copy_(scale * torch.randn(p.shape, generator=g, dtype=p.dtype))
    return module


def numpy_paciorek(z1, z2, Sig1, Sig2, s1, s2):
    """Independent reference: explicit det / inv per pair."""
    K = np.empty((z1.shape[0], z2.shape[0]))
    for a in range(z1.shape[0]):
        for b in range(z2.shape[0]):
            S = 0.5 * (Sig1[a] + Sig2[b])
            r = z1[a] - z2[b]
            K[a, b] = (s1[a] * s2[b] * np.linalg.det(Sig1[a]) ** 0.25
                       * np.linalg.det(Sig2[b]) ** 0.25
                       / np.sqrt(np.linalg.det(S))
                       * np.exp(-r @ np.linalg.inv(S) @ r))
    return K


def test_14_reduces_to_scaled_rbf():
    ell, s0 = 0.37, 1.7
    for d in (1, 2, 4):
        Sig0 = 2 * ell ** 2 * torch.eye(d, dtype=DT)
        k = NonStationaryPaciorekKernel(d, field=ConstantField(Sig0, s0))
        z1 = torch.randn(30, d, dtype=DT)
        z2 = torch.randn(25, d, dtype=DT)
        rbf = RBFKernel().to(DT)
        rbf.lengthscale = torch.tensor(ell, dtype=DT)
        assert rbf.lengthscale.item() == ell
        with torch.no_grad():
            K = k.forward(z1, z2)
            R = s0 ** 2 * rbf(z1, z2).to_dense()
        assert torch.allclose(K, R, rtol=0, atol=1e-12)


@pytest.mark.parametrize("d", [1, 2, 4])
def test_15_symmetric_exact_diagonal_and_psd(d):
    worst = []
    for seed in range(20):
        field = randomize(SigmaField(d), seed)
        k = NonStationaryPaciorekKernel(d, field=field)
        z = torch.randn(200, d, generator=torch.Generator().manual_seed(seed),
                        dtype=DT)
        with torch.no_grad():
            K = k.matrix(z)
            _, s = field(z)
            assert torch.equal(K, K.T)
            assert torch.equal(torch.diagonal(K), s * s)
            assert torch.equal(k.forward(z, z, diag=True), s * s)
            ev = torch.linalg.eigvalsh(K)
        worst.append(float(ev.min() / torch.trace(K)))
        assert ev.min() >= -1e-10 * torch.trace(K)
    assert min(worst) >= -1e-10


def test_16_matches_independent_numpy_implementation():
    for d in (1, 2, 3):
        field = randomize(SigmaField(d), 100 + d, scale=0.5)
        z1 = torch.randn(12, d, dtype=DT)
        z2 = torch.randn(9, d, dtype=DT)
        with torch.no_grad():
            S1, s1 = field(z1)
            S2, s2 = field(z2)
            K = paciorek_matrix(z1, z2, S1, S2, s1, s2)
        ref = numpy_paciorek(z1.numpy(), z2.numpy(), S1.numpy(),
                             S2.numpy(), s1.numpy(), s2.numpy())
        assert np.allclose(K.numpy(), ref, rtol=0, atol=1e-12)
    # row chunking (one row per chunk) gives the same matrix bit for bit;
    # a budget below one row is refused
    z = torch.randn(40, 2, dtype=DT)
    f = randomize(SigmaField(2), 7)
    one_row = 40 * 8 * (3 * 4 + 6 * 2 + 24)
    with torch.no_grad():
        S, s = f(z)
        assert torch.equal(paciorek_matrix(z, z, S, S, s, s, 2 ** 20),
                           paciorek_matrix(z, z, S, S, s, s, one_row))
        with pytest.raises(NOGPResourceError):
            paciorek_matrix(z, z, S, S, s, s, one_row - 1)
    # under autograd the chunks are recomputed in backward (checkpoint)
    # when their saved tensors exceed the budget: same values, same grads
    zz = z.clone().requires_grad_(True)
    outs = []
    for mb in (2 ** 30, 4 * one_row):
        S, s = f(zz)
        K = paciorek_matrix(zz, zz, S, S, s, s, mb)
        g, = torch.autograd.grad(K.sum(), zz)
        outs.append((K.detach(), g))
    assert torch.equal(outs[0][0], outs[1][0])
    # gradients: same terms accumulated in a different order; the error is
    # relative to the scale of the (heavily cancelling) gradient sums
    gmax = float(outs[0][1].abs().max())
    assert torch.allclose(outs[0][1], outs[1][1], rtol=0, atol=1e-8 * gmax)


@pytest.mark.parametrize("d", [1, 2, 4])
def test_17_sigma_is_spd_even_for_extreme_inputs(d):
    eps = 1e-6
    for seed in range(10):
        field = randomize(SigmaField(d, eps_sigma=eps), 200 + seed,
                          scale=1.0 + 30.0 * (seed % 3))
        g = torch.Generator().manual_seed(seed)
        base = torch.randn(64, d, generator=g, dtype=DT)
        for mag in (1.0, 1e3, 1e8, 1e15, 1e100):
            z = base * mag
            with torch.no_grad():
                Sig, sig = field(z)
            assert torch.isfinite(Sig).all() and torch.isfinite(sig).all()
            assert torch.equal(Sig, Sig.transpose(-1, -2))
            assert torch.all(sig > 0)
            ev = torch.linalg.eigvalsh(Sig)
            norm2 = ev[..., -1]
            assert torch.all(ev[..., 0] >= eps - 8 * d * U_ROUND * norm2)
            _, info = torch.linalg.cholesky_ex(
                Sig - 0.5 * eps * torch.eye(d, dtype=DT))
            assert int(info.abs().sum()) == 0


def test_13_gradcheck_kernel_and_small_cholesky():
    field = randomize(SigmaField(2), 31, scale=0.5)
    k = NonStationaryPaciorekKernel(2, field=field)
    z1 = torch.randn(5, 2, dtype=DT, requires_grad=True)
    z2 = torch.randn(4, 2, dtype=DT, requires_grad=True)
    assert torch.autograd.gradcheck(lambda a, b: k.forward(a, b), (z1, z2))
    assert torch.autograd.gradcheck(lambda a: k.matrix(a), (z1,))
    A = torch.randn(50, 4, 4, dtype=DT)
    S = A @ A.transpose(-1, -2) + 0.1 * torch.eye(4, dtype=DT)
    Lf = small_cholesky(lambda i, j: S[..., i, j], 4)
    L = torch.zeros_like(S)
    for i in range(4):
        for j in range(i + 1):
            L[..., i, j] = Lf[i][j]
    assert torch.allclose(L, torch.linalg.cholesky(S), rtol=0, atol=1e-12)


# --------------------------------------------- non-linear Sigma(x), test 18 --

def _gp_logpdf(Ktt, Kts, kss, y, noise, y_test):
    C = Ktt + noise * torch.eye(Ktt.shape[0], dtype=DT)
    Lc = torch.linalg.cholesky(C)
    alpha = torch.cholesky_solve(y.unsqueeze(-1), Lc).squeeze(-1)
    mean = Kts.T @ alpha
    V = torch.linalg.solve_triangular(Lc, Kts, upper=False)
    var = kss - (V * V).sum(0) + noise
    return (-0.5 * (np.log(2 * np.pi) + torch.log(var)
                    + (y_test - mean) ** 2 / var)).mean()


class RBFModel(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.k = gpytorch.kernels.ScaleKernel(RBFKernel()).to(DT)
        self.k.base_kernel.lengthscale = torch.tensor(0.3, dtype=DT)
        self.log_noise = torch.nn.Parameter(torch.tensor(np.log(0.05),
                                                         dtype=DT))

    def K(self, a, b):
        return self.k(a, b).to_dense()

    def kdiag(self, a):
        return self.k(a, a, diag=True)


class NNPModel(torch.nn.Module):
    def __init__(self, d):
        super().__init__()
        self.k = NonStationaryPaciorekKernel(d, init_lengthscale=0.3)
        self.log_noise = torch.nn.Parameter(torch.tensor(np.log(0.05),
                                                         dtype=DT))

    def K(self, a, b):
        return self.k.forward(a, b)

    def kdiag(self, a):
        return self.k.forward(a, a, diag=True)


def _fit(model, x, y, xv, yv, seed=0, lr=1e-3, weight_decay=1e-4,
         max_steps=4000, check_every=10, patience=20):
    """Exact marginal likelihood with the settings of §3.8 (Adam, lr 1e-3,
    weight decay 1e-4) and early stopping on the validation predictive
    density, patience 20 checks (the test points are never used); the best
    state is restored."""
    import copy
    torch.manual_seed(seed)
    opt = torch.optim.Adam(model.parameters(), lr=lr,
                           weight_decay=weight_decay)
    best, best_state, bad = -np.inf, copy.deepcopy(model.state_dict()), 0
    for step in range(max_steps):
        opt.zero_grad()
        noise = torch.exp(model.log_noise).expand(y.shape)
        loss = -exact_log_likelihood(y, model.K(x, x), noise) / y.shape[0]
        loss.backward()
        opt.step()
        if (step + 1) % check_every == 0:
            v = _lpd(model, x, y, xv, yv)
            if v > best + 1e-9:
                best, best_state, bad = v, copy.deepcopy(model.state_dict()), 0
            else:
                bad += 1
                if bad >= patience:
                    break
    model.load_state_dict(best_state)
    return model


def _lpd(model, x, y, xt, yt):
    with torch.no_grad():
        return float(_gp_logpdf(model.K(x, x), model.K(x, xt),
                                model.kdiag(xt), y,
                                torch.exp(model.log_noise), yt))


def ell_star(x):
    return 0.05 + 0.45 * torch.sigmoid(8.0 * x[..., 0])


def _sample_gp(d, seed, stationary=False, n=400, n_val=100, n_test=200,
               noise=0.01):
    """One joint GP draw split into train (n = 400), validation, test."""
    g = torch.Generator().manual_seed(seed)
    tot = n + n_val + n_test
    x = 2 * torch.rand(tot, d, generator=g, dtype=DT) - 1
    ell = torch.full((tot,), 0.2, dtype=DT) if stationary else ell_star(x)
    Sig = 2 * ell[:, None, None] ** 2 * torch.eye(d, dtype=DT)
    one = torch.ones(tot, dtype=DT)
    K = paciorek_matrix(x, x, Sig, Sig, one, one)
    C = K + 1e-9 * torch.eye(tot, dtype=DT)
    f = torch.linalg.cholesky(C) @ torch.randn(tot, generator=g, dtype=DT)
    y = f + noise ** 0.5 * torch.randn(tot, generator=g, dtype=DT)
    a, b = n, n + n_val
    return x[:a], y[:a], x[a:b], y[a:b], x[b:], y[b:]


def _grid(d, m=None):
    if d == 1:
        return torch.linspace(-1, 1, m or 201, dtype=DT)[:, None]
    t = torch.linspace(-1, 1, m or 41, dtype=DT)
    return torch.cartesian_prod(t, t)


def _spearman(a, b):
    from scipy.stats import spearmanr
    return float(spearmanr(np.asarray(a), np.asarray(b)).correlation)


TEST18 = {}


@pytest.mark.parametrize("d", [1, 2])
def test_18_learned_sigma_field_is_nonlinear(d):
    """(a) Spearman >= 0.8, (b) LPD NNP > RBF on 5/5 seeds, (c) non-affine,
    (d) negative control on stationary data (CV < 0.15, LPD within 1 %)."""
    lpd_wins, spear, curv = [], [], []
    for seed in range(5):
        x, y, xv, yv, xt, yt = _sample_gp(d, seed)
        nnp = _fit(NNPModel(d), x, y, xv, yv, seed=seed)
        rbf = _fit(RBFModel(), x, y, xv, yv, seed=seed)
        lpd_n, lpd_r = _lpd(nnp, x, y, xt, yt), _lpd(rbf, x, y, xt, yt)
        lpd_wins.append(lpd_n > lpd_r)
        grid = _grid(d)
        with torch.no_grad():
            ell = nnp.k.field.lengthscale(grid)
            spear.append(_spearman(ell, ell_star(grid)))
            h = 0.05
            worst = 0.0
            for e in torch.eye(d, dtype=DT):
                Sp, _ = nnp.k.field(grid + h * e)
                S0, _ = nnp.k.field(grid)
                Sm, _ = nnp.k.field(grid - h * e)
                sec = torch.linalg.matrix_norm(Sp - 2 * S0 + Sm) / h ** 2
                worst = max(worst, float(sec.max()
                                         / torch.linalg.matrix_norm(S0)
                                         .max()))
            curv.append(worst)
        TEST18[(d, seed)] = dict(lpd_nnp=lpd_n, lpd_rbf=lpd_r,
                                 spearman=spear[-1], curvature=worst)
    neg = []
    for seed in range(5):
        x, y, xv, yv, xt, yt = _sample_gp(d, 50 + seed, stationary=True)
        nnp = _fit(NNPModel(d), x, y, xv, yv, seed=seed)
        rbf = _fit(RBFModel(), x, y, xv, yv, seed=seed)
        with torch.no_grad():
            ell = nnp.k.field.lengthscale(_grid(d))
        cv = float(ell.std() / ell.mean())
        lpd_n, lpd_r = _lpd(nnp, x, y, xt, yt), _lpd(rbf, x, y, xt, yt)
        neg.append((cv, lpd_n, lpd_r))
        TEST18[(d, "neg", seed)] = dict(cv=cv, lpd_nnp=lpd_n, lpd_rbf=lpd_r)
    print(f"\n[test 18, d={d}] spearman={np.round(spear, 3).tolist()} "
          f"wins={lpd_wins} curvature={np.round(curv, 4).tolist()} "
          f"negative(cv, lpd_nnp, lpd_rbf)="
          f"{[tuple(np.round(v, 4)) for v in neg]}")
    assert min(spear) >= 0.8
    assert all(lpd_wins)
    assert min(curv) > 1e-3
    for cv, lpd_n, lpd_r in neg:
        assert cv < 0.15
        assert lpd_n >= lpd_r - 0.01 * abs(lpd_r)


# ----------------------------------------------------------------- GP 19-20 --

def _latent_gp(seed=0, d=3):
    torch.manual_seed(seed)
    P = NOGPParams(latent_dim=d)
    gp = LatentGP(P)
    randomize(gp.kernel.field, seed, scale=0.4)
    return gp


def test_19_exact_loglik_equals_manual_cholesky():
    gp = _latent_gp(19)
    z = torch.randn(4, 30, 3, dtype=DT)
    y = torch.randn(4, 30, dtype=DT)
    with torch.no_grad():
        K, psi = gp.covariance(z)
        ll = gp.log_likelihood(z, y)
        assert torch.equal(ll, exact_log_likelihood(y, K, psi))
    C = (K + torch.diag_embed(psi)).numpy()
    for b in range(4):
        Lc = np.linalg.cholesky(C[b])
        a = np.linalg.solve(Lc, y[b].numpy())
        ref = -0.5 * (a @ a) - np.log(np.diag(Lc)).sum() \
            - 0.5 * 30 * np.log(2 * np.pi)
        assert ll[b].item() == pytest.approx(ref, abs=1e-10)


def test_20_sgpr_bound_properties():
    gp = _latent_gp(20)
    z = torch.randn(3, 25, 3, dtype=DT)
    y = torch.randn(3, 25, dtype=DT)
    with torch.no_grad():
        K, psi = gp.covariance(z)
        exact = exact_log_likelihood(y, K, psi)
        kdiag = torch.diagonal(K, dim1=-2, dim2=-1)
        kern = gp.kernel
        # inducing = inputs: equality
        for b in range(3):
            zb = z[b]
            Kuu = kern.forward(zb, zb)
            bound = sgpr_bound(y[b:b + 1], Kuu, Kuu.unsqueeze(0),
                               kdiag[b:b + 1], psi[b:b + 1])
            assert bound.item() == pytest.approx(exact[b].item(), abs=1e-8)
        # nested inducing sets: bound non-decreasing and <= exact
        pool = torch.randn(40, 3, dtype=DT)
        prev = -np.inf
        for M in (1, 3, 8, 16, 30, 40):
            u = pool[:M]
            Kuu = kern.forward(u, u)
            Kun = kern.forward(u.expand(3, M, 3), z)
            bnd = sgpr_bound(y, Kuu, Kun, kdiag, psi)
            assert torch.all(bnd <= exact + 1e-10)
            assert torch.all(bnd >= prev - 1e-10)
            prev = bnd
        # the LatentGP SGPR path uses the same bound
        gp.force_sgpr = True
        gp.init_inducing(z, generator=torch.Generator().manual_seed(0))
        u = gp.inducing
        Kuu = kern.forward(u, u)
        Kun = kern.forward(u.expand(3, *u.shape), z)
        assert torch.allclose(gp.log_likelihood(z, y),
                              sgpr_bound(y, Kuu, Kun, kdiag, psi),
                              rtol=0, atol=1e-12)


# ----------------------------------------------- encoder, training 21 - 23 --

from models.neural_operator_gp.layers import (  # noqa: E402
    HGGFNO_Layer, HGGFNOEncoder)
from models.neural_operator_gp.training import (  # noqa: E402
    NOGPModel, count_parameters, dataset_tensors, deterministic,
    fit_ensemble, fit_rbf_ablation, graph_for, predict, temporal_split)

SMALL = dict(window=5, graph_window=40, ewma_burn_in=10, logvol_window=40,
             latent_dim=3,
             channels=8, n_layers=2, cheb_order=3, embed_dim=4,
             embed_hidden=8, lift_hidden=8, kernel_hidden=8, psi_hidden=8,
             n_seeds=1, batch_dates=16)


def synthetic_closes(T, N, seed, n_factors=2):
    r = np.random.default_rng(seed)
    f = r.standard_normal((T, n_factors)) * 0.01
    B = r.uniform(0.3, 1.0, (n_factors, N))
    ret = f @ B + 0.008 * r.standard_normal((T, N))
    return 100 * np.exp(np.cumsum(ret, axis=0))


def test_11_encoder_is_permutation_equivariant():
    P = NOGPParams(**SMALL)
    ds = build_dataset(synthetic_closes(120, 9, 111), P)
    A = torch.tensor(np.array(graph_for(ds, P).adjacency))
    X = torch.tensor(np.array(ds.X[:4]))
    with deterministic(0):
        enc = HGGFNOEncoder(P)
    perm = torch.as_tensor(np.random.default_rng(1).permutation(9))
    with torch.no_grad():
        z = enc(X, A)
        zp = enc(X[:, perm], A[perm][:, perm])
    assert torch.allclose(zp, z[:, perm], rtol=0, atol=1e-12)


def test_13_gradcheck_hggfno_layer():
    n, c = 7, 3
    Lc = torch.tensor(
        normalized_laplacian_np(random_connected_adjacency(n, 5)))
    with deterministic(13):
        layer = HGGFNO_Layer(c, order=3)
    X = torch.randn(n, c, dtype=DT, requires_grad=True)
    assert torch.autograd.gradcheck(lambda x_: layer(Lc, x_), (X,))


def test_21_no_lookahead_bit_for_bit():
    P = NOGPParams(**SMALL)
    closes = synthetic_closes(160, 8, 21)
    ds = build_dataset(closes, P)
    s = 40
    t = int(ds.sample_index[s])               # return index of the date
    closes2 = closes.copy()
    rng = np.random.default_rng(0)
    closes2[t + 2:] *= np.exp(np.cumsum(
        0.05 * rng.standard_normal(closes2[t + 2:].shape), axis=0))
    ds2 = build_dataset(closes2, P)
    assert np.array_equal(ds.X[:s + 1], ds2.X[:s + 1])
    assert np.array_equal(ds.scale[:s + 1], ds2.scale[:s + 1])
    assert not np.array_equal(ds.target[s], ds2.target[s])  # y_{t+1} moved
    g1, g2 = graph_for(ds, P), graph_for(ds2, P)
    assert np.array_equal(g1.adjacency, g2.adjacency)
    with deterministic(3):
        model = NOGPModel(P).eval()
    A = torch.tensor(np.array(g1.adjacency))
    with torch.no_grad():
        X1 = torch.tensor(np.array(ds.X[:s + 1]))
        X2 = torch.tensor(np.array(ds2.X[:s + 1]))
        z1, z2 = model.latent(X1, A), model.latent(X2, A)
        assert torch.equal(z1, z2)
        K1, p1 = model.covariance_from_latent(z1)
        K2, p2 = model.covariance_from_latent(z2)
        assert torch.equal(K1, K2) and torch.equal(p1, p2)


def test_22_embargo_and_untouched_test_block():
    P = NOGPParams(**SMALL)
    ds = build_dataset(synthetic_closes(220, 6, 22), P)
    fit = fit_ensemble(ds, P, max_epochs=3)
    sp = fit.split
    E = P.embargo_days
    assert E == P.window
    assert sp.train[-1] + E < sp.val[0] and sp.val[-1] + E < sp.test[0]
    assert sp.val[0] - sp.train[-1] - 1 == E
    assert sp.test[0] - sp.val[-1] - 1 == E
    h = fit.histories[0]
    tr, va, te = set(sp.train), set(sp.val), set(sp.test)
    assert set(h.touched_train) == tr and set(h.touched_val) == va
    assert not (set(h.touched_train) | set(h.touched_val)) & te
    assert max(h.touched_val) + E < min(te)
    # the audit of the DATA actually read (target-row fingerprints), not of
    # the indices: train batches only from train rows, validation exactly
    # the validation rows, nothing from the test block
    from models.neural_operator_gp.training import row_fingerprints
    _, Y = dataset_tensors(ds)
    fp = {k: set(row_fingerprints(Y[torch.as_tensor(np.array(v))]))
          for k, v in (("train", sp.train), ("val", sp.val),
                       ("test", sp.test))}
    assert len(fp["train"]) == sp.train.size        # rows are distinct
    assert set(h.read_train_fp) == fp["train"]
    assert set(h.read_val_fp) == fp["val"]
    assert not (set(h.read_train_fp) | set(h.read_val_fp)) & fp["test"]
    n = int(ds.has_target().sum())
    assert sp.test[-1] == n - 1
    split2 = temporal_split(n, P)
    assert np.array_equal(split2.test, sp.test)


def test_23_same_seed_same_weights_bit_for_bit():
    P = NOGPParams(**SMALL)
    ds = build_dataset(synthetic_closes(200, 6, 23), P)
    f1 = fit_ensemble(ds, P, max_epochs=2, seeds=[77])
    f2 = fit_ensemble(ds, P, max_epochs=2, seeds=[77])
    s1, s2 = f1.models[0].state_dict(), f2.models[0].state_dict()
    assert s1.keys() == s2.keys()
    assert all(torch.equal(s1[k], s2[k]) for k in s1)
    assert f1.histories[0].val_ll == f2.histories[0].val_ll
    f3 = fit_ensemble(ds, P, max_epochs=2, seeds=[78])
    assert not all(torch.equal(s1[k], f3.models[0].state_dict()[k])
                   for k in s1)


def test_sgpr_path_is_reachable_in_training():
    """N > exact_max_n (or force_sgpr): training initialises the inducing
    points from TRAINING latents and optimises the Titsias bound."""
    P = NOGPParams(**{**SMALL, "n_inducing": 12, "exact_max_n": 4})
    ds = build_dataset(synthetic_closes(160, 7, 31), P)
    fit = fit_ensemble(ds, P, max_epochs=2, seeds=[5])
    gp = fit.models[0].gp
    assert gp.use_sgpr(ds.n_assets) and bool(gp.inducing_ready)
    assert count_parameters(fit.models[0], n_assets=ds.n_assets) == \
        count_parameters(fit.models[0])          # inducing points are used
    X, Y = dataset_tensors(ds)
    va = torch.as_tensor(np.array(fit.split.val[:8]))
    with torch.no_grad():
        m = fit.models[0]
        z = m.latent(X[va], fit.A_static)
        bound = gp.log_likelihood(z, Y[va])
        K, psi = gp.covariance(z)
        exact = exact_log_likelihood(Y[va], K, psi)
    assert torch.all(bound <= exact + 1e-9)
    Pf = NOGPParams(**{**SMALL, "n_inducing": 12, "force_sgpr": True})
    fitf = fit_ensemble(ds, Pf, max_epochs=1, seeds=[5])
    assert fitf.models[0].gp.use_sgpr(ds.n_assets)
    assert bool(fitf.models[0].gp.inducing_ready)


def test_parameter_count_and_rbf_audit():
    P = NOGPParams(**SMALL)
    ds = build_dataset(synthetic_closes(200, 6, 32), P)
    fit = fit_ensemble(ds, P, max_epochs=2, seeds=[3])
    m = fit.models[0]
    n_ind = m.gp.inducing.numel()
    assert count_parameters(m, n_assets=6) == count_parameters(m) - n_ind
    assert fit.n_params() == count_parameters(m) - n_ind
    rbf = fit_rbf_ablation(fit, ds, max_epochs=2)
    h = rbf.histories[0]
    sp = fit.split
    assert set(h.touched_train) <= set(sp.train.tolist())
    assert set(h.touched_val) == set(sp.val.tolist())
    assert not set(h.touched_train + h.touched_val) & set(sp.test.tolist())


def test_static_graph_allows_more_assets_than_days():
    r = np.random.default_rng(40)
    y = r.standard_normal((20, 30)) + r.standard_normal((20, 1))
    g = static_graph(y, knn_k=5)
    assert is_connected(g.adjacency)
    assert np.linalg.eigvalsh(g.corr_clipped).min() > 0
    with pytest.raises(NOGPInputError):
        static_graph(y[:, :5], knn_k=5)            # N < knn_k + 1


# ------------------------------------------------ slow: regime change, 8 --

def _hac_mean_diff(x, d, lag=5):
    """OLS of x on [1, d] with Newey-West SE; returns (coef_d, se_d)."""
    Z = np.column_stack([np.ones_like(d), d])
    beta, *_ = np.linalg.lstsq(Z, x, rcond=None)
    e = x - Z @ beta
    g = Z * e[:, None]
    S = g.T @ g
    for k in range(1, lag + 1):
        w = 1 - k / (lag + 1)
        G = g[k:].T @ g[:-k]
        S += w * (G + G.T)
    ZZi = np.linalg.inv(Z.T @ Z)
    V = ZZi @ S @ ZZi
    return beta[1], float(np.sqrt(V[1, 1]))


def regime_closes(T, N, t_star, seed):
    """Two-block structure up to t_star, one common factor afterwards."""
    r = np.random.default_rng(seed)
    blk = np.repeat([0, 1], N // 2)
    ret = np.empty((T, N))
    f2 = r.standard_normal((t_star, 2)) * 0.012
    ret[:t_star] = f2[:, blk] + 0.006 * r.standard_normal((t_star, N))
    f1 = r.standard_normal(T - t_star) * 0.012
    ret[t_star:] = f1[:, None] + 0.006 * r.standard_normal((T - t_star, N))
    return 100 * np.exp(np.cumsum(ret, axis=0))


@pytest.mark.slow
def test_08_regime_change_moves_lambda2():
    P = NOGPParams(n_seeds=1)                    # §3.8 training budget
    T, N = 700, 20
    t_star = 450
    closes = regime_closes(T, N, t_star, seed=8)
    ds = build_dataset(closes, P)
    fit = fit_ensemble(ds, P)
    X, _ = dataset_tensors(ds)
    out = predict(fit.models, X, fit.A_static, with_graph=True)
    from models.neural_operator_gp.graph import normalized_laplacian_np
    lam2 = np.linalg.eigvalsh(normalized_laplacian_np(out["A"]))[:, 1]
    after = (ds.sample_index + 1 >= t_star).astype(float)   # return index
    # lambda_2(t) comes from overlapping P-day windows: HAC lag P - 1
    lag = P.window - 1
    coef, se = _hac_mean_diff(lam2, after, lag=lag)
    # reference only (not asserted): the same seed, untrained
    with deterministic(P.seeds()[0]):
        m0 = NOGPModel(P, "hggfno", fit.gamma_init).eval()
    out0 = predict([m0], X, fit.A_static, with_graph=True)
    lam0 = np.linalg.eigvalsh(normalized_laplacian_np(out0["A"]))[:, 1]
    c0, s0 = _hac_mean_diff(lam0, after, lag=lag)
    print(f"\n[test 8] mean lambda2 before={lam2[after == 0].mean():.5f} "
          f"after={lam2[after == 1].mean():.5f} diff={coef:.5f} "
          f"HAC(lag {lag}) se={se:.5f} t={coef / se:.2f} gamma0="
          f"{fit.gamma_init:.4f} gamma="
          f"{float(fit.models[0].encoder.laplacian.gamma):.4f} epochs="
          f"{fit.histories[0].epochs_run}; untrained t={c0 / s0:.2f}")
    assert abs(coef) > 4 * se


# ------------------------------------------ evaluation and directions 25-27 --

from models.neural_operator_gp.directions import (  # noqa: E402
    benjamini_hochberg, export_edges, granger_latent, operator_attribution)
from models.neural_operator_gp.evaluation import (  # noqa: E402
    baseline_correlations, gaussian_loglik, gmv_weights,
    ledoit_wolf_constant_correlation, mp_clip_batched, newey_west_se,
    sample_correlation)


def lw_reference(X):
    """Ledoit-Wolf (2004) constant-correlation shrinkage, explicit loops."""
    T, N = X.shape
    m = X.mean(0)
    Xc = X - m
    S = Xc.T @ Xc / T
    sd = np.sqrt(np.diag(S))
    rbar = 0.0
    for i in range(N):
        for j in range(N):
            if i != j:
                rbar += S[i, j] / (sd[i] * sd[j])
    rbar /= N * (N - 1)
    F = np.empty((N, N))
    for i in range(N):
        for j in range(N):
            F[i, j] = S[i, i] if i == j else rbar * sd[i] * sd[j]
    pi = np.zeros((N, N))
    for i in range(N):
        for j in range(N):
            pi[i, j] = np.mean((Xc[:, i] * Xc[:, j] - S[i, j]) ** 2)
    rho = np.trace(pi)
    for i in range(N):
        for j in range(N):
            if i == j:
                continue
            th_ii = np.mean((Xc[:, i] ** 2 - S[i, i])
                            * (Xc[:, i] * Xc[:, j] - S[i, j]))
            th_jj = np.mean((Xc[:, j] ** 2 - S[j, j])
                            * (Xc[:, i] * Xc[:, j] - S[i, j]))
            rho += rbar / 2 * (np.sqrt(S[j, j] / S[i, i]) * th_ii
                               + np.sqrt(S[i, i] / S[j, j]) * th_jj)
    gamma = np.sum((F - S) ** 2)
    delta = max(0.0, min(1.0, (pi.sum() - rho) / gamma / T))
    return delta * F + (1 - delta) * S, delta


def test_25_ledoit_wolf_constant_correlation():
    rng = np.random.default_rng(25)
    deltas = []
    for T, N in ((40, 6), (100, 8), (252, 12), (30, 25)):
        B = rng.uniform(0.2, 1.0, (2, N))
        X = rng.standard_normal((T, 2)) @ B + rng.standard_normal((T, N))
        X = X * rng.uniform(0.5, 3.0, N)
        sh, dl = ledoit_wolf_constant_correlation(X)
        ref, dref = lw_reference(X)
        assert 0.0 <= dl <= 1.0
        assert dl == pytest.approx(dref, abs=1e-12)
        assert np.allclose(sh, ref, rtol=0, atol=1e-12 * np.abs(ref).max())
        assert np.linalg.eigvalsh(sh).min() >= -1e-12
        deltas.append(float(dl))
    # batched over dates == one at a time
    Xb = rng.standard_normal((3, 60, 5))
    shb, dlb = ledoit_wolf_constant_correlation(Xb)
    for k in range(3):
        s1, d1 = ledoit_wolf_constant_correlation(Xb[k])
        assert np.allclose(shb[k], s1, rtol=0, atol=1e-14)
        assert dlb[k] == pytest.approx(d1, abs=1e-15)
    # baselines are correlations (unit diagonal), PSD
    y = rng.standard_normal((300, 7))
    b = baseline_correlations(y, np.array([260, 299]), window=252)
    for name in ("ledoit_wolf", "marchenko_pastur", "identity"):
        assert np.allclose(np.diagonal(b[name], axis1=1, axis2=2), 1.0)
        assert np.linalg.eigvalsh(b[name]).min() >= -1e-12
    assert any(0 < d < 1 for d in deltas)
    # batched MP clip == the per-matrix models.metric_graph reference
    from models.metric_graph.graph import clip_correlation_mp
    Wb = rng.standard_normal((4, 120, 9)) @ rng.uniform(0, 1, (9, 9))
    Rb = sample_correlation(Wb)
    mpb = mp_clip_batched(Rb, 9 / 120)
    for k in range(4):
        assert np.allclose(Rb[k], np.corrcoef(Wb[k].T), rtol=0, atol=1e-14)
        ref_k = clip_correlation_mp(np.corrcoef(Wb[k].T), 9 / 120)[0]
        assert np.allclose(mpb[k], ref_k, rtol=0, atol=1e-12)


def _granger_data(N, T, parents, beta, seed, d=2, p=2):
    r"""Latent panel whose pairwise Granger nulls are known exactly.

    $z_{\cdot}(t)\in\mathbb R^{N\times d}$ i.i.d. N(0, I) over dates, and
    $y_{i,t+1}=\beta z_{par(i),1}(t)+0.5m_{t+1}+\varepsilon_{i,t+1}$ with a
    common shock $m$. The market regressor is the cross-sectional mean of
    $y_{\cdot,t}$, independent of $z(t)$; nothing feeds back into $z$, so
    there are no indirect paths and the null "z_j has no predictive
    content for y_i given own lags and the market" is false exactly for
    the pairs (i, par(i)). It is a VAR(1) on the stacked process
    $(z(t), y_{\cdot,t})$ with the known edges $z_{par(i)}\to y_i$ (a VAR
    directly on $y$ with $z=y$ is not used: chains $j\to k\to i$ and a
    market factor that contains $1/N$ of the parent make the pairwise null
    false for pairs without a direct edge, NOTES §8).
    """
    r = np.random.default_rng(seed)
    z = r.standard_normal((T + p - 1, N, d))
    y_full = 0.5 * r.standard_normal((T + 1, 1)) \
        + r.standard_normal((T + 1, N))
    for i, j in parents:
        y_full[1:, i] += beta * z[p - 1:, j, 0]
    return y_full[1:], z, y_full[:-1].mean(1)


def test_26_granger_fdr_power_and_null():
    N, T, R = 8, 600, 40
    strong = [(1, 0), (2, 1), (5, 3), (7, 6)]          # (target, source)
    truth = np.zeros((N, N), dtype=bool)
    for i, j in strong:
        truth[i, j] = True
    fdp, power, null_any = [], [], []
    for rep in range(R):
        y, z, mk = _granger_data(N, T, strong, 0.25, seed=2600 + rep)
        g = granger_latent(y, z, mk, lags=2, hac_lag=5, q=0.10)
        rej = g["reject"]
        assert g["df"] == 4
        n_disc = int(rej.sum())
        false = int((rej & ~truth).sum())
        fdp.append(false / max(n_disc, 1))
        power.append(np.mean([rej[i, j] for i, j in strong]))
        y0, z0, m0 = _granger_data(N, T, [], 0.0, seed=9000 + rep)
        g0 = granger_latent(y0, z0, m0, lags=2, hac_lag=5, q=0.10)
        null_any.append(float(g0["n_discoveries"] > 0))
    fdr, se = np.mean(fdp), np.std(fdp, ddof=1) / np.sqrt(R)
    any_rate = np.mean(null_any)
    se_any = np.sqrt(max(any_rate * (1 - any_rate), 0.1 * 0.9) / R)
    print(f"\n[test 26] FDR={fdr:.3f} (se {se:.3f}) power={np.mean(power):.3f}"
          f" null P(any discovery)={any_rate:.3f}")
    assert fdr <= 0.10 + 3 * se
    assert np.mean(power) > 0.8
    assert any_rate <= 0.10 + 3 * se_any
    edges = export_edges(g, None, [f"A{i}" for i in range(N)])
    assert all(e["kind"] == "granger_predictive_direction" for e in edges)
    assert {(e["target"], e["source"]) for e in edges} == \
        {(f"A{i}", f"A{j}") for i, j in zip(*np.nonzero(g["reject"]))}


def test_26_bootstrap_null_calibration_realistic_block():
    """Size of the latent Granger test in the real test-block geometry.

    T = 190 dates, d_z = 4, p = 2 (18 regressors, 8 restrictions): the
    wild-bootstrap p-values have the nominal size within 3 SE (replicate
    level), while the asymptotic chi^2 reference over-rejects.
    """
    N, T, R = 8, 190, 60
    r05, r01, a05 = [], [], []
    off = ~np.eye(N, dtype=bool)
    for rep in range(R):
        y0, z0, m0 = _granger_data(N, T, [], 0.0, seed=12000 + rep, d=4)
        g = granger_latent(y0, z0, m0, lags=2, hac_lag=5, q=0.10,
                           seed=rep)
        assert g["df"] == 8 and g["n_boot"] == 20
        p, pa = g["p_value"][off], g["p_value_asymptotic"][off]
        r05.append(np.mean(p < 0.05))
        r01.append(np.mean(p < 0.01))
        a05.append(np.mean(pa < 0.05))
    m05, s05 = np.mean(r05), np.std(r05, ddof=1) / np.sqrt(R)
    m01, s01 = np.mean(r01), np.std(r01, ddof=1) / np.sqrt(R)
    print(f"\n[test 26 size] bootstrap P(p<.05)={m05:.4f} (se {s05:.4f}) "
          f"P(p<.01)={m01:.4f} (se {s01:.4f}); chi2 P(p<.05)="
          f"{np.mean(a05):.4f}")
    assert abs(m05 - 0.05) <= 3 * s05
    assert m01 <= 0.01 + 3 * s01
    assert np.mean(a05) > 0.10


def test_bh_matches_definition():
    p = np.array([0.001, 0.2, 0.012, 0.04, 0.03, 0.5, 0.0101])
    out = benjamini_hochberg(p, 0.05)
    m = p.size
    srt = np.sort(p)
    k = max(i + 1 for i in range(m) if srt[i] <= 0.05 * (i + 1) / m)
    assert out["reject"].sum() == k
    assert np.all(out["q_value"][out["reject"]] <= 0.05)


def test_27_attribution_equals_finite_differences():
    P = NOGPParams(**SMALL)
    ds = build_dataset(synthetic_closes(120, 6, 27), P)   # N > knn_k
    A = torch.tensor(np.array(graph_for(ds, P).adjacency))
    with deterministic(27):
        model = NOGPModel(P).eval()
    X = torch.tensor(np.array(ds.X[:2]))
    I_jac = operator_attribution(model, X, A)
    h = 1e-6
    n, N = X.shape[0], X.shape[1]
    I_fd = np.zeros((N, N))
    with torch.no_grad():
        for b in range(n):
            J = np.zeros((N, P.latent_dim, N, 2, P.window))
            for j in range(N):
                for c in range(2):
                    for t in range(P.window):
                        Xp, Xm = X[b:b + 1].clone(), X[b:b + 1].clone()
                        Xp[0, j, c, t] += h
                        Xm[0, j, c, t] -= h
                        J[:, :, j, c, t] = ((model.latent(Xp, A)
                                             - model.latent(Xm, A))[0]
                                            / (2 * h)).numpy()
            I_fd += np.sqrt((J ** 2).sum(axis=(1, 3, 4))) / n
    assert np.allclose(I_jac, I_fd, rtol=0, atol=1e-6)
    assert np.all(I_jac >= 0)


def test_hac_se_and_gmv_weights():
    rng = np.random.default_rng(5)
    d = rng.standard_normal(500)
    se0 = newey_west_se(d, 0)
    assert se0 == pytest.approx(d.std() / np.sqrt(500), rel=1e-12)
    # lag 5, Bartlett weights 1 - k/(L+1), explicit double sum
    x = np.convolve(rng.standard_normal(505), np.ones(6) / 6, "valid")
    e = x - x.mean()
    n, L = x.size, 5
    lrv = sum((1 - abs(k) / (L + 1)) * np.dot(e[abs(k):], e[:n - abs(k)])
              for k in range(-L, L + 1)) / n
    assert newey_west_se(x, L) == pytest.approx(np.sqrt(lrv / n), rel=1e-12)
    # comparison signs: a better model gives t > 0 on both metrics
    from models.neural_operator_gp.evaluation import compare
    base = {"b": {"loglik": rng.normal(-5, 1, 300),
                  "gmv_sq": rng.gamma(2, 1, 300)}}
    better = {"loglik": base["b"]["loglik"] + 0.5,
              "gmv_sq": base["b"]["gmv_sq"] * 0.5}
    res = compare(better, base, {"loglik": "b", "gmv_sq": "b"}, 5)
    assert res["loglik"]["t"] > 3 and res["gmv_sq"]["t"] > 3
    worse = compare({"loglik": base["b"]["loglik"] - 0.5,
                     "gmv_sq": base["b"]["gmv_sq"] * 2.0}, base,
                    {"loglik": "b", "gmv_sq": "b"}, 5)
    assert worse["loglik"]["t"] < -3 and worse["gmv_sq"]["t"] < -3
    assert worse["loglik"]["p_one_sided"] > 0.99
    C = np.cov(rng.standard_normal((50, 6)).T)
    w = gmv_weights(C)
    assert w.sum() == pytest.approx(1.0)
    g = np.linalg.solve(C, np.ones(6))
    assert np.allclose(w, g / g.sum())
    y = rng.standard_normal((4, 6))
    from scipy.stats import multivariate_normal
    ref = [multivariate_normal(np.zeros(6), C).logpdf(v) for v in y]
    assert np.allclose(gaussian_loglik(y, np.broadcast_to(C, (4, 6, 6))),
                       ref, rtol=1e-12)


# --------------------------------------------- slow: positive control, 24 --

def ps_gp_closes(T, N, seed):
    """Prices whose standardised returns follow a Paciorek-Schervish GP on
    a latent built from the last 3 standardised returns (known law)."""
    r = np.random.default_rng(seed)
    lam, b = 0.94, 20
    ret = np.zeros((T, N))
    ret[:b] = 0.01 * r.standard_normal((b, N))
    var = np.mean(ret[:b] ** 2, axis=0)
    ys = np.zeros((T, N))
    for t in range(b, T):
        zt = ys[max(t - 3, 0):t].mean(0) if t > b else np.zeros(N)
        ell = 0.25 + 0.5 / (1.0 + np.exp(-3.0 * zt))
        S = 0.5 * (ell[:, None] ** 2 + ell[None, :] ** 2) * 2
        dz = zt[:, None] - zt[None, :]
        K = 0.85 * np.sqrt(np.outer(2 * ell ** 2, 2 * ell ** 2) ** 0.5
                           / S) * np.exp(-dz ** 2 / S)
        C = K + 0.15 * np.eye(N)
        yt = np.linalg.cholesky(C) @ r.standard_normal(N)
        ys[t] = yt
        ret[t] = yt * np.sqrt(var)
        var = lam * var + (1 - lam) * ret[t] ** 2
    # leading price row so that the pipeline's returns are exactly `ret`
    return 100 * np.exp(np.vstack([np.zeros((1, N)),
                                   np.cumsum(ret, axis=0)]))


@pytest.mark.slow
def test_24_positive_control_beats_ledoit_wolf():
    P = NOGPParams(n_seeds=1)                    # §3.8 training budget
    closes = ps_gp_closes(900, 12, seed=24)
    ds = build_dataset(closes, P)
    fit = fit_ensemble(ds, P)
    X, _ = dataset_tensors(ds)
    te = fit.split.test
    out = predict(fit.models, X[torch.as_tensor(te)], fit.A_static)
    C = out["K"] + np.eye(ds.n_assets)[None] * out["psi"][:, None, :]
    ll_model = gaussian_loglik(ds.target[te], C)
    base = baseline_correlations(ds.y, ds.sample_index[te], window=252)
    ll_lw = gaussian_loglik(ds.target[te], base["ledoit_wolf"])
    d = ll_model - ll_lw
    print(f"\n[test 24] mean LL model={ll_model.mean():.4f} "
          f"LW={ll_lw.mean():.4f} diff={d.mean():.4f} HAC se="
          f"{newey_west_se(d, 5):.4f} (n={te.size}, epochs="
          f"{fit.histories[0].epochs_run})")
    assert d.mean() > 3 * newey_west_se(d, 5)
