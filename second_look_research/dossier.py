"""The living research dossier: an evidence map built from every finished investigation, plus the research agenda.

Evidence map (nodes and edges in the notebook's SQLite file, no graph database):
  run       one investigation: question, mode, date, profile version
  finding   a verified finding: category, strength, status (supported, uncertain, contradicted), its quotes
  source    a paper, trial record or curated entry, with the date it was retrieved
  fact      a case fact (confirmed, derived, reported, conflicting, unknown)
  entity    a gene, alteration, pathway, mechanism, therapy, biomarker or disease context named by findings
  question  an open research question or unknown raised by an investigation
Edges carry the run that created them: produced, supported_by, contradicted_by, depends_on, about, follows_up, raised,
found_trial, and entity-to-entity relations such as "activates" or "is targeted by".

Reassessment: each run stores the case facts it saw. When a fact a finding depends on has a different status or value
today, the finding is flagged for reassessment with the change named.

Agenda: seeded with directions for this case, then extended by each investigation's suggestions. Priority is a fixed
weighted score of patient relevance, importance, evidence gap and actionability (each 1 to 5), so ranking is
reproducible and explainable.
"""
from __future__ import annotations

import hashlib
import json
import re
import time

from .notebook import Notebook

SCHEMA = """
create table if not exists nodes (id text primary key, type text, label text, status text, data text, first_run text, last_run text);
create table if not exists edges (src text, rel text, dst text, run_id text, primary key (src, rel, dst));
create table if not exists agenda (id text primary key, question text, why text, scores text, priority real, status text,
                                   origin text, run_id text, created real);
"""

WEIGHTS = {"patient_relevance": 0.35, "importance": 0.25, "evidence_gap": 0.2, "actionability": 0.2}

SEED_AGENDA = [
    ("What do her two NF1 truncating variants likely do to the NF1 protein, and what is known about NF1 loss as a driver in adult IDH-wildtype glioblastoma?",
     "Both variants are Tier I; whether they remove NF1 function in her tumor shapes every NF1-based idea.", (5, 4, 3, 3)),
    ("What is known about EGFR A289V specifically (an extracellular-domain point change) in glioblastoma, and does it matter at a 4.6% allele fraction?",
     "A variant-specific question the panel raises but does not answer.", (4, 3, 5, 3)),
    ("Which treatment strategies have been studied for NF1-altered glioblastoma (MEK, SHP2, mTOR or combinations), and what is the evidence for and against each?",
     "Turns the NF1 finding into concrete, cited questions for her oncologist.", (5, 5, 3, 4)),
    ("What evidence supports or contradicts immunotherapy for MGMT-methylated, low mutation burden, microsatellite-stable glioblastoma?",
     "Families often ask about immunotherapy; her markers make this answerable with evidence.", (4, 4, 2, 4)),
    ("Which clinical trials could matter for her now (after radiation) or at any regrowth, and which eligibility criteria are still unresolved?",
     "Trial windows open and close; knowing the unresolved criteria early saves time.", (5, 5, 3, 5)),
    ("What additional molecular tests (NF1 phasing and copy number, germline testing, methylation profiling, RNA fusions) would most refine her options?",
     "Several unknowns in her record limit every other answer.", (5, 4, 4, 5)),
    ("What emerging research (2025 onward) on IDH-wildtype glioblastoma maintenance or recurrence treatment is relevant to her profile?",
     "Keeps the dossier current with new results.", (4, 4, 4, 3)),
]


def _h(s: str, n: int = 10) -> str:
    return hashlib.sha1(s.encode()).hexdigest()[:n]


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _similar(a: str, b: str) -> bool:
    A, B = set(_norm(a).split()), set(_norm(b).split())
    return bool(A and B) and len(A & B) / len(A | B) >= 0.6


def profile_snapshot(ctx: dict) -> dict:
    return {f["id"]: [f["status"], f["value"]] for f in ctx["facts"]}


def profile_version(ctx: dict) -> str:
    return _h(json.dumps(profile_snapshot(ctx), sort_keys=True), 12)


