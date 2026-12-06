"""Acceptance test 1: loaders and gene-ID harmonisation (synthetic, tiny files)."""
import gzip
import shutil

import h5py
import numpy as np
import pandas as pd
import pytest
import scipy.io as sio
import scipy.sparse as sp

from mixcheck.io import harmonise, load_10x, load_bulk, load_labels, SCData

# 5 features (4 genes + 1 antibody) x 3 barcodes
DENSE = np.array([[1, 0, 2], [0, 3, 0], [4, 0, 0], [0, 1, 1], [9, 9, 9]], dtype=np.int32)
IDS = ["ENSG00000000001", "ENSG00000000002", "ENSG00000000003", "ENSG00000000004", "AB_CD3"]
NAMES = ["GA", "GB", "GC", "GD", "CD3"]
TYPES = ["Gene Expression"] * 4 + ["Antibody Capture"]
BARCODES = ["AAAC-1", "AAAG-1", "AACT-1"]
EXPECTED = DENSE[:4].T  # cells x genes after filtering


def write_h5(path):
    m = sp.csc_matrix(DENSE)
    with h5py.File(path, "w") as f:
        g = f.create_group("matrix")
        g["data"], g["indices"], g["indptr"] = m.data, m.indices, m.indptr
        g["shape"] = np.array(m.shape)
        g["barcodes"] = np.array([b.encode() for b in BARCODES])
        ft = g.create_group("features")
        ft["id"] = np.array([x.encode() for x in IDS])
        ft["name"] = np.array([x.encode() for x in NAMES])
        ft["feature_type"] = np.array([x.encode() for x in TYPES])


def write_mtx_dir(d, gz):
    d.mkdir()
    sio.mmwrite(str(d / "matrix.mtx"), sp.coo_matrix(DENSE))
    pd.DataFrame({0: IDS, 1: NAMES, 2: TYPES}).to_csv(d / "features.tsv", sep="\t", header=False, index=False)
    pd.DataFrame({0: BARCODES}).to_csv(d / "barcodes.tsv", sep="\t", header=False, index=False)
    if gz:
        for n in ("matrix.mtx", "features.tsv", "barcodes.tsv"):
            with open(d / n, "rb") as fi, gzip.open(d / (n + ".gz"), "wb") as fo:
                shutil.copyfileobj(fi, fo)
            (d / n).unlink()


def test_10x_h5_and_mtx_load_identically(tmp_path):
    write_h5(tmp_path / "t.h5")
    write_mtx_dir(tmp_path / "plain", gz=False)
    write_mtx_dir(tmp_path / "zipped", gz=True)
    a = load_10x(tmp_path / "t.h5")
    b = load_10x(tmp_path / "plain")
    c = load_10x(tmp_path / "zipped")
    for x in (a, b, c):
        assert x.counts.shape == (3, 4)  # antibody feature filtered out
        assert np.array_equal(x.counts.toarray(), EXPECTED)
        assert list(x.gene_ids) == IDS[:4]
        assert list(x.gene_names) == NAMES[:4]
        assert list(x.barcodes) == BARCODES
        assert np.issubdtype(x.counts.dtype, np.integer)
    assert (a.counts != b.counts).nnz == 0 and (b.counts != c.counts).nnz == 0


def test_legacy_genes_tsv_without_feature_type(tmp_path):
    d = tmp_path / "legacy"
    d.mkdir()
    sio.mmwrite(str(d / "matrix.mtx"), sp.coo_matrix(DENSE[:4]))
    pd.DataFrame({0: IDS[:4], 1: NAMES[:4]}).to_csv(d / "genes.tsv", sep="\t", header=False, index=False)
    pd.DataFrame({0: BARCODES}).to_csv(d / "barcodes.tsv", sep="\t", header=False, index=False)
    x = load_10x(d)
    assert np.array_equal(x.counts.toarray(), EXPECTED)


