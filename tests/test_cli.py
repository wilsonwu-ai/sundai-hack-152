"""Acceptance test 10: the CLI end to end (SYNTHETIC)."""
import json
import time

import numpy as np

from mixcheck import synth
from mixcheck.cli import main


def test10_demo_end_to_end(tmp_path, capsys):
    out = tmp_path / "demo-SYNTHETIC"
    t0 = time.time()
    rc = main(["demo", "--out", str(out)])
    dt = time.time() - t0
    print("T10 demo seconds", round(dt, 1))
    assert rc == 0 and dt < 60
    for f in ("results.json", "summary.md", "figure.png", "figure.svg"):
        assert (out / f).stat().st_size > 0
    res = json.loads((out / "results.json").read_text())
    assert res["synthetic"] is True and "SYNTHETIC" in res["title"]
    assert res["headline"].startswith("Against this tumor's own single-cell reference")
    assert "7.7%" in res["headline"]
    assert "—" not in (out / "summary.md").read_text()
    shown = capsys.readouterr().out
    assert res["headline"] in shown
    # a scored run is never overwritten
    assert main(["demo", "--out", str(out)]) == 2


def _write_inputs(tmp_path):
    w = synth.make_world(41, n_genes=800, shared_marker_frac=0.3)
    comp = synth.composition()
    sc, labels = synth.sample_cells(w, {t: 200 for t in w.types}, seed=42)
    barcodes = [b.replace("-1", "") for b in sc.barcodes]  # labels file omits the -1 suffix
    synth.write_10x_h5(tmp_path / "filtered.h5", sc)
    synth.write_labels_csv(tmp_path / "labels.csv", barcodes, labels)
    bulk = synth.make_bulk(w, synth.composition(fraction=0.003), platform_sigma=0.2, seed=43, index="ids")
    synth.write_bulk_csv(tmp_path / "bulk.csv", bulk, versions=True)
    return w


def test10_run_gives_headline_and_refuses_existing(tmp_path, capsys):
    _write_inputs(tmp_path)
    out = tmp_path / "run1"
    args = ["run", "--bulk", str(tmp_path / "bulk.csv"), "--bulk-name", "Lab X (SYNTHETIC)",
            "--sc", str(tmp_path / "filtered.h5"), "--labels", str(tmp_path / "labels.csv"),
            "--target", "T_NK", "--claim", "T_NK=7.7", "--bootstrap", "60", "--genes", "GENE00001",
            "--out", str(out)]
    assert main(args) == 0
    res = json.loads((out / "results.json").read_text())
    assert res["headline"] and "T_NK" in res["headline"] and "7.7%" in res["headline"]
    assert res["headline"] in capsys.readouterr().out
    assert len(res["input_sha256"]["bulk"]) == 64 and len(res["input_sha256"]["single_cell"]) == 64
    assert res["gene_harmonisation"]["n_shared"] == 800 and res["bulk_name"] == "Lab X (SYNTHETIC)"
    est = res["target"]["estimate_percent"]
    assert est < 3.0  # truth 0.3%, the 7.7% claim is far away
    for f in ("summary.md", "figure.png", "figure.svg"):
        assert (out / f).exists()
    before = (out / "results.json").read_bytes()
    assert main(args) == 2  # refuses the existing directory
    assert (out / "results.json").read_bytes() == before


def test10_run_without_target_gives_per_type_table(tmp_path, capsys):
    _write_inputs(tmp_path)
    out = tmp_path / "run2"
    rc = main(["run", "--bulk", str(tmp_path / "bulk.csv"), "--sc", str(tmp_path / "filtered.h5"),
               "--labels", str(tmp_path / "labels.csv"), "--bootstrap", "20", "--out", str(out)])
    assert rc == 0
    res = json.loads((out / "results.json").read_text())
    assert res["headline"] is None and res["target"] is None
    assert (out / "figure.png").exists()
    assert "Per-type" in capsys.readouterr().out


def test_selfcheck_cli(tmp_path):
    _write_inputs(tmp_path)
    out = tmp_path / "sc1"
    rc = main(["selfcheck", "--sc", str(tmp_path / "filtered.h5"), "--labels", str(tmp_path / "labels.csv"),
               "--spike-type", "T_NK", "--out", str(out)])
    assert rc == 0
    res = json.loads((out / "results.json").read_text())
    assert len(res["self_consistency"]["levels"]) == 5
    assert (out / "figure.png").exists() and (out / "summary.md").exists()
