"""Reference profiles, content, composition and pseudo-bulk from labelled single-cell counts."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import scipy.sparse as sp


@dataclass
class Reference:
    types: list
    genes: np.ndarray
    profiles: np.ndarray  # genes x types, each column sums to 1
    content: np.ndarray  # mean total count per cell, per type
    n_cells: np.ndarray  # N_k
    cell_fraction: np.ndarray  # N_k / sum N
    mrna_fraction: np.ndarray  # N_k c_k / sum_j N_j c_j
    pseudobulk: np.ndarray  # q(g) = sum_k m_k p_k(g)
    merged: dict = field(default_factory=dict)  # merged label -> list of original labels
    min_cells: int = 20

    def type_index(self, label: str) -> int:
        return self.types.index(label)

    def gene_index(self) -> dict:
        return {g: i for i, g in enumerate(self.genes)}

    def align_bulk(self, bulk: pd.Series) -> np.ndarray:
        """Bulk vector on the reference genes, scaled to sum to 1 over G: b(g) = bulk(g) / sum_G bulk."""
        b = bulk.reindex(self.genes).fillna(0.0).to_numpy(dtype=float)
        total = b.sum()
        if total <= 0:
            raise ValueError("bulk has no signal on the shared genes")
        return b / total

    def summary_rows(self) -> list:
        rows = []
        for k, t in enumerate(self.types):
            rows.append(
                {
                    "type": t,
                    "n_cells": int(self.n_cells[k]),
                    "content": float(self.content[k]),
                    "cell_fraction": float(self.cell_fraction[k]),
                    "mrna_fraction": float(self.mrna_fraction[k]),
                }
            )
        return rows


def merge_small(labels, min_cells: int = 20, keep_small: bool = False, protect=()):
    """Merge types with fewer than min_cells cells into 'Other (<min_cells cells)'.

    Labels in protect (the target, the spike type) are never merged: the question is about them.
    """
    s = pd.Series(np.asarray(labels, dtype=object))
    counts = s.dropna().value_counts()
    other = f"Other (<{min_cells} cells)"
    merged = {}
    if not keep_small:
        keep = {p for p in protect if p}
        small = [t for t, n in counts.items() if n < min_cells and t not in keep]
        if small:
            merged[other] = sorted(small)
            s = s.map(lambda x: other if x in set(small) else x)
    return s.to_numpy(dtype=object), merged


def build_reference(counts, labels, genes, min_cells: int = 20, keep_small: bool = False,
                    protect=()) -> Reference:
    """Build the reference from cells x genes counts (already restricted to the shared gene set G)."""
    counts = sp.csr_matrix(counts)
    labels = np.asarray(labels, dtype=object)
    if counts.shape[0] != len(labels):
        raise ValueError("counts rows and labels differ in length")
    if counts.shape[1] != len(genes):
        raise ValueError("counts columns and genes differ in length")
    has = np.array([isinstance(x, str) for x in labels])
    counts = counts[np.flatnonzero(has), :]
    labels, merged = merge_small(labels[has], min_cells=min_cells, keep_small=keep_small, protect=protect)
    other = f"Other (<{min_cells} cells)"
    uniq, n = np.unique(labels.astype(str), return_counts=True)
    order = sorted(range(len(uniq)), key=lambda i: (uniq[i] == other, -n[i], uniq[i]))
    types = [str(uniq[i]) for i in order]
    K = len(types)
    idx = {t: j for j, t in enumerate(types)}
    L = sp.csr_matrix(
        (np.ones(len(labels)), (np.array([idx[str(x)] for x in labels]), np.arange(len(labels)))),
        shape=(K, len(labels)),
    )
    agg = np.asarray((L @ counts.astype(np.float64)).todense())  # K x G
    totals = agg.sum(axis=1)
    if np.any(totals <= 0):
        bad = [types[i] for i in np.flatnonzero(totals <= 0)]
        raise ValueError(f"types with no counts on the shared genes: {bad}")
    profiles = (agg / totals[:, None]).T  # G x K
    n_cells = np.array([int((labels.astype(str) == t).sum()) for t in types])
    content = totals / n_cells
    cell_fraction = n_cells / n_cells.sum()
    nc = n_cells * content
    mrna_fraction = nc / nc.sum()
    q = profiles @ mrna_fraction
    return Reference(types, np.asarray(genes, dtype=object), profiles, content, n_cells,
                     cell_fraction, mrna_fraction, q, merged, min_cells)
