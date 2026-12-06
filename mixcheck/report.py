"""results.json, summary.md and the figure."""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from . import __version__
from .checks import expected_vs_observed, provenance
from .deconv import alternative_estimates, default_estimate, q_log_ratio_diagnostic
from .genesets import informative
from .reference import Reference

NAVY, COPPER, GREY = "#0A2942", "#A8481B", "#8A94A3"


# ----------------------------------------------------------------------------- helpers


def fmt_pct(x: float) -> str:
    """Percent with sensible precision: 7.7, 0.3, 0.25, 0.003."""
    if x is None or not np.isfinite(x):
        return "n/a"
    if x >= 1:
        return f"{x:.1f}"
    if x >= 0.01:
        return f"{x:.2f}".rstrip("0").rstrip(".")
    return f"{x:.3f}".rstrip("0").rstrip(".") if x > 0 else "0"


def sha256_path(path) -> object:
    p = Path(path)

    def one(f: Path) -> str:
        h = hashlib.sha256()
        with open(f, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    if p.is_dir():
        return {f.name: one(f) for f in sorted(p.iterdir()) if f.is_file()}
    return one(p)


def to_jsonable(x):
    if isinstance(x, dict):
        return {str(k): to_jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [to_jsonable(v) for v in x]
    if isinstance(x, np.ndarray):
        return to_jsonable(x.tolist())
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.floating, float)):
        v = float(x)
        return v if math.isfinite(v) else None
    if isinstance(x, np.bool_):
        return bool(x)
    return x


def parse_claim(text: str) -> dict:
    if "=" not in text:
        raise ValueError(f"claim {text!r} must look like LABEL=PERCENT")
    label, pct = text.rsplit("=", 1)
    return {"label": label.strip(), "percent": float(pct.strip().rstrip("%"))}


def headline(target: str, ours: float, lo: float, hi: float, claims: list, sc_pct: float) -> str:
    parts = []
    for c in claims:
        parts.append(f"the {c['label']} claim of {fmt_pct(c['percent'])}%")
    comp = ("; ".join(parts) + "; ") if parts else ""
    return (
        f"Against this tumor's own single-cell reference, the bulk RNA gives {target} {fmt_pct(ours)}% of "
        f"cells (95% CI {fmt_pct(lo)} to {fmt_pct(hi)}%). Compared with: {comp}single-cell count "
        f"{fmt_pct(sc_pct)}%."
    )


# ----------------------------------------------------------------------------- analysis


