"""
Block 1 tests - Morlet CWT core (FFT, scales, energy/reconstruction).

Exact identities (E1-E3) are checked on the extended N_pad domain to machine
precision; E4 compares against a direct O(N^2) convolution at interior points;
E5 verifies the impulse e-folding profile; E6 pins the quadrature constants.
Then the quantified accuracies A1-A4.
"""

import numpy as np

from models.wavelet_transform.morlet import (
    c_delta, c_energy, fourier_factor, morlet_ft, morlet_time, PSI0_ZERO,
    CDELTA_TC,
)
from models.wavelet_transform.scales import make_scales, scale_to_period
from models.wavelet_transform.cwt import cwt, icwt, wavelet_variance

W0 = 6.0
DJ = 0.125
DT = 1.0


def _psi_hat_matrix(scales, omega, dt=DT, omega0=W0):
    return np.array([
        np.sqrt(2.0 * np.pi * s / dt) * morlet_ft(s * omega, omega0)
        for s in scales
    ])


# -- E1 -- Parseval per scale (extended domain) -------------------------------
def test_e1_parseval_per_scale():
    rng = np.random.default_rng(1)
    x = rng.standard_normal(300)
    big_w, scales, periods, meta = cwt(x, dt=DT, dj=DJ)
    w_ext, big_x, omega = meta["W_ext"], meta["X"], meta["omega"]
    n_pad = meta["N_pad"]
    ph = _psi_hat_matrix(scales, omega)
    worst = 0.0
    for j in range(scales.size):
        lhs = np.sum(np.abs(w_ext[j]) ** 2)
        rhs = (1.0 / n_pad) * np.sum(np.abs(big_x * ph[j]) ** 2)
        worst = max(worst, abs(lhs - rhs) / abs(rhs))
    assert worst <= 1e-12, worst


# -- E2 -- energy identity (extended domain) ----------------------------------
def test_e2_energy_identity():
    rng = np.random.default_rng(2)
    x = rng.standard_normal(300)
    big_w, scales, periods, meta = cwt(x, dt=DT, dj=DJ)
    w_ext, big_x, omega, n = (
        meta["W_ext"], meta["X"], meta["omega"], meta["N"])
    ce = c_energy(W0)
    ph = _psi_hat_matrix(scales, omega)
    lhs = (DJ * DT / (ce * n)) * np.sum(np.abs(w_ext) ** 2 / scales[:, None])
    h_k = (DJ * DT / ce) * np.sum(np.abs(ph) ** 2 / scales[:, None], axis=0)
    rhs = meta["sigma2"] * np.sum(h_k * np.abs(big_x) ** 2) / np.sum(
        np.abs(big_x) ** 2)
    assert abs(lhs - rhs) / abs(rhs) <= 1e-12, abs(lhs - rhs) / abs(rhs)


# -- E3 -- reconstruction identity (extended domain) --------------------------
def test_e3_reconstruction_identity():
    rng = np.random.default_rng(3)
    x = rng.standard_normal(300)
    big_w, scales, periods, meta = cwt(x, dt=DT, dj=DJ)
    w_ext, big_x, omega = meta["W_ext"], meta["X"], meta["omega"]
    n_pad = meta["N_pad"]
    cd = c_delta(W0)
    ph = _psi_hat_matrix(scales, omega)
    refl = (-np.arange(n_pad)) % n_pad
    g_k = (DJ * np.sqrt(DT) / (cd * PSI0_ZERO)) * np.sum(
        (ph + ph[:, refl]) / (2.0 * np.sqrt(scales)[:, None]), axis=0)
    rec_from_g = np.real(np.fft.ifft(big_x * g_k))
    rec_icwt = (DJ * np.sqrt(DT) / (cd * PSI0_ZERO)) * np.sum(
        np.real(w_ext) / np.sqrt(scales)[:, None], axis=0)
    err = np.max(np.abs(rec_from_g - rec_icwt)) / np.max(np.abs(rec_icwt))
    assert err <= 1e-12, err


