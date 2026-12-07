"""Second Look (docs/second-look): the evidence table, the rule engine, the report reader, the graphics and the hub.

The JavaScript runs under node through tests/js/second_look_harness.mjs, so the page and the tests share one code path.
"""
import importlib.util
import json
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SL = ROOT / "docs" / "second-look"
EV = json.loads((SL / "data" / "evidence.json").read_text(encoding="utf-8"))
SEATS = json.loads((SL / "data" / "seats.json").read_text(encoding="utf-8"))
CASE3 = json.loads((SL / "data" / "case3.json").read_text(encoding="utf-8"))

GRADES = {"approved", "guideline", "rct-positive", "rct-negative", "single-arm", "observational", "early-phase", "preclinical", "review", "registry"}
TOPICS = {"testing", "targeted", "immunotherapy", "standard-care", "time-sensitive", "recurrence", "lifestyle", "fringe", "access", "board"}
SEAT_KEYS = {"pathology", "genomics", "immunotherapy", "treatment", "supportive", "access"}
REALISM = {"standard", "ask", "cost", "trial", "not-standard", "caution"}

_spec = importlib.util.spec_from_file_location("second_look_evidence", ROOT / "scripts" / "second_look_evidence.py")
checker = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(checker)


@pytest.fixture(scope="module")
def js():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    out = subprocess.run([node, str(ROOT / "tests" / "js" / "second_look_harness.mjs")], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


# ---------- evidence table ----------

def test_every_row_is_complete_and_in_vocabulary():
    ids = [r["id"] for r in EV["rows"]]
    assert len(ids) == len(set(ids))
    for r in EV["rows"]:
        for k in ("id", "seat", "topic", "title", "claim", "grade", "applies", "source", "quote", "realism", "check"):
            assert k in r, (r["id"], k)
        assert r["grade"] in GRADES and r["topic"] in TOPICS and r["seat"] in SEAT_KEYS and r["realism"] in REALISM, r["id"]
        assert r["source"].get("url", "").startswith("https://"), r["id"]
        n = len(r["quote"].split())
        assert 6 <= n <= 45, (r["id"], n)


def test_every_quote_was_found_in_its_source_by_code():
    for r in EV["rows"]:
        c = r["check"]
        assert c["quote"] is True and c["meta"] is not False, (r["id"], c)
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", c["on"]), r["id"]


def test_the_quote_checker_can_fail():
    # A verifier that never says no is decorative. Same normalizer as the checker, on a sentence from Hegi 2005.
    source = "Among patients whose tumor contained a methylated MGMT promoter, a survival benefit was observed in patients treated with temozolomide and radiotherapy; their median survival was 21.7 months"
    norm = checker.normalize
    assert norm("a survival benefit was observed in patients treated with temozolomide and radiotherapy") in norm(source)
    assert norm("a survival benefit was observed in patients treated with lomustine and radiotherapy") not in norm(source)
    assert norm("median survival was 27.1 months") not in norm(source)
    assert norm("Median overall survival was 31·4 months") == norm("median overall survival was 31.4 months")


def test_seat_notes_point_at_real_rows():
    ids = {r["id"] for r in EV["rows"]}
    for seat, note in SEATS.items():
        assert note["headline"], seat
        for b in note["bullets"]:
            assert set(b["rows"]) <= ids, (seat, b["rows"])


def test_public_text_has_no_em_dash_and_no_banned_term():
    for p in [*SL.rglob("*.*"), ROOT / "docs" / "index.html", ROOT / "README.md"]:
        if p.suffix not in {".html", ".js", ".css", ".json", ".md", ".svg"}:
            continue
        s = p.read_text(encoding="utf-8")
        assert "—" not in s, p.name
        assert "eli5" not in s.lower(), p.name


def test_case3_is_de_identified_month_level():
    s = json.dumps(CASE3)
    assert not re.search(r"\b\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\b", s), "day-level dates"
    assert not re.search(r"\b(?:MRN|Sample No|Lab Reference|NP\. No|Referred by|Dr\.)", s, re.I)
    for when in [t["when"] for t in CASE3["timeline"]] + [r["when"] for r in CASE3["reports"]]:
        assert re.fullmatch(r"[A-Z][a-z]{2} \d{4}", when), when


# ---------- engine and reader ----------

def test_rules_use_known_fields_only(js):
    assert js["lint"] == []


def test_case3_runs_end_to_end(js):
    c = js["case3"]
    assert c["diagnosis"]["label"] == "Glioblastoma, IDH-wildtype, CNS WHO grade 4"
    assert c["diagnosis"]["reasons"] == ["TERT promoter mutation"]
    assert "lower grade" in c["diagnosis"]["note"]
    p = c["profile"]
    assert (p["idh"], p["tert"], p["mgmt"], p["egfr_amp"], p["codel_1p19q"], p["braf_v600e"]) == ("wildtype", "mutant", "methylated", "no", "no", "no")
    assert p["mgmt_pct"] == 40 and p["gbm_histology"] == "no" and p["setting"] == "chemoradiation"
    assert c["found"]["tert_variant"] == "C228T"
    keys = [t["key"] for t in c["onFile"]]
    assert keys[:3] == ["he", "glial", "idh_ihc"] and "mgmt" in keys and "codel" in keys
    assert [t["key"] for t in c["onFile"] if t["target"]] == ["braf_ihc"]
    assert c["purpose"].startswith("14 test results are on file") and "Only one looked for a change that a drug can target" in c["purpose"]
    assert c["notDone"][:2] == ["panel", "mmr"]
    assert c["status"]["imm-checkmate548"] == "applies"           # methylated, newly diagnosed: the negative trial is hers
    assert c["status"]["imm-checkmate498"] == "not-applicable"    # that one was for unmethylated tumors
    assert c["status"]["imm-pembro-msi-approval"] == "undecided"  # waits on the mismatch-repair stain
    assert c["status"]["trt-ef14-ttfields"] == "applies"
    assert c["status"]["trt-cetec-lomustine"] == "not-applicable"  # decided before radiation, which already began


def test_sample_with_a_target(js):
    s = js["sample"]
    assert s["profile"]["braf_v600e"] == "yes" and s["profile"]["ngs_panel_done"] == "yes"
    assert s["profile"]["tmb_high"] == "no" and s["profile"]["mmr_deficient"] == "no"
    assert s["status"]["gen-braf-roar"] == "applies"
    assert s["diagnosis"]["gbm"] is None and s["diagnosis"]["needs"] == ["copy"]  # TERT and EGFR negative: the copy test decides the grade


def test_reader_does_not_flip_negatives(js):
    t = js["tricky"]["profile"]
    assert t["idh"] == "wildtype"           # "No mutation is observed in IDH1" is not a mutation
    assert t["mgmt"] == "unmethylated"      # the cut-off sentence says "methylated" but is not a result
    assert t["codel_1p19q"] == "no"          # "non-codeleted" is not "codeleted"
    assert t["h3k27m"] == "no" and t["location"] == "midline"


def test_form_profiles_classify(js):
    assert js["form_idh_mutant"]["diagnosis"]["label"].startswith("Oligodendroglioma")
    assert js["form_idh_only"]["diagnosis"]["needs"] == ["codel"]  # 1p/19q untested: not called astrocytoma
    assert js["form_idh_intact"]["diagnosis"]["label"] == "Astrocytoma, IDH-mutant"
    assert js["form_midline"]["diagnosis"]["label"].startswith("Diffuse midline glioma")
    assert js["form_empty"]["diagnosis"]["needs"] == ["idh"]
    assert js["form_empty"]["onFile"] == []


# ---------- graphics ----------

def test_second_look_graphics_are_self_contained_and_accessible():
    files = sorted((SL / "img").glob("*.svg"))
    assert [p.name for p in files] == ["sl-architecture.svg", "sl-brain-why.svg","sl-loop.svg", "sl-pic-1-pile.svg", "sl-pic-2-blanks.svg", "sl-pic-3-checked.svg", "sl-pic-4-questions.svg", "sl-pipeline.svg"]
    for p in files:
        s = p.read_text(encoding="utf-8")
        low = s.lower()
        for bad in ("<script", "<image", "<foreignobject", "@import", 'href="http', "—"):
            assert bad not in low, (p.name, bad)
        assert re.search(r"url\((?!#)", low) is None, p.name
        assert 'role="img"' in s and s.index("<title") < s.index("<style"), p.name
        prefix = re.search(r'<title id="([a-z0-9]+)-title"', s).group(1)
        for cls in re.findall(r'class="([^"]+)"', s):
            assert all(c.startswith(prefix + "-") for c in cls.split()), (p.name, cls)
        assert len(s.encode()) < 40_000, p.name


def test_loop_can_stop():
    s = (SL / "img" / "sl-loop.svg").read_text(encoding="utf-8")
    assert "@media (prefers-reduced-motion:reduce){*{animation:none!important}}" in s
    assert ".sll-paused.sll-anim{animation-play-state:paused}" in s.replace(" ", "")  # spaces removed on both sides


def test_picture_two_shows_the_real_results():
    s = (SL / "img" / "sl-pic-2-blanks.svg").read_text(encoding="utf-8")
    texts = re.findall(r"<text[^>]*>([^<]*)</text>", s)
    for t in ["Wildtype", "Mutant", "Methylated", "Intact", "Not amplified", "Panel", "MMR"]:
        assert t in texts, t
    assert "R132H" not in texts and "Lost" not in texts  # the draft showed values that contradict Jyothi's case


# ---------- pages ----------

class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        for k, v in attrs:
            if k in ("href", "src") and v:
                self.links.append(v)


@pytest.mark.parametrize("page", ["index.html", "mixcheck.html", "john.html", "gbm-review.html", "second-look/index.html"])
def test_local_links_resolve(page):
    base = ROOT / "docs" / page
    parser = _Links()
    parser.feed(base.read_text(encoding="utf-8"))
    for link in parser.links:
        if re.match(r"(?:https?:|mailto:|#|data:)", link):
            continue
        target = (base.parent / link.split("#")[0]).resolve()
        if link.endswith("/") or target.is_dir():
            target = target / "index.html"
        assert target.exists(), (page, link)


def test_hub_has_one_button_per_case():
    s = (ROOT / "docs" / "index.html").read_text(encoding="utf-8")
    for href in ('href="mixcheck.html"', 'href="john.html"', 'href="second-look/"'):
        assert f'<a class="proj" {href}' in s, href
    assert 'class="proj soon"' not in s  # the placeholder card was replaced by the live one


@pytest.mark.parametrize("page", ["index.html", "mixcheck.html", "john.html", "gbm-review.html", "second-look/index.html"])
def test_every_page_links_second_look(page):
    s = (ROOT / "docs" / page).read_text(encoding="utf-8")
    nav = re.search(r'<nav class="pages"[^>]*>(.*?)</nav>', s, re.S).group(1)
    assert "Second Look: Jyothi's case" in nav


# ---------- the claim review's fixes stay fixed ----------

ROWS = {r["id"]: r for r in EV["rows"]}


def test_asks_do_not_assume_the_patients_sex():
    for r in EV["rows"]:
        assert not re.search(r"\b(her|she|hers|herself|his|he)\b", r.get("ask") or "", re.I), r["id"]


def test_approval_rows_state_their_conditions():
    for rid in ("imm-pembro-msi-approval", "imm-pembro-tmb-approval", "gen-ret-selpercatinib", "gen-ntrk-larotrectinib"):
        assert "no satisfactory alternative" in ROWS[rid]["claim"], rid
    assert "10 mutations per megabase" in ROWS["imm-pembro-tmb-approval"]["claim"]


def test_reviewed_rows_carry_their_caveats():
    assert ROWS["trt-cetec-lomustine"]["realism"] == "ask" and "caution" in ROWS["trt-cetec-lomustine"]["claim"]
    geino = ROWS["trt-geino-extended-tmz"]
    assert geino["grade"] == "rct-negative" and "18.2 versus 23.3" in geino["claim"] and "not checked" not in geino["claim"]
    assert ROWS["imm-dcvax-l"]["grade"] == "observational"
    assert "and/or" in ROWS["path-cimpact3-markers"]["claim"]


def test_skeptic_seat_speaks_for_case3():
    note = SEATS["skeptic"]
    assert note["headline"] and len(note["bullets"]) >= 3 and note["dissent"]
    for seat in ("genomics", "immunotherapy", "treatment", "supportive", "access", "skeptic"):
        assert seat in SEATS, seat
    assert "BN001" not in json.dumps(SEATS)  # an uncited conference abstract, removed in review


# ---------- the reader never turns a negated line into a finding ----------

def test_reader_respects_negation_and_spacing(js):
    p = js["negated"]["profile"]
    assert p.get("egfr_amp") == "no"          # "EGFR:   not   amplified" read through PDF spacing
    assert p.get("tert") == "wildtype"
    assert p.get("braf_v600e") == "no"
    assert p.get("cdkn2ab_del") == "no"
    assert p.get("mmr_deficient") != "yes"
    assert p.get("gbm_histology") != "yes"
    assert p.get("location") == "hemispheric"  # "no midline shift" is not a midline tumor
    assert p.get("ngs_panel_done") == "no" and p.get("methylation_array_done") == "no"
    assert "glioblastoma" not in js["negated"]["diagnosis"]["label"].lower()


def test_reader_keeps_true_positives(js):
    p = js["positive"]["profile"]
    assert p.get("egfr_amp") == "yes" and p.get("tert") == "mutant" and p.get("braf_v600e") == "yes"
    assert p.get("cdkn2ab_del") == "yes" and p.get("gbm_histology") == "yes" and p.get("location") == "midline"
    assert p.get("mmr_deficient") == "yes" and "mmr_deficient" not in js["positive"]["conflicts"]  # one lost protein is enough
    assert p.get("ngs_panel_done") == "yes"
    assert js["retained"]["profile"].get("mmr_deficient") == "no"


def test_braf_from_dna_is_not_called_a_stain(js):
    names = {t["key"]: t["name"] for t in js["positive"]["onFile"]}
    assert names.get("braf_ihc") == "BRAF V600E (DNA test)"
    assert {t["key"]: t["name"] for t in js["case3"]["onFile"]}["braf_ihc"] == "BRAF V600E stain"


# ---------- the tumor section: every number shown is a checked fact ----------

FACTS = json.loads((SL / "data" / "facts.json").read_text(encoding="utf-8"))


def _tumor_section():
    html = (SL / "index.html").read_text(encoding="utf-8")
    return html[html.index('<section id="tumor"'):html.index("</section>", html.index('<section id="tumor"'))]


def test_every_fact_quote_was_checked():
    for r in FACTS["rows"]:
        assert r["check"]["quote"] is True, r["id"]
        assert r["check"].get("meta") is not False, r["id"]
        assert 6 <= len(r["quote"].split()) <= 45, r["id"]
        assert r["source"]["link"].startswith("https://"), r["id"]


def test_tumor_section_shows_only_checked_numbers():
    sec = _tumor_section()
    for r in FACTS["rows"]:
        for shown in r["shown"]:
            assert shown in sec, (r["id"], shown)
        assert r["source"]["link"] in sec, r["id"]
    text = re.sub(r"<[^>]+>", " ", re.sub(r'(?:href|src|style|title)="[^"]*"', "", sec)).replace("Jyothi's case", "Case")
    allowed = {x for r in FACTS["rows"] for v in r["shown"] for x in re.findall(r"\d[\d,.]*", v)}
    allowed |= {"2005", "2009", "2016", "2017", "2019", "2021", "2022", "2024", "2026", "100,000", "100", "0", "14", "15", "39", "40", "74", "1", "8", "11"}
    stray = sorted({n.rstrip(".,") for n in re.findall(r"\d[\d,.]*", text)} - allowed)
    assert stray == [], stray  # a number on the page that no checked quote backs


def test_trial_enrollment_line_points_at_its_checked_row():
    sec = _tumor_section()
    assert 'href="#row-acc-trial-enrollment"' in sec
    row = {r["id"]: r for r in EV["rows"]}["acc-trial-enrollment"]
    assert "8% to 11%" in row["claim"] and "8% to 11%" in sec


# ---------- questions to bring: specific to the reports ----------

ASK_KEYS = ("asks_case3", "asks_case3_changed", "asks_sample", "asks_tricky", "asks_empty")
GROUP_ORDER = ["soon", "tests", "dx", "plan", "life", "facts", "more"]


def _ask_text(a):
    return a["q"] + " " + a["from"]


def _numbers(s):
    # Gene, variant and trial names carry digits that are names, not values: IDH1, C228T, p53, 1p/19q, Ki-67, EF-14.
    s = re.sub(r"1p/19q|Ki-?67|EF-14|RANO 2\.0|CheckMate \d+", " ", s)
    s = re.sub(r"\b[A-Za-z]+\d+[A-Za-z0-9]*\b", " ", s)
    return {n.rstrip(".,") for n in re.findall(r"\d+(?:[.,]\d+)*", s)}


def test_case_questions_name_the_reports_own_findings(js):
    a = js["asks_case3"]
    text = " ".join(_ask_text(x) for x in a["sheet"])
    assert 12 <= len(a["sheet"]) <= 15
    for must in ("40%", "30% cut-off", "MSRE-qPCR", "C228T", "August 2026 surgery block", "November 2026",
                 "December 2026 or early January 2027", "March or early April 2027", "hand tremor",
                 "Diffuse high grade glioma, NOS, histological grade 3", "chromosome 7 result", "MLH1, MSH2, MSH6, PMS2",
                 "Family history of cancer is not in the reports", "Seizure history is not in the reports",
                 "IDH-wildtype, TERT promoter C228T, MGMT methylated (40%)", "parietal and sensory cortex"):
        assert must in text, must
    assert "which lab method and cut-off" not in text  # the reports already answer that
    groups = [x["group"] for x in a["sheet"]]
    assert groups == sorted(groups, key=GROUP_ORDER.index)
    assert "Decide before chemoradiation ends (December 2026 or early January 2027)" in a["titles"]


def test_every_number_in_a_question_comes_from_the_reports_or_a_cited_row(js):
    for key in ASK_KEYS:
        a = js[key]
        for x in a["sheet"] + a["cards"]:
            corpus = " ".join([a["corpus"], *a["readings"], *a["dx"]])
            for rid in x["rows"]:
                r = ROWS[rid]
                corpus += " " + r["quote"] + " " + r["claim"] + " " + (r.get("time_sensitive") or "")
            allowed = _numbers(corpus)
            allowed |= {str(int(y) + 1) for y in allowed if re.fullmatch(r"20\d\d", y)}  # a course that ends in the next year
            stray = _numbers(_ask_text(x)) - allowed
            assert not stray, (key, x["id"], sorted(stray))


def test_specific_questions_do_not_assume_the_patients_sex(js):
    for key in ASK_KEYS:
        for x in js[key]["sheet"] + js[key]["cards"]:
            assert not re.search(r"\b(her|she|hers|herself|his|he|him|himself)\b", _ask_text(x), re.I), (key, x["id"])


def test_questions_without_a_timeline_name_no_dates_and_leave_no_placeholders(js):
    for key in ("asks_sample", "asks_tricky", "asks_empty"):
        for x in js[key]["sheet"] + js[key]["cards"]:
            s = _ask_text(x)
            assert not re.search(r"undefined|\bnull\b|NaN|\[object|\$\{", s), (key, x["id"], s)
            assert not re.search(r"(January|February|March|April|May|June|July|August|September|October|November|December) \d{4}", s), (key, x["id"])
    assert js["asks_sample"]["sheet"], "a report with values still gets specific questions"


def test_a_value_changed_on_the_form_drops_the_reports_number(js):
    a = js["asks_case3_changed"]
    s = " ".join(_ask_text(x) for x in a["sheet"] + a["cards"])
    assert "40%" not in s and "MGMT unmethylated" in s


def test_reader_reads_lab_phrasing(js):
    p = js["lab_phrasing"]["profile"]
    assert (p.get("idh"), p.get("codel_1p19q"), p.get("cdkn2ab_del")) == ("mutant", "no", "no")
    assert js["lab_phrasing"]["diagnosis"]["label"] == "Astrocytoma, IDH-mutant"
    assert js["lab_yes"]["profile"].get("codel_1p19q") == "yes"
    assert js["lab_yes"]["diagnosis"]["label"].startswith("Oligodendroglioma")
    g = js["lab_guard"]["profile"]
    assert "codel_1p19q" not in g and "cdkn2ab_del" not in g  # a test not done is not a result
    assert js["lab_guard"]["diagnosis"]["label"].startswith("IDH-mutant diffuse glioma: the 1p/19q result decides")


IDH_PHRASINGS = {
 "IDH1 R132H mutation detected.": "mutant",
 "IDH1 R132H mutant": "mutant",
 "IDH1 mutation: detected": "mutant",
 "IDH2 R172K mutation detected": "mutant",
 "IDH1 R132H immunohistochemistry: positive": "mutant",
 "No IDH1 or IDH2 mutation detected": "wildtype",
 "IDH1/2 mutation: not detected": "wildtype",
 "IDH1 R132H immunohistochemistry: negative": "wildtype",
 "IDH1 R132H mutation detected; IDH2 mutation: not detected": "mutant",
 "IDH1 R132H mutation not detected": None,
 "No IDH1 R132H mutation detected.": None,
 "Mutation analysis for IDH1 was not performed.": None,
 "IDH1 mutation status: pending": None
}


def test_reader_reads_idh_lab_phrasing(js):
    """A hotspot-only negative stays unread: one R132H test does not exclude other IDH mutations."""
    assert js["idh_phrasings"] == IDH_PHRASINGS