def analyse(ref: Reference, bulk, *, target=None, claims=(), genes=(), n_markers: int = 50,
            tau: float = 3.0, bootstrap: int = 500, seed: int = 0) -> dict:
    """Run the default estimate, the alternatives, the diagnostics and both direct checks."""
    b = ref.align_bulk(bulk)
    res, ms = default_estimate(ref, b, n_markers=n_markers, tau=tau, bootstrap=bootstrap, seed=seed)
    alts = alternative_estimates(ref, b, ms, tau=tau)
    diag = q_log_ratio_diagnostic(ref, b, ms.union)
    prov, missing = provenance(ref, extra_genes=genes, n_markers=n_markers)

    out = {
        "reference": {
            "types": ref.summary_rows(),
            "merged_small_types": ref.merged,
            "min_cells": ref.min_cells,
            "n_shared_genes": int(len(ref.genes)),
            "n_informative_genes": int(len(informative(ref.profiles))),
        },
        "markers": {
            "n_markers_per_type_requested": n_markers,
            "found": ms.counts,
            "union_size": int(len(ms.union)),
            "top5": {t: [str(ref.genes[g]) for g in ms.per_type[t][:5]] for t in ref.types},
        },
        "default_estimate": res.to_dict(),
        "alternatives": {
            "wnnls_markers_untrimmed": alts["wnnls_markers_untrimmed"].to_dict(),
            "huber_trimmed_informative": alts["huber_trimmed_informative"].to_dict(),
            "tau_sweep_markers": {k: v.to_dict() for k, v in alts["tau_sweep"].items()},
        },
        "bulk_vs_singlecell_pseudobulk_diagnostic": diag,
        "provenance": {"table": prov.to_dict(orient="records"), "missing_genes": missing},
    }

    resolved = []
    for c in claims:
        ctype = c["label"] if c["label"] in ref.types else (target if target in ref.types else None)
        entry = {"label": c["label"], "percent": c["percent"], "type": ctype, "check": None}
        if ctype is not None:
            entry["check"] = expected_vs_observed(
                ref, b, ctype, claim=c["percent"] / 100.0, estimate=res.cell,
                kept_idx=res.kept_idx)
        resolved.append(entry)
    out["claims"] = resolved

    if target is not None and target in ref.types:
        k = ref.type_index(target)
        sc_pct = float(ref.cell_fraction[k] * 100)
        ours = float(res.cell[k] * 100)
        lo = float(res.cell_ci[0, k] * 100) if res.cell_ci is not None else ours
        hi = float(res.cell_ci[1, k] * 100) if res.cell_ci is not None else ours
        target_claims = [c for c in resolved if c["type"] == target]
        out["target"] = {
            "label": target,
            "estimate_percent": ours,
            "ci95_percent": [lo, hi],
            "single_cell_percent": sc_pct,
            "claims": [{"label": c["label"], "percent": c["percent"]} for c in target_claims],
        }
        # Stability: trimming against the fit can remove the target's own markers when the fit
        # overestimates it, and the estimate then confirms itself. Report how many survived.
        kept = {int(g) for g in res.kept_idx}
        tm = [int(g) for g in ms.per_type[target]]
        sweep = {key: float(v.cell[k] * 100) for key, v in alts["tau_sweep"].items()}
        out["target"]["stability"] = {
            "target_markers_kept": int(sum(g in kept for g in tm)),
            "target_markers_total": int(len(tm)),
            "tau_sweep_percent": sweep,
            "tau_sweep_range_percent": [min(sweep.values()), max(sweep.values())] if sweep else None,
        }
        if target_claims:
            out["target"]["check"] = target_claims[0]["check"]
        else:
            out["target"]["check"] = expected_vs_observed(
                ref, b, target, claim=None, estimate=res.cell, kept_idx=res.kept_idx)
        out["headline"] = headline(target, ours, lo, hi, target_claims, sc_pct)
    else:
        out["target"] = None
        out["headline"] = None
    return out


def finalise(results: dict, *, kind: str, title: str, params: dict, inputs: dict, synthetic: bool,
             harmonisation: dict | None = None, extra: dict | None = None) -> dict:
    meta = {
        "kind": kind,
        "title": title,
        "synthetic": bool(synthetic),
        "mixcheck_version": __version__,
        "timestamp_utc": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"),
        "parameters": params,
        "input_sha256": inputs,
        "gene_harmonisation": harmonisation,
    }
    if extra:
        meta.update(extra)
    return {**meta, **results}


# ----------------------------------------------------------------------------- summary.md


def _table(headers, rows) -> str:
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |"]
    for r in rows:
        lines.append("| " + " | ".join(str(c) for c in r) + " |")
    return "\n".join(lines)


def _est_row(name, d, types, key="cell_fraction"):
    return [name, d["n_genes"], f"{d['raw_sum']:.3f}"] + [fmt_pct(d[key][t] * 100) for t in types]


