# MixCheck

Single-sample bulk-RNA deconvolution against the same tumor's own single-cell reference, with mRNA-content correction (an answer in cells, not RNA), bootstrap intervals, and two direct checks that do not depend on the fit.

## Install and run

Python 3.11 or newer with numpy, scipy, pandas, h5py, openpyxl and matplotlib. No network access is needed.

```
python -m mixcheck demo --out out/demo-SYNTHETIC
```

`demo` runs the whole pipeline on a synthetic world. Every title and file says SYNTHETIC. It writes `results.json`, `summary.md`, `figure.png`, `figure.svg` and `report.html`.

Every run also writes `report.html`: one self-contained page (no scripts, nothing loaded from the network) with the headline, the stability check, the figure, the claim check and which cells make the listed genes. Open it in any browser. Live synthetic example: https://wilsonwu-ai.github.io/sundai-hack-152/

```
python -m mixcheck run \
  --bulk data/bulk.csv --bulk-name "Lab A" \
  --sc data/filtered_feature_bc_matrix.h5 --labels data/cell_labels.csv \
  --target "TARGET_LABEL" --claim "TARGET_LABEL=PERCENT" \
  --out out/run-001
```

`run` deconvolves one bulk sample. `--claim LABEL=PERCENT` may repeat. If LABEL is a cell type it is a claim about that type; otherwise it is a named source claiming a fraction of the target. The target is never merged into "Other", however few cells it has. A run refuses to write into an existing directory, so a scored run is never overwritten.

The summary also says how stable the target's estimate is: its value across trimming settings, and how many of the target's own marker genes the fit kept. When the fit trims away more than a fifth of them, the summary warns that the estimate may be confirming itself (see "Why the default threshold is loose" in `docs/METHOD.md`).

```
python -m mixcheck selfcheck --sc data/filtered_feature_bc_matrix.h5 \
  --labels data/cell_labels.csv --spike-type "TARGET_LABEL" --out out/selfcheck-001
```

`selfcheck` builds the reference from half of the single-cell data, makes pseudo-bulks from the other half at known compositions (spiking one type from 0.1% up to 7.7%), and shows estimate versus truth.

Run `python -m mixcheck run --help` for every option. The method is in `docs/METHOD.md`.

## Tests

```
python -m pytest -q tests
```

All tests use synthetic data generated in code with fixed seeds.

```
python scripts/power_check.py --out out/power-SYNTHETIC-1 --tau 3
```

The power check asks whether the estimate tells a true 0.3% from a true 7.7% across 16 synthetic worlds and three levels of platform noise. At the default it did in every run (table in `docs/METHOD.md`).

## Data

Put input files in `data/`. That directory is gitignored, as is `out/` apart from its placeholder. Patient data, and any result derived from it, never enter this repository. See `data/README.md` for the expected files.

## Results

Pending the data (Dec 6). Until then, this is the synthetic demo ([full report](https://wilsonwu-ai.github.io/sundai-hack-152/)): the reference holds the small type at 0.3%, a bulk method claims 7.7%, and the bulk truly holds 0.3%.

![SYNTHETIC demo: the estimate and its 95% interval sit near the single-cell count, far below the 7.7% claim](docs/demo-SYNTHETIC.png)

## License

MIT. See `LICENSE`.