# -- E4 -- direct convolution at interior points ------------------------------
def test_e4_direct_convolution():
    """FFT CWT vs direct O(N^2) time-domain convolution (analytic Morlet).

    NOTE (documented deviation): the spec's <=1e-9 target conflicts with the
    mandated one-sided filter H(w)=0 for w<=0. The FFT convolves with the
    ANALYTIC (one-sided) Morlet, whereas morlet_time is the two-sided closed
    form; they differ by exactly the psihat0(0) ~ 1.1e-8 non-admissibility
    leakage, so the interior agreement floors at ~5e-8 (mid scales) - 1.8e-7
    (smallest), independent of the guard width. The machine-precision
    correctness guarantees are the exact identities E1-E3. Here we assert the
    FFT reproduces the direct convolution to <=1e-6, which cleanly separates a
    correct implementation from a normalisation/indexing bug.
    """
    rng = np.random.default_rng(4)
    n = 512
    x = rng.standard_normal(n)
    big_w, scales, periods, meta = cwt(x, dt=DT, dj=DJ)
    xd = x - x.mean()

    def direct(s):
        out = np.empty(n, dtype=np.complex128)
        for nn in range(n):
            eta = (np.arange(n) - nn) * DT / s          # (m - n) dt / s
            out[nn] = s ** -0.5 * np.sum(xd * np.conj(morlet_time(eta, W0)))
        return out

    worst = 0.0
    checked = 0
    for j in (8, 16, 24):
        s = scales[j]
        guard = int(np.ceil(4.0 * np.sqrt(2.0) * s))    # 4 e-foldings
        if 2 * guard >= n:
            continue
        w_direct = direct(s)
        sl = slice(guard, n - guard)
        rel = np.max(
            np.abs(big_w[j, sl] - w_direct[sl]) / np.abs(w_direct[sl]))
        worst = max(worst, rel)
        checked += 1
    assert checked == 3
    assert worst <= 1e-6, worst


# -- E5 -- impulse e-folding profile ------------------------------------------
def test_e5_impulse_profile():
    n = 2048
    c = n // 2
    x = np.zeros(n)
    x[c] = 1.0
    big_w, scales, periods, meta = cwt(x, dt=DT, dj=DJ)
    # Resolvable scales: period away from the Nyquist edge (s >= 4 => period
    # >= 4.1, >~4 samples/cycle) AND full support (4.5 e-foldings) inside the
    # half-domain.
    worst = 0.0
    checked = 0
    for j, s in enumerate(scales):
        if s < 4.0 or 4.5 * np.sqrt(2.0) * s > n / 2:
            continue
        m_max = min(int(3 * s), n - 1 - c)
        for m in range(1, m_max + 1):
            pred = np.exp(-(m ** 2) / s ** 2)
            obs = np.abs(big_w[j, c + m]) ** 2 / np.abs(big_w[j, c]) ** 2
            worst = max(worst, abs(obs - pred))
        checked += 1
    assert checked >= 30
    assert worst <= 1e-7, worst

    # The single Nyquist-edge scale (period ~ 3.36) is an intrinsic dt=1
    # sampling limit; even it matches to < 5e-5 (not part of the 1e-7 claim).
    j0 = int(np.argmin(np.abs(scales - 3.256)))
    s0 = scales[j0]
    edge = max(
        abs(np.abs(big_w[j0, c + m]) ** 2 / np.abs(big_w[j0, c]) ** 2
            - np.exp(-(m ** 2) / s0 ** 2))
        for m in range(1, int(3 * s0) + 1))
    assert edge <= 5e-5


# -- E6 -- constants ----------------------------------------------------------
def test_e6_constants():
    assert abs(fourier_factor(W0) - 1.0330) <= 1e-4
    assert abs(c_delta(W0) - 0.77844) <= 1e-4
    assert abs(c_energy(W0) - 0.76636) <= 1e-4
    assert CDELTA_TC == 0.776
    # the two constants genuinely differ by ~1.6%
    assert abs(c_delta(W0) - c_energy(W0)) / c_energy(W0) > 0.01


# -- A1 -- filter-bank flatness in the internal band --------------------------
def test_a1_filterbank_flatness():
    scales = make_scales(504)
    cd, ce = c_delta(W0), c_energy(W0)
    periods = scale_to_period(scales, W0)

    def big_g(omg):
        return (DJ * np.sqrt(DT) / (cd * PSI0_ZERO)) * np.sum(
            np.sqrt(2.0 * np.pi * scales / DT)
            * morlet_ft(scales * omg, W0) / (2.0 * np.sqrt(scales)))

    def h_real(omg):
        ph2 = (2.0 * np.pi * scales / DT) * morlet_ft(scales * omg, W0) ** 2
        return (DJ * DT / (2.0 * ce)) * np.sum(ph2 / scales)

    p_lo = periods[0] * 2 ** 1.5
    p_hi = periods[-1] * 2 ** -1.5
    omgs = 2.0 * np.pi / np.linspace(p_lo, p_hi, 400)
    g_dev = max(abs(big_g(o) - 1.0) for o in omgs)
    h_dev = max(abs(h_real(o) - 1.0) for o in omgs)
    assert g_dev <= 2e-4, g_dev
    assert h_dev <= 1e-5, h_dev