def summary_markdown(r: dict) -> str:
    L = []
    title = r["title"]
    L.append(f"# {title}")
    L.append("")
    if r["synthetic"]:
        L.append("**SYNTHETIC data generated in code. Nothing here is a patient result.**")
        L.append("")
    if r.get("headline"):
        L.append(f"**{r['headline']}**")
        L.append("")
        st = (r.get("target") or {}).get("stability")
        if st and st["tau_sweep_range_percent"]:
            name = r["target"]["label"]
            a, c = st["tau_sweep_range_percent"]
            L.append(f"Stability: across trimming settings (tau = {', '.join(st['tau_sweep_percent'])}) the {name} "
                     f"estimate ranges {fmt_pct(a)} to {fmt_pct(c)}% of cells. The default fit kept "
                     f"{st['target_markers_kept']} of {st['target_markers_total']} {name} marker genes.")
            L.append("")
            if st["target_markers_total"] and st["target_markers_kept"] < 0.8 * st["target_markers_total"]:
                L.append("**Warning: the default fit trimmed away more than a fifth of the target's own marker "
                         "genes. Those genes carry the evidence against an overestimate, so the estimate may "
                         "be self-confirming. Compare the tau = inf row below.**")
                L.append("")
    L.append(f"mixcheck {r['mixcheck_version']}, {r['timestamp_utc']}")
    L.append("")
    if r["kind"] == "selfcheck":
        return _selfcheck_md(r, L)
    types = [t["type"] for t in r["reference"]["types"]]
    d = r["default_estimate"]
    L.append("## Per-type result")
    L.append("")
    rows = []
    for t in r["reference"]["types"]:
        n = t["type"]
        lo, hi = (d["cell_ci95"][n] if d["cell_ci95"] else (None, None))
        ci = f"{fmt_pct(lo * 100)} to {fmt_pct(hi * 100)}" if lo is not None else "n/a"
        mci = ""
        if d["mrna_ci95"]:
            a, c = d["mrna_ci95"][n]
            mci = f"{fmt_pct(a * 100)} to {fmt_pct(c * 100)}"
        rows.append([n, t["n_cells"], f"{t['content']:.0f}", fmt_pct(t["cell_fraction"] * 100),
                     fmt_pct(t["mrna_fraction"] * 100), fmt_pct(d["mrna_fraction"][n] * 100), mci,
                     fmt_pct(d["cell_fraction"][n] * 100), ci])
    L.append(_table(
        ["Type", "Cells (N_k)", "Content (counts/cell)", "Single-cell % of cells", "Single-cell % of mRNA",
         "Bulk % of mRNA", "mRNA 95% CI", "Bulk % of cells", "Cells 95% CI"], rows))
    L.append("")
    L.append("Small N_k means a thin reference profile for that type.")
    if r["reference"]["merged_small_types"]:
        L.append("")
        L.append(f"Merged small types: {json.dumps(r['reference']['merged_small_types'])}")
    L.append("")
    L.append("## Default estimate and alternatives (percent of cells)")
    L.append("")
    L.append(f"Default: {d['gene_set']} genes, {d['method']} with model-based trimming at tau = "
             f"{d['tau']}, {d['n_genes']} of {d['n_genes_start']} genes kept, "
             f"{d['n_bootstrap']} bootstrap resamples. Raw coefficient sum {d['raw_sum']:.3f}.")
    L.append("")
    a = r["alternatives"]
    rows = [_est_row("Default (markers, Huber, trimmed)", d, types)]
    rows.append(_est_row("Weighted NNLS, markers, no trimming", a["wnnls_markers_untrimmed"], types))
    rows.append(_est_row("Huber, trimmed, informative genes", a["huber_trimmed_informative"], types))
    for k, v in a["tau_sweep_markers"].items():
        rows.append(_est_row(f"Default across tau = {k}", v, types))
    L.append(_table(["Method", "Genes used", "Raw sum"] + types, rows))
    L.append("")
    tr = d["trimming"]
    L.append("## Trimming (relative to the fitted model)")
    L.append("")
    L.append(f"Rounds {tr['rounds']}, converged {tr['converged']}, kept {tr['n_kept']} of {tr['n_start']}. "
             "Final log2(bulk / model) quantiles, all genes: "
             + ", ".join(f"{k} {v:.2f}" for k, v in tr["d_quantiles_all"].items()) + ".")
    L.append("")
    dg = r["bulk_vs_singlecell_pseudobulk_diagnostic"]
    L.append("Bulk versus single-cell pseudo-bulk log2 ratio, markers (not used for filtering): "
             + ", ".join(f"{k} {v:.2f}" for k, v in dg["quantiles"].items()) + ".")
    L.append("")
    L.append(f"Note: {dg['note']}")
    L.append("")
    L.append("## Check 2: expected versus observed signal at the target's markers")
    L.append("")
    shown = False
    for c in r["claims"]:
        ev = c["check"]
        if not ev or not ev["scenarios"]:
            continue
        shown = True
        L.append(f"Type {ev['target']}, claim {c['label']} = {fmt_pct(c['percent'])}% of cells, "
                 f"{ev['n_markers']} top markers (median observed/expected below 1 means the bulk holds "
                 "less of this type's RNA than that composition needs):")
        L.append("")
        names = {"claim": "Claimed fraction", "deconvolution_estimate": "Deconvolution estimate",
                 "single_cell_composition": "Single-cell composition"}
        L.append(_table(["Composition", "Cells %", "Median observed/expected"],
                        [[names[k], fmt_pct(v["cell_fraction"] * 100), f"{v['median_ratio']:.2f}"]
                         for k, v in ev["scenarios"].items()]))
        L.append("")
    if not shown and r.get("target") and r["target"].get("check"):
        ev = r["target"]["check"]
        L.append(f"No claim given. Type {ev['target']}, {ev['n_markers']} top markers:")
        L.append("")
        names = {"deconvolution_estimate": "Deconvolution estimate",
                 "single_cell_composition": "Single-cell composition"}
        L.append(_table(["Composition", "Cells %", "Median observed/expected"],
                        [[names[k], fmt_pct(v["cell_fraction"] * 100), f"{v['median_ratio']:.2f}"]
                         for k, v in ev["scenarios"].items() if k in names]))
        L.append("")
    L.append("## Check 1: marker provenance (share of each gene's transcripts by source type)")
    L.append("")
    prov = r["provenance"]["table"]
    if r["provenance"]["missing_genes"]:
        L.append(f"Genes not found or with no signal: {', '.join(r['provenance']['missing_genes'])}")
        L.append("")
    L.append(_table(["Gene", "Listed as", "Main source", "Main share %"] + types,
                    [[p["gene"], p["listed_as"], p["main_source"], fmt_pct(p["main_share"] * 100)]
                     + [fmt_pct(p[t] * 100) for t in types] for p in prov]))
    L.append("")
    L.append("## Markers found per type")
    L.append("")
    L.append(_table(["Type", "Markers"], [[t, n] for t, n in r["markers"]["found"].items()]))
    L.append("")
    h = r.get("gene_harmonisation")
    if h:
        L.append("## Gene harmonisation")
        L.append("")
        L.append(f"Bulk genes {h['n_bulk_genes']}, single-cell genes {h['n_sc_genes']}, shared "
                 f"{h['n_shared']}, mapping: {h['mapping_mode']}.")
        L.append("")
    L.append("## Caveats")
    L.append("")
    L.append("Bulk and single-cell platforms differ gene by gene. Small populations give noisy "
             "profiles. Tissue blocks can differ between the bulk and the single-cell sample. "
             "Intervals come from resampling genes only; they do not include reference sampling noise.")
    L.append("")
    return "\n".join(L)


