"""Regression test: trimming must not erase the evidence against an overestimate (SYNTHETIC).

World 6 of scripts/power_check.py: the reference holds T_NK at 0.3% and so does the bulk, under platform noise
sigma 0.4. Trimming at tau = 1 removed 26 of the 50 T_NK markers there and reported 7.9%, which would have
"confirmed" a 7.7% claim. The default must keep the markers and the answer, and the report must flag the
strict setting.
"""
import numpy as np
import pytest

from mixcheck import deconv, synth
from mixcheck.io import harmonise
from mixcheck.reference import build_reference
from mixcheck.report import analyse


@pytest.fixture(scope="module")
def hard_case():
    s = 6
    world = synth.make_world(s, shared_marker_frac=0.3)
    sc, labels = synth.sample_cells(world, synth.counts_from_fractions(world, synth.composition(), 20000), seed=s + 1)
    bulk = synth.make_bulk(world, synth.composition(fraction=0.003), platform_sigma=0.4, noise_sigma=0.05,
                           seed=1000 + s)
    h = harmonise(bulk, sc)
    ref = build_reference(h.counts, labels, h.genes)
    return ref, h.bulk


def test_default_keeps_markers_and_rejects_the_claim(hard_case):
    ref, bulk = hard_case
    k = ref.type_index("T_NK")
    res, ms = deconv.default_estimate(ref, ref.align_bulk(bulk), bootstrap=100, seed=0)
    markers = np.asarray(ms.per_type["T_NK"])
    kept = np.isin(markers, res.kept_idx).mean()
    print("default T_NK", res.cell[k], "CI", res.cell_ci[:, k], "markers kept", kept)
    assert res.cell[k] < 0.03
    assert res.cell_ci[1, k] < 0.077
    assert kept >= 0.9


def test_report_flags_self_confirming_trim(hard_case):
    ref, bulk = hard_case
    strict = analyse(ref, bulk, target="T_NK", tau=1.0, bootstrap=0)["target"]["stability"]
    default = analyse(ref, bulk, target="T_NK", bootstrap=0)["target"]["stability"]
    print("strict", strict["target_markers_kept"], "of", strict["target_markers_total"],
          "default", default["target_markers_kept"], "sweep", default["tau_sweep_percent"])
    assert strict["target_markers_kept"] < 0.8 * strict["target_markers_total"]
    assert default["target_markers_kept"] >= 0.8 * default["target_markers_total"]
    assert set(default["tau_sweep_percent"]) == {"1", "2", "3", "inf"}
