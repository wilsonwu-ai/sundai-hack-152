"""Offline tests for the Second Look research agent: no network, no model calls (a scripted model stands in)."""
import json
from pathlib import Path

import pytest

from second_look_research import agent, context, tools, verify

CASE = Path(__file__).resolve().parent.parent / "docs" / "second-look" / "data" / "case3.json"

ABSTRACT = ("In adults with recurrent glioblastoma, MEK inhibition produced no objective responses. "
            "Median progression-free survival was 1.8 months.")
EFETCH = f"""<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>11111111</PMID><Article><Journal><Title>J Neurooncol</Title>
<JournalIssue><PubDate><Year>2024</Year></PubDate></JournalIssue></Journal><ArticleTitle>A trial of a MEK inhibitor</ArticleTitle>
<Abstract><AbstractText>{ABSTRACT}</AbstractText></Abstract><AuthorList><Author><LastName>Doe</LastName><Initials>J</Initials></Author></AuthorList>
<PublicationTypeList><PublicationType>Clinical Trial, Phase II</PublicationType></PublicationTypeList></Article></MedlineCitation></PubmedArticle></PubmedArticleSet>"""
TRIAL = {"protocolSection": {
    "identificationModule": {"nctId": "NCT01234567", "briefTitle": "Drug X in glioblastoma"},
    "statusModule": {"overallStatus": "RECRUITING", "lastUpdatePostDateStruct": {"date": "2026-10-01"}},
    "eligibilityModule": {"eligibilityCriteria": "Inclusion Criteria:\n* Age 18 years or older\n* Karnofsky performance status of 70 or higher\n",
                          "minimumAge": "18 Years", "sex": "ALL"},
    "contactsLocationsModule": {"locations": [{"facility": "Center A", "city": "Boston", "country": "United States", "status": "RECRUITING"}],
                                "centralContacts": [{"name": "Trial office", "role": "CONTACT", "email": "trials@example.org"}]},
    "descriptionModule": {"briefSummary": "Tests drug X."}}}


@pytest.fixture
def offline(monkeypatch):
    def fake_get(url, **kw):
        if "efetch" in url:
            return EFETCH.encode()
        if "clinicaltrials.gov/api/v2/studies/NCT01234567" in url:
            return json.dumps(TRIAL).encode()
        raise AssertionError(f"unexpected network call {url}")
    monkeypatch.setattr(tools, "_get", fake_get)


# ---------- context ----------

def test_context_confirms_only_what_reports_say():
    ctx = context.build(CASE)
    f = {x["id"]: x for x in ctx["facts"]}
    assert f["idh"]["status"] == "confirmed" and "IDH-wildtype" in f["idh"]["source"]["line"]
    assert f["who_2021"]["status"] == "derived"
    assert f["nf1_biallelic"]["status"] == "unknown"
    assert f["trial_eligibility"]["status"] == "unknown"
    assert f["current_status"]["status"] == "unknown"
    assert f["age"]["status"] == "conflicting"
    for x in ctx["facts"]:
        if x["status"] == "confirmed":  # every confirmed value cites a line that is really in the case file
            assert x["source"]["line"] in CASE.read_text(encoding="utf-8")


def test_context_without_panel_leaves_nf1_unknown(tmp_path):
    case = json.loads(CASE.read_text(encoding="utf-8"))
    case["reports"] = [r for r in case["reports"] if "panel" not in r["title"].lower()]
    p = tmp_path / "case.json"
    p.write_text(json.dumps(case))
    f = {x["id"]: x for x in context.build(p)["facts"]}
    assert f["nf1_variants"]["status"] == "unknown" and f["nf1_variants"]["value"] is None


def test_user_notes_are_marked_reported():
    f = {x["id"]: x for x in context.build(CASE, {"country": "India"})["facts"]}
    assert f["user_country"]["status"] == "reported" and f["user_country"]["value"] == "India"


# ---------- privacy ----------

@pytest.mark.parametrize("q", ["glioblastoma 12/03/1961", "MRN 12345678", "a@b.com glioma"])
def test_identifiers_refused(q):
    with pytest.raises(tools.ToolError):
        tools.check_query(q)


