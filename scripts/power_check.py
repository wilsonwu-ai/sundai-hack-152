"""SYNTHETIC power check: can the default estimate tell a 0.3% population from a 7.7% one under platform noise?

For each seed: one synthetic world (30% of the small type's markers also made by the tumor type), one single-cell
reference of 20,000 cells holding the small type at 0.3%, then bulk samples whose true fraction is 0.3% or 7.7%,
under three platform conditions. Reports the estimates, how often the 95% interval holds the truth, and how often
it excludes the other value.

usage (repo root): /opt/anaconda3/bin/python scripts/power_check.py --out out/power-SYNTHETIC-1 [--seeds 16] [--bootstrap 60] [--tau 1.0]
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mixcheck import synth  # noqa: E402
from mixcheck.deconv import default_estimate  # noqa: E402
from mixcheck.io import harmonise  # noqa: E402
from mixcheck.reference import build_reference  # noqa: E402

TARGET = "T_NK"
TRUTHS = (0.003, 0.077)


def conditions(biased_fc: float):
    return (("platform sigma 0.4", 0.4, 0), ("platform sigma 0.8", 0.8, 0),
            (f"sigma 0.4 + 5% genes {biased_fc:g}x off", 0.4, 100))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seeds", type=int, default=16)
    ap.add_argument("--bootstrap", type=int, default=60)
    ap.add_argument("--tau", type=float, default=1.0, help="trimming tau; inf disables trimming")
    ap.add_argument("--biased-fc", type=float, default=8.0, help="fold change of the 5%% of genes the platform gets wrong")
    a = ap.parse_args()
    CONDITIONS = conditions(a.biased_fc)
    out = Path(a.out)
    if out.exists():
        print(f"{out} exists; a run is never overwritten", file=sys.stderr)
        return 2
    rows, t0 = [], time.time()
    for s in range(a.seeds):
        world = synth.make_world(s, shared_marker_frac=0.3)
        scd, lab = synth.sample_cells(world, synth.counts_from_fractions(world, synth.composition(), 20000), seed=s + 1)
        ref = None
        for name, sigma, n_biased in CONDITIONS:
            for truth in TRUTHS:
                bulk = synth.make_bulk(world, synth.composition(fraction=truth), platform_sigma=sigma,
                                       n_biased=n_biased, biased_fc=a.biased_fc, noise_sigma=0.05, seed=1000 + s)
                h = harmonise(bulk, scd)
                if ref is None:
                    ref = build_reference(h.counts, lab, h.genes)
                res, _ = default_estimate(ref, ref.align_bulk(h.bulk), tau=a.tau, bootstrap=a.bootstrap, seed=s)
                k = ref.types.index(TARGET)
                rows.append({"seed": s, "condition": name, "truth": truth, "estimate": float(res.cell[k]),
                             "lo": float(res.cell_ci[0, k]), "hi": float(res.cell_ci[1, k]),
                             "converged": bool(res.trimming["converged"]), "n_genes": res.n_genes})
    summary = []
    for name, _, _ in CONDITIONS:
        for truth in TRUTHS:
            r = [x for x in rows if x["condition"] == name and x["truth"] == truth]
            est = np.array([x["estimate"] for x in r]) * 100
            other = TRUTHS[1] if truth == TRUTHS[0] else TRUTHS[0]
            excl = [(x["hi"] < other) if other > truth else (x["lo"] > other) for x in r]
            summary.append({"condition": name, "truth_pct": truth * 100, "n": len(r),
                            "median_pct": float(np.median(est)), "min_pct": float(est.min()),
                            "max_pct": float(est.max()),
                            "ci_covers_truth": float(np.mean([x["lo"] <= truth <= x["hi"] for x in r])),
                            "ci_excludes_other": float(np.mean(excl)),
                            "trim_converged": float(np.mean([x["converged"] for x in r]))})
    out.mkdir(parents=True)
    (out / "rows.json").write_text(json.dumps(rows, indent=1) + "\n")
    (out / "summary.json").write_text(json.dumps({"synthetic": True, "seeds": a.seeds, "bootstrap": a.bootstrap, "tau": a.tau, "biased_fc": a.biased_fc,
                                                  "seconds": round(time.time() - t0, 1), "summary": summary},
                                                 indent=1) + "\n")
    print(f"SYNTHETIC power check: tau {a.tau:g}, {a.seeds} seeds, {a.bootstrap} bootstrap draws, {time.time() - t0:.0f} s")
    print(f"{'condition':30s} {'truth':>6s} {'median':>7s} {'range':>14s} {'CI covers':>9s} {'CI excludes other':>18s} {'conv':>5s}")
    for x in summary:
        print(f"{x['condition']:30s} {x['truth_pct']:5.1f}% {x['median_pct']:6.2f}% {x['min_pct']:5.2f} to {x['max_pct']:5.2f}%"
              f" {x['ci_covers_truth']:8.0%} {x['ci_excludes_other']:17.0%} {x['trim_converged']:5.0%}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
