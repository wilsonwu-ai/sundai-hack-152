"""Acceptance test 2: reference quantities on a hand-built example."""
import numpy as np
import scipy.sparse as sp

from mixcheck.reference import build_reference


def test_hand_built_reference_exact():
    counts = sp.csr_matrix(np.array([[2, 1, 1], [0, 2, 2], [1, 0, 5]]))
    labels = np.array(["A", "A", "B"], dtype=object)
    ref = build_reference(counts, labels, ["g1", "g2", "g3"], min_cells=1)
    assert ref.types == ["A", "B"]
    a, b = ref.types.index("A"), ref.types.index("B")
    # p_k: summed counts over the type, divided by the type's total on G
    np.testing.assert_allclose(ref.profiles[:, a], [2 / 8, 3 / 8, 3 / 8], atol=1e-15)
    np.testing.assert_allclose(ref.profiles[:, b], [1 / 6, 0.0, 5 / 6], atol=1e-15)
    np.testing.assert_allclose(ref.profiles.sum(axis=0), [1, 1], atol=1e-15)
    # content: mean total count per cell
    assert ref.content[a] == 4.0 and ref.content[b] == 6.0
    assert list(ref.n_cells) == [2, 1]
    np.testing.assert_allclose(ref.cell_fraction, [2 / 3, 1 / 3], atol=1e-15)
    # mRNA fractions m_k = N_k c_k / sum_j N_j c_j = (8, 6) / 14
    np.testing.assert_allclose(ref.mrna_fraction, [8 / 14, 6 / 14], atol=1e-15)
    # pseudo-bulk q = sum_k m_k p_k
    q = (8 / 14) * np.array([2 / 8, 3 / 8, 3 / 8]) + (6 / 14) * np.array([1 / 6, 0, 5 / 6])
    np.testing.assert_allclose(ref.pseudobulk, q, atol=1e-15)
    assert abs(ref.pseudobulk.sum() - 1) < 1e-15


def test_small_types_merge_unless_kept():
    counts = sp.csr_matrix(np.ones((6, 3), dtype=int))
    labels = np.array(["A"] * 4 + ["B", "C"], dtype=object)
    ref = build_reference(counts, labels, ["a", "b", "c"], min_cells=3)
    assert ref.types == ["A", "Other (<3 cells)"]
    assert ref.merged == {"Other (<3 cells)": ["B", "C"]} and list(ref.n_cells) == [4, 2]
    kept = build_reference(counts, labels, ["a", "b", "c"], min_cells=3, keep_small=True)
    assert sorted(kept.types) == ["A", "B", "C"]


def test_target_is_never_merged():
    # A rare target (say 15 NK cells) must stay its own type even below min_cells.
    counts = sp.csr_matrix(np.ones((6, 3), dtype=int))
    labels = np.array(["A"] * 4 + ["B", "C"], dtype=object)
    ref = build_reference(counts, labels, ["a", "b", "c"], min_cells=3, protect=("B",))
    assert ref.types == ["A", "B", "Other (<3 cells)"]
    assert ref.merged == {"Other (<3 cells)": ["C"]}
