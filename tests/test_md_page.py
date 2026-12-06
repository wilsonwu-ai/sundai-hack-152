"""Second Look MD page: static checks on docs/md/index.html, app.js and md.css, read as text."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MD = ROOT / "docs" / "md"
HTML = (MD / "index.html").read_text(encoding="utf-8")
JS = (MD / "app.js").read_text(encoding="utf-8")
CSS = (MD / "md.css").read_text(encoding="utf-8")
BOTH = HTML + "\n" + JS

EM_DASH = chr(0x2014)

# Every id the contract names. Some are rendered by app.js, so a template string counts as much as the markup.
IDS = (
    "rail", "chat", "side", "thread", "checklist", "checklist-meter", "start-demo", "start-attach", "sample-mri",
    "composer", "composer-chips", "composer-input", "composer-attach", "composer-files", "composer-send",
    "tree", "tree-zoom-out", "tree-zoom-in", "tree-fit", "tree-focus", "history",
    "preview-banner", "preview-continue", "preview-exit", "toast", "live", "new-case", "tabbar",
)


def test_every_contract_id_exists():
    for id_ in IDS:
        assert re.search(r"\bid=\"%s\"" % re.escape(id_), BOTH), f"#{id_} is missing"


def test_imports_point_at_the_six_modules():
    for mod in ("versions", "checklist", "whatif", "onepager", "literature", "reader"):
        assert re.search(r"from \"\./%s\.js\"" % mod, JS), f"app.js does not import ./{mod}.js"
    for mod in ("extract", "uploads"):
        assert f"../second-look/{mod}.js" in JS


def test_no_blocking_dialogs_or_console_logging():
    assert not re.search(r"(?<![\w.])(alert|confirm|prompt)\(", JS)
    assert "console.log" not in BOTH
    assert "console." not in JS


def test_decision_support_sentence_once():
    sentence = "Decision support for clinicians, not a diagnosis."
    assert HTML.count(sentence) == 1
    assert sentence not in JS


def test_live_region_and_tab_bar():
    assert re.search(r"id=\"live\"[^>]*aria-live=\"polite\"", HTML)
    assert HTML.count("aria-live=") == 1
    assert 'role="tablist"' in HTML
    assert len(re.findall(r"data-pane=\"(chat|checklist|tree|history)\"", HTML.split('id="tabbar"')[1])) == 4


def test_tree_markup_and_roles():
    assert re.search(r"id=\"tree\"[^>]*role=\"tree\"", HTML)
    assert 'aria-label="Versions of this case"' in HTML
    assert 'role="treeitem"' in JS and "aria-selected" in JS and "aria-current" in JS and "aria-level" in JS
    assert 'aria-pressed="false"' in HTML.split('id="tree-focus"')[1].split(">")[0]


def test_no_em_dash_and_no_forbidden_terms():
    for name, text in (("index.html", HTML), ("app.js", JS), ("md.css", CSS), ("test_md_page.py", Path(__file__).read_text(encoding="utf-8"))):
        assert EM_DASH not in text, f"em dash in {name}"
        assert ("ELI" + "5") not in text, f"banned term in {name}"


def test_patient_label_is_never_shown():
    label = json.loads((ROOT / "docs" / "second-look" / "data" / "case3.json").read_text(encoding="utf-8"))["label"]
    assert label
    for text in (HTML, JS, CSS):
        assert label.lower() not in text.lower()
    # app.js drops the field before anything can read it
    assert "delete c3.label" in JS
    assert not re.search(r"\.label\b[^\n]*CASE|CASE\.label|caseData\.label", JS)


def test_network_calls_are_the_allowed_ones():
    # fetch() targets: same-origin JSON and sample text only; the literature search goes through literature.js
    targets = re.findall(r"fetch\(([^)]*)\)", JS)
    for t in targets:
        assert "http" not in t, f"fetch to an absolute URL: {t}"
    assert "XMLHttpRequest" not in JS and "sendBeacon" not in JS
    srcs = re.findall(r"(?:src|href)=\"(https?://[^\"]+)\"", HTML)
    assert all(u.startswith(("https://fonts.googleapis.com", "https://fonts.gstatic.com")) for u in srcs), srcs


def test_reduced_motion_and_focus_rules_in_css():
    assert "prefers-reduced-motion: reduce" in CSS
    assert ":focus-visible" in CSS
    assert "100dvh" in CSS
    assert "272px minmax(440px, 1fr) 480px" in CSS


def test_source_popup_is_a_native_dialog_with_an_esc_guard():
    assert re.search(r'<dialog id="src-dialog"[^>]*aria-labelledby="src-title"', HTML)
    for id_ in ("src-title", "src-sub", "src-body", "src-close"):
        assert f'id="{id_}"' in HTML, id_
    assert "showModal()" in JS and 'data-act="src-open"' in JS
    assert 'document.querySelector("dialog[open]")' in JS, "Esc must not also leave preview while the popup is open"
    assert 'target="_blank" rel="noopener noreferrer"' in JS
    assert ".src-dialog::backdrop" in CSS and ".f-open:focus-visible" in CSS
