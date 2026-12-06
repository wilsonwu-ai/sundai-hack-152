"""Site-level checks for Second Look MD: the entry button on every page, the Consensus evidence file and the CLI's key handling."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
PAGES = {"index.html": "md/", "mixcheck.html": "md/", "john.html": "md/", "gbm-review.html": "md/", "second-look/index.html": "../md/"}
CONSENSUS = DOCS / "md" / "data" / "consensus.json"
EMDASH = "\u2014"


def first_name():
    return json.loads((DOCS / "second-look" / "data" / "case3.json").read_text(encoding="utf-8"))["label"].split("'")[0]


def test_every_page_has_the_portal_button_in_its_top_bar():
    for name, href in PAGES.items():
        html = (DOCS / name).read_text(encoding="utf-8")
        nav = re.search(r'<nav class="pages".*?</nav>', html, re.S).group(0)
        assert f'class="md-cta" href="{href}"' in nav, name
        assert "Second Look MD" in nav, name


def test_hub_has_a_portal_card():
    hub = (DOCS / "index.html").read_text(encoding="utf-8")
    assert '<a class="proj" href="md/">' in hub
    assert "Open Second Look MD" in hub


def test_consensus_file_shape_and_hygiene():
    data = json.loads(CONSENSUS.read_text(encoding="utf-8"))
    assert data["version"] == 1 and data["retrieved"] and "Consensus" in data["source"]
    assert len(data["items"]) >= 6
    from_fields = {"setting", "mgmt", "tmb_high", "braf_v600e", "idh", "tert", "gbm_histology", "mmr_deficient", "codel_1p19q", "egfr_amp", "grade"}
    for item in data["items"]:
        assert item["id"] and item["question"] and item["query"]
        assert set(item["when"]) <= from_fields, item["id"]
        assert item["papers"], item["id"]
        for p in item["papers"]:
            assert p["title"] and p["url"].startswith("https://"), item["id"]
            assert "abstract" not in p, "keep only metadata and the takeaway"
        titles = [p["title"] for p in item["papers"]]
        assert len(titles) == len(set(titles)), item["id"]  # one entry per paper
    raw = CONSENSUS.read_text(encoding="utf-8")
    assert EMDASH not in raw
    assert first_name() not in raw


def test_cli_never_holds_or_prints_a_key():
    src = (ROOT / "scripts" / "consensus_cli.py").read_text(encoding="utf-8")
    assert "ak_live_" not in src
    assert not re.search(r"print\([^)]*api_key\(\)", src)
    assert 'headers={"x-api-key": api_key()' in src
    assert "api.consensus.app" in src
    questions = (ROOT / "scripts" / "consensus_questions.json").read_text(encoding="utf-8")
    assert first_name() not in questions
    for f in ["scripts/consensus_cli.py", "scripts/consensus_questions.json"]:
        assert EMDASH not in (ROOT / f).read_text(encoding="utf-8"), f
