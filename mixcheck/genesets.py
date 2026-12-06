"""Informative genes and cell-type markers."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def informative(profiles: np.ndarray, min_p: float = 1e-6) -> np.ndarray:
    """Indices of genes with max_k p_k(g) >= min_p."""
    return np.flatnonzero(profiles.max(axis=1) >= min_p)


def specificity(profiles: np.ndarray) -> np.ndarray:
    """s_k(g) = log2((p_k(g) + 1e-7) / (max over j != k of p_j(g) + 1e-7)), genes x types."""
    G, K = profiles.shape
    s = np.empty((G, K))
    for k in range(K):
        if K > 1:
            others = np.delete(profiles, k, axis=1).max(axis=1)
        else:
            others = np.zeros(G)
        s[:, k] = np.log2((profiles[:, k] + 1e-7) / (others + 1e-7))
    return s


@dataclass
class MarkerSet:
    per_type: dict  # type -> gene indices ordered by specificity, best first
    union: np.ndarray  # sorted unique gene indices
    counts: dict  # type -> number of markers found
    spec: np.ndarray  # genes x types


def markers(profiles: np.ndarray, types, n_markers: int = 50, min_spec: float = 1.0,
            min_p: float = 1e-5) -> MarkerSet:
    """Top n_markers genes per type with s_k >= min_spec and p_k >= min_p; union over types."""
    spec = specificity(profiles)
    per_type, counts, chosen = {}, {}, []
    for k, t in enumerate(types):
        ok = np.flatnonzero((spec[:, k] >= min_spec) & (profiles[:, k] >= min_p))
        ok = ok[np.argsort(-spec[ok, k], kind="stable")][:n_markers]
        per_type[t] = ok
        counts[t] = int(len(ok))
        chosen.append(ok)
    union = np.unique(np.concatenate(chosen)) if chosen else np.array([], dtype=int)
    return MarkerSet(per_type, union, counts, spec)
