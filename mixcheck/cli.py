"""Command line: run, selfcheck, demo."""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import numpy as np

from . import __version__
from .io import harmonise, load_10x, load_bulk, load_labels
from .reference import build_reference
from .report import analyse, finalise, parse_claim, sha256_path, write_outputs
from .validate import self_consistency


def _claim_arg(text):
    try:
        return parse_claim(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e))


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="mixcheck", description=__doc__)
    ap.add_argument("--version", action="version", version=f"mixcheck {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="deconvolve one bulk sample against its own single-cell reference")
    r.add_argument("--bulk", required=True)
    r.add_argument("--bulk-name", default=None)
    r.add_argument("--gene-col", default=None)
    r.add_argument("--value-col", default=None)
    r.add_argument("--sheet", default=None)
    r.add_argument("--sc", required=True, help="10x .h5 file or matrix directory")
    r.add_argument("--labels", required=True)
    r.add_argument("--barcode-col", default=None)
    r.add_argument("--label-col", default=None)
    r.add_argument("--group-map", default=None)
    r.add_argument("--min-cells", type=int, default=20)
    r.add_argument("--n-markers", type=int, default=50)
    r.add_argument("--tau", type=float, default=3.0,
                   help="drop genes more than tau log2 units off the fit (default 3, about 8-fold); inf disables")
    r.add_argument("--bootstrap", type=int, default=500)
    r.add_argument("--seed", type=int, default=0)
    r.add_argument("--target", default=None)
    r.add_argument("--claim", action="append", default=[], type=_claim_arg, metavar="LABEL=PERCENT")
    r.add_argument("--genes", default=None, help="comma-separated genes for the provenance table")
    r.add_argument("--title", default=None)
    r.add_argument("--out", required=True)

    s = sub.add_parser("selfcheck", help="spike-in recovery on the real single-cell data")
    s.add_argument("--sc", required=True)
    s.add_argument("--labels", required=True)
    s.add_argument("--barcode-col", default=None)
    s.add_argument("--label-col", default=None)
    s.add_argument("--group-map", default=None)
    s.add_argument("--spike-type", default=None)
    s.add_argument("--min-cells", type=int, default=20)
    s.add_argument("--seed", type=int, default=0)
    s.add_argument("--out", required=True)

    d = sub.add_parser("demo", help="the whole pipeline on a SYNTHETIC world")
    d.add_argument("--out", required=True)
    d.add_argument("--seed", type=int, default=0)
    d.add_argument("--bootstrap", type=int, default=500)
    return ap


def _claim_out_dir(out) -> Path:
    p = Path(out)
    try:
        p.mkdir(parents=True, exist_ok=False)
    except FileExistsError:
        raise FileExistsError(f"refusing to write into existing directory {p}; use a new directory") from None
    return p


def _guarded(out: Path, fn):
    try:
        return fn()
    except BaseException:
        shutil.rmtree(out, ignore_errors=True)
        raise


def _print_result(results: dict) -> None:
    if results.get("headline"):
        print(results["headline"])
    else:
        d = results["default_estimate"]["cell_fraction"]
        print("Per-type cell fractions (percent), default estimate:")
        for t, v in d.items():
            print(f"  {t}: {v * 100:.2f}")


def cmd_run(a) -> int:
    out = _claim_out_dir(a.out)

    def go():
        bulk, bulk_report = load_bulk(a.bulk, gene_col=a.gene_col, value_col=a.value_col, sheet=a.sheet)
        sc = load_10x(a.sc)
        labels, label_report = load_labels(a.labels, sc.barcodes, barcode_col=a.barcode_col,
                                           label_col=a.label_col, group_map=a.group_map)
        h = harmonise(bulk, sc)
        ref = build_reference(h.counts, labels.to_numpy(dtype=object), h.genes, min_cells=a.min_cells,
                              protect=(a.target,) if a.target else ())
        genes = [g for g in (a.genes or "").split(",") if g.strip()]
        res = analyse(ref, h.bulk, target=a.target, claims=a.claim, genes=genes, n_markers=a.n_markers,
                      tau=a.tau, bootstrap=a.bootstrap, seed=a.seed)
        if a.target and res["target"] is None:
            print(f"warning: target {a.target!r} not among the labels after grouping: {ref.types}",
                  file=sys.stderr)
        title = a.title or (f"{a.target}: which estimate is right?" if res["target"] else "MixCheck result")
        inputs = {"bulk": sha256_path(a.bulk), "single_cell": sha256_path(a.sc),
                  "labels": sha256_path(a.labels)}
        if a.group_map:
            inputs["group_map"] = sha256_path(a.group_map)
        params = {k: v for k, v in vars(a).items() if k not in ("cmd", "claim")}
        params["claims"] = a.claim
        full = finalise(res, kind="run", title=title, params=params, inputs=inputs, synthetic=False,
                        harmonisation=h.report,
                        extra={"bulk_name": a.bulk_name, "load_reports": {
                            "bulk": bulk_report, "single_cell": sc.report, "labels": label_report},
                            "figure_title": a.title})
        write_outputs(out, full)
        _print_result(full)
        return 0

    return _guarded(out, go)


def cmd_selfcheck(a) -> int:
    out = _claim_out_dir(a.out)

    def go():
        sc = load_10x(a.sc)
        labels, label_report = load_labels(a.labels, sc.barcodes, barcode_col=a.barcode_col,
                                           label_col=a.label_col, group_map=a.group_map)
        sconsist = self_consistency(sc.counts, labels.to_numpy(dtype=object), a.seed,
                                    spike_type=a.spike_type, genes=sc.gene_ids, min_cells=a.min_cells)
        params = {k: v for k, v in vars(a).items() if k != "cmd"}
        inputs = {"single_cell": sha256_path(a.sc), "labels": sha256_path(a.labels)}
        full = finalise({"self_consistency": sconsist, "headline": None}, kind="selfcheck",
                        title="Self-consistency check", params=params, inputs=inputs, synthetic=False,
                        extra={"load_reports": {"single_cell": sc.report, "labels": label_report}})
        write_outputs(out, full)
        if a.spike_type:
            for l in sconsist["levels"]:
                print(f"spike {l['level'] * 100:g}%: truth {l['spike_truth'] * 100:.3f}%, "
                      f"estimate {l['spike_estimate_mean'] * 100:.3f}%")
        else:
            print("observed composition recovered; see summary.md")
        return 0

    return _guarded(out, go)


def cmd_demo(a) -> int:
    from . import synth

    out = _claim_out_dir(a.out)

    def go():
        seed = a.seed
        world = synth.make_world(seed, shared_marker_frac=0.3)
        comp = synth.composition()  # T_NK at 0.3% of cells
        n_per = synth.counts_from_fractions(world, comp, 20000)
        scd, lab = synth.sample_cells(world, n_per, seed=seed + 1)
        bulk = synth.make_bulk(world, comp, platform_sigma=0.4, noise_sigma=0.05, seed=seed + 2)
        h = harmonise(bulk, scd)
        ref = build_reference(h.counts, lab, h.genes)
        claims = [{"label": "T_NK", "percent": 7.7}]
        res = analyse(ref, h.bulk, target="T_NK", claims=claims, bootstrap=a.bootstrap, seed=seed)
        title = "T_NK: which estimate is right? (SYNTHETIC)"
        params = {"seed": seed, "bootstrap": a.bootstrap, "tau": 3.0, "n_markers": 50, "min_cells": 20,
                  "world": {"n_genes": 2000, "shared_marker_frac": 0.3, "platform_sigma": 0.4,
                            "noise_sigma": 0.05, "true_T_NK_cell_fraction": 0.003,
                            "reference_cells": 20000},
                  "claims": claims}
        full = finalise(res, kind="demo", title="SYNTHETIC demo: " + title, params=params, inputs={},
                        synthetic=True, harmonisation=h.report, extra={"figure_title": title})
        write_outputs(out, full)
        _print_result(full)
        return 0

    return _guarded(out, go)


def main(argv=None) -> int:
    ap = build_parser()
    a = ap.parse_args(argv)
    try:
        return {"run": cmd_run, "selfcheck": cmd_selfcheck, "demo": cmd_demo}[a.cmd](a)
    except (ValueError, FileNotFoundError, FileExistsError, KeyError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