def test_medical_query_allowed():
    tools.check_query("NF1 glioblastoma MEK inhibitor phase 2")


# ---------- quote gate ----------

def test_quote_found_normalizes_and_handles_ellipsis():
    t = "Median overall survival was 20.9 months – versus 16.0 months with “temozolomide alone”."
    assert verify.quote_found("median overall survival was 20.9 months - versus 16.0 months", t)
    assert verify.quote_found("Median overall survival was 20.9 months ... with temozolomide alone", t)
    assert not verify.quote_found("Median overall survival was 25 months", t)
    assert not verify.quote_found("months", t)


def test_citation_to_unfetched_source_is_dropped():
    r = verify.check_citation(tools.SourceStore(), {"source_id": "PMID:1234567", "quote": "anything at all here"})
    assert not r["verified"] and "not fetched" in r["reason"]


# ---------- full run with a scripted model ----------

class Msg(dict):
    pass


def _msg(content, stop="end_turn"):
    return {"content": content, "stop_reason": stop, "usage": {"input_tokens": 100, "output_tokens": 50}}


PLAN = {"interpretation": "q", "fact_ids_used": ["nf1_variants", "not_a_fact"], "unknowns_that_matter": ["nf1_biallelic"],
        "steps": [{"goal": "g", "tools": ["get_pubmed_abstracts"], "example_queries": ["x"]}], "contradictions_to_check": []}
REPORT = {
    "bottom_line": "b",
    "findings": [
        {"title": "MEK inhibition alone showed no responses", "explanation": "e", "category": "clinical_evidence", "strength": "limited",
         "citations": [{"source_id": "11111111", "quote": "MEK inhibition produced no objective responses"}],
         "relevance": {"level": "indirect", "explanation": "r", "fact_ids": ["nf1_variants", "made_up"]},
         "status": "uncertain",
         "entities": [{"type": "alteration", "name": "NF1 loss"}, {"type": "pathway", "name": "RAS/MAPK signaling"},
                      {"type": "therapy", "name": "MEK inhibitor"}],
         "links": [{"from": "NF1 loss", "relation": "activates", "to": "RAS/MAPK signaling"},
                   {"from": "RAS/MAPK signaling", "relation": "is blocked by", "to": "MEK inhibitor"},
                   {"from": "NF1 loss", "relation": "causes", "to": "Something never named"}],
         "contradicting": [], "missing_information": ["m"], "next_steps": ["n"]},
        {"title": "Invented claim", "explanation": "e", "category": "clinical_evidence", "strength": "strong",
         "citations": [{"source_id": "PMID:11111111", "quote": "MEK inhibition cured every patient in the study"}],
         "relevance": {"level": "direct", "explanation": "r", "fact_ids": []}, "contradicting": [], "missing_information": [], "next_steps": []},
    ],
    "trials": [
        {"nct_id": "NCT01234567", "why_relevant": "w", "summary_call": "unclear", "unresolved": ["KPS"],
         "criteria": [{"criterion": "Karnofsky performance status of 70 or higher", "assessment": "unknown", "fact_ids": ["unknown_1"], "explanation": "x"},
                      {"criterion": "Must have NF1 biallelic loss", "assessment": "appears_met", "fact_ids": [], "explanation": "x"}]},
        {"nct_id": "NCT09999999", "why_relevant": "never fetched", "summary_call": "worth_asking_about", "unresolved": [], "criteria": []},
    ],
    "unknowns": [{"topic": "Whether both NF1 copies are lost", "fact_id": "nf1_biallelic", "why_it_matters": "w", "how_to_find_out": "phasing"}],
    "questions_for_clinicians": [{"question": "Were the two NF1 variants phased?", "why": "w"}], "limitations": [],
    "open_questions": [{"question": "Does NF1 loss predict MEK benefit in adults?", "why_it_matters": "w"}],
    "agenda_suggestions": [{"question": "Which SHP2 inhibitor trials enroll adults with NF1-altered glioma?", "why": "w",
                            "patient_relevance": 5, "importance": 4, "evidence_gap": 4, "actionability": 5}],
}


