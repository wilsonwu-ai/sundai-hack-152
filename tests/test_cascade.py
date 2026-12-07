"""Check the map against the family's existing text and sources."""
import json
import re
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

SITE = Path(__file__).resolve().parents[1] / "docs" / "second-look"
DATA = json.loads((SITE / "data/cascade.json").read_text())
SECTION = (SITE / "index.html").read_text().split('<section id="tumor"', 1)[1].split("</section>", 1)[0]
BLOCK = SECTION.split('<div class="cascade">', 1)[1].split("</figure>", 1)[0]
CREDIT = "Cascade adapted from patient-map-kit by Maya Levy"
CREDIT_URL = "https://github.com/mayafrommiami/patient-map-kit"


class Fragment(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.words = []
        self.labels = []
        self.links = []
        self.feed(html)

    def handle_data(self, data):
        self.words.append(data)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            self.links.append(attrs["href"])
        self.labels.extend(attrs[k] for k in ("aria-label", "title", "alt") if k in attrs)

    @property
    def text(self):
        return " ".join("".join(self.words).split())


def test_graph_structure_and_effects():
    library = DATA["nodes"]
    assert len(DATA["models"]) == 1
    model, = DATA["models"]
    assert len(model["cols"]) == len(model["nodes"])
    ids = [n[0] if isinstance(n, list) else n for column in model["nodes"] for n in column]
    assert Counter(ids) == Counter(library.keys())
    assert model["nodes"][0] == [["tumor", "root"]]
    assert library["tumor"]["effect"] is None
    assert {n["effect"] for key, n in library.items() if key != "tumor"} == set(range(1, 6))
    pairs = {}
    for source, dest, strength, quote, effect, lit in model["edges"]:
        assert source in library and dest in library and source != dest
        assert (source, dest) not in pairs
        assert strength in {"assoc", "spec", "eases"}
        pairs[source, dest] = strength
    assert pairs["lobe", "seizures"] == "spec"
    assert pairs["swelling", "pressure"] == pairs["pressure", "headache"] == "assoc"
    assert {src for src, dest in pairs if dest == "regrowth"} == {"tumor"}


def test_quotes_and_citations_match_the_effect_that_states_them():
    lead = Fragment(re.search(r'<p class="lead">(.*?)</p>', SECTION, re.S)[1])
    ordered = re.search(r'<ol class="why-list">(.*?)</ol>', SECTION, re.S)[1]
    effects = {i: Fragment(li) for i, li in enumerate(re.findall(r"<li>(.*?)</li>", ordered, re.S), 1)}
    assert len(effects) == 5
    passages = [(n["effect"], n["quote"], n["lit"]) for n in DATA["nodes"].values()]
    for model in DATA["models"]:
        for source, dest, strength, quote, effect, keys in model["edges"]:
            assert effect in effects
            passages.append((effect, quote, keys))
    for effect, quote, keys in passages:
        original = lead if effect is None else effects[effect]
        quote = " ".join(quote.split())
        assert quote and quote in original.text
        assert all(key in DATA["literature"] for key in keys)
        assert [DATA["literature"][k] for k in keys] == original.links


def test_plain_labels_and_static_text():
    block = Fragment(BLOCK)
    labels = [block.text, *block.labels, *DATA["models"][0]["cols"]]
    labels.extend(n[field] for n in DATA["nodes"].values() for field in ("t", "s"))
    labels.extend(DATA["literature"])
    for label in labels:
        assert not re.search(r"\d|[–—]|\s-\s", label), label


def test_local_assets_and_attribution():
    for name in ("cascade.css", "cascade.js"):
        code = (SITE / name).read_text()
        assert not re.search(r"""https?:|["'(]\s*//""", code, re.I)
        assert "patient-map-kit/templates/cascade.html" in code.splitlines()[0]
    license_text = (SITE / "vendor/patient-map-kit/LICENSE").read_text()
    assert "MIT License" in license_text and "Maya Levy" in license_text
    assert re.search(rf'<a href="{re.escape(CREDIT_URL)}"[^>]*>{CREDIT}</a>', BLOCK)
