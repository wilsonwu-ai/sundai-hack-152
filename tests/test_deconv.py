"""Acceptance tests 3 to 7: recovery on SYNTHETIC worlds (all draws seeded)."""
import numpy as np
import pytest

from mixcheck import checks, deconv, genesets, synth, validate
from mixcheck.reference import build_reference

TRUTH = synth.composition()  # (0.62, 0.22, 0.08, 0.05, 0.003, 0.027)


@pytest.fixture(scope="module")
def world_a():
    w = synth.make_world(1)
    ref = synth.reference_from_world(w, {t: 300 for t in w.types}, seed=2)
    return w, ref


@pytest.fixture(scope="module")
def shared_world():
    """Reference of 20,000 cells holding T_NK at 0.3% (60 cells); a third of T_NK markers shared by Tumor."""
    w = synth.make_world(11, shared_marker_frac=0.3)
    sc, labels = synth.sample_cells(w, synth.counts_from_fractions(w, TRUTH, 20000), seed=12)
    ref = build_reference(sc.counts, labels, w.gene_names)
    return w, ref


def test3_no_platform_noise(world_a):
    w, ref = world_a
    bulk = synth.make_bulk(w, TRUTH, seed=3)  # platform_sigma 0
    res, _ = deconv.default_estimate(ref, ref.align_bulk(bulk), bootstrap=0)
    rec = validate.recovery(res.cell_dict(), TRUTH)
    print("T3 MAE", rec["mae"], "T_NK abs err", rec["abs_errors"]["T_NK"])
    assert rec["mae"] <= 0.01
    assert rec["abs_errors"]["T_NK"] <= 0.005
    # content correction: cell fractions match the truth, mRNA fractions follow content
    nc = np.array([TRUTH[t] for t in ref.types]) * w.content[[w.type_index(t) for t in ref.types]]
    true_m = nc / nc.sum()
    cell_truth = np.array([TRUTH[t] for t in ref.types])
    assert np.max(np.abs(res.mrna - true_m)) <= 0.02
    assert np.max(np.abs(res.mrna - cell_truth)) > 0.1  # mRNA share is not the cell share
    assert np.max(np.abs(res.cell - cell_truth)) <= 0.02


def test4_platform_noise_beats_untrimmed(world_a):
    w, ref = world_a
    bulk = synth.make_bulk(w, TRUTH, platform_sigma=0.5, n_biased=int(0.05 * 2000), biased_fc=8.0, seed=4)
    b = ref.align_bulk(bulk)
    res, _ = deconv.default_estimate(ref, b, bootstrap=0)
    base = deconv.deconvolve(ref, b, genesets.informative(ref.profiles), method="wnnls")
    mae = validate.recovery(res.cell_dict(), TRUTH)["mae"]
    mae_base = validate.recovery(base.cell_dict(), TRUTH)["mae"]
    print("T4 default MAE", mae, "plain wNNLS informative MAE", mae_base)
    assert mae <= 0.03
    assert mae < mae_base
    # Trimming settles: either the kept set stops changing or a cycle is resolved deterministically.
    # Checked at the default and at the strict tau = 1, where cycling was seen.
    for tau in (3.0, 1.0):
        one, _ = deconv.default_estimate(ref, b, tau=tau, bootstrap=0)
        two, _ = deconv.default_estimate(ref, b, tau=tau, bootstrap=0)
        assert one.trimming["converged"], tau
        assert np.array_equal(one.kept_idx, two.kept_idx) and np.allclose(one.cell, two.cell), tau


def test5_trimming_is_not_circular(shared_world):
    w, ref = shared_world
    k = ref.type_index("T_NK")
    assert ref.n_cells[k] >= 60 and abs(ref.cell_fraction[k] - 0.003) < 1e-9
    truth = synth.composition(fraction=0.077)  # the bulk holds 7.7% T_NK, the reference 0.3%
    bulk = synth.make_bulk(w, truth, seed=13)
    res, _ = deconv.default_estimate(ref, ref.align_bulk(bulk), bootstrap=0)
    print("T5 T_NK estimate", res.cell[k], "error (pp)", abs(res.cell[k] - 0.077) * 100)
    assert abs(res.cell[k] - 0.077) <= 0.015
    strict, _ = deconv.default_estimate(ref, ref.align_bulk(bulk), tau=1.0, bootstrap=0)
    assert abs(strict.cell[k] - 0.077) <= 0.015  # trimming against the fit is not circular at tau = 1 either


def test6_shared_markers(shared_world):
    w, ref = shared_world
    k = ref.type_index("T_NK")
    bulk = synth.make_bulk(w, TRUTH, seed=14)  # true T_NK is 0.3%
    b = ref.align_bulk(bulk)
    res, _ = deconv.default_estimate(ref, b, bootstrap=0)
    ev = checks.expected_vs_observed(ref, b, "T_NK", claim=0.077, estimate=res.cell, kept_idx=res.kept_idx)
    claim_ratio = ev["scenarios"]["claim"]["median_ratio"]
    est_ratio = ev["scenarios"]["deconvolution_estimate"]["median_ratio"]
    print("T6 estimate", res.cell[k], "claim ratio", claim_ratio, "estimate ratio", est_ratio)
    assert abs(res.cell[k] - 0.003) <= 0.01
    assert claim_ratio < 0.3
    assert 0.5 <= est_ratio <= 2.0


def test7_bootstrap_intervals(world_a):
    w, ref = world_a
    bulk = synth.make_bulk(w, TRUTH, noise_sigma=0.0, seed=5)
    res, _ = deconv.default_estimate(ref, ref.align_bulk(bulk), bootstrap=500, seed=6)
    covered = 0
    for j, t in enumerate(ref.types):
        lo, hi = res.cell_ci[:, j]
        assert lo <= res.cell[j] <= hi, (t, lo, res.cell[j], hi)
        covered += lo <= TRUTH[t] <= hi
    print("T7 intervals containing truth:", covered, "of", len(ref.types))
    assert covered >= 5


def test_determinism(world_a):
    w, ref = world_a
    bulk = synth.make_bulk(w, TRUTH, platform_sigma=0.3, seed=7)
    b = ref.align_bulk(bulk)
    r1, _ = deconv.default_estimate(ref, b, bootstrap=20, seed=9)
    r2, _ = deconv.default_estimate(ref, b, bootstrap=20, seed=9)
    assert np.array_equal(r1.cell, r2.cell) and np.array_equal(r1.cell_ci, r2.cell_ci)


def test_raw_coefficients_are_not_renormalised(world_a):
    w, ref = world_a
    bulk = synth.make_bulk(w, TRUTH, noise_sigma=0.0, seed=8)
    res, _ = deconv.default_estimate(ref, ref.align_bulk(bulk), bootstrap=0)
    assert abs(res.raw_sum - 1.0) < 0.1  # a raw-scale diagnostic, close to 1 on clean data
    assert abs(res.mrna.sum() - 1.0) < 1e-12 and abs(res.cell.sum() - 1.0) < 1e-12
