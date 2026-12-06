"""Weighted NNLS, Huber IRLS, model-based trimming, content correction, bootstrap."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import nnls

from .genesets import informative, markers
from .reference import Reference

EPS_LOG = 1e-9
QUANTILES = (0.05, 0.25, 0.5, 0.75, 0.95)

Q_NOTE = (
    "Diagnostic only. This compares the bulk with the single-cell pseudo-bulk q. It is NOT used for "
    "filtering: dropping genes by this ratio would remove exactly the genes whose bulk level reflects a "
    "composition different from the single-cell composition, and pull the answer toward the single-cell "
    "answer (circular)."
)


def _weights(S: np.ndarray) -> np.ndarray:
    return 1.0 / np.maximum(S.mean(axis=1), 1e-6)


def wnnls(S: np.ndarray, b: np.ndarray, weights: np.ndarray | None = None) -> np.ndarray:
    """Minimise sum_g w_g^2 (S_g m - b_g)^2 subject to m >= 0. Returns the raw coefficients."""
    w = _weights(S) if weights is None else weights
    m, _ = nnls(S * w[:, None], b * w, maxiter=2000)
    return m


def huber_irls(S: np.ndarray, b: np.ndarray, max_iter: int = 50, tol: float = 1e-7):
    """Huber IRLS started from weighted NNLS. Returns (raw m, iterations)."""
    w = _weights(S)
    m = wnnls(S, b, w)
    n_iter = 0
    for it in range(max_iter):
        r = w * (S @ m - b)
        scale = 1.4826 * np.median(np.abs(r))
        if scale <= 0:
            break
        h = np.minimum(1.0, 1.345 * scale / np.maximum(np.abs(r), 1e-300))
        m_new = wnnls(S, b, w * np.sqrt(h))
        delta = float(np.max(np.abs(m_new - m)))
        m = m_new
        n_iter = it + 1
        if delta < tol:
            break
    return m, n_iter


def log_ratio(b: np.ndarray, e: np.ndarray) -> np.ndarray:
    return np.log2((b + EPS_LOG) / (e + EPS_LOG))


def _quantiles(x: np.ndarray) -> dict:
    return {f"q{int(q * 100):02d}": float(np.quantile(x, q)) for q in QUANTILES}


def trimmed_fit(S: np.ndarray, b: np.ndarray, tau: float = 3.0, max_rounds: int = 10):
    """Model-based trimming. Never compares the bulk with the single-cell pseudo-bulk.

    1. Huber IRLS on the gene set. 2. e = S m; d = log2((b + eps) / (e + eps)); keep genes with
    |d - median(d)| <= tau. 3. Refit on the kept genes; repeat until the kept set stops changing.
    """
    n, K = S.shape
    min_genes = max(3 * K, 10)
    keep = np.ones(n, dtype=bool)
    m, _ = huber_irls(S, b)
    rounds, converged, cycle_length = 0, True, 0
    if np.isfinite(tau):
        converged = False
        seen = [keep.copy()]
        while rounds < max_rounds:
            d = log_ratio(b, S @ m)
            new = np.abs(d - np.median(d)) <= tau
            if new.sum() < min_genes or np.array_equal(new, keep):
                converged = True
                break
            j = next((i for i, s in enumerate(seen) if np.array_equal(new, s)), None)
            if j is not None:
                # The kept set cycles between sets that differ only at the tau boundary. Settle it
                # deterministically on the genes that every set in the cycle keeps.
                settled = np.logical_and.reduce(seen[j:])
                if settled.sum() >= min_genes:
                    keep = settled
                m, _ = huber_irls(S[keep], b[keep])
                rounds += 1
                converged, cycle_length = True, len(seen) - j
                break
            seen.append(new.copy())
            keep = new
            m, _ = huber_irls(S[keep], b[keep])
            rounds += 1
    d_final = log_ratio(b, S @ m)
    info = {
        "tau": None if not np.isfinite(tau) else float(tau),
        "rounds": int(rounds),
        "converged": bool(converged),
        "cycle_length": int(cycle_length),
        "n_start": int(n),
        "n_kept": int(keep.sum()),
        "d_quantiles_all": _quantiles(d_final),
        "d_quantiles_kept": _quantiles(d_final[keep]),
        "d_median_all": float(np.median(d_final)),
    }
    return m, keep, info


def cell_from_mrna(m: np.ndarray, content: np.ndarray) -> np.ndarray:
    """n_k = (m_k / c_k) / sum_j (m_j / c_j)."""
    x = m / content
    s = x.sum()
    return x / s if s > 0 else np.zeros_like(x)


def _normalise(m_raw: np.ndarray) -> np.ndarray:
    s = m_raw.sum()
    return m_raw / s if s > 0 else np.zeros_like(m_raw)


@dataclass
class DeconvResult:
    method: str
    gene_set: str
    tau: float | None
    n_genes_start: int
    n_genes: int
    raw_sum: float
    types: list
    mrna: np.ndarray
    cell: np.ndarray
    mrna_ci: np.ndarray | None
    cell_ci: np.ndarray | None
    n_boot: int
    kept_idx: np.ndarray
    residuals: dict
    trimming: dict | None
    content: np.ndarray = field(repr=False, default=None)

    def cell_dict(self) -> dict:
        return dict(zip(self.types, map(float, self.cell)))

    def to_dict(self) -> dict:
        def ci(a):
            if a is None:
                return None
            return {t: [float(a[0, k]), float(a[1, k])] for k, t in enumerate(self.types)}

        return {
            "method": self.method,
            "gene_set": self.gene_set,
            "tau": self.tau,
            "n_genes_start": self.n_genes_start,
            "n_genes": self.n_genes,
            "raw_sum": self.raw_sum,
            "mrna_fraction": dict(zip(self.types, map(float, self.mrna))),
            "cell_fraction": self.cell_dict(),
            "mrna_ci95": ci(self.mrna_ci),
            "cell_ci95": ci(self.cell_ci),
            "n_bootstrap": self.n_boot,
            "residuals": self.residuals,
            "trimming": self.trimming,
        }


def _residual_stats(S, b, m_raw) -> dict:
    e = S @ m_raw
    w = _weights(S)
    r = w * (e - b)
    d = log_ratio(b, e)
    both = (e > 0) & (b > 0)
    corr = float(np.corrcoef(np.log(b[both]), np.log(e[both]))[0, 1]) if both.sum() > 2 else None
    return {
        "weighted_residual_rms": float(np.sqrt(np.mean(r ** 2))),
        "weighted_residual_median_abs": float(np.median(np.abs(r))),
        "median_abs_log2_ratio": float(np.median(np.abs(d - np.median(d)))),
        "log_correlation": corr,
    }


def deconvolve(ref: Reference, b: np.ndarray, gene_idx: np.ndarray, method: str = "huber",
               tau: float = 3.0, bootstrap: int = 0, seed: int = 0, gene_set: str = "custom",
               ci: float = 95.0) -> DeconvResult:
    """Deconvolve b (sum 1 over all reference genes) on the gene subset gene_idx.

    method 'wnnls' is a plain weighted NNLS with no trimming. method 'huber' is Huber IRLS with
    model-based trimming at tau (tau = inf disables trimming).
    """
    gene_idx = np.asarray(gene_idx)
    S, bb = ref.profiles[gene_idx], b[gene_idx]
    if method == "wnnls":
        m_raw = wnnls(S, bb)
        keep = np.ones(len(bb), dtype=bool)
        trimming = None
        tau_rep = None
    elif method == "huber":
        m_raw, keep, trimming = trimmed_fit(S, bb, tau=tau)
        tau_rep = trimming["tau"]
    else:
        raise ValueError(f"unknown method {method!r}")
    m = _normalise(m_raw)
    n = cell_from_mrna(m, ref.content)
    Sk, bk = S[keep], bb[keep]
    mci = nci = None
    if bootstrap and bootstrap > 0:
        rng = np.random.default_rng(seed)
        nk = len(bk)
        M = np.empty((bootstrap, len(m)))
        N = np.empty_like(M)
        for i in range(bootstrap):
            pick = rng.integers(0, nk, nk)
            if method == "wnnls":
                mr = wnnls(Sk[pick], bk[pick])
            else:
                mr, _ = huber_irls(Sk[pick], bk[pick])
            mm = _normalise(mr)
            M[i] = mm
            N[i] = cell_from_mrna(mm, ref.content)
        lo, hi = (100 - ci) / 2, 100 - (100 - ci) / 2
        mci = np.percentile(M, [lo, hi], axis=0)
        nci = np.percentile(N, [lo, hi], axis=0)
    return DeconvResult(
        method=method,
        gene_set=gene_set,
        tau=tau_rep,
        n_genes_start=int(len(gene_idx)),
        n_genes=int(keep.sum()),
        raw_sum=float(m_raw.sum()),
        types=list(ref.types),
        mrna=m,
        cell=n,
        mrna_ci=mci,
        cell_ci=nci,
        n_boot=int(bootstrap or 0),
        kept_idx=gene_idx[keep],
        residuals=_residual_stats(Sk, bk, m_raw),
        trimming=trimming,
        content=ref.content,
    )


def default_estimate(ref: Reference, b: np.ndarray, n_markers: int = 50, tau: float = 3.0,
                     bootstrap: int = 500, seed: int = 0):
    """Default estimate: markers, Huber IRLS, model-based trimming at tau. Returns (result, MarkerSet)."""
    ms = markers(ref.profiles, ref.types, n_markers=n_markers)
    res = deconvolve(ref, b, ms.union, method="huber", tau=tau, bootstrap=bootstrap, seed=seed,
                     gene_set="markers")
    return res, ms


def alternative_estimates(ref: Reference, b: np.ndarray, ms, tau: float = 3.0,
                          taus=(1.0, 2.0, 3.0, np.inf)) -> dict:
    """The other estimates the spec asks to report (no bootstrap)."""
    inf_idx = informative(ref.profiles)
    out = {
        "wnnls_markers_untrimmed": deconvolve(ref, b, ms.union, method="wnnls", gene_set="markers"),
        "huber_trimmed_informative": deconvolve(ref, b, inf_idx, method="huber", tau=tau,
                                                gene_set="informative"),
        "tau_sweep": {},
    }
    for t in taus:
        key = "inf" if not np.isfinite(t) else f"{t:g}"
        out["tau_sweep"][key] = deconvolve(ref, b, ms.union, method="huber", tau=t, gene_set="markers")
    return out


def q_log_ratio_diagnostic(ref: Reference, b: np.ndarray, gene_idx: np.ndarray) -> dict:
    d = log_ratio(b[gene_idx], ref.pseudobulk[gene_idx])
    return {"n_genes": int(len(gene_idx)), "quantiles": _quantiles(d), "note": Q_NOTE}
