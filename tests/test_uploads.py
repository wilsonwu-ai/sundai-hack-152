"""Second Look upload panel: the pure logic and strings in docs/second-look/uploads.js, run under node."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SL = ROOT / "docs" / "second-look"


@pytest.fixture(scope="module")
def up():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    out = subprocess.run([node, str(ROOT / "tests" / "js" / "uploads_harness.mjs")], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def _strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)


def test_classify(up):
    c = up["classify"]
    assert c["pdf"] == {"kind": "pdf", "heic": False}
    assert c["jpeg"]["kind"] == "photo"
    assert c["heic"] == {"kind": "photo", "heic": True}
    assert c["heicType"] == {"kind": "photo", "heic": True}
    assert c["txt"]["kind"] == "text"
    assert c["docx"]["kind"] == "unsupported"


def test_format_size(up):
    f = up["formatSize"]
    assert f["zero"] == "1 KB" and f["small"] == "1 KB"
    assert f["kb"] == "12 KB"
    assert f["mb"] == "2.1 MB"


def test_row_text_is_complete_and_clean(up):
    for key, r in up["rows"].items():
        assert r["chip"] and r["detail"], key
        assert r["tone"] in {"neutral", "busy", "good", "warn", "bad"}, key
        assert "\u2014" not in r["chip"] + r["detail"], key


def test_row_text_required_phrases(up):
    rows = up["rows"]
    for key in ("photo/ready/plain", "pdf/ready/plain", "photo/ocr/plain", "pdf/ocr/plain"):
        assert "OCR" in rows[key]["detail"], key
    assert "not sent" in rows["pdf/engine/plain"]["detail"]
    for kind in ("pdf", "photo", "text"):
        assert "other files are fine" in rows[f"{kind}/failed/plain"]["detail"]
        assert "HEIC" in rows[f"{kind}/failed/heic"]["detail"]
        assert "HEIC" not in rows[f"{kind}/failed/plain"]["detail"]
    assert rows["pdf/done/plain"]["detail"] == "Read. 5 pages. 3 markers found in this file."
    assert rows["photo/done/plain"]["detail"] == "Read with OCR. 3 markers found in this file."
    assert rows["pdf/reading/plain"]["detail"] == "Reading page 2 of 5"
    assert rows["photo/reading/plain"]["detail"] == "Opening the file"
    assert rows["pdf/ocr/plain"]["detail"] == "Page 2 of 5 is a scan. Reading it with OCR, 40%"
    assert rows["photo/empty/plain"]["detail"].endswith("Try a sharper photo, or paste the text.")
    assert rows["pdf/empty/plain"]["detail"].endswith("try pasting its text.")


def test_singular_forms(up):
    assert up["singular"]["page"] == "Read. 1 page. 1 marker found in this file."
    assert up["singular"]["marker"] == "Read. 1 marker found in this file."


def test_summary_variants(up):
    s = up["summary"]
    assert s["all"] == "Read 3 files in this browser. 12 markers found. Nothing was uploaded."
    assert s["some"] == "Read 3 of 4 files in this browser. 12 markers found. 1 could not be read. Nothing was uploaded."
    assert s["none"] == "No text could be read from these files. Try the Paste text tab instead. Nothing was uploaded."
    assert s["one"] == "Read 1 file in this browser. 1 marker found. Nothing was uploaded."
    assert s["oneOfTwo"].startswith("Read 1 of 2 files in this browser. 1 marker found.")
    for text in s.values():
        assert text.endswith("Nothing was uploaded.")


def test_read_button_label(up):
    b = up["button"]
    assert b == {"one": "Read 1 file", "three": "Read 3 files", "newTwo": "Read 2 new files", "newOne": "Read 1 new file"}


def test_announce_strings(up):
    a = up["announce"]
    for text in a.values():
        assert "%" not in text
    assert a["added"] == "3 files added. Press Read 3 files to start."
    assert a["addedOne"] == "1 file added. Press Read 1 file to start."
    assert a["start"] == "Reading file 2 of 3: a.pdf."
    assert a["result"] == "a.pdf: Read."
    assert a["end"].endswith("Nothing was uploaded.")


def test_no_banned_words_in_any_string(up):
    banned = re.compile(r"Jyothi|ELI5|\bseconds?\b|\bminutes?\b|MB download|\u2014", re.I)
    for text in list(_strings(up["rows"])) + list(_strings(up["summary"])) + list(_strings(up["announce"])) + list(_strings(up["labels"])):
        assert not banned.search(text), text
    source = (SL / "uploads.js").read_text(encoding="utf-8")
    assert "\u2014" not in source
    assert "–" not in source


def test_done_chip_never_reads_like_ready(up):
    """'Ready' (picked) and the finished chip must differ by more than one letter."""
    chips = {k: v["chip"] for k, v in up["rows"].items()}
    done = [c for k, c in chips.items() if "/done/" in k]
    assert done and all(c == "Done" for c in done), done


def test_heic_warns_before_reading_and_scans_keep_their_ocr_note(up):
    assert "HEIC" in up["extra"]["ready_heic"]["detail"] and "JPG" in up["extra"]["ready_heic"]["detail"]
    assert "read with OCR" in up["extra"]["done_scan"]["detail"]
    assert up["extra"]["done_scan"]["detail"].startswith("Read. 1 page, read with OCR.")
    assert "2 read with OCR" in up["extra"]["done_mixed"]["detail"]
