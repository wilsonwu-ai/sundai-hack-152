"""The HTML report: self-contained, escaped, and faithful to the run (SYNTHETIC)."""
import html
import json
import re

import pytest

from mixcheck import synth
from mixcheck.cli import main
from mixcheck.html_report import md_to_html

HOSTILE = '<script>alert(1)</script>"T_NK'


def _no_external_loads(page: str) -> None:
    low = page.lower()
    for bad in ("<script", "<link", "<iframe", "<img", "@import", 'src="http', "src='http"):
        assert bad not in low, bad
    # url(#id) points inside the page (matplotlib clip paths); any other url( could fetch something
    assert re.search(r"url\((?!#)", low) is None


def test_md_subset():
    h = md_to_html("## Title <x>\n\nSome **bold** and `code`.\n\n| A | B |\n| --- | --- |\n| x<y | 1.5% |\n")
    assert "<h3>Title &lt;x&gt;</h3>" in h
    assert "<strong>bold</strong>" in h and "<code>code</code>" in h
    assert "<th>A</th>" in h and '<td class="num">1.5%</td>' in h and "<td>x&lt;y</td>" in h


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    out = tmp_path_factory.mktemp("html") / "demo-SYNTHETIC"
    assert main(["demo", "--out", str(out), "--bootstrap", "50"]) == 0
    return json.loads((out / "results.json").read_text()), (out / "report.html").read_text()


def test_demo_report_is_self_contained(demo):
    res, page = demo
    assert page.startswith("<!DOCTYPE html>")
    assert "<svg" in page and "viewBox" in page
    assert html.escape(res["headline"]) in page
    assert "SYNTHETIC data generated in code" in page
    assert "Would that fraction leave a trace in the bulk RNA?" in page
    assert "Stability:" in page and "All tables" in page
    assert "—" not in page
    _no_external_loads(page)


def test_hostile_label_is_escaped(tmp_path):
    w = synth.make_world(41, n_genes=800, shared_marker_frac=0.3)
    sc, labels = synth.sample_cells(w, {t: 200 for t in w.types}, seed=42)
    labels = [HOSTILE if x == "T_NK" else x for x in labels]
    synth.write_10x_h5(tmp_path / "filtered.h5", sc)
    synth.write_labels_csv(tmp_path / "labels.csv", sc.barcodes, labels)
    bulk = synth.make_bulk(w, synth.composition(fraction=0.003), platform_sigma=0.2, seed=43, index="ids")
    synth.write_bulk_csv(tmp_path / "bulk.csv", bulk)
    out = tmp_path / "run-hostile"
    assert main(["run", "--bulk", str(tmp_path / "bulk.csv"), "--sc", str(tmp_path / "filtered.h5"),
                 "--labels", str(tmp_path / "labels.csv"), "--target", HOSTILE, "--claim", f"{HOSTILE}=7.7",
                 "--bootstrap", "20", "--out", str(out)]) == 0
    page = (out / "report.html").read_text()
    _no_external_loads(page)
    assert "&lt;script&gt;" in page
    assert re.search(r"<script", page, re.I) is None
