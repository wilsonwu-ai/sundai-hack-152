"""Recovery metrics and self-consistency on single-cell data."""
from __future__ import annotations

import numpy as np
import scipy.sparse as sp

from .deconv import default_estimate
from .reference import build_reference, merge_small


def recovery(est, truth) -> dict:
    """Mean absolute error and per-type absolute errors on cell fractions (dicts keyed by type)."""
    est = dict(est)
    truth = dict(truth)
    errs = {t: abs(float(est.get(t, 0.0)) - float(truth[t])) for t in truth}
    return {"mae": float(np.mean(list(errs.values()))), "abs_errors": errs}


def _mix(counts, idx_by_type, composition, n_cells, rng) -> tuple[np.ndarray, dict]:
    """Sample cells with replacement to an exact composition; return (summed counts, truth)."""
    types = list(composition)
    f = np.array([composition[t] for t in types], dtype=float)
    f = f / f.sum()
    n_each = np.floor(f * n_cells).astype(int)
    rem = n_cells - n_each.sum()
    if rem > 0:
        n_each[np.argsort(-(f * n_cells - n_each))[:rem]] += 1
    mult = np.zeros(counts.shape[0], dtype=np.float64)
    for t, n in zip(types, n_each):
        if n == 0:
            continue
        pick = rng.choice(idx_by_type[t], size=n, replace=True)
        mult += np.bincount(pick, minlength=counts.shape[0])
    bulk = np.asarray(counts.T @ mult).ravel()
    truth = {t: float(n / n_each.sum()) for t, n in zip(types, n_each)}
    return bulk, truth


def self_consistency(counts, labels, seed, spike_type=None, spike_fractions=(0.001, 0.003, 0.01, 0.03, 0.077),
                     cells_per_mix=20000, n_reps=3, genes=None, min_cells=20, n_markers=50, tau=3.0):
    """Split each type's cells into halves A and B; reference from A; pseudo-bulks from B.

    Pseudo-bulks are sampled with replacement to a known composition (the observed one; for spikes the
    spike type is set to each level and the others rescaled). Returns a dict with estimate versus truth.
    """
    counts = sp.csr_matrix(counts)
    labels = np.asarray(labels, dtype=object)
    has = np.array([isinstance(x, str) for x in labels])
    counts = counts[np.flatnonzero(has), :]
    labels, merged = merge_small(labels[has], min_cells=min_cells, protect=(spike_type,) if spike_type else ())
    if genes is None:
        genes = np.array([f"g{i}" for i in range(counts.shape[1])], dtype=object)
    rng = np.random.default_rng(seed)
    types = sorted(set(labels.tolist()))
    a_idx, b_idx = [], []
    idx_b_by_type = {}
    for t in types:
        ii = np.flatnonzero(labels == t)
        ii = rng.permutation(ii)
        h = max(len(ii) // 2, 1)
        a_idx.append(ii[:h])
        bt = ii[h:] if len(ii) > h else ii[:h]
        b_idx.append(bt)
        idx_b_by_type[t] = bt
    a_idx = np.concatenate(a_idx)
    ref = build_reference(counts[a_idx], labels[a_idx], genes, keep_small=True)
    observed = {t: float((labels == t).sum()) for t in types}
    tot = sum(observed.values())
    observed = {t: v / tot for t, v in observed.items()}
    if spike_type is not None and spike_type not in observed:
        raise ValueError(f"spike type {spike_type!r} not among the labels: {sorted(observed)}")

    scenarios = [("observed", observed)]
    if spike_type is not None:
        scenarios = []
        for lvl in spike_fractions:
            rest = 1.0 - observed[spike_type]
            comp = {t: v * (1.0 - lvl) / rest for t, v in observed.items()}
            comp[spike_type] = float(lvl)
            scenarios.append((float(lvl), comp))
    out = []
    for name, comp in scenarios:
        ests, truths, maes = [], [], []
        for rep in range(n_reps):
            r = np.random.default_rng([seed, rep, 7919])
            bulk, truth = _mix(counts, idx_b_by_type, comp, cells_per_mix, r)
            s = bulk.sum()
            res, _ = default_estimate(ref, bulk / s, n_markers=n_markers, tau=tau, bootstrap=0, seed=seed)
            est = res.cell_dict()
            rec = recovery(est, truth)
            ests.append(est)
            truths.append(truth)
            maes.append(rec["mae"])
        entry = {
            "level": name,
            "truth": {t: float(np.mean([x[t] for x in truths])) for t in comp},
            "estimate_mean": {t: float(np.mean([e[t] for e in ests])) for t in comp},
            "estimate_reps": [e for e in ests],
            "mae_mean": float(np.mean(maes)),
        }
        if spike_type is not None:
            entry["spike_truth"] = entry["truth"][spike_type]
            entry["spike_estimate_mean"] = entry["estimate_mean"][spike_type]
            entry["spike_estimate_reps"] = [e[spike_type] for e in ests]
            entry["spike_abs_error"] = abs(entry["spike_estimate_mean"] - entry["spike_truth"])
        out.append(entry)
    return {
        "spike_type": spike_type,
        "n_reps": n_reps,
        "cells_per_mix": cells_per_mix,
        "types": types,
        "n_cells_reference_half": {t: int(n) for t, n in zip(ref.types, ref.n_cells)},
        "merged": merged,
        "levels": out,
    }
