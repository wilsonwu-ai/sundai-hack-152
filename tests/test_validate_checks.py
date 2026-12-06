"""Acceptance tests 8 and 9: self-consistency and marker provenance (SYNTHETIC)."""
import numpy as np

from mixcheck import checks, synth, validate


def test8_self_consistency_spike_in():
    w = synth.make_world(21)
    sc, labels = synth.sample_cells(w, {t: 600 for t in w.types}, seed=22)
    out = validate.self_consistency(sc.counts, labels, seed=3, spike_type="T_NK", genes=w.gene_names,
                                    cells_per_mix=20000, n_reps=3)
    means = [l["spike_estimate_mean"] for l in out["levels"]]
    truth = [l["spike_truth"] for l in out["levels"]]
    print("T8 spike truth", truth, "estimate", means)
    assert all(b > a for a, b in zip(means, means[1:]))  # monotone rise with the spike level
    last = out["levels"][-1]
    assert abs(last["level"] - 0.077) < 1e-12
    assert abs(last["spike_estimate_mean"] - 0.077) <= 0.02


def test_self_consistency_without_spike_and_recovery():
    w = synth.make_world(23)
    sc, labels = synth.sample_cells(w, {t: 400 for t in w.types}, seed=24)
    out = validate.self_consistency(sc.counts, labels, seed=1, genes=w.gene_names, cells_per_mix=5000, n_reps=2)
    assert len(out["levels"]) == 1 and out["levels"][0]["mae_mean"] < 0.02
    rec = validate.recovery({"a": 0.5, "b": 0.4}, {"a": 0.6, "b": 0.4})
    assert abs(rec["mae"] - 0.05) < 1e-12 and abs(rec["abs_errors"]["a"] - 0.1) < 1e-12


def test9_provenance_shares_sum_to_one():
    w = synth.make_world(31, shared_marker_frac=0.3)
    n_per = {"Tumor": 3000, "Microglia": 600, "Oligodendrocyte": 300, "Macrophage": 200, "T_NK": 30,
             "Endothelial": 200}  # tumor-dominated, like a tumor sample
    ref = synth.reference_from_world(w, n_per, seed=32)
    shared_gene = str(w.gene_names[w.shared_idx[0]])
    df, missing = checks.provenance(ref, extra_genes=[shared_gene, "NOT_A_GENE"])
    assert missing == ["NOT_A_GENE"]
    assert len(df) >= 6 * 10
    sums = df[list(ref.types)].sum(axis=1).to_numpy()
    assert np.max(np.abs(sums - 1.0)) < 1e-9
    row = df[df.gene == shared_gene].iloc[0]
    # a gene sold as a T_NK marker mostly comes from Tumor here
    assert row["Tumor"] > row["T_NK"]
