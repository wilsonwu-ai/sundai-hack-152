"""scripts/trial_finder.py on made-up ClinicalTrials.gov records (no network)."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("trial_finder", ROOT / "scripts" / "trial_finder.py")
tf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tf)


def _study(nct, title, elig, countries=("United States",), phases=("PHASE2",)):
    return {"protocolSection": {
        "identificationModule": {"nctId": nct, "briefTitle": title},
        "designModule": {"phases": list(phases)},
        "eligibilityModule": {"eligibilityCriteria": elig, "minimumAge": "18 Years"},
        "contactsLocationsModule": {"locations": [{"country": c} for c in countries]},
        "armsInterventionsModule": {"interventions": [{"name": "Drug X"}]},
    }}


MAINT = _study("NCT00000001", "Adjuvant drug X in newly diagnosed glioblastoma",
               "Inclusion Criteria:\n* Newly diagnosed IDH-wildtype glioblastoma\n"
               "* Completion of chemoradiation with temozolomide\nExclusion Criteria:\n* Pregnancy")
PRE_RT = _study("NCT00000002", "Drug Y with radiation and temozolomide",
                "Inclusion Criteria:\n* Newly diagnosed glioblastoma, IDH wild-type\n* MGMT unmethylated\n"
                "Exclusion Criteria:\n* Prior radiation therapy to the brain")
RECUR = _study("NCT00000003", "Drug Z for recurrent glioblastoma",
               "Inclusion Criteria:\n* Recurrent glioblastoma after standard therapy\nExclusion Criteria:\n* None",
               countries=("India",))
IDH_MUT = _study("NCT00000004", "Inhibitor for newly diagnosed glioma",
                 "Inclusion Criteria:\n* Newly diagnosed glioma with IDH1 mutation\nExclusion Criteria:\n* None")


def test_classify_reads_setting_timing_mgmt_and_idh():
    lab = tf.classify(tf.summarize(MAINT))
    assert lab == {"setting": "newly diagnosed", "timing": "after chemoradiation", "mgmt": "not stated",
                   "idh": "wildtype"}
    lab = tf.classify(tf.summarize(PRE_RT))
    assert lab["timing"] == "before chemoradiation" and lab["mgmt"] == "unmethylated only"
    lab = tf.classify(tf.summarize(RECUR))
    assert lab["setting"] == "recurrent" and lab["timing"] == "at recurrence"
    assert tf.classify(tf.summarize(IDH_MUT))["idh"] == "mutant"


def test_filters_and_ordering(tmp_path):
    pages = [{"studies": [PRE_RT, MAINT], "nextPageToken": "t2"}, {"studies": [RECUR, IDH_MUT]}]
    calls = []

    def fake_fetch(cond, term, country, token):
        calls.append(token)
        return pages[len(calls) - 1]

    out = tmp_path / "trials.md"
    assert tf.main(["--setting", "newly-diagnosed", "--mgmt", "methylated", "--idh", "wildtype",
                    "--out", str(out)], fetcher=fake_fetch) == 0
    assert calls == [None, "t2"]  # followed the page token
    text = out.read_text()
    assert "NCT00000001" in text  # maintenance-phase, IDH-wildtype
    assert "NCT00000002" not in text  # requires unmethylated
    assert "NCT00000003" not in text  # recurrent only
    assert "NCT00000004" not in text  # IDH-mutant only
    assert "Completion of chemoradiation" in text  # the deciding line is quoted
    assert "\u2014" not in text


def test_key_lines_keep_only_deciding_lines():
    lines = tf.key_lines("* Age 18 or older\n* MGMT promoter methylated\n* Adequate liver function\n"
                         "* At least 4 weeks since completion of radiation therapy")
    assert lines == ["MGMT promoter methylated", "At least 4 weeks since completion of radiation therapy"]