def _selfcheck_md(r: dict, L: list) -> str:
    L.append("## Self-consistency (reference from half A, pseudo-bulks from half B)")
    L.append("")
    sc = r["self_consistency"]
    L.append(f"Cells per mix {sc['cells_per_mix']}, repetitions {sc['n_reps']}, "
             f"spike type {sc['spike_type']}.")
    L.append("")
    if sc["spike_type"]:
        L.append(_table(["Spike level %", "Truth %", "Estimate % (mean)", "Estimate % (each rep)", "Abs error (pp)"],
                        [[fmt_pct(float(l["level"]) * 100), fmt_pct(l["spike_truth"] * 100),
                          fmt_pct(l["spike_estimate_mean"] * 100),
                          ", ".join(fmt_pct(x * 100) for x in l["spike_estimate_reps"]),
                          f"{l['spike_abs_error'] * 100:.2f}"] for l in sc["levels"]]))
    else:
        l = sc["levels"][0]
        L.append(_table(["Type", "Truth %", "Estimate % (mean)"],
                        [[t, fmt_pct(l["truth"][t] * 100), fmt_pct(l["estimate_mean"][t] * 100)]
                         for t in sc["types"]]))
    L.append("")
    return "\n".join(L)


# ----------------------------------------------------------------------------- figure


