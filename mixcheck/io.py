"""Loaders (bulk table, 10x single-cell, cell labels) and gene-ID harmonisation."""
from __future__ import annotations

import gzip
import re
import warnings
from dataclasses import dataclass, field
from pathlib import Path

import h5py
import numpy as np
import pandas as pd
import scipy.io as sio
import scipy.sparse as sp

ENSG_RE = re.compile(r"^ENSG\d+(\.\d+)?$")
SYMBOL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-_]*$")
NUMERIC_RE = re.compile(r"^[+-]?\d+(\.\d*)?([eE][+-]?\d+)?$")
VERSION_RE = re.compile(r"^(ENS[A-Z]*\d+)\.\d+$")

_VALUE_KEYWORDS = ("tpm", "transcripts per million", "fpkm", "expression", "value", "count")
_VALUE_EXCLUDE = ("percentile", "pct", "rank")
# "log2_tpm", "logTPM", "tpm_log10", "ln_fpkm" (but not "biological"): the method needs linear values
_LOG_NAME_RE = re.compile(r"(?<![a-z])log|(?<![a-z])ln(?![a-z])")
_GROUPED_RE = re.compile(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?$")


def _parse_numbers(col: pd.Series) -> tuple[pd.Series, dict]:
    """Read numbers the way spreadsheet exports write them.

    Excel's comma and accounting styles pad values with spaces, group thousands with commas
    (" 12,345 ") and show exactly zero as "-". A plain to_numeric turns all of those into NaN,
    which silently drops both the most and the least expressed genes.
    """
    if pd.api.types.is_numeric_dtype(col):
        return pd.to_numeric(col, errors="coerce"), {"thousands_separators_removed": 0, "dashes_read_as_zero": 0}
    out = np.full(len(col), np.nan)
    grouped = dashes = 0
    for i, v in enumerate(col.tolist()):
        if v is None or (isinstance(v, float) and np.isnan(v)):
            continue
        t = str(v).strip()
        if t == "-":
            out[i] = 0.0
            dashes += 1
            continue
        if _GROUPED_RE.match(t):
            t = t.replace(",", "")
            grouped += 1
        try:
            out[i] = float(t)
        except ValueError:
            pass
    return pd.Series(out, index=col.index), {"thousands_separators_removed": grouped, "dashes_read_as_zero": dashes}


def _looks_log_scaled(vals: pd.Series) -> bool:
    """Linear TPM, FPKM or counts over a whole transcriptome reach the hundreds or more; log values stay small."""
    v = vals[np.isfinite(vals)]
    return len(v) >= 1000 and float(v.max()) <= 25 and float(v.sum()) > 100


def strip_version(x: str) -> str:
    m = VERSION_RE.match(x)
    return m.group(1) if m else x


def _is_gene_like(s: str) -> bool:
    if ENSG_RE.match(s):
        return True
    return bool(SYMBOL_RE.match(s)) and not NUMERIC_RE.match(s)


def _gene_fraction(col: pd.Series) -> float:
    vals = col.dropna().astype(str).str.strip()
    vals = vals[vals != ""]
    if len(vals) == 0:
        return 0.0
    return float(np.mean([_is_gene_like(v) for v in vals]))


def _sniff_delimiter(path: Path) -> str:
    opener = gzip.open if path.suffix.lower() == ".gz" else open
    with opener(path, "rt", encoding="utf-8-sig", errors="replace") as fh:
        head = ""
        for line in fh:
            if line.strip():
                head = line
                break
    counts = {d: head.count(d) for d in ("\t", ",", ";", "|")}
    best = max(counts, key=counts.get)
    return best if counts[best] > 0 else ","


def read_table(path, sheet=None) -> pd.DataFrame:
    """Read a csv/tsv/txt/xlsx table with a sniffed delimiter."""
    p = Path(path)
    name = p.name.lower()
    if name.endswith((".xlsx", ".xlsm")):
        sh = 0 if sheet is None else sheet
        if isinstance(sh, str):
            names = pd.ExcelFile(p, engine="openpyxl").sheet_names
            if sh not in names and sh.isdigit():
                sh = int(sh)
        return pd.read_excel(p, sheet_name=sh, engine="openpyxl")
    delim = _sniff_delimiter(p)
    return pd.read_csv(p, sep=delim, low_memory=False, encoding="utf-8-sig")


# ----------------------------------------------------------------------------- bulk


def load_bulk(path, gene_col=None, value_col=None, sheet=None):
    """Load one bulk sample. Returns (pandas.Series indexed by gene id, report dict)."""
    df = read_table(path, sheet=sheet)
    df.columns = [str(c).strip() for c in df.columns]
    cols = list(df.columns)
    rows_read = len(df)

    if gene_col is not None:
        if gene_col not in cols:
            raise ValueError(f"gene column {gene_col!r} not found; columns: {cols}")
        gcol = gene_col
    else:
        gcol = next((c for c in cols if _gene_fraction(df[c]) >= 0.8), None)
        if gcol is None:
            raise ValueError(f"no column looks like gene identifiers; columns: {cols}")

    if value_col is not None:
        if value_col not in cols:
            raise ValueError(f"value column {value_col!r} not found; columns: {cols}")
        vcol = value_col
    else:
        vcol = None
        eligible = [
            c for c in cols if c != gcol
            and not any(x in c.lower() for x in _VALUE_EXCLUDE)
            and not _LOG_NAME_RE.search(c.lower())
        ]
        for kw in _VALUE_KEYWORDS:
            vcol = next((c for c in eligible if kw in c.lower()), None)
            if vcol is not None:
                break
        if vcol is None:
            raise ValueError(f"no value column found (looked for {_VALUE_KEYWORDS}; log-scaled columns are "
                             f"skipped because the method needs linear values); columns: {cols}")

    genes = df[gcol].astype("string").str.strip()
    vals, number_formats = _parse_numbers(df[vcol])
    if _looks_log_scaled(vals):
        raise ValueError(
            f"values in {vcol!r} look log-scaled (max {float(np.nanmax(vals)):.3g} across "
            f"{int(np.isfinite(vals).sum())} genes); the method needs linear values such as TPM or counts. "
            "Pass a linear column with --value-col.")
    ok = genes.notna() & (genes != "") & np.isfinite(vals) & (vals >= 0)
    dropped = int((~ok).sum())
    genes = genes[ok].astype(str)
    vals = vals[ok].astype(float)
    stripped = genes.map(strip_version)
    n_versions = int((stripped != genes).sum())
    s = pd.Series(vals.values, index=stripped.values)
    n_before = len(s)
    s = s.groupby(level=0, sort=False).sum()
    s.index.name = "gene"
    s.name = "bulk"
    report = {
        "rows_read": rows_read,
        "rows_dropped": dropped,
        "duplicates_merged": int(n_before - len(s)),
        "ensembl_versions_stripped": n_versions,
        "n_genes": int(len(s)),
        "gene_column": gcol,
        "value_column": vcol,
        **number_formats,
        "value_sum": float(s.sum()),  # TPM sums to about 1,000,000 over a full transcriptome
    }
    return s, report


# ----------------------------------------------------------------------------- single cell


@dataclass
class SCData:
    counts: sp.csr_matrix  # cells x genes, integer counts
    barcodes: np.ndarray
    gene_ids: np.ndarray
    gene_names: np.ndarray
    report: dict = field(default_factory=dict)


def _dec(arr) -> np.ndarray:
    return np.array([x.decode() if isinstance(x, (bytes, np.bytes_)) else str(x) for x in arr], dtype=object)


def _to_int(mat: sp.spmatrix) -> sp.csr_matrix:
    mat = sp.csr_matrix(mat)
    if not np.issubdtype(mat.dtype, np.integer):
        mat.data = np.rint(mat.data)
    mat = mat.astype(np.int32)
    mat.eliminate_zeros()
    return mat


def _open_text(path: Path):
    if path.suffix.lower() == ".gz":
        return gzip.open(path, "rt", encoding="utf-8", errors="replace")
    return open(path, "rt", encoding="utf-8", errors="replace")


def _find(d: Path, names) -> Path | None:
    for n in names:
        for cand in (d / n, d / (n + ".gz")):
            if cand.exists():
                return cand
    return None


def load_10x(path) -> SCData:
    """Load a 10x Cell Ranger .h5 file or a matrix.mtx(.gz) directory."""
    p = Path(path)
    ftype = None
    if p.is_dir():
        mtx = _find(p, ["matrix.mtx"])
        feat = _find(p, ["features.tsv", "genes.tsv"])
        bcf = _find(p, ["barcodes.tsv"])
        if mtx is None or feat is None or bcf is None:
            raise FileNotFoundError(f"{p}: need matrix.mtx(.gz), features.tsv(.gz) or genes.tsv, barcodes.tsv(.gz)")
        mat = sio.mmread(str(mtx))
        mat = sp.csc_matrix(mat)
        ft = pd.read_csv(feat, sep="\t", header=None, dtype=str, keep_default_na=False)
        gene_ids = ft[0].values.astype(object)
        gene_names = (ft[1] if ft.shape[1] > 1 else ft[0]).values.astype(object)
        ftype = ft[2].values.astype(object) if ft.shape[1] > 2 else None
        barcodes = pd.read_csv(bcf, sep="\t", header=None, dtype=str, keep_default_na=False)[0].values.astype(object)
        source = "mtx"
    else:
        with h5py.File(p, "r") as f:
            if "matrix" not in f:
                raise ValueError(f"{p}: no 'matrix' group (expected Cell Ranger v3 h5)")
            g = f["matrix"]
            shape = tuple(int(x) for x in g["shape"][:])
            mat = sp.csc_matrix((g["data"][:], g["indices"][:], g["indptr"][:]), shape=shape)
            barcodes = _dec(g["barcodes"][:])
            feats = g["features"]
            gene_ids = _dec(feats["id"][:])
            gene_names = _dec(feats["name"][:])
            ftype = _dec(feats["feature_type"][:]) if "feature_type" in feats else None
        source = "h5"
    n_features_raw = mat.shape[0]
    if mat.shape[0] != len(gene_ids) or mat.shape[1] != len(barcodes):
        raise ValueError(
            f"matrix shape {mat.shape} does not match {len(gene_ids)} features x {len(barcodes)} barcodes"
        )
    if ftype is not None:
        keep = np.asarray(ftype == "Gene Expression")
        mat = mat[np.flatnonzero(keep), :]
        gene_ids, gene_names = gene_ids[keep], gene_names[keep]
    counts = _to_int(mat.T)
    if len(barcodes) > 100_000:
        warnings.warn(
            f"{len(barcodes)} barcodes: this looks like the raw, unfiltered matrix; use the filtered one",
            UserWarning,
            stacklevel=2,
        )
    report = {
        "source": source,
        "n_barcodes": int(len(barcodes)),
        "n_features_raw": int(n_features_raw),
        "n_genes": int(counts.shape[1]),
        "feature_type_filtered": ftype is not None,
    }
    return SCData(counts, np.asarray(barcodes, dtype=object), np.asarray(gene_ids, dtype=object),
                  np.asarray(gene_names, dtype=object), report)


# ----------------------------------------------------------------------------- labels


def _strip_suffix(x: str) -> str:
    return re.sub(r"-\d+$", "", x)


def _strip_prefix(x: str) -> str:
    i = max(x.rfind("_"), x.rfind(":"))
    return x[i + 1:] if i >= 0 else x


_VARIANTS = {
    "exact": lambda x: x,
    "strip -N suffix": _strip_suffix,
    "strip prefix": _strip_prefix,
    "strip prefix and suffix": lambda x: _strip_suffix(_strip_prefix(x)),
}


def _is_numeric_col(col: pd.Series) -> bool:
    if pd.api.types.is_numeric_dtype(col):
        return True
    v = col.dropna().astype(str)
    return len(v) > 0 and bool(np.mean([bool(NUMERIC_RE.match(x.strip())) for x in v]) > 0.9)


def _best_variant(lab_bcs: pd.Series, matrix_bcs):
    mset = {}
    best = (-1, None)
    for name, fn in _VARIANTS.items():
        ms = set(fn(b) for b in matrix_bcs)
        n = int(sum(fn(b) in ms for b in lab_bcs))
        if n > best[0]:
            best = (n, name)
    return best[1], best[0]


def load_labels(path, barcodes, barcode_col=None, label_col=None, group_map=None):
    """Cell labels aligned to the matrix barcodes.

    Returns (labels: pandas.Series indexed by matrix barcode, NaN where unlabelled; report dict).
    """
    df = read_table(path)
    df.columns = [str(c).strip() for c in df.columns]
    cols = list(df.columns)
    barcodes = list(barcodes)
    if barcode_col is not None:
        if barcode_col not in cols:
            raise ValueError(f"barcode column {barcode_col!r} not found; columns: {cols}")
        bcol = barcode_col
    else:
        best = (-1, None)
        for c in cols:
            if _is_numeric_col(df[c]):
                continue
            vals = df[c].dropna().astype(str)
            _, n = _best_variant(vals, barcodes)
            if n > best[0]:
                best = (n, c)
        bcol = best[1]
        if bcol is None:
            raise ValueError(f"no barcode column found; columns: {cols}")
    if label_col is not None:
        if label_col not in cols:
            raise ValueError(f"label column {label_col!r} not found; columns: {cols}")
        lcol = label_col
    else:
        lcol = next((c for c in cols if c != bcol and not _is_numeric_col(df[c])), None)
        if lcol is None:
            raise ValueError(f"no label column found; columns: {cols}")
    sub = df[[bcol, lcol]].dropna()
    sub = sub[sub[lcol].astype(str).str.strip() != ""]
    sub[bcol] = sub[bcol].astype(str).str.strip()
    sub = sub.drop_duplicates(subset=bcol, keep="first")
    variant, n_match = _best_variant(sub[bcol], barcodes)
    n_labelled = len(sub)
    rate = n_match / n_labelled if n_labelled else 0.0
    if rate < 0.5:
        raise ValueError(
            f"only {n_match} of {n_labelled} labelled barcodes ({rate:.0%}) match the matrix barcodes "
            f"(best variant: {variant}); check the barcode column"
        )
    fn = _VARIANTS[variant]
    lookup = dict(zip(sub[bcol].map(fn), sub[lcol].astype(str).str.strip()))
    labels = pd.Series([lookup.get(fn(b), np.nan) for b in barcodes], index=barcodes, dtype=object)
    group_report = None
    if group_map is not None:
        gm = read_table(group_map)
        mapping = dict(zip(gm.iloc[:, 0].astype(str).str.strip(), gm.iloc[:, 1].astype(str).str.strip()))
        labels = labels.map(lambda x: mapping.get(x, x) if isinstance(x, str) else x)
        group_report = {"n_mappings": len(mapping), "n_groups": int(labels.dropna().nunique())}
    report = {
        "barcode_column": bcol,
        "label_column": lcol,
        "barcode_match_variant": variant,
        "n_labelled": int(n_labelled),
        "n_matched": int(n_match),
        "match_rate": float(rate),
        "n_matrix_barcodes": len(barcodes),
        "n_cells_with_label": int(labels.notna().sum()),
        "group_map": group_report,
    }
    return labels, report


# ----------------------------------------------------------------------------- harmonise


@dataclass
class Harmonised:
    bulk: pd.Series  # indexed by shared gene key
    counts: sp.csr_matrix  # cells x shared genes (columns merged where a key repeats)
    genes: np.ndarray
    report: dict


def _kind(keys) -> str:
    keys = [str(k) for k in keys]
    if not keys:
        return "symbol"
    frac = np.mean([bool(ENSG_RE.match(k)) for k in keys])
    return "ensembl" if frac >= 0.5 else "symbol"


def harmonise(bulk: pd.Series, sc: SCData) -> Harmonised:
    """Put the bulk and single-cell data on one gene key, mapping through the features table."""
    bulk_keys = pd.Index([strip_version(str(k)) for k in bulk.index])
    bulk = pd.Series(bulk.values, index=bulk_keys).groupby(level=0, sort=False).sum()
    bset = set(bulk.index)
    ids = np.array([strip_version(str(x)) for x in sc.gene_ids], dtype=object)
    names = np.array([strip_version(str(x)) for x in sc.gene_names], dtype=object)
    n_ids = sum(k in bset for k in set(ids))
    n_names = sum(k in bset for k in set(names))
    use = "ids" if n_ids >= n_names else "names"
    keys = ids if use == "ids" else names
    bulk_kind, id_kind = _kind(bulk.index), _kind(ids)
    mode = "direct" if use == "ids" else "mapped through feature names"
    uniq = pd.unique(keys)
    shared = [k for k in uniq if k in bset]
    if not shared:
        raise ValueError(
            f"no shared genes between the bulk ({bulk_kind} ids, e.g. {list(bulk.index[:3])}) and the "
            f"single-cell features (ids e.g. {list(ids[:3])}, names e.g. {list(names[:3])})"
        )
    col_of = {k: i for i, k in enumerate(shared)}
    rows, cols = [], []
    for j, k in enumerate(keys):
        i = col_of.get(k)
        if i is not None:
            rows.append(j)
            cols.append(i)
    M = sp.csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(len(keys), len(shared)))
    counts = sp.csr_matrix(sc.counts @ M)
    counts = _to_int(counts)
    n_merged = int(len(rows) - len(shared))
    report = {
        "n_bulk_genes": int(len(bulk)),
        "n_sc_genes": int(len(sc.gene_ids)),
        "n_shared": int(len(shared)),
        "mapping_mode": mode,
        "sc_key_used": use,
        "bulk_identifier_kind": bulk_kind,
        "sc_id_kind": id_kind,
        "sc_columns_merged_into_shared_keys": n_merged,
    }
    return Harmonised(bulk.reindex(shared).astype(float), counts, np.array(shared, dtype=object), report)
