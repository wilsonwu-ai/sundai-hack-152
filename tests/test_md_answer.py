"""Second Look MD answer modules (docs/md/onepager.js, literature.js, reader.js): the one-pager, the diff, the literature parsers."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MD = ROOT / "docs" / "md"
MINE = [MD / "onepager.js", MD / "literature.js", MD / "reader.js", ROOT / "tests" / "js" / "md_answer_harness.mjs", ROOT / "tests" / "test_md_answer.py"]
DASH = chr(0x2014)


@pytest.fixture(scope="module")
def out():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    run = subprocess.run([node, str(ROOT / "tests" / "js" / "md_answer_harness.mjs")], capture_output=True, text=True, check=True)
    return json.loads(run.stdout)


def _strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)


# ---------- the demo one-pager ----------
def test_demo_headline_and_why(out):
    b = out["demo"]["bottom"]
    assert b["headline"] == "Glioblastoma, IDH-wildtype, CNS WHO grade 4"
    assert b["why"].startswith("Because: ")
    assert "TERT promoter mutation" in b["why"]
    assert "grade 4" in b["why"] and "lower grade" in b["why"]  # the diagnosis note rides along


def test_demo_bottom_lines(out):
    b = out["demo"]["bottom"]
    assert b["next"].startswith("Act soon: ")
    assert b["gap"].startswith("Biggest gap: ") and "wait on." in b["gap"]
    assert re.fullmatch(r"Read from 6 reports; \d+ test results on file; \d+ findings wait on a test or a fact\.", b["confidence"])


def test_counts_come_from_the_engine(out):
    c = out["demo"]["counts"]
    assert c["applies"] + c["undecided"] + c["notApplicable"] == c["total"] == 63
    n = int(re.search(r"; (\d+) findings wait", out["demo"]["bottom"]["confidence"]).group(1))
    assert n == c["undecided"]


def test_consider_has_five_and_no_caution_or_fringe(out):
    rows = {r["id"]: r for r in json.loads((ROOT / "docs/second-look/data/evidence.json").read_text())["rows"]}
    cons = out["demo"]["consider"]
    assert len(cons) == 5
    for c in cons:
        assert rows[c["id"]]["realism"] != "caution" and rows[c["id"]]["topic"] != "fringe"
        assert c["gradeLabel"] and c["cite"] and c["url"].startswith("https://")
    ts = [bool(c["time_sensitive"]) for c in cons]
    assert ts == sorted(ts, reverse=True)  # time-sensitive first


def test_section_caps_and_shapes(out):
    d = out["demo"]
    assert 1 <= len(d["findings"]) <= 6
    assert len(d["notConsidered"]) <= 6 and {n["kind"] for n in d["notConsidered"]} == {"test", "fact"}
    assert 1 <= len(d["questions"]) <= 6 and all(q["q"] for q in d["questions"])
    assert len(d["evidence"]) <= 12
    assert {f["kind"] for f in d["findings"]} <= {"symptom", "marker", "whatif", "case"}
    assert d["findings"][0]["kind"] == "symptom"  # symptoms first
    assert d["changes"] is None  # no parent


def test_findings_name_their_source(out):
    f = {x["text"]: x for x in out["demo"]["findings"]}
    assert f["IDH1 and IDH2: wildtype"]["source"].startswith("Results")
    assert f["Age: 64"]["source"] == "Case note"
    assert all(x["source"] for x in out["demo"]["findings"])


def test_evidence_rows_carry_quote_and_grade(out):
    for e in out["demo"]["evidence"]:
        assert e["quote"] and e["cite"] and e["gradeLabel"] and e["status"] in ("applies", "undecided", "not-applicable")


def test_patient_name_never_appears(out):
    assert out["nameLeak"] is False
    label = json.loads((ROOT / "docs/second-look/data/case3.json").read_text())["label"].lower()
    assert label
    blob = json.dumps(out).lower()
    assert label not in blob
    for f in MINE:
        assert label not in f.read_text().lower(), f.name


# ---------- what-ifs and the diff ----------
def test_mgmt_unmethylated_diff(out):
    ch = out["mgmtUnmeth"]["changes"]
    assert len(ch["nowApplies"]) == 1 and len(ch["noLonger"]) == 4
    assert ch["sentence"] == "1 finding now applies and 4 findings no longer apply. The diagnosis is unchanged."
    assert ch["whatifs"] == ["MGMT unmethylated"]
    assert ch["dxChanged"] is False
    w = out["mgmtUnmeth"]["findingsWhatif"]
    assert w and w[0]["source"] == "What-if" and "unmethylated" in w[0]["text"]


def test_progression_diff_and_setting_finding(out):
    p = out["progression"]
    assert p["changes"]["whatifs"] == ["True progression"]
    assert p["changes"]["nowApplies"] > 0 and p["changes"]["noLonger"] > 0
    assert any(f["kind"] == "whatif" and f["text"] == "Where in treatment: recurrent" for f in p["findings"])
    assert p["query"].endswith("recurrent")


def test_describe_diff_wording(out):
    d = out["describe"]
    assert d["one"] == "1 finding now applies. The diagnosis is unchanged."
    assert d["both"] == "3 findings now apply and 2 findings no longer apply. The diagnosis is unchanged."
    assert d["dx"] == "The diagnosis changed from A to B."
    assert out["sameDiff"] == {"dxChanged": False, "sentence": "No finding changed."}


# ---------- other inputs ----------
def test_added_mri_report_counts_as_a_document(out):
    m = out["withMri"]
    assert m["headline"].startswith("Glioblastoma")
    assert m["confidence"].startswith("Read from 7 reports")


def test_no_case_data_and_empty_input(out):
    b = out["bare"]
    assert b["headline"] == "IDH-wildtype diffuse glioma: grade 4 criteria undecided"
    assert b["symptoms"] == ["Patient has headaches and seizure."]  # the negated line ("No numbness") is skipped
    assert b["questions"] > 0
    e = out["empty"]
    assert e["headline"].startswith("IDH status is needed")
    assert e["confidence"].startswith("Read from 0 reports; 0 test results on file;")
    assert e["consider"] <= 5


def test_consensus_matching(out):
    c = out["consensus"]
    assert c["demo"] == ["a", "b"]
    assert c["unmeth"] == ["a", "b", "d"]
    assert c["max1"] == ["a"]
    assert c["nullData"] == []


def test_consensus_covers_idh_mutant_cases(out):
    r = out["consensusReal"]
    # the demo case (IDH-wildtype) shows exactly what it showed before the IDH-mutant questions were added
    assert r["demo"] == ["molecular-gbm-grading", "mgmt-methylated", "proton", "pseudoprogression", "ttfields", "lymphopenia"]
    assert r["astro3"] == ["mgmt-methylated", "idh-astro-cdkn2ab-grade", "idh-astro-adjuvant-tmz", "idh-glioma-guideline", "antiseizure-choice"]
    assert r["astro2"] == ["idh-astro-cdkn2ab-grade", "idh-grade2-vorasidenib", "idh-glioma-guideline", "antiseizure-choice"]
    assert r["oligo3"] == ["oligo-rt-pcv", "idh-glioma-guideline", "antiseizure-choice"]
    assert r["idhOnly"] == ["idh-glioma-guideline", "antiseizure-choice"]


def test_plain_text_copy(out):
    t = out["demoText"]
    assert t.startswith("One-pager v1 14:05")
    for h in ("Symptoms and findings", "Things to consider", "What the reports did not consider", "Questions for the next visit"):
        assert h in t
    assert "<" not in t and DASH not in t
    assert out["demo"]["bottom"]["headline"] in t


# ---------- literature ----------
def test_europe_pmc_parse(out):
    papers = out["lit"]["papers"]
    assert len(papers) == 5
    for p in papers:
        assert p["title"] and p["year"] and p["journal"]
        assert "&lt;" not in p["title"] and "<i>" not in p["title"] and "<" not in p["title"] and "&amp;" not in p["title"]
        assert re.fullmatch(r"https://europepmc\.org/article/[A-Z]+/\w+", p["url"])
    assert "IDH-mutated gliomas" in papers[0]["title"]


def test_trials_parse(out):
    trials = out["lit"]["trials"]
    assert len(trials) == 3
    t = trials[1]
    assert t["nct"] == "NCT04699773" and t["status"] == "RECRUITING" and t["phases"] == ["NA"]
    assert t["countries"] == ["United States"]  # five sites in one country list once
    assert t["url"] == "https://clinicaltrials.gov/study/NCT04699773"


def test_parsers_survive_garbage(out):
    assert out["lit"]["parseEmpty"] == [[], [], [], []]


def test_urls(out):
    assert out["lit"]["epmcUrl"] == "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=glioblastoma%20IDH-wildtype&format=json&pageSize=5&resultType=lite&sort=P_PDATE_D%20desc"
    assert out["lit"]["trialsUrl"] == "https://clinicaltrials.gov/api/v2/studies?query.cond=glioblastoma%20IDH-wildtype&filter.overallStatus=RECRUITING&pageSize=3&fields=NCTId,BriefTitle,OverallStatus,Phase,LocationCountry"


def test_query_builder(out):
    q = out["lit"]["queries"]
    assert out["demoQuery"] == "glioblastoma IDH-wildtype MGMT methylated"
    assert q["unmethRecurrent"] == "glioblastoma IDH-wildtype MGMT methylated recurrent"
    assert q["empty"] == "glioma"
    assert q["idhMutant"] == "oligodendroglioma IDH-mutant"
    assert len(q["long"].split()) <= 8
    for v in list(q.values()) + [out["demoQuery"]]:
        assert re.fullmatch(r"[A-Za-z0-9 /\-]+", v)  # fixed vocabulary only, never report text


def test_search_with_fake_fetch(out):
    s = out["search"]
    assert s["sent"] == "glioblastoma IDH-wildtype"
    assert s["papers"] == 5 and s["trials"] == 3 and s["errors"] == []
    assert len(s["urls"]) == 2  # exactly two requests, one per service
    assert sum("ebi.ac.uk" in u for u in s["urls"]) == 1 and sum("clinicaltrials.gov" in u for u in s["urls"]) == 1


def test_search_survives_one_failing_call(out):
    f = out["search"]["failTrials"]
    assert f["papers"] == 5 and f["trials"] == 0 and f["errors"] == ["ClinicalTrials.gov could not be reached."]
    a = out["search"]["failAll"]
    assert a["papers"] == 0 and a["trials"] == 0 and len(a["errors"]) == 2


# ---------- hygiene ----------
def test_no_em_dash_no_network_noise_in_my_files():
    for f in MINE:
        t = f.read_text()
        assert DASH not in t, f.name
        if f.suffix == ".js":
            assert "console." not in t, f.name
            assert not re.search(r"\b(alert|confirm|prompt)\(", t), f.name


def test_reader_is_browser_only_and_local():
    t = (MD / "reader.js").read_text()
    assert 'from "../second-look/uploads.js"' in t
    assert "pdfjs-dist@4.10.38" in t and "tesseract.js@5" in t
    assert "fetch(" not in t and "XMLHttpRequest" not in t  # the file is never sent anywhere
    assert 'new Error("unsupported")' in t and 'new Error("heic")' in t
    assert "./checklist.js" not in t


def test_onepager_does_not_import_other_builders():
    t = (MD / "onepager.js").read_text()
    assert "whatif.js" not in t and "versions.js" not in t
    assert "console." not in t


def test_node_syntax_check():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    for f in (MD / "onepager.js", MD / "literature.js", MD / "reader.js"):
        subprocess.run([node, "--check", str(f)], check=True)


def test_report_findings_keep_their_full_line(out):
    """The page opens the report at the line a finding came from, so each report-read marker carries that exact line."""
    c3 = json.loads((ROOT / "docs" / "second-look" / "data" / "case3.json").read_text(encoding="utf-8"))
    report_lines = {l.strip() for r in c3["reports"] for l in r["lines"]}
    found = out["demo"]["findings"]
    idh = next(x for x in found if x["text"].startswith("IDH1 and IDH2"))
    assert idh["line"] == "Results: Tumor is IDH-wildtype"
    markers = [x for x in found if x["kind"] == "marker" and not x["source"].startswith("Derived")]
    assert len(markers) >= 3
    for x in markers:
        assert x["line"].strip() in report_lines, x["text"]
    for x in found:
        if x["kind"] in ("case", "whatif") or x["source"].startswith("Case timeline"):
            assert x["line"] == "", x["text"]
    assert out["mgmtUnmeth"]["findingsWhatif"] and all(x["line"] == "" for x in out["mgmtUnmeth"]["findingsWhatif"])