def test_barcode_suffix_and_prefix_matching(tmp_path):
    p = tmp_path / "labels.csv"
    pd.DataFrame({"Barcode": ["AAAC", "AAAG", "AACT"], "Cluster": ["T", "T", "B"]}).to_csv(p, index=False)
    labels, rep = load_labels(p, BARCODES)
    assert list(labels) == ["T", "T", "B"]
    assert rep["barcode_match_variant"] == "strip -N suffix" and rep["match_rate"] == 1.0
    p2 = tmp_path / "labels2.tsv"
    pd.DataFrame({"cell": ["S1_AAAC-1", "S1_AAAG-1", "S1_AACT-1"], "lab": ["x", "y", "z"], "n": [1, 2, 3]}).to_csv(
        p2, sep="\t", index=False)
    labels, rep = load_labels(p2, BARCODES)
    assert list(labels) == ["x", "y", "z"] and rep["label_column"] == "lab"
    assert rep["barcode_column"] == "cell"


def test_labels_reject_low_overlap_and_group_map(tmp_path):
    p = tmp_path / "bad.csv"
    pd.DataFrame({"Barcode": ["ZZZ1", "ZZZ2", "ZZZ3"], "Cluster": list("abc")}).to_csv(p, index=False)
    with pytest.raises(ValueError):
        load_labels(p, BARCODES)
    ok = tmp_path / "ok.csv"
    pd.DataFrame({"Barcode": BARCODES, "Cluster": ["T1", "T2", "B"]}).to_csv(ok, index=False)
    gm = tmp_path / "gm.csv"
    pd.DataFrame({"fine": ["T1", "T2"], "coarse": ["T", "T"]}).to_csv(gm, index=False)
    labels, _ = load_labels(ok, BARCODES, group_map=gm)
    assert list(labels) == ["T", "T", "B"]


def test_bulk_prefers_tpm_over_percentile_and_strips_versions(tmp_path):
    p = tmp_path / "bulk.csv"
    pd.DataFrame({
        "Gene": ["ENSG00000000001.5", "ENSG00000000002.3", "ENSG00000000002.7", "ENSG00000000003.1",
                 "ENSG00000000004"],
        "Percentile": [99.0, 50.0, 40.0, 10.0, 5.0],
        "TPM": [10.0, 5.0, 3.0, -1.0, np.nan],
    }).to_csv(p, index=False)
    s, rep = load_bulk(p)
    assert rep["value_column"] == "TPM" and rep["gene_column"] == "Gene"
    assert list(s.index) == ["ENSG00000000001", "ENSG00000000002"]
    assert s["ENSG00000000002"] == 8.0  # duplicates summed
    assert rep["rows_dropped"] == 2 and rep["duplicates_merged"] == 1
    assert rep["ensembl_versions_stripped"] == 3  # versions on the three kept rows


def test_bulk_percentile_first_and_error_lists_columns(tmp_path):
    p = tmp_path / "b.tsv"
    pd.DataFrame({"Percentile": [1.0, 2.0], "Symbol": ["TP53", "EGFR"], "Expression": [3.0, 4.0]}).to_csv(
        p, sep="\t", index=False)
    s, rep = load_bulk(p)
    assert rep["gene_column"] == "Symbol" and rep["value_column"] == "Expression"
    q = tmp_path / "nov.csv"
    pd.DataFrame({"Symbol": ["TP53"], "Percentile": [1.0], "Rank": [3]}).to_csv(q, index=False)
    with pytest.raises(ValueError, match="Percentile"):
        load_bulk(q)


def test_bulk_spelled_out_tpm_column(tmp_path):
    p = tmp_path / "lab_export.csv"
    pd.DataFrame({"Gene Name": ["TP53", "EGFR", "GFAP"],
                  "Transcripts per Million": [3.0, 4.0, 5.0]}).to_csv(p, index=False)
    s, rep = load_bulk(p)
    assert rep["gene_column"] == "Gene Name" and rep["value_column"] == "Transcripts per Million"
    assert s["EGFR"] == 4.0


def test_bulk_skips_log_scaled_columns(tmp_path):
    # Vendor export where log2(TPM + 1) sits before the linear TPM column
    p = tmp_path / "vendor.csv"
    pd.DataFrame({"gene": ["TP53", "EGFR", "GFAP"], "log2_tpm": [1.58, 2.32, 2.58],
                  "tpm": [2.0, 4.0, 5.0]}).to_csv(p, index=False)
    s, rep = load_bulk(p)
    assert rep["value_column"] == "tpm"
    assert s["GFAP"] == 5.0