class ScriptedModel:
    def __init__(self):
        self.turn = 0
        self.calls = []

    def create(self, **kw):
        self.calls.append(kw)
        fmt = (kw.get("output_config") or {}).get("format")
        if fmt and fmt["schema"] is agent.prompts.PLAN_SCHEMA:
            return _msg([{"type": "text", "text": json.dumps(PLAN)}])
        if fmt and fmt["schema"] is agent.prompts.SUPPORT_SCHEMA:
            return _msg([{"type": "text", "text": json.dumps({"verdicts": [{"index": 0, "verdict": "overstated", "note": "small study"}]})}])
        self.turn += 1
        if self.turn == 1:
            return _msg([{"type": "thinking", "thinking": "Read the trial and abstract.", "signature": "s"},
                         {"type": "tool_use", "id": "t1", "name": "get_pubmed_abstracts", "input": {"pmids": ["11111111"]}},
                         {"type": "tool_use", "id": "t2", "name": "get_trial", "input": {"nct_id": "NCT01234567"}},
                         {"type": "tool_use", "id": "t3", "name": "search_pubmed", "input": {"query": "glioma 01/02/1960"}}], "tool_use")
        return _msg([{"type": "text", "text": "Covered MEK and one trial."}])

    def final(self, **kw):
        self.calls.append(kw)
        assert kw["tool_choice"] == {"type": "none"}
        nxt = ("open_questions", "agenda_suggestions")
        if kw["output_config"]["format"]["schema"] is agent.prompts.NEXT_SCHEMA:
            return _msg([{"type": "text", "text": json.dumps({k: REPORT[k] for k in nxt})}])
        return _msg([{"type": "text", "text": json.dumps({k: v for k, v in REPORT.items() if k not in nxt})}])


def test_full_run_verifies_and_fills_registry(offline):
    m = ScriptedModel()
    events = list(agent.run("What does NF1 loss mean for MEK inhibitors?", model=m, case_path=CASE))
    types = [e["type"] for e in events]
    assert types[0] == "phase" and types[-1] == "done", events[-1]
    errs = [e for e in events if e["type"] == "tool_result" and not e["ok"]]
    assert len(errs) == 1 and "date" in errs[0]["error"]  # the identifier-looking query never left the machine

    done = events[-1]
    assert done["plan"]["fact_ids_used"] == ["nf1_variants"]
    rep = done["report"]
    assert [f["title"] for f in rep["findings"]] == ["MEK inhibition alone showed no responses"]
    f = rep["findings"][0]
    assert f["citations"][0]["verified"] and f["citations"][0]["source_id"] == "PMID:11111111"
    assert f["relevance"]["fact_ids"] == ["nf1_variants"]
    assert f["support"]["verdict"] == "overstated"
    assert any(r["title"] == "Invented claim" for r in rep["removed"])
    assert any("NCT09999999" in r["title"] for r in rep["removed"])

    (t,) = rep["trials"]
    assert t["registry"]["status"] == "RECRUITING" and t["registry"]["last_update"] == "2026-10-01"
    assert t["registry"]["central_contacts"][0]["email"] == "trials@example.org"
    assert [c["criterion"] for c in t["criteria"]] == ["Karnofsky performance status of 70 or higher"]

    sys_text = m.calls[0]["system"][0]["text"]
    assert "[nf1_biallelic] (unknown)" in sys_text


def test_refusal_is_reported_not_raised(offline):
    class Refuser(ScriptedModel):
        def create(self, **kw):
            return {"content": [], "stop_reason": "refusal", "stop_details": {"category": "bio"}, "usage": {}}
    events = list(agent.run("A question about NF1", model=Refuser(), case_path=CASE))
    assert events[-1]["type"] == "error" and "declined" in events[-1]["error"]


# ---------- server ----------