def _pick_font() -> str:
    try:
        from matplotlib import font_manager

        names = {f.name for f in font_manager.fontManager.ttflist}
        for n in ("Public Sans", "Helvetica", "Arial", "DejaVu Sans"):
            if n in names:
                return n
    except Exception:
        pass
    return "DejaVu Sans"


def _plot(rows, title, footnote, png, svg, xlabel):
    """rows: list of dict(label, value, lo, hi, colour). Values in percent."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    font = _pick_font()
    with plt.rc_context({"font.family": [font], "text.color": NAVY, "axes.labelcolor": NAVY,
                         "xtick.color": NAVY, "ytick.color": NAVY}):
        fig, ax = plt.subplots(figsize=(12, 6.75), dpi=100)
        fig.patch.set_facecolor("white")
        ax.set_facecolor("white")
        vals = [v for r in rows for v in (r["value"], r.get("lo"), r.get("hi")) if v is not None and v > 0]
        use_log = bool(vals) and (max(vals) / min(vals) > 10)
        floor, ticks = 0.0, []
        if use_log:
            import math

            decades = (0.001, 0.01, 0.1, 1, 10, 100)
            lo_x, hi_x = min(vals) / 2.5, max(vals) * 12
            if sum(lo_x <= t <= hi_x for t in decades) < 3:  # show the decade below, e.g. 0.1%
                lo_x = min(lo_x, 0.8 * 10 ** math.floor(math.log10(lo_x)))
            ticks = [t for t in decades if lo_x <= t <= hi_x]
            floor = lo_x * 1.12  # a zero is drawn at the left edge, and the footnote says so
            if any(v is not None and v <= 0 for r in rows for v in (r["value"], r.get("lo"))):
                footnote += " A value of 0 is drawn at the left edge of the log axis."

        def X(v):
            return max(v, floor) if use_log else v

        n = len(rows)
        for i, r in enumerate(rows):
            y = n - 1 - i
            if r.get("lo") is not None and r.get("hi") is not None:
                ax.hlines(y, X(r["lo"]), X(r["hi"]), color=r["colour"], linewidth=14, alpha=0.30,
                          zorder=2)
            ax.plot([X(r["value"])], [y], "o", color=r["colour"], markersize=15, zorder=3)
            txt = f"{fmt_pct(r['value'])}%"
            if r.get("lo") is not None and r.get("hi") is not None:
                txt += f"  (95% CI {fmt_pct(r['lo'])} to {fmt_pct(r['hi'])}%)"
            xr = X(r.get("hi") if r.get("hi") is not None else r["value"])
            ax.annotate(txt, (xr, y), xytext=(14, 0), textcoords="offset points", va="center",
                        fontsize=13, color=r["colour"])
        ax.set_yticks(range(n))
        ax.set_yticklabels([r["label"] for r in reversed(rows)], fontsize=14)
        ax.set_ylim(-0.7, n - 0.3)
        if use_log:
            ax.set_xscale("log")
            ax.set_xlim(lo_x, hi_x)
            from matplotlib.ticker import FixedLocator, FuncFormatter, NullFormatter

            ax.xaxis.set_major_locator(FixedLocator(ticks))
            ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}%"))
            ax.xaxis.set_minor_formatter(NullFormatter())
        else:
            top = max(vals) if vals else 1.0
            ax.set_xlim(0, top * 1.55)
        ax.set_xlabel(xlabel, fontsize=13)
        ax.grid(axis="x", color="#E3E6EA", linewidth=1)
        ax.set_axisbelow(True)
        for s in ("top", "right", "left"):
            ax.spines[s].set_visible(False)
        ax.spines["bottom"].set_color("#B8BFC9")
        ax.tick_params(axis="y", length=0)
        fig.suptitle(title, x=0.04, ha="left", fontsize=22, fontweight="bold", color=NAVY, y=0.955)
        import textwrap

        fig.text(0.04, 0.025, "\n".join(textwrap.wrap(footnote, 150)), fontsize=10.5, color=NAVY,
                 ha="left", va="bottom")
        fig.subplots_adjust(left=0.22, right=0.96, top=0.84, bottom=0.19)
        fig.savefig(png, dpi=100, facecolor="white")
        fig.savefig(svg, facecolor="white")
        plt.close(fig)


def figure(r: dict, png, svg) -> None:
    if r["kind"] == "selfcheck":
        _selfcheck_figure(r, png, svg)
        return
    d = r["default_estimate"]
    tau = f"{d['tau']:g}" if d["tau"] is not None else "inf"
    gs = {"markers": "marker", "custom": "selected"}.get(d["gene_set"], d["gene_set"])
    foot = (f"Method: {gs} genes ({d['n_genes']} used), Huber IRLS with model-based trimming "
            f"(tau = {tau}), content-corrected to cells, {d['n_bootstrap']} bootstraps. "
            "Reference: this tumor's own single-cell data.")
    if r["synthetic"]:
        foot = "SYNTHETIC data. " + foot
    t = r.get("target")
    if t:
        rows = []
        seen = {}
        for c in t["claims"]:
            seen[c["label"]] = seen.get(c["label"], 0) + 1
            lab = f"Claim: {c['label']}" + (f" #{seen[c['label']]}" if seen[c["label"]] > 1 else "")
            rows.append({"label": lab, "value": c["percent"], "colour": COPPER})
        rows.append({"label": "Single-cell count", "value": t["single_cell_percent"], "colour": GREY})
        rows.append({"label": "Our estimate", "value": t["estimate_percent"],
                     "lo": t["ci95_percent"][0], "hi": t["ci95_percent"][1], "colour": NAVY})
        title = r.get("figure_title") or f"{t['label']}: which estimate is right?"
        _plot(rows, title, foot, png, svg, f"{t['label']} as percent of cells")
    else:
        rows = []
        for tp in r["reference"]["types"]:
            n = tp["type"]
            rows.append({"label": f"{n} (single-cell)", "value": tp["cell_fraction"] * 100, "colour": GREY})
            lo, hi = d["cell_ci95"][n] if d["cell_ci95"] else (None, None)
            rows.append({"label": f"{n} (bulk)", "value": d["cell_fraction"][n] * 100,
                         "lo": None if lo is None else lo * 100, "hi": None if hi is None else hi * 100,
                         "colour": NAVY})
        _plot(rows, r.get("figure_title") or "Cell fractions by type", foot, png, svg,
              "percent of cells")


def _selfcheck_figure(r, png, svg):
    sc = r["self_consistency"]
    rows = []
    if sc["spike_type"]:
        for l in sc["levels"]:
            rows.append({"label": f"Truth {fmt_pct(l['spike_truth'] * 100)}%",
                         "value": max(l["spike_estimate_mean"] * 100, 1e-4), "colour": NAVY})
    else:
        l = sc["levels"][0]
        for t in sc["types"]:
            rows.append({"label": t, "value": max(l["estimate_mean"][t] * 100, 1e-4), "colour": NAVY})
    title = r.get("figure_title") or "Self-consistency: estimate versus truth"
    foot = ("Reference from half A of the cells, pseudo-bulks from half B. "
            + ("SYNTHETIC data. " if r["synthetic"] else ""))
    _plot(rows, title, foot, png, svg, "estimated percent of cells")


# ----------------------------------------------------------------------------- writing


def write_outputs(out_dir, results: dict) -> None:
    out = Path(out_dir)
    (out / "results.json").write_text(json.dumps(to_jsonable(results), indent=2, allow_nan=False) + "\n")
    (out / "summary.md").write_text(summary_markdown(results))
    figure(results, str(out / "figure.png"), str(out / "figure.svg"))
    from .html_report import write_html  # local import: html_report imports from this module

    write_html(out, results)
