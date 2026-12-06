"""Second Look MD model modules (versions.js, checklist.js, whatif.js), run under node."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MD = ROOT / "docs" / "md"
FILES = [MD / "versions.js", MD / "checklist.js", MD / "whatif.js"]


@pytest.fixture(scope="module")
def m():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    out = subprocess.run([node, str(ROOT / "tests" / "js" / "md_model_harness.mjs")], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


# ---------------------------------------------------------------- checklist


def test_demo_reports_are_pathology_and_molecular_only(m):
    for row in m["demoClassify"] + [{"name": "title only", "keys": k} for k in m["demoTitleOnly"]]:
        assert row["keys"], row
        assert set(row["keys"]) <= {"pathology", "molecular"}, row
    # the neuropathology report is both; every molecular report is molecular
    assert set(m["demoClassify"][0]["keys"]) == {"pathology", "molecular"}
    for row in m["demoClassify"][1:]:
        assert row["keys"] == ["molecular"], row
    assert m["demoTitleOnly"][0] == ["pathology", "molecular"]


def test_synthetic_mri_sample_is_mri_not_pathology(m):
    assert [c["key"] for c in m["sample"]] == ["mri"]
    assert m["sampleTextOnly"] == ["mri"]


def test_scan_files_by_name(m):
    assert m["dcm"] == [{"key": "mri", "why": "file name (scan images are listed, not read)"}]
    assert m["dcmNoKind"] == ["mri"]
    assert m["ctScan"] == ["ct"]
    k = m["scanKinds"]
    assert k["dcm"] == k["dicom"] == k["nii"] == k["niigz"] == k["zipMri"] == "scan"
    assert k["zipPlain"] is None and k["pdf"] is None and k["zipAct"] is None


def test_single_line_documents(m):
    assert m["cbc"] == ["labs"] and m["cbcTextOnly"] == ["labs"]
    assert [c["key"] for c in m["tmz"]] == ["systemic"]
    assert [c["key"] for c in m["dex"]] == ["meds"]
    assert m["xray"] == ["xray"]
    assert m["ctHeader"] == ["ct"] and m["petHeader"] == ["pet"]
    assert m["capsStudy"] == ["mri"]
    assert m["surgeryHeader"] == ["surgery"]
    assert m["radiationHeader"] == ["radiation"]
    assert m["notesHeader"] == ["notes"]


def test_passing_mention_does_not_file_the_document_as_that_study(m):
    assert m["pathMri"] == ["pathology"]
    assert m["pathMriOneLine"] == ["pathology"]


def test_ct_does_not_match_act_or_ct(m):
    assert m["actNotCt"] == []
    assert m["ctLower"] == []


def test_classify_is_safe_on_empty_input_and_caps_why(m):
    assert m["garbage"] == [[], [], []]
    assert m["whyLen"] <= 140


def test_timeline_mentions(m):
    assert {"mri", "surgery", "radiation", "systemic"} <= set(m["mentions"])
    rows = {r["key"]: r["why"] for r in m["mentionsRows"]}
    assert rows["mri"] == "First MRI, after a hand tremor."
    assert m["mentionsEmpty"] == []


def test_demo_checklist_state(m):
    s = m["demoState"]
    assert s["rows"] == 12 and s["onFile"] == 2 and s["needed"] == 12
    assert s["status"]["pathology"] == "on-file" and s["status"]["molecular"] == "on-file"
    assert s["status"]["mri"] == "missing"
    assert "pathology" not in s["missingKeys"] and len(s["missingKeys"]) == 10
    assert m["demoMentioned"]["mri"] == "First MRI, after a hand tremor."
    assert m["demoMissingLine"].startswith("Missing: MRI scans or reports, CT scans or reports")


def test_sample_mri_raises_the_meter_by_exactly_one(m):
    assert m["afterSample"]["onFile"] == m["demoState"]["onFile"] + 1
    assert m["afterSample"]["status"] == "on-file"
    assert m["afterSample"]["files"] == ["SYNTHETIC MRI brain report.txt"]


def test_not_needed_shrinks_the_total(m):
    n = m["notNeeded"]
    assert n["needed"] == 9
    assert n["status"]["ct"] == n["status"]["pet"] == n["status"]["xray"] == "not-needed"
    assert "ct" not in n["missing"]
    assert m["emptyState"] == {"onFile": 0, "needed": 12, "missing": 12, "line": m["lines"]["none"]}


def test_missing_line_wording(m):
    ln = m["lines"]
    assert ln["three"] == "Missing: MRI scans or reports, radiation records and blood tests."
    assert ln["two"] == "Missing: CT scans or reports and blood tests."
    assert ln["one"] == "Missing: x-rays."
    assert ln["four"].endswith("and x-rays.") and " more" not in ln["four"]
    assert ln["five"].endswith("x-rays and 1 more.")
    assert ln["none"].endswith("and 8 more.")
    assert ln["all"] == "Every item is on file."


def test_groups_and_categories_are_frozen(m):
    g = m["groups"]
    assert g["groups"] == ["imaging", "path", "treat", "notes", "labs"]
    assert [c[0] for c in g["categories"]] == ["mri", "ct", "pet", "xray", "pathology", "molecular", "surgery", "radiation", "systemic", "notes", "meds", "labs"]
    assert {c[1] for c in g["categories"]} == set(g["groups"])


# ---------------------------------------------------------------- whatif


def test_progression_is_the_top_suggestion(m):
    s = m["suggest"]
    assert s[0] == {"id": "progression", "n": 15}
    assert {"id": "mgmt-unmeth", "n": 5} in s
    assert all(x["n"] > 0 for x in s)
    assert [x["n"] for x in s] == sorted((x["n"] for x in s), reverse=True)
    assert m["suggestMax"] == 4


def test_suggest_skips_what_is_already_set_and_empty_input(m):
    assert "progression" not in m["suggestAlreadySet"]
    assert m["suggestNoRows"] == []
    assert m["suggestEmptyProfile"] <= 4


def test_whatif_table_is_frozen(m):
    ids = [w[0] for w in m["whatifs"]]
    assert ids == ["progression", "maintenance", "mgmt-unmeth", "mgmt-meth", "idh-mut", "idh-wt", "braf", "tmb", "mmr", "codel", "egfr"]
    assert dict((w[0], w[2]) for w in m["whatifs"])["mgmt-unmeth"] == {"mgmt": "unmethylated"}


def test_parse_keywords(m):
    p = m["parse"]
    assert p["unmeth"]["ids"] == ["mgmt-unmeth"] and p["unmethHyphen"]["ids"] == ["mgmt-unmeth"] and p["upper"]["ids"] == ["mgmt-unmeth"]
    assert p["meth"]["ids"] == ["mgmt-meth"]
    assert p["progress"]["ids"] == ["progression"] and p["recur"]["ids"] == ["progression"]
    assert p["maint"]["ids"] == ["maintenance"]
    assert p["maintFinished"]["ids"] == ["maintenance"] and p["maintCompleted"]["ids"] == ["maintenance"]
    assert p["pseudoAfterRt"]["ids"] == [], "a pseudoprogression question is not a maintenance or progression branch"
    assert p["idhMut"]["ids"] == p["idhMut2"]["ids"] == ["idh-mut"] and p["idhWild"]["ids"] == ["idh-wt"]
    assert p["braf"]["ids"] == ["braf"] and p["tmb"]["ids"] == p["tmb2"]["ids"] == ["tmb"] and p["mmr"]["ids"] == ["mmr"]
    assert p["codel"]["ids"] == ["codel"] and p["egfr"]["ids"] == ["egfr"]
    for k in ("unmeth", "meth", "progress", "braf", "age", "kps"):
        assert p[k]["unknown"] is False


def test_parse_age_kps_and_unknown(m):
    assert m["parseAgeObj"] == {"id": "age-70", "label": "Age 70", "set": {"age": 70}}
    assert m["parseKpsObj"] == {"id": "kps-60", "label": "KPS 60", "set": {"kps": 60}}
    assert m["parse"]["multi"]["ids"] == ["mgmt-unmeth", "age-70", "kps-60"]
    for k in ("nothing", "empty", "nul", "pseudo", "nonCodel"):
        assert m["parse"][k] == {"ids": [], "unknown": True}, k


# ---------------------------------------------------------------- versions


def test_store_shape(m):
    s = m["store"]
    assert s["caseId"] == "abc" and s["current"] is None
    assert s["versions"] == [] and s["docs"] == {} and s["notNeeded"] == []
    assert m["storeKey"] == "second-look-md:v1"


def test_add_version_ids_parents_and_cumulative_state(m):
    assert m["ids"] == [["v1", 1, None, "start"], ["v2", 2, "v1", "files"], ["v3", 3, "v2", "whatif"], ["v4", 4, "v1", "whatif"], ["v5", 5, "v3", "whatif"], ["v6", 6, "v3", "whatif"]]
    assert m["current"] == "v6"
    c = m["cumulative"]
    assert c["v2Docs"] == ["d1", "d2", "d3"] and c["v2Over"] == {"age": 64}
    assert c["v4Docs"] == ["d1", "d2"] and c["v4Over"] == {"age": 64}
    assert c["v5Over"] == {"mgmt": "unmethylated", "age": 64}
    assert m["noAlias"] == {"v1": ["d1", "d2"], "v4": ["d1", "d2"]}


def test_path_children_get(m):
    assert m["pathTo"] == ["v1", "v2", "v3", "v5"] and m["pathToRoot"] == ["v1"] and m["pathToMissing"] == []
    assert m["children"] == {"v1": ["v2", "v4"], "v3": ["v5", "v6"], "v6": []}
    assert m["getVersion"] == ["Added 1 file", True]


def test_layout_is_a_tidy_deterministic_tree(m):
    lay = m["layout"]
    assert lay == m["layoutAgain"]
    pos = {n["id"]: n for n in lay["nodes"]}
    assert [pos[i]["x"] for i in ("v1", "v2", "v3", "v5")] == [0, 208, 416, 624]
    # leaves take consecutive rows in depth-first order: v5, v6, v4
    leaf_y = [pos[i]["y"] for i in ("v5", "v6", "v4")]
    assert leaf_y == [0, 76, 152]
    assert pos["v3"]["y"] == (pos["v5"]["y"] + pos["v6"]["y"]) / 2
    assert pos["v1"]["y"] == (pos["v2"]["y"] + pos["v4"]["y"]) / 2
    assert lay["edges"] == [{"from": "v1", "to": "v2"}, {"from": "v2", "to": "v3"}, {"from": "v1", "to": "v4"}, {"from": "v3", "to": "v5"}, {"from": "v3", "to": "v6"}]
    assert lay["width"] == max(n["x"] for n in lay["nodes"]) + 184
    assert lay["height"] == max(n["y"] for n in lay["nodes"]) + 60
    assert pos["v1"]["depth"] == 0 and pos["v6"]["depth"] == 3
    custom = {n["id"]: n for n in m["layoutCustom"]["nodes"]}
    assert custom["v2"]["x"] == 100 and custom["v6"]["y"] == 50
    assert m["layoutEmpty"] == {"nodes": [], "edges": [], "width": 0, "height": 0}
    assert m["layoutSingle"]["width"] == 184 and m["layoutSingle"]["height"] == 60


def test_restore_adds_a_child_and_never_deletes(m):
    r = m["restore"]
    assert r["id"] == "v7" and r["kind"] == "restore" and r["parent"] == "v2" and r["restoredFrom"] == "v2"
    assert r["label"] == "Back to v2"
    assert re.fullmatch(r"Went back to v2 \((?:.+, )?\d\d:\d\d\) from v6", r["change"]), r["change"]
    assert r["docIds"] == ["d1", "d2", "d3"] and r["overrides"] == {"age": 64}
    assert r["current"] == "v7" and r["count"] == 7
    assert r["prefixIntact"] is True and r["noAlias"] is True
    r2 = m["restore2"]
    assert r2["id"] == "v8" and r2["count"] == 8 and r2["current"] == "v8" and r2["change"].endswith("from v7")
    assert m["restoreMissingThrows"] is True and m["restoreMissingKept"] == 8


def test_time_labels(m):
    t = m["timeLabel"]
    assert t["today"] == "14:05" and t["todayPad"] == "07:03" and t["midnight"] == "00:00"
    assert t["yesterday"] == "Yesterday 23:52"
    assert t["older"] == "Dec 4, 23:52"
    assert t["bad"] == ""


def test_group_by_day_newest_first(m):
    assert m["groups_by_day"] == [
        {"day": "Today", "ids": ["v4", "v3"]},
        {"day": "Yesterday", "ids": ["v5", "v2"]},
        {"day": "Dec 4", "ids": ["v1"]},
    ]
    assert m["groupsEmpty"] == []


def test_serialize_round_trip(m):
    rt = m["roundTrip"]
    assert rt["isString"] and rt["equal"] and rt["currentKept"] and not rt["sameObject"]
    assert m["roundTripEmpty"] == {"current": None, "versions": 0, "caseId": "zero"}
    d = m["roundTripDocs"]
    assert d["equal"] and d["notNeeded"] == ["ct"] and d["summary"] == {"headline": "H"} and d["lit"] == {"sent": "q"}
    assert d["docs"]["d1"]["text"] == "hello"


def test_deserialize_garbage_returns_null(m):
    g = dict(m["garbage_deserialize"])
    assert g.pop("goodStillOk") is True
    assert g and all(v is None for v in g.values()), {k: v for k, v in g.items() if v is not None}


# ---------------------------------------------------------------- hygiene


def test_files_are_clean():
    label = json.loads((ROOT / "docs" / "second-look" / "data" / "case3.json").read_text(encoding="utf-8"))["label"]
    harness = ROOT / "tests" / "js" / "md_model_harness.mjs"
    for f in FILES + [harness, Path(__file__)]:
        src = f.read_text(encoding="utf-8")
        assert "\u2014" not in src, f
        assert ("ELI" + "5") not in src, f
        assert not re.search(r"\b" + re.escape(label) + r"\b", src, re.I), f.name
        assert not re.search(r"\b(alert|confirm|prompt)\(", src), f
    for f in FILES:
        src = f.read_text(encoding="utf-8")
        assert "fetch(" not in src and "document." not in src and "window." not in src and "console." not in src, f



def test_version_keeps_files_that_were_not_read(m):
    assert m["skipped"]["kept"] == [{"name": "a.heic", "chip": "Could not read", "tone": "bad", "detail": "x"}]
    assert m["skipped"]["plain"] == []