def test_server_requires_consent_and_streams(offline, tmp_path):
    from fastapi.testclient import TestClient
    from second_look_research.notebook import Notebook
    from second_look_research.server import create_app

    nb = Notebook(tmp_path / "nb.sqlite")
    c = TestClient(create_app(nb, model_factory=ScriptedModel))
    assert c.post("/api/research", json={"question": "What about NF1 and MEK?"}).status_code == 403
    assert c.post("/api/settings", json={"country": "born 01/02/1960"}).status_code == 400
    assert c.post("/api/settings", json={"country": "India"}).json()["country"] == "India"
    ctx = c.get("/api/context").json()
    assert "[user_country] (reported)" in ctx["model_text"]

    r = c.post("/api/research", json={"question": "What about NF1 and MEK?", "consent": {"send_case_facts": True}})
    assert r.status_code == 200
    evs = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    assert evs[0]["type"] == "run" and evs[-1]["type"] == "done"
    runs = c.get("/api/runs").json()
    assert runs[0]["status"] == "done" and runs[0]["n_findings"] == 1
    full = c.get(f"/api/runs/{runs[0]['id']}").json()
    assert full["report"]["trials"][0]["nct_id"] == "NCT01234567"
    sid = c.post("/api/saved", json={"run_id": runs[0]["id"], "finding": full["report"]["findings"][0]}).json()["id"]
    assert c.get("/api/saved").json()[0]["id"] == sid
    assert c.get("/second-look/research.html").status_code in (200, 404)


# ---------- modes ----------

def test_discover_marks_new_and_briefs_the_model(offline):
    m = ScriptedModel()
    events = list(agent.run("", model=m, case_path=CASE, mode="discover", seen_ids={"NCT01234567"}))
    rep = events[-1]["report"]
    assert rep["meta"]["mode"] == "discover" and rep["meta"]["question"] == agent.DISCOVER_QUESTION
    assert rep["findings"][0]["new_since_last"] is True and rep["findings"][0]["citations"][0]["new"] is True
    assert rep["trials"][0]["new_since_last"] is False
    first = m.calls[0]["messages"][0]["content"]
    assert "DISCOVERY SCAN" in first and "NCT01234567" in first


def test_deep_mode_uses_bigger_budget(offline):
    m = ScriptedModel()
    events = list(agent.run("NF1 and MEK inhibitors", model=m, case_path=CASE, mode="deep"))
    assert events[-1]["report"]["meta"]["effort"] == "high"
    assert "DEEP INVESTIGATION" in m.calls[0]["messages"][0]["content"]
    with pytest.raises(ValueError):
        next(agent.run("x" * 10, model=m, mode="nope"))


def test_server_discover_needs_no_question_and_tracks_seen(offline, tmp_path):
    from fastapi.testclient import TestClient
    from second_look_research.notebook import Notebook
    from second_look_research.server import create_app

    nb = Notebook(tmp_path / "nb.sqlite")
    c = TestClient(create_app(nb, model_factory=ScriptedModel))
    assert c.post("/api/research", json={"mode": "bogus", "question": "abcdefghij", "consent": {"send_case_facts": True}}).status_code == 400
    r1 = c.post("/api/research", json={"mode": "discover", "consent": {"send_case_facts": True}})
    assert r1.status_code == 200 and '"type": "done"' in r1.text
    assert nb.seen_source_ids() >= {"PMID:11111111", "NCT01234567"}
    r2 = c.post("/api/research", json={"mode": "discover", "consent": {"send_case_facts": True}})
    done = [json.loads(x[6:]) for x in r2.text.splitlines() if x.startswith("data: ")][-1]
    assert done["report"]["findings"][0]["new_since_last"] is False
    assert c.get("/api/runs").json()[0]["mode"] == "discover"


# ---------- dossier: evidence map, prior research, reassessment, agenda, follow-ups ----------

def _client(tmp_path):
    from fastapi.testclient import TestClient
    from second_look_research.notebook import Notebook
    from second_look_research.server import create_app
    nb = Notebook(tmp_path / "nb.sqlite")
    return TestClient(create_app(nb, model_factory=ScriptedModel)), nb


def _events(r):
    return [json.loads(x[6:]) for x in r.text.splitlines() if x.startswith("data: ")]


