"""
decomposition.py — thin SVD of the block trajectory matrix.
================================================================================
Broomhead–King lag-covariance (the Toeplitz Vautard–Ghil estimator is NOT
implemented):

    C = T T^T / K  in R^{ML x ML},  block (m, m') = X^(m) X^(m')^T / K.

Production path: the thin SVD of T, never the eigendecomposition of C
(which would square the condition number):

    T = U diag(sigma) V^T,  d = min(ML, K),  sigma_1 >= ... >= sigma_d >= 0,

    lambda_k = sigma_k^2 / K     eigenvalues of C
    U_k                          space-time EOFs (ST-EOFs)
    T^T U_k = sigma_k V_k        (normalised) principal components
    tr C = ||T||_F^2 / K = sum_k lambda_k.

scipy.linalg.svd(lapack_driver="gesdd"), falling back to "gesvd" on
LinAlgError. Deterministic sign: (U_k, V_k) is flipped so that the entry of
U_k with the largest modulus is positive (ties: the lowest index).
Numerical rank: #{k : sigma_k > sigma_1 * max(ML, K) * eps}.
Cost O(ML * K * min(ML, K)).
"""

from __future__ import annotations

from typing import Tuple

import numpy as np
import scipy.linalg as sla

from .types import FloatArray, MSSADecomposition, MSSAInputError

EPS = float(np.finfo(np.float64).eps)


def thin_svd(T: np.ndarray) -> Tuple[FloatArray, FloatArray, FloatArray,
                                     str]:
    """(U, s, V, driver) with V of shape (K, d); gesdd -> gesvd fallback."""
    try:
        U, s, Vt = sla.svd(T, full_matrices=False, check_finite=False,
                           lapack_driver="gesdd")
        driver = "gesdd"
    except np.linalg.LinAlgError:
        U, s, Vt = sla.svd(T, full_matrices=False, check_finite=False,
                           lapack_driver="gesvd")
        driver = "gesvd"
    return U, s, Vt.T, driver


def fix_signs(U: np.ndarray, V: np.ndarray) -> Tuple[FloatArray, FloatArray]:
    """Flip (U_k, V_k) so that argmax_i |U_ik| is positive (lowest index)."""
    idx = np.argmax(np.abs(U), axis=0)
    sgn = np.sign(U[idx, np.arange(U.shape[1])])
    sgn[sgn == 0] = 1.0
    return U * sgn, V * sgn


def numerical_rank(s: np.ndarray, shape: Tuple[int, int]) -> int:
    if s.size == 0 or s[0] <= 0:
        return 0
    return int(np.sum(s > s[0] * max(shape) * EPS))


def decompose(T: np.ndarray, M: int, L: int) -> MSSADecomposition:
    """Thin SVD of T (ML x K) with the derived covariance spectrum."""
    T = np.asarray(T, dtype=np.float64)
    if T.ndim != 2 or T.shape[0] != M * L:
        raise MSSAInputError(f"T must be (M*L, K) = ({M * L}, K), "
                             f"got {T.shape}")
    K = T.shape[1]
    U, s, V, driver = thin_svd(T)
    U, V = fix_signs(U, V)
    s2 = s * s
    total = float(np.sum(s2))
    share = s2 / total if total > 0 else np.zeros_like(s2)
    return MSSADecomposition(
        singular_values=s, eigenvalues=s2 / K, U=U, V=V,
        energy_share=share, total_energy=total,
        numerical_rank=numerical_rank(s, T.shape), svd_driver=driver,
        M=int(M), L=int(L), K=int(K))


def lag_covariance(T: np.ndarray) -> FloatArray:
    """C = T T^T / K, formed explicitly — validation / small sizes only."""
    T = np.asarray(T, dtype=np.float64)
    return (T @ T.T) / T.shape[1]


def principal_components(dec: MSSADecomposition) -> FloatArray:
    """sigma_k V_k (= T^T U_k), shape (K, d)."""
    return dec.V * dec.singular_values[None, :]
