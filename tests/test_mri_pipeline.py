import json

from scripts.mri_pipeline import build_summary, write_outputs


def test_report_summary_is_conservative_and_browser_readable(tmp_path):
    report = tmp_path / "report.txt"
    report.write_text(
        "Impression: stable enhancement with mild edema.\n"
        "Findings: no mass effect.\n",
        encoding="utf-8",
    )

    summary = build_summary([report])
    assert summary["reports"]["report_count"] == 1
    assert any("stable enhancement" in line for line in summary["reports"]["relevant_sentences"])
    assert summary["limitations"]

    out = tmp_path / "out"
    write_outputs(summary, out)
    saved = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert saved["reports"]["character_count"] > 0
    assert "MRI review summary" in (out / "summary.html").read_text(encoding="utf-8")
