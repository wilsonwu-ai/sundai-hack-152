"""Synthetic worlds for tests and the demo. Everything here is SYNTHETIC and seeded."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import h5py
import numpy as np
import pandas as pd
import scipy.sparse as sp

from .io import SCData
from .reference import Reference, build_reference

DEFAULT_TYPES = ("Tumor", "Microglia", "Oligodendrocyte", "Macrophage", "T_NK", "Endothelial")
# Immune types carry about a third of the tumor cells' RNA content.
DEFAULT_CONTENT = (3000.0, 1100.0, 1500.0, 1000.0, 900.0, 1500.0)
BASE_FRACTIONS = (0.62, 0.22, 0.08, 0.05, 0.003, 0.027)


@dataclass
class World:
    seed: int
    types: tuple
    gene_names: np.ndarray
    gene_ids: np.ndarray
    profiles: np.ndarray  # genes x types, columns sum to 1
    content: np.ndarray  # mean total count per cell
    dispersion: float
    marker_idx: dict = field(default_factory=dict)
    shared_idx: np.ndarray = field(default_factory=lambda: np.array([], dtype=int))

    def type_index(self, t: str) -> int:
        return list(self.types).index(t)


def make_world(seed, n_genes=2000, types=DEFAULT_TYPES, content=DEFAULT_CONTENT, n_markers=40,
               marker_fc=8.0, dispersion=0.3, shared_marker_frac=0.0, marker_leak=0.05,
               shared_level=0.25, shared_type="T_NK", shared_with="Tumor") -> World:
    """True profiles summing to 1, plus the content needed to sample cells.

    Each type has n_markers marker genes: marker_fc times the typical level in the type itself and
    marker_leak times the typical level in every other type. With shared_marker_frac > 0, that
    fraction of shared_type's markers is also expressed by shared_with at shared_level of the
    marker level (like a neural gene that is also a classic immune marker).
    """
    types = tuple(types)
    K = len(types)
    if K * n_markers > n_genes:
        raise ValueError("not enough genes for the requested markers")
    if len(content) != K:
        content = tuple(content) if len(content) == K else DEFAULT_CONTENT[:K]
    rng = np.random.default_rng(seed)
    base = rng.lognormal(0.0, 0.8, n_genes)
    noise = rng.lognormal(0.0, 0.3, (n_genes, K))
    P = base[:, None] * noise
    perm = rng.permutation(n_genes)
    marker_idx = {}
    for k, t in enumerate(types):
        mk = np.sort(perm[k * n_markers:(k + 1) * n_markers])
        marker_idx[t] = mk
        others = [j for j in range(K) if j != k]
        P[np.ix_(mk, others)] = base[mk][:, None] * marker_leak * noise[np.ix_(mk, others)]
        P[mk, k] = base[mk] * marker_fc * noise[mk, k]
    shared = np.array([], dtype=int)
    if shared_marker_frac > 0 and shared_type in types and shared_with in types:
        n_sh = int(round(shared_marker_frac * n_markers))
        shared = marker_idx[shared_type][:n_sh]
        P[shared, types.index(shared_with)] = (
            base[shared] * marker_fc * shared_level * noise[shared, types.index(shared_with)]
        )
    P = P / P.sum(axis=0, keepdims=True)
    names = np.array([f"GENE{i:05d}" for i in range(n_genes)], dtype=object)
    ids = np.array([f"ENSG{100000 + i:011d}" for i in range(n_genes)], dtype=object)
    return World(seed, types, names, ids, P, np.asarray(content, dtype=float), dispersion, marker_idx, shared)


def composition(types=DEFAULT_TYPES, target="T_NK", fraction=None, base=BASE_FRACTIONS) -> dict:
    """Cell fractions: the base composition, or with `target` set to `fraction` and the rest rescaled."""
    f = dict(zip(types, base))
    if fraction is not None:
        rest = 1.0 - f[target]
        scale = (1.0 - fraction) / rest
        f = {t: v * scale for t, v in f.items()}
        f[target] = fraction
    return f


def _frac_vector(world: World, cell_fractions) -> np.ndarray:
    if isinstance(cell_fractions, dict):
        v = np.array([cell_fractions.get(t, 0.0) for t in world.types], dtype=float)
    else:
        v = np.asarray(cell_fractions, dtype=float)
    return v / v.sum()


def sample_cells(world: World, n_per_type, seed: int, chunk: int = 2000):
    """Negative-binomial counts (gamma-Poisson) for n_per_type cells of each type.

    Returns (SCData, labels array). Per-cell size factors are lognormal with mean 1, so the mean
    total count of a type is its content.
    """
    rng = np.random.default_rng(seed)
    if not isinstance(n_per_type, dict):
        n_per_type = dict(zip(world.types, n_per_type))
    blocks, labels = [], []
    shape = 1.0 / world.dispersion
    for t in world.types:
        n = int(n_per_type.get(t, 0))
        if n <= 0:
            continue
        k = world.type_index(t)
        p = world.profiles[:, k]
        done = 0
        while done < n:
            m = min(chunk, n - done)
            size = rng.lognormal(-0.5 * 0.2 ** 2, 0.2, m) * world.content[k]
            mu = np.outer(size, p)
            lam = rng.gamma(shape, world.dispersion * mu)
            x = rng.poisson(lam)
            blocks.append(sp.csr_matrix(x.astype(np.int32)))
            done += m
        labels += [t] * n
    counts = sp.vstack(blocks, format="csr")
    barcodes = np.array([f"SYNTH{i:07d}-1" for i in range(counts.shape[0])], dtype=object)
    sc = SCData(counts, barcodes, world.gene_ids.copy(), world.gene_names.copy(),
                {"source": "synthetic"})
    return sc, np.array(labels, dtype=object)


def counts_from_fractions(world: World, cell_fractions, total: int, minimum: int = 0) -> dict:
    v = _frac_vector(world, cell_fractions)
    return {t: max(int(round(f * total)), minimum) for t, f in zip(world.types, v)}


def reference_from_world(world: World, n_per_type, seed: int, min_cells: int = 20) -> Reference:
    sc, labels = sample_cells(world, n_per_type, seed)
    return build_reference(sc.counts, labels, world.gene_names, min_cells=min_cells)


def make_bulk(world: World, cell_fractions, platform_sigma=0.0, n_biased=0, biased_fc=8.0,
              noise_sigma=0.05, seed=0, index="names") -> pd.Series:
    """TPM-like bulk: mRNA mixture of the true profiles, gene-wise platform factors, noise, sum 1e6."""
    rng = np.random.default_rng(seed)
    n = _frac_vector(world, cell_fractions)
    nc = n * world.content
    m = nc / nc.sum()
    x = world.profiles @ m
    G = len(x)
    if platform_sigma > 0:
        x = x * rng.lognormal(0.0, platform_sigma, G)
    if n_biased > 0:
        pick = rng.choice(G, size=int(n_biased), replace=False)
        sign = rng.choice([-1.0, 1.0], size=len(pick))
        x[pick] = x[pick] * np.power(biased_fc, sign)
    if noise_sigma > 0:
        x = x * rng.lognormal(0.0, noise_sigma, G)
    x = x / x.sum() * 1e6
    idx = world.gene_names if index == "names" else world.gene_ids
    return pd.Series(x, index=pd.Index(idx, name="gene"), name="bulk_SYNTHETIC")


# ---- file writers, used by tests and the CLI round trip ------------------------------------------


def write_10x_h5(path, sc: SCData) -> None:
    mat = sp.csc_matrix(sc.counts.T)  # features x barcodes
    with h5py.File(path, "w") as f:
        g = f.create_group("matrix")
        g.create_dataset("data", data=mat.data.astype(np.int32))
        g.create_dataset("indices", data=mat.indices.astype(np.int64))
        g.create_dataset("indptr", data=mat.indptr.astype(np.int64))
        g.create_dataset("shape", data=np.array(mat.shape, dtype=np.int64))
        g.create_dataset("barcodes", data=np.array([str(b).encode() for b in sc.barcodes]))
        ft = g.create_group("features")
        ft.create_dataset("id", data=np.array([str(x).encode() for x in sc.gene_ids]))
        ft.create_dataset("name", data=np.array([str(x).encode() for x in sc.gene_names]))
        ft.create_dataset("feature_type", data=np.array([b"Gene Expression"] * mat.shape[0]))


def write_labels_csv(path, barcodes, labels, column="Cell type (SYNTHETIC)") -> None:
    pd.DataFrame({"Barcode": list(barcodes), column: list(labels)}).to_csv(path, index=False)


def write_bulk_csv(path, bulk: pd.Series, versions: bool = False) -> None:
    ids = [f"{g}.{(i % 9) + 1}" if versions else g for i, g in enumerate(bulk.index)]
    pd.DataFrame({"gene_id": ids, "TPM": bulk.values}).to_csv(Path(path), index=False)