def test_run_feeds_the_evidence_map(offline, tmp_path):
    c, nb = _client(tmp_path)
    r = c.post("/api/research", json={"question": "What about NF1 and MEK?", "consent": {"send_case_facts": True}})
    assert _events(r)[-1]["type"] == "done"
    g = c.get("/api/map").json()
    ids = {n["id"]: n for n in g["nodes"]}
    rel = {(e["src"], e["rel"], e["dst"]) for e in g["edges"]}
    (fid,) = [i for i in ids if i.startswith("finding:")]
    assert ids[fid]["status"] == "uncertain"
    assert (fid, "supported_by", "source:PMID:11111111") in rel
    assert (fid, "depends_on", "fact:nf1_variants") in rel
    assert ("entity:nf1-loss", "activates", "entity:ras-mapk-signaling") in rel
    assert ("entity:ras-mapk-signaling", "is blocked by", "entity:mek-inhibitor") in rel
    assert not any("never-named" in i for i in ids)  # a link to an entity the finding never named is dropped
    assert ids["source:NCT01234567"]["type"] == "trial" and ids["source:NCT01234567"]["data"]["retrieved"]
    assert any(n["type"] == "question" and "both NF1 copies" in n["label"] for n in g["nodes"])
    assert any(n["type"] == "clinician_question" for n in g["nodes"])


def test_second_run_gets_prior_research(offline, tmp_path):
    from second_look_research import agent as A
    seen = []
    orig = A.run
    def spy(*a, **kw):
        seen.append(kw.get("prior", ""))
        return orig(*a, **kw)
    A.run = spy
    try:
        c, _ = _client(tmp_path)
        for _ in range(2):
            c.post("/api/research", json={"question": "What about NF1 and MEK?", "consent": {"send_case_facts": True}})
    finally:
        A.run = orig
    assert seen[0] == ""
    assert "PRIOR RESEARCH" in seen[1] and "MEK inhibition alone showed no responses" in seen[1] and "NCT01234567" in seen[1]


def test_reassessment_when_a_fact_changes(offline, tmp_path):
    c, nb = _client(tmp_path)
    c.post("/api/research", json={"question": "What about NF1 and MEK?", "consent": {"send_case_facts": True}})
    from second_look_research.dossier import Dossier
    ctx = context.build(CASE)
    for f in ctx["facts"]:
        if f["id"] == "nf1_variants":
            f["value"] = "One truncating variant only (corrected report)"
    g = Dossier(nb).graph(ctx)
    (f,) = [n for n in g["nodes"] if n["type"] == "finding"]
    assert f["reassess"] and "NF1" in f["reassess"][0] and "corrected report" in f["reassess"][0]
    g2 = Dossier(nb).graph(context.build(CASE))
    assert not [n for n in g2["nodes"] if n.get("reassess")]


def test_agenda_seeds_merges_and_launches(offline, tmp_path):
    c, nb = _client(tmp_path)
    ag = c.get("/api/agenda").json()
    assert len(ag) == 7 and ag == sorted(ag, key=lambda a: -a["priority"])
    top = ag[0]
    r = c.post("/api/research", json={"agenda_id": top["id"], "consent": {"send_case_facts": True}})
    assert _events(r)[-1]["type"] == "done"
    ag2 = {a["id"]: a for a in c.get("/api/agenda").json()}
    assert ag2[top["id"]]["status"] == "done" and ag2[top["id"]]["run_id"]
    new = [a for a in ag2.values() if a["origin"] not in ("seed",)]
    assert len(new) == 1 and "SHP2" in new[0]["question"] and new[0]["priority"] == 4.55
    assert c.post(f"/api/agenda/{new[0]['id']}/dismiss").status_code == 200
    from second_look_research.dossier import Dossier
    d = Dossier(nb)
    d.add_suggestions([{"question": new[0]["question"] + "?", "why": "dup"}], origin="x")
    assert len(d.agenda()) == len(ag2)  # near-duplicates are not added twice


