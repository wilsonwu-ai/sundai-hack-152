# Data

Files placed here are gitignored on purpose. Patient data and anything derived from it never enter the repository.

## Expected files

| File | What it is |
| --- | --- |
| bulk RNA, one file per lab | Gene-level TPM as CSV, or expression with percentiles as CSV or XLSX. Needs one gene column (Ensembl ids or symbols) and one value column. Percentile, pct and rank columns are never used as the value. |
| single-cell matrix | 10x Cell Ranger output: the filtered `.h5` file, or a directory holding `matrix.mtx(.gz)`, `features.tsv(.gz)` (or `genes.tsv`) and `barcodes.tsv(.gz)`. Use the filtered matrix, not the raw one. |
| cell labels | CSV or TSV with a barcode column and a cluster or cell-type column (a Loupe export works). |
| group map (optional) | CSV mapping each fine label (first column) to a coarse group (second column). |

## Command

Replace the file names with the real ones. Use `--gene-col`, `--value-col` and `--sheet` if the bulk file is not detected correctly, and `--barcode-col` and `--label-col` for the labels.

```
python -m mixcheck run \
  --bulk data/BULK_FILE.csv --bulk-name "Lab A" \
  --sc data/FILTERED_MATRIX.h5 \
  --labels data/CELL_LABELS.csv --group-map data/GROUP_MAP.csv \
  --target "TARGET_LABEL" --claim "TARGET_LABEL=PERCENT" \
  --genes GENE1,GENE2 \
  --out out/run-001
```

Run it once per bulk file, each into a new directory under `out/`. Then check the reference on the single-cell data alone:

```
python -m mixcheck selfcheck --sc data/FILTERED_MATRIX.h5 --labels data/CELL_LABELS.csv \
  --group-map data/GROUP_MAP.csv --spike-type "TARGET_LABEL" --out out/selfcheck-001
```
