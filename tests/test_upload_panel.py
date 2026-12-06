"""Second Look upload panel: page wiring checks on index.html and app.js, read as text."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SL = ROOT / "docs" / "second-look"
HTML = (SL / "index.html").read_text(encoding="utf-8")
JS = (SL / "app.js").read_text(encoding="utf-8")


def _tag(html: str, id_: str) -> str:
    m = re.search(r"<[^>]*\bid=\"%s\"[^>]*>" % re.escape(id_), html)
    assert m, f"#{id_} is missing from index.html"
    return m.group(0)


def test_panel_elements_exist():
    for id_ in ("dropzone", "files", "uploaded-reports", "read-go", "read-status", "drop-overlay"):
        _tag(HTML, id_)


def test_file_input_takes_several_files():
    assert re.search(r"\bmultiple\b", _tag(HTML, "files"))


def test_read_status_is_a_live_region():
    tag = _tag(HTML, "read-status")
    assert 'role="status"' in tag
    assert 'aria-live="polite"' in tag


def test_hero_link_opens_the_reports_tab():
    m = re.search(r"<a[^>]*>\s*Read my reports\s*</a>", HTML)
    assert m, "hero link not found"
    assert 'data-open-tab="tab-pdf"' in m.group(0)


def test_reports_list_container_anatomy():
    sec = HTML[HTML.index('id="uploaded-reports"'):]
    sec = sec[: sec.index("</section>")]
    assert 'id="uploaded-reports-h"' in sec and "Your reports" in sec
    assert "These files stay in this browser. Open one in a new tab, or preview it here." in sec
    assert '<ul class="filelist"' in sec
    assert 'id="uploaded-reports-preview"' in sec


def test_panel_order():
    pdf = HTML[HTML.index('id="panel-pdf"'):HTML.index('id="panel-scans"')]
    order = [pdf.index(k) for k in ('id="dropzone"', 'id="uploaded-reports"', 'id="actionbar"', 'id="read-summary"', 'id="read-status"')]
    assert order == sorted(order)


def test_scans_tab_is_untouched():
    for id_ in ("panel-scans", "tab-scans", "scan-files"):
        _tag(HTML, id_)
    assert "submitScanJob" in JS and "MRI_API_CONFIGURED" in JS


def test_one_shared_ocr_worker():
    assert JS.count("createWorker(") == 1
    assert "Tesseract.recognize(" not in JS


def _body(name: str) -> str:
    start = JS.index(f"async function {name}")
    rest = JS[start + 1:]
    m = re.search(r"\n(?:async )?function ", rest)
    return rest[: m.start()] if m else rest


def test_read_batch_never_scrolls():
    assert "scrollIntoView" not in _body("readBatch")


def test_no_file_names_in_the_console():
    assert 'console.error("Second Look: could not read a file", error)' in JS
    assert "Could not read ${" not in JS
    for line in re.findall(r"console\.error\(.*", JS):
        assert ".name" not in line and "${" not in line, line


def test_scans_panel_drop_is_ignored():
    assert 'closest("#panel-scans")' in JS


def test_teammate_features_kept():
    assert 'target="_blank"' in JS and 'rel="noopener"' in JS
    assert "Preview here" in JS and "Close preview" in JS
    assert "results-uploaded-reports" in JS
    assert "state.reportFiles" in JS
