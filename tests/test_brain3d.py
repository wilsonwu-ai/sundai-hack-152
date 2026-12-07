"""Offline checks for the template illustration, its reader, and its generator."""
import gzip
import json
import math
import re
import struct
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "docs" / "second-look"
ASSETS = SITE / "3d"
LAYERS = {"left", "right", "parietal", "ring", "core", "swelling", "cells", "spark"}
NOTICE = ("An illustration, not a scan. The brain is an average adult brain template; "
          "the tumor's size and shape are made up.")


def text_of(path):
    return path.read_text(encoding="utf-8")


def guide_parts():
    guide = text_of(SITE / "index.html")
    section = guide.split('<section id="tumor"', 1)[1].split("</section>", 1)[0]
    figure = section.split('<figure class="brain-figure">', 1)[1].split("</figure>", 1)[0]
    activation = guide.split('<script>\n(() => {\n  const figure', 1)[1].split("</script>", 1)[0]
    return section, figure, activation


class PageText(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip = False
        self.feed(source)

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script"):
            self.skip = True
        self.parts.extend(value for key, value in attrs if key in ("title", "aria-label", "alt"))

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self.skip = False

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def spz(path):
    raw = gzip.decompress(path.read_bytes())
    magic, version, count, degree, bits, flags, reserved = struct.unpack_from("<IIIBBBB", raw)
    assert (magic, version, degree, bits, flags, reserved) == (0x5053474E, 2, 0, 12, 0, 0)
    assert count > 0 and len(raw) == 16 + count * 19
    return count, raw


def test_layer_assets_and_budget():
    paths = list(ASSETS.glob("*.spz"))
    assert {p.stem for p in paths} == LAYERS
    assert 150_000 <= sum(spz(path)[0] for path in paths) <= 250_000
    assert sum(p.stat().st_size for p in ASSETS.rglob("*") if p.is_file()) <= 5_000_000
    assert (ASSETS / "NOTICE.txt").stat().st_size > 0


def test_marker_ids_and_positions_inside_surface_bounds():
    anchors = json.loads(text_of(ASSETS / "markers.json"))
    assert set(anchors) == set("12345")
    low, high = [math.inf] * 3, [-math.inf] * 3
    for layer in ["right", "left", "parietal"]:
        count, raw = spz(ASSETS / (layer + ".spz"))
        for i in range(16, 16 + count * 9, 9):
            for axis in range(3):
                start = i + 3 * axis
                value = int.from_bytes(raw[start:start + 3], "little", signed=True) / 4096
                low[axis] = min(low[axis], value)
                high[axis] = max(high[axis], value)
    for position in anchors.values():
        assert len(position) == 3
        assert all(math.isfinite(v) and a < v < b for a, v, b in zip(low, position, high))


def test_assets_and_imports_are_local():
    page = text_of(SITE / "brain-3d.html")
    _, figure, activation = guide_parts()
    sources = [page, figure, activation, text_of(SITE / "brain3d.js"),
               text_of(SITE / "brain3d.css"), text_of(SITE / "app.css").split("#tumor .brain-box", 1)[1]]
    for source in sources:
        assert not re.search(r"""(?:https?:|["'(]\s*//)""", source, re.I)
    for url in re.findall(r'(?:src|href)="([^"]+)"', page + figure):
        path = urlsplit(url)
        if path.scheme == "data":
            continue
        assert not path.scheme and not path.netloc and (SITE / path.path).exists()
    imports = json.loads(re.search(r'<script type="importmap">(.+?)</script>', page, re.S)[1])["imports"]
    assert all((SITE / path).exists() for path in imports.values())
    for module in ["controls/OrbitControls.js", "postprocessing/Pass.js"]:
        assert (SITE / imports["three/addons/"] / module).is_file()
    for package in ["three", "spark"]:
        assert (SITE / "vendor" / package / "LICENSE").is_file()
    assert 'href="3d/NOTICE.txt"' in page


def test_notice_labels_and_checked_numbers():
    section, figure, _ = guide_parts()
    page = text_of(SITE / "brain-3d.html")
    assert NOTICE in figure and NOTICE in page
    # No visible digits at all in the added guide markup. The existing checked
    # numbers test covers the full section and its links to the evidence.
    assert not re.search(r"\d", " ".join(PageText(figure).parts))
    headings = re.findall(r"<strong>([^<]+)\.</strong>", section.split('<ol class="why-list">')[1].split("</ol>")[0])
    effects = re.findall(r'<button aria-pressed="false">([^<]+)</button>', page.split('<ol class="effects"')[1])
    assert len(headings) == 5 and headings == effects


def test_no_dash_punctuation():
    _, figure, activation = guide_parts()
    parts = PageText(figure).parts + PageText(text_of(SITE / "brain-3d.html")).parts
    parts += re.findall(r'"([^"\n]+)"', activation + text_of(SITE / "brain3d.js"))
    assert not re.search(r"[–—]|\s-\s", "\n".join(parts))


def test_small_run_repeats_byte_for_byte(tmp_path):
    python = ROOT.parent / "brain3d-staging/venv/bin/python"
    if not python.is_file():
        for module in ("skimage", "nilearn", "nibabel"):
            pytest.importorskip(module)
        python = Path(sys.executable)
    outputs = [tmp_path / "first", tmp_path / "second"]
    for folder in outputs:
        subprocess.run([str(python), str(ROOT / "scripts/brain3d/make_brain_splats.py"),
                        "--count", "2000", "--seed", "19", "--output", str(folder)],
                       cwd=ROOT, check=True, timeout=20)
    first, second = outputs
    names = {p.name for p in first.iterdir()}
    assert names == {s + ".spz" for s in LAYERS} | {"markers.json", "NOTICE.txt"}
    assert sum(spz(path)[0] for path in first.glob("*.spz")) == 2000
    assert all((first / name).read_bytes() == (second / name).read_bytes() for name in names)
