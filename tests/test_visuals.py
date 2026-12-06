"""The explainer graphics in docs/img/ are generated, self-contained and current."""
import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IMG = ROOT / "docs" / "img"

_spec = importlib.util.spec_from_file_location("make_visuals", ROOT / "scripts" / "make_visuals.py")
make_visuals = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(make_visuals)


EXPECTED = sorted([
    "mixcheck-loop.svg", "method.svg",
    "idea-1-crowd.svg", "idea-2-two-counts.svg", "idea-3-unblend.svg", "idea-4-checks.svg",
])


def test_committed_graphics_match_the_generator(tmp_path):
    make_visuals.main(tmp_path)
    made = sorted(p.name for p in tmp_path.glob("*.svg"))
    assert made == EXPECTED
    assert sorted(p.name for p in IMG.glob("*.svg")) == EXPECTED  # no stale or renamed files left behind
    for name in made:
        assert (IMG / name).read_text(encoding="utf-8") == (tmp_path / name).read_text(encoding="utf-8"), name


def test_graphics_are_self_contained_and_accessible():
    for p in sorted(IMG.glob("*.svg")):
        s = p.read_text(encoding="utf-8")
        low = s.lower()
        for bad in ("<script", "<image", "<foreignobject", "@import", 'href="http', "\u2014"):
            assert bad not in low, (p.name, bad)
        assert re.search(r"url\((?!#)", low) is None, p.name  # only in-file references such as url(#clip)
        assert 'role="img"' in s and s.index("<title") < s.index("<style"), p.name
        prefix = re.search(r'<title id="([a-z0-9]+)-title"', s).group(1)
        for cls in re.findall(r'class="([^"]+)"', s):
            assert all(c.startswith(prefix + "-") for c in cls.split()), (p.name, cls)


def test_motion_has_a_still_frame_for_reduced_motion():
    s = (IMG / "mixcheck-loop.svg").read_text(encoding="utf-8")
    assert "@media (prefers-reduced-motion:reduce){*{animation:none!important}}" in s
    assert "synthetic test" in s.lower()  # every MixCheck number shown is labeled synthetic