def test_bulk_refuses_values_that_look_log_scaled(tmp_path):
    rng = np.random.default_rng(0)
    n = 1500
    p = tmp_path / "logged.csv"
    pd.DataFrame({"Symbol": [f"G{i}" for i in range(n)],
                  "Expression": np.round(rng.uniform(0, 14, n), 2)}).to_csv(p, index=False)
    with pytest.raises(ValueError, match="log-scaled"):
        load_bulk(p)
    with pytest.raises(ValueError, match="log-scaled"):
        load_bulk(p, value_col="Expression")


def test_bulk_reads_spreadsheet_number_formats(tmp_path):
    # Spreadsheet comma style: padded values, thousands separators, "-" for exactly zero
    p = tmp_path / "lab.csv"
    p.write_text('Gene Name,Transcripts per Million\n'
                 'ACTB," 12,345 "\n'
                 'GFAP," 1,234.5 "\n'
                 'EGFR, 321 \n'
                 'TP53, 0 \n'
                 'MYC, - \n', encoding="utf-8")
    s, rep = load_bulk(p)
    assert s.to_dict() == {"ACTB": 12345.0, "GFAP": 1234.5, "EGFR": 321.0, "TP53": 0.0, "MYC": 0.0}
    assert rep["rows_dropped"] == 0
    assert rep["thousands_separators_removed"] == 2 and rep["dashes_read_as_zero"] == 1
    assert rep["value_sum"] == 13900.5


def test_bulk_xlsx_round_trip(tmp_path):
    df = pd.DataFrame({"gene_symbol": ["TP53", "EGFR", "GFAP"], "expression percentile": [90, 10, 50],
                       "TPM": [1.5, 2.5, 3.5]})
    p = tmp_path / "bulk.xlsx"
    with pd.ExcelWriter(p) as w:
        pd.DataFrame({"x": [1]}).to_excel(w, sheet_name="Notes", index=False)
        df.to_excel(w, sheet_name="Data", index=False)
    s, rep = load_bulk(p, sheet="Data")
    assert s.to_dict() == {"TP53": 1.5, "EGFR": 2.5, "GFAP": 3.5}
    s2, _ = load_bulk(p, sheet=1)
    assert s2.to_dict() == s.to_dict()


def _sc(ids, names, n_cells=2):
    counts = sp.csr_matrix(np.arange(1, n_cells * len(ids) + 1, dtype=np.int32).reshape(n_cells, len(ids)))
    return SCData(counts, np.array([f"c{i}" for i in range(n_cells)], dtype=object),
                  np.array(ids, dtype=object), np.array(names, dtype=object))


def test_harmonise_symbols_to_ensembl_through_features_table():
    sc = _sc(["ENSG1", "ENSG2", "ENSG3", "ENSG4"], ["AAA", "BBB", "BBB", "DDD"])
    bulk = pd.Series({"AAA": 1.0, "BBB": 2.0, "CCC": 5.0})
    h = harmonise(bulk, sc)
    assert h.report["mapping_mode"] == "mapped through feature names"
    assert list(h.genes) == ["AAA", "BBB"] and h.report["n_shared"] == 2
    # BBB maps to two ids: their counts are summed
    assert np.array_equal(h.counts.toarray(), np.array([[1, 2 + 3], [5, 6 + 7]]))
    assert h.report["n_bulk_genes"] == 3 and h.report["n_sc_genes"] == 4


def test_harmonise_ensembl_with_versions_direct_and_reverse():
    sc = _sc(["ENSG00000000001", "ENSG00000000002"], ["AAA", "BBB"])
    h = harmonise(pd.Series({"ENSG00000000001.4": 1.0, "ENSG00000000002.9": 2.0}), sc)
    assert h.report["mapping_mode"] == "direct" and h.report["n_shared"] == 2
    # reverse: single-cell "ids" are symbols and names hold Ensembl ids
    sc2 = _sc(["AAA", "BBB"], ["ENSG00000000001", "ENSG00000000002"])
    h2 = harmonise(pd.Series({"ENSG00000000001": 1.0, "ENSG00000000002": 2.0}), sc2)
    assert h2.report["mapping_mode"] == "mapped through feature names" and h2.report["n_shared"] == 2
    with pytest.raises(ValueError):
        harmonise(pd.Series({"ZZZ": 1.0}), sc)
