"""Direct checks that do not depend on the deconvolution fit."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .genesets import markers
from .reference import Reference


def provenance(ref: Reference, extra_genes=(), top: int = 10, n_markers: int = 50):
    """Marker provenance: share_k(g) = m_k p_k(g) / q(g), shares summing to 1 per gene.

    Rows: the top `top` markers of every type, plus any extra genes. Returns (DataFrame, missing genes).
    """
    ms = markers(ref.profiles, ref.types, n_markers=n_markers)
    gidx = ref.gene_index()
    rows, seen = [], set()
    for k, t in enumerate(ref.types):
        for g in ms.per_type[t][:top]:
            if g not in seen:
                seen.add(g)
                rows.append((int(g), f"marker of {t}"))
    missing = []
    for name in extra_genes:
        name = str(name).strip()
        if not name:
            continue
        g = gidx.get(name)
        if g is None or ref.pseudobulk[g] <= 0:
            missing.append(name)
        elif g not in seen:
            seen.add(g)
            rows.append((int(g), "user-listed"))
    out = []
    for g, why in rows:
        share = ref.mrna_fraction * ref.profiles[g] / ref.pseudobulk[g]
        rec = {"gene": str(ref.genes[g]), "listed_as": why, "q": float(ref.pseudobulk[g])}
        for k, t in enumerate(ref.types):
            rec[t] = float(share[k])
        top_k = int(np.argmax(share))
        rec["main_source"] = ref.types[top_k]
        rec["main_share"] = float(share[top_k])
        out.append(rec)
    cols = ["gene", "listed_as", "q", *ref.types, "main_source", "main_share"]
    return pd.DataFrame(out, columns=cols), missing


def scenario_cell_fractions(ref: Reference, target: str, f: float) -> np.ndarray:
    """Set n_target = f and scale the other types' single-cell cell fractions to fill 1 - f."""
    k = ref.type_index(target)
    n = ref.cell_fraction.copy()
    rest = 1.0 - n[k]
    out = n * ((1.0 - f) / rest) if rest > 0 else np.zeros_like(n)
    out[k] = f
    return out


def expected_profile(ref: Reference, cell_fractions: np.ndarray) -> np.ndarray:
    """e(g) = sum_k m_k p_k(g), with m from the cell fractions and content (sums to 1 over G)."""
    nc = np.asarray(cell_fractions) * ref.content
    m = nc / nc.sum()
    return ref.profiles @ m


def _scenario(ref, b, mk_idx, cell_fractions) -> dict:
    e = expected_profile(ref, cell_fractions)
    tiny = 1e-12
    ratios = (b[mk_idx] + tiny) / (e[mk_idx] + tiny)
    return {
        "median_ratio": float(np.median(ratios)),
        "ratios": {str(ref.genes[g]): float(r) for g, r in zip(mk_idx, ratios)},
    }


def expected_vs_observed(ref: Reference, b: np.ndarray, target: str, claim: float | None = None,
                         estimate=None, kept_idx=None, n_markers: int = 20) -> dict:
    """Observed/expected bulk signal at the target's top markers under several compositions.

    b is the bulk scaled to sum 1 over the reference genes. `claim` is a cell fraction in [0, 1];
    `estimate` is the deconvolution's cell-fraction vector (aligned to ref.types). Markers are the
    target's top n_markers by specificity, kept by trimming (kept_idx) when that leaves any.
    """
    k = ref.type_index(target)
    ms = markers(ref.profiles, ref.types, n_markers=n_markers)
    mk = ms.per_type[target]
    used_trim = False
    if kept_idx is not None:
        kept = set(int(x) for x in kept_idx)
        sel = np.array([g for g in mk if int(g) in kept], dtype=int)
        if len(sel) > 0:
            mk, used_trim = sel, True
    if len(mk) == 0:
        return {"target": target, "n_markers": 0, "markers": [], "scenarios": {},
                "note": "no markers for this type"}
    scen = {}
    if claim is not None:
        s = _scenario(ref, b, mk, scenario_cell_fractions(ref, target, claim))
        s["cell_fraction"] = float(claim)
        scen["claim"] = s
    if estimate is not None:
        est = np.asarray(estimate, dtype=float)
        s = _scenario(ref, b, mk, est)
        s["cell_fraction"] = float(est[k])
        scen["deconvolution_estimate"] = s
    s = _scenario(ref, b, mk, ref.cell_fraction)
    s["cell_fraction"] = float(ref.cell_fraction[k])
    scen["single_cell_composition"] = s
    return {
        "target": target,
        "n_markers": int(len(mk)),
        "markers": [str(ref.genes[g]) for g in mk],
        "markers_restricted_to_trimming_kept_set": used_trim,
        "scenarios": scen,
    }
