"""
core.py — MetricGraph data structure (Module: metric-graph Schrödinger operator)
================================================================================
Pure data + derived combinatorial/topological quantities for a metric graph
G = (V, E). Each edge e is identified with the interval [0, L_e] under an
arbitrary orientation u_e -> v_e. No I/O, no network — graph.py (phase 3)
builds this from correlation data; this module only stores and validates it.

Potential modes
---------------
* "edge_constant": one constant c_e >= 0 per edge (the mode secular.py solves
  exactly).
* "linear": V_e affine on the edge, given by its endpoint values V_e(0), V_e(L_e)
  (both >= 0). Exact for the P1 + 2-point Gauss FEM mass/stiffness assembly.

Multigraphs and self-loops are first-class: the short-edge contraction in
graph.py routinely produces parallel edges and loops, and a self-loop counts
twice toward the degree of its vertex.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

POTENTIAL_EDGE_CONSTANT = "edge_constant"
POTENTIAL_LINEAR = "linear"


def _as_float_array(x: Any, name: str) -> np.ndarray:
    arr = np.asarray(x, dtype=np.float64).ravel()
    if not np.all(np.isfinite(arr)):
        raise ValueError(f"{name} must be finite")
    return arr


@dataclass
class MetricGraph:
    """A metric graph with a non-negative per-edge potential.

    Attributes
    ----------
    n_vertices : int
    u, v : int arrays (E,)   edge endpoints (u_e -> v_e orientation)
    lengths : float array (E,)   edge lengths, strictly > 0 and finite
    potential_mode : "edge_constant" | "linear"
    edge_potential : (E,) constants c_e >= 0            (edge_constant mode)
    potential_v0, potential_v1 : (E,) endpoint values   (linear mode)
    vertex_labels : optional per-vertex label
    vertex_members : optional per-vertex list of merged member labels
    """

    n_vertices: int
    u: np.ndarray
    v: np.ndarray
    lengths: np.ndarray
    potential_mode: str = POTENTIAL_EDGE_CONSTANT
    edge_potential: Optional[np.ndarray] = None
    potential_v0: Optional[np.ndarray] = None
    potential_v1: Optional[np.ndarray] = None
    vertex_labels: Optional[List[str]] = None
    vertex_members: Optional[List[List[str]]] = None

    def __post_init__(self) -> None:
        self.n_vertices = int(self.n_vertices)
        self.u = np.asarray(self.u, dtype=np.int64).ravel()
        self.v = np.asarray(self.v, dtype=np.int64).ravel()
        self.lengths = _as_float_array(self.lengths, "lengths")
        E = self.u.size
        if self.v.size != E or self.lengths.size != E:
            raise ValueError("u, v and lengths must have the same length")
        if self.n_vertices <= 0:
            raise ValueError("n_vertices must be positive")
        if E > 0:
            if self.u.min() < 0 or self.u.max() >= self.n_vertices \
                    or self.v.min() < 0 or self.v.max() >= self.n_vertices:
                raise ValueError("edge endpoint out of range [0, n_vertices)")
            if not np.all(self.lengths > 0):
                raise ValueError("edge lengths must be strictly positive")

        if self.potential_mode == POTENTIAL_EDGE_CONSTANT:
            if self.edge_potential is None:
                self.edge_potential = np.zeros(E, dtype=np.float64)
            self.edge_potential = _as_float_array(self.edge_potential, "edge_potential")
            if self.edge_potential.size != E:
                raise ValueError("edge_potential must have one entry per edge")
            if np.any(self.edge_potential < 0):
                raise ValueError("potential must be non-negative")
            # convenience endpoint arrays so linear consumers can be uniform
            self.potential_v0 = self.edge_potential.copy()
            self.potential_v1 = self.edge_potential.copy()
        elif self.potential_mode == POTENTIAL_LINEAR:
            if self.potential_v0 is None or self.potential_v1 is None:
                raise ValueError("linear mode requires potential_v0 and potential_v1")
            self.potential_v0 = _as_float_array(self.potential_v0, "potential_v0")
            self.potential_v1 = _as_float_array(self.potential_v1, "potential_v1")
            if self.potential_v0.size != E or self.potential_v1.size != E:
                raise ValueError("potential endpoint arrays must have one entry per edge")
            if np.any(self.potential_v0 < 0) or np.any(self.potential_v1 < 0):
                raise ValueError("potential must be non-negative")
        else:
            raise ValueError(f"unknown potential_mode: {self.potential_mode!r}")

        if self.vertex_labels is not None and len(self.vertex_labels) != self.n_vertices:
            raise ValueError("vertex_labels length must equal n_vertices")
        if self.vertex_members is not None and len(self.vertex_members) != self.n_vertices:
            raise ValueError("vertex_members length must equal n_vertices")

    # ── derived quantities ────────────────────────────────────────────────
    @property
    def n_edges(self) -> int:
        return int(self.u.size)

    @property
    def L_tot(self) -> float:
        return float(np.sum(self.lengths))

    @property
    def degrees(self) -> np.ndarray:
        """Vertex degrees; a self-loop counts 2 toward its vertex."""
        deg = np.zeros(self.n_vertices, dtype=np.int64)
        np.add.at(deg, self.u, 1)
        np.add.at(deg, self.v, 1)
        return deg

    @property
    def V_max(self) -> float:
        if self.potential_mode == POTENTIAL_EDGE_CONSTANT:
            return float(self.edge_potential.max()) if self.n_edges else 0.0
        vals = np.concatenate([self.potential_v0, self.potential_v1]) if self.n_edges \
            else np.array([0.0])
        return float(vals.max())

    def _adjacency(self) -> coo_matrix:
        n = self.n_vertices
        if self.n_edges == 0:
            return coo_matrix((n, n), dtype=np.float64)
        rows = np.concatenate([self.u, self.v])
        cols = np.concatenate([self.v, self.u])
        data = np.ones(rows.size, dtype=np.float64)
        return coo_matrix((data, (rows, cols)), shape=(n, n))

    def components(self) -> np.ndarray:
        """Connected-component label per vertex (self-loops ignored)."""
        _, labels = connected_components(self._adjacency(), directed=False)
        return labels

    @property
    def n_components(self) -> int:
        return int(self.components().max()) + 1 if self.n_vertices else 0

    @property
    def beta_1(self) -> int:
        """First Betti number |E| - |V| + c (cycle rank of the multigraph)."""
        return int(self.n_edges - self.n_vertices + self.n_components)

    def edge_constant_potential(self) -> np.ndarray:
        """Per-edge constant potential (edge_constant mode only)."""
        if self.potential_mode != POTENTIAL_EDGE_CONSTANT:
            raise ValueError("edge_constant_potential requires edge_constant mode")
        return self.edge_potential

    def summary(self) -> Dict[str, Any]:
        return {
            "n_vertices": self.n_vertices,
            "n_edges": self.n_edges,
            "L_tot": round(self.L_tot, 10),
            "beta_1": self.beta_1,
            "n_components": self.n_components,
            "V_max": round(self.V_max, 10),
            "potential_mode": self.potential_mode,
        }