def test_followup_on_a_finding(offline, tmp_path):
    c, nb = _client(tmp_path)
    c.post("/api/research", json={"question": "What about NF1 and MEK?", "consent": {"send_case_facts": True}})
    (fid,) = [n["id"] for n in c.get("/api/map").json()["nodes"] if n["type"] == "finding"]
    assert c.post("/api/research", json={"followup": {"node_id": fid, "action": "nope"}, "consent": {"send_case_facts": True}}).status_code == 400
    r = c.post("/api/research", json={"followup": {"node_id": fid, "action": "contradict"}, "consent": {"send_case_facts": True}})
    ev = _events(r)
    assert ev[-1]["type"] == "done" and ev[-1]["report"]["meta"]["question"].startswith("Search specifically for evidence that contradicts")
    g = c.get("/api/map").json()
    assert any(e["rel"] == "follows_up" and e["dst"] == fid for e in g["edges"])


def test_runs_from_before_the_map_are_backfilled(offline, tmp_path):
    import sqlite3
    c, nb = _client(tmp_path)
    c.post("/api/research", json={"question": "What about NF1 and MEK?", "consent": {"send_case_facts": True}})
    with sqlite3.connect(tmp_path / "nb.sqlite") as db:  # simulate a notebook made before the map existed
        db.execute("delete from nodes"); db.execute("delete from edges")
    c2, _ = _client(tmp_path)
    ids = {n["id"] for n in c2.get("/api/map").json()["nodes"]}
    assert any(i.startswith("run:") for i in ids) and any(i.startswith("finding:") for i in ids)
    c3, _ = _client(tmp_path)  # a second start adds nothing twice
    assert len(c3.get("/api/map").json()["nodes"]) == len(ids)


def test_rate_limited_request_is_retried(monkeypatch, tmp_path):
    import httpx
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(429, headers={"retry-after": "0"}) if len(calls) < 2 else httpx.Response(200, content=b"ok")
    real = httpx.Client
    monkeypatch.setattr(tools.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    monkeypatch.setattr(tools, "CACHE", tmp_path)
    assert tools._get("https://example.org/x?retry-test") == b"ok" and len(calls) == 2


def test_hosted_server_needs_the_access_code_and_caps_runs(offline, tmp_path, monkeypatch):
    monkeypatch.setenv("SLR_ACCESS_CODE", "demo-code")
    monkeypatch.setenv("SLR_MAX_RUNS_PER_DAY", "1")
    c, nb = _client(tmp_path)
    st = c.get("/api/status").json()  # open, so the page can ask for the code
    assert st["access_code"] is True and st["runs_left_today"] == 1
    assert c.get("/api/context").status_code == 401
    assert c.get("/api/context", headers={"x-access-code": "wrong"}).status_code == 401
    h = {"x-access-code": "demo-code"}
    assert c.get("/api/context", headers=h).status_code == 200
    body = {"question": "What about NF1 and MEK?", "consent": {"send_case_facts": True}}
    assert c.post("/api/research", json=body).status_code == 401
    assert _events(c.post("/api/research", json=body, headers=h))[-1]["type"] == "done"
    assert c.post("/api/research", json=body, headers=h).status_code == 429
    pre = c.options("/api/context", headers={"Origin": "https://wilsonwu-ai.github.io", "Access-Control-Request-Method": "GET",
                                             "Access-Control-Request-Headers": "x-access-code"})
    assert pre.status_code == 200 and pre.headers["access-control-allow-origin"] == "https://wilsonwu-ai.github.io"
    assert c.get("/api/status", headers={"Origin": "https://evil.example"}).headers.get("access-control-allow-origin") is None


def test_serving_beyond_localhost_requires_a_code(monkeypatch):
    from second_look_research import server
    monkeypatch.delenv("SLR_ACCESS_CODE", raising=False)
    with pytest.raises(SystemExit):
        server.main(8799, "0.0.0.0")


def test_github_pages_may_reach_the_local_server(offline, tmp_path):
    c, _ = _client(tmp_path)
    pre = c.options("/api/research", headers={"Origin": "https://wilsonwu-ai.github.io", "Access-Control-Request-Method": "POST",
                                              "Access-Control-Request-Headers": "content-type",
                                              "Access-Control-Request-Private-Network": "true"})
    assert pre.status_code == 200
    assert pre.headers["access-control-allow-private-network"] == "true"
    assert pre.headers["access-control-allow-origin"] == "https://wilsonwu-ai.github.io"
    assert "access-control-allow-private-network" not in c.get("/api/status").headers