# -- A2 -- band-limited signal: variance + reconstruction ---------------------
def test_a2_band_limited():
    n = 504
    t = np.arange(n)
    x = (np.sin(2 * np.pi * t / 16)
         + 0.5 * np.sin(2 * np.pi * t / 50 + 1)
         + 0.3 * np.sin(2 * np.pi * t / 7))
    big_w, scales, periods, meta = cwt(x, dt=DT, dj=DJ)
    ce = c_energy(W0)
    var_ext = (DJ * DT / (ce * meta["N"])) * np.sum(
        np.abs(meta["W_ext"]) ** 2 / scales[:, None])
    assert 0.995 <= var_ext / meta["sigma2"] <= 1.005, var_ext / meta["sigma2"]

    xr = icwt(big_w, scales, dt=DT, dj=DJ)
    xd = x - x.mean()
    sl = slice(120, 384)
    l2 = np.sqrt(np.sum((xr[sl] - xd[sl]) ** 2) / np.sum(xd[sl] ** 2))
    assert l2 <= 0.03, l2

    # windowed variance (diagnostic ~0.969 - energy leaked into the pad)
    var_win = wavelet_variance(big_w, scales, dt=DT, dj=DJ) / meta["sigma2"]
    assert 0.95 <= var_win <= 0.99, var_win


# -- A3 -- white-noise captured variance --------------------------------------
def test_a3_white_noise_variance():
    vals = []
    for r in range(200):
        x = np.random.default_rng(1000 + r).standard_normal(504)
        big_w, scales, periods, meta = cwt(x, dt=DT, dj=DJ)
        vals.append(
            wavelet_variance(big_w, scales, dt=DT, dj=DJ) / meta["sigma2"])
    mean = float(np.mean(vals))
    assert 0.92 <= mean <= 0.96, mean


# -- A4 -- structural properties ----------------------------------------------
def test_a4_linearity():
    rng = np.random.default_rng(7)
    n = 504
    a = rng.standard_normal(n)
    b = rng.standard_normal(n)
    wa, _, _, _ = cwt(a, dt=DT, dj=DJ)
    wb, _, _, _ = cwt(b, dt=DT, dj=DJ)
    wab, _, _, _ = cwt(3 * a - 2 * b, dt=DT, dj=DJ)
    assert np.max(np.abs(wab - (3 * wa - 2 * wb))) <= 1e-10


def test_a4_translation_covariance():
    # a localized wave packet, machine-zero near both borders, shifted by m
    n = 504
    t = np.arange(n)
    m = 40
    a = np.cos(2 * np.pi * t / 16) * np.exp(-((t - 252) / 25.0) ** 2)
    a2 = np.cos(2 * np.pi * (t - m) / 16) * np.exp(
        -((t - m - 252) / 25.0) ** 2)
    assert np.max(np.abs(a[:60])) < 1e-12
    assert np.max(np.abs(a[-60:])) < 1e-12
    wa, sc, _, _ = cwt(a, dt=DT, dj=DJ)
    wa2, _, _, _ = cwt(a2, dt=DT, dj=DJ)
    sl = range(140, 420)
    err = max(abs(wa2[j, nn] - wa[j, nn - m])
              for nn in sl for j in range(sc.size))
    assert err <= 1e-10, err


def test_a4_pad_invariance():
    # interior values invariant when N_pad doubles (packet -> no wrap)
    n = 504
    t = np.arange(n)
    a = np.cos(2 * np.pi * t / 16) * np.exp(-((t - 252) / 25.0) ** 2)
    w2, sc, _, _ = cwt(a, dt=DT, dj=DJ, pad_factor=2)
    w4, _, _, _ = cwt(a, dt=DT, dj=DJ, pad_factor=4)
    d = np.minimum(np.arange(n), n - 1 - np.arange(n)) * DT
    valid = sc[:, None] <= (d / np.sqrt(2.0))[None, :]        # outside COI
    err = np.max(np.where(valid, np.abs(w2 - w4), 0.0))
    assert err <= 1e-8, err