class Dossier:
    def __init__(self, nb: Notebook):
        self.nb = nb
        with nb._c() as c:
            c.executescript(SCHEMA)

    # ---------- writing ----------
    def _node(self, c, nid, typ, label, status, data, run_id):
        row = c.execute("select first_run from nodes where id=?", (nid,)).fetchone()
        c.execute("insert into nodes values (?,?,?,?,?,?,?) on conflict(id) do update set label=excluded.label, "
                  "status=coalesce(excluded.status, nodes.status), data=excluded.data, last_run=excluded.last_run",
                  (nid, typ, label[:300], status, json.dumps(data, ensure_ascii=False), row[0] if row else run_id, run_id))

    def _edge(self, c, src, rel, dst, run_id):
        c.execute("insert or ignore into edges values (?,?,?,?)", (src, rel[:60], dst, run_id))

    def ingest(self, run_id: str, report: dict, ctx: dict, parent: str | None = None):
        """Add one finished investigation to the map. Only verified content arrives here."""
        meta = report.get("meta", {})
        day = time.strftime("%Y-%m-%d")
        with self.nb._c() as c:
            rnode = f"run:{run_id}"
            self._node(c, rnode, "run", meta.get("question", run_id), None,
                       {"mode": meta.get("mode"), "date": day, "profile_version": meta.get("profile_version"),
                        "bottom_line": report.get("bottom_line")}, run_id)
            if parent:
                self._edge(c, rnode, "follows_up", parent, run_id)
            for f in ctx["facts"]:
                self._node(c, f"fact:{f['id']}", "fact", f["label"], f["status"], f, run_id)

            def entity(name, typ="concept"):
                nid = f"entity:{_norm(name).replace(' ', '-')[:80]}"
                row = c.execute("select data from nodes where id=?", (nid,)).fetchone()
                kind = typ if (typ != "concept" or not row) else json.loads(row[0]).get("kind", typ)
                self._node(c, nid, "entity", name, None, {"kind": kind}, run_id)
                return nid

            for i, f in enumerate(report.get("findings", [])):
                fid = f"finding:{run_id}:{i}"
                self._node(c, fid, "finding", f["title"], f.get("status", "uncertain"),
                           {**f, "run_id": run_id, "question": meta.get("question"), "date": day,
                            "profile_version": meta.get("profile_version"),
                            "profile_seen": {k: meta.get("profile", {}).get(k) for k in f["relevance"].get("fact_ids", [])}}, run_id)
                self._edge(c, rnode, "produced", fid, run_id)
                for cit in f.get("citations", []):
                    sid = f"source:{cit['source_id']}"
                    self._node(c, sid, "source", cit.get("title") or cit["source_id"], cit.get("kind"),
                               {k: cit.get(k) for k in ("source_id", "url", "kind", "year", "journal", "types", "preprint")} | {"retrieved": day}, run_id)
                    self._edge(c, fid, "supported_by", sid, run_id)
                for cx in f.get("contradicting", []):
                    for cit in cx.get("citations", []):
                        sid = f"source:{cit['source_id']}"
                        self._node(c, sid, "source", cit.get("title") or cit["source_id"], cit.get("kind"),
                                   {k: cit.get(k) for k in ("source_id", "url", "kind", "year", "journal", "types", "preprint")} | {"retrieved": day}, run_id)
                        self._edge(c, fid, "contradicted_by", sid, run_id)
                for fact_id in f["relevance"].get("fact_ids", []):
                    self._edge(c, fid, "depends_on", f"fact:{fact_id}", run_id)
                kinds = {}
                for e in f.get("entities", []):
                    kinds[_norm(e["name"])] = e["type"]
                    self._edge(c, fid, "about", entity(e["name"], e["type"]), run_id)
                for l in f.get("links", []):
                    a = entity(l["from"], kinds.get(_norm(l["from"]), "concept"))
                    b = entity(l["to"], kinds.get(_norm(l["to"]), "concept"))
                    self._edge(c, a, l["relation"], b, run_id)
            for t in report.get("trials", []):
                g = t.get("registry", {})
                sid = f"source:{t['nct_id']}"
                self._node(c, sid, "trial", f"{t['nct_id']}: {g.get('title')}", g.get("status"),
                           {"nct_id": t["nct_id"], "url": g.get("url"), "status": g.get("status"), "last_update": g.get("last_update"),
                            "retrieved": day, "summary_call": t.get("summary_call"), "why_relevant": t.get("why_relevant"),
                            "unresolved": t.get("unresolved"), "criteria": t.get("criteria"), "phases": g.get("phases"),
                            "sponsor": g.get("sponsor"), "n_sites": len(g.get("locations") or [])}, run_id)
                self._edge(c, rnode, "found_trial", sid, run_id)
            for q in report.get("open_questions", []):
                qid = f"question:{_h(_norm(q['question']))}"
                self._node(c, qid, "question", q["question"], "open", {**q, "date": day}, run_id)
                self._edge(c, rnode, "raised", qid, run_id)
            for u in report.get("unknowns", []):
                qid = f"question:{_h(_norm(u['topic']))}"
                self._node(c, qid, "question", u["topic"], "open", {"question": u["topic"], "why_it_matters": u["why_it_matters"],
                                                                     "how_to_find_out": u["how_to_find_out"], "date": day}, run_id)
                self._edge(c, rnode, "raised", qid, run_id)
                if u.get("fact_id"):
                    self._edge(c, qid, "concerns", f"fact:{u['fact_id']}", run_id)
            for q in report.get("questions_for_clinicians", []):
                qid = f"clinq:{_h(_norm(q['question']))}"
                self._node(c, qid, "clinician_question", q["question"], "open", {**q, "date": day, "run_id": run_id}, run_id)
                self._edge(c, rnode, "raised", qid, run_id)
        self.add_suggestions(report.get("agenda_suggestions", []), origin=run_id)

    def backfill(self, ctx: dict):
        """Add finished investigations that ran before the map existed (oldest first)."""
        with self.nb._c() as c:
            have = {r[0][4:] for r in c.execute("select id from nodes where type='run'")}
            rows = c.execute("select id, report, consent from runs where status='done' and report is not null order by created").fetchall()
        for r in rows:
            if r["id"] not in have:
                self.ingest(r["id"], json.loads(r["report"]), ctx, parent=(json.loads(r["consent"] or "{}")).get("parent"))

    # ---------- reading ----------
    def graph(self, ctx: dict | None = None) -> dict:
        with self.nb._c() as c:
            nodes = [{**dict(r), "data": json.loads(r["data"])} for r in c.execute("select * from nodes")]
            edges = [dict(r) for r in c.execute("select * from edges")]
        if ctx:
            now = profile_snapshot(ctx)
            labels = {f["id"]: f["label"] for f in ctx["facts"]}
            for n in nodes:
                if n["type"] == "fact" and n["id"][5:] in now:
                    n["status"], n["data"]["value"] = now[n["id"][5:]]
                if n["type"] != "finding":
                    continue
                changes = []
                for fid, seen in (n["data"].get("profile_seen") or {}).items():
                    cur = now.get(fid)
                    if seen and cur != seen:
                        was = seen[1] or seen[0]
                        changes.append(f"{labels.get(fid, fid)} changed from '{was}' to '{(cur or ['removed', None])[1] or (cur or ['removed'])[0]}'")
                if changes:
                    n["reassess"] = changes
        return {"nodes": nodes, "edges": edges}

    def digest(self, max_chars: int = 9000) -> str:
        """What earlier investigations established, for the agent to build on instead of repeating."""
        g = self.graph()
        by = {}
        for n in g["nodes"]:
            by.setdefault(n["type"], []).append(n)
        if not by.get("run"):
            return ""
        out = ["PRIOR RESEARCH IN THIS DOSSIER (verified findings from earlier investigations; build on them, do not repeat them, "
               "and say explicitly if new evidence contradicts one):"]
        for r in sorted(by.get("run", []), key=lambda n: n["data"].get("date", "")):
            out.append(f"- Investigation ({r['data'].get('date')}): {r['label']}")
        sup = {e["src"]: [] for e in g["edges"]}
        for e in g["edges"]:
            if e["rel"] in ("supported_by", "contradicted_by"):
                sup.setdefault(e["src"], []).append(("-" if e["rel"] == "contradicted_by" else "") + e["dst"].removeprefix("source:"))
        out.append("Findings:")
        for f in by.get("finding", []):
            d = f["data"]
            out.append(f"- [{f['status']}; {d.get('category')}; {d.get('strength')}] {f['label']} (sources: {', '.join(sup.get(f['id'], [])[:6])})")
        if by.get("trial"):
            out.append("Trials already reviewed: " + "; ".join(f"{t['data']['nct_id']} ({t['status']}, checked {t['data'].get('retrieved')})" for t in by["trial"]))
        qs = [q for q in by.get("question", []) if q["status"] == "open"]
        if qs:
            out.append("Open questions: " + "; ".join(q["label"] for q in qs[:20]))
        text = "\n".join(out)
        return text if len(text) <= max_chars else text[: max_chars - 40] + "\n[earlier entries truncated]"

    # ---------- agenda ----------
    @staticmethod
    def score(s: dict) -> float:
        return round(sum(WEIGHTS[k] * max(1, min(5, int(s.get(k, 3)))) for k in WEIGHTS), 2)

    def seed(self):
        with self.nb._c() as c:
            if c.execute("select count(*) from agenda").fetchone()[0]:
                return
        self.add_suggestions([{"question": q, "why": w, **dict(zip(WEIGHTS, s))} for q, w, s in SEED_AGENDA], origin="seed")

    def add_suggestions(self, items: list[dict], origin: str):
        with self.nb._c() as c:
            existing = [r[0] for r in c.execute("select question from agenda")]
            for it in items or []:
                q = (it.get("question") or "").strip()
                if len(q) < 12 or any(_similar(q, e) for e in existing):
                    continue
                scores = {k: int(it.get(k, 3)) for k in WEIGHTS}
                c.execute("insert into agenda values (?,?,?,?,?,?,?,?,?)",
                          (_h(q + origin), q[:400], (it.get("why") or "")[:400], json.dumps(scores), self.score(scores), "open",
                           origin, None, time.time()))
                existing.append(q)

    def agenda(self) -> list[dict]:
        with self.nb._c() as c:
            rows = c.execute("select * from agenda order by case status when 'open' then 0 when 'running' then 1 else 2 end, "
                             "priority desc, created").fetchall()
        return [{**dict(r), "scores": json.loads(r["scores"])} for r in rows]

    def set_agenda(self, aid: str, status: str, run_id: str | None = None):
        with self.nb._c() as c:
            c.execute("update agenda set status=?, run_id=coalesce(?, run_id) where id=?", (status, run_id, aid))

    def agenda_item(self, aid: str) -> dict | None:
        with self.nb._c() as c:
            r = c.execute("select * from agenda where id=?", (aid,)).fetchone()
        return dict(r) if r else None

    def node(self, nid: str) -> dict | None:
        with self.nb._c() as c:
            r = c.execute("select * from nodes where id=?", (nid,)).fetchone()
        return {**dict(r), "data": json.loads(r["data"])} if r else None
