"""Code checks on the agent's report. Nothing the model wrote about a source survives unless its quote is found in
the text that source returned during this run, and trial registry facts are copied from the registry record, not
from the model.
"""
from __future__ import annotations

import re
import unicodedata

from .tools import SourceStore, normalize_id

CLINICAL_TYPES = {"clinical trial", "randomized controlled trial", "clinical trial, phase i", "clinical trial, phase ii",
                  "clinical trial, phase iii", "meta-analysis", "systematic review", "observational study",
                  "multicenter study", "comparative study", "practice guideline", "guideline", "case reports"}


def normalize(s: str) -> str:
    """Same normalization as scripts/second_look_evidence.py, so both quote gates agree."""
    s = unicodedata.normalize("NFKC", s or "")
    s = s.replace("·", ".").replace("≤", "<=").replace("≥", ">=")
    s = re.sub(r"[‐-―−]", "-", s)
    s = re.sub(r"[‘’‚‛`]", "'", s)
    s = re.sub(r"[“”„\"]", "", s)
    s = s.lower()
    s = re.sub(r"[^a-z0-9%.<>=+/'-]+", " ", s)
    s = re.sub(r"\s*([./%-])\s*", r"\1", s)
    return re.sub(r"\s+", " ", s).strip(" .")


def quote_found(quote: str, text: str) -> bool:
    """True if the quote (or each part of it around an ellipsis, in order) appears verbatim after normalizing."""
    parts = [normalize(p) for p in re.split(r"\.\.\.|…|\[\.\.\.\]", quote or "")]
    parts = [p for p in parts if p]
    if not parts or sum(len(p) for p in parts) < 12:
        return False
    hay, pos = normalize(text), 0
    for p in parts:
        if len(parts) > 1 and len(p) < 15:
            return False
        i = hay.find(p, pos)
        if i < 0:
            return False
        pos = i + len(p)
    return True


def check_citation(store: SourceStore, c: dict) -> dict:
    sid = normalize_id(c.get("source_id", ""))
    src = store.get(sid)
    out = {"source_id": sid, "quote": c.get("quote", "")}
    if not src:
        return {**out, "verified": False, "reason": "source not fetched in this run"}
    if not quote_found(c.get("quote", ""), src["text"]):
        return {**out, "verified": False, "reason": "quote not found in the fetched source text"}
    m = src["meta"]
    return {**out, "verified": True, "title": src["title"], "url": src["url"], "kind": src["kind"],
            "year": m.get("year") or (m.get("last_update") or "")[:4], "journal": m.get("journal"),
            "types": m.get("types", []), "preprint": bool(m.get("preprint")), "civic_level": m.get("level"),
            "civic_citation": m.get("citation")}


def _is_clinical(c: dict) -> bool:
    if c["kind"] == "trial":
        return True
    if c["kind"] == "civic":
        return c.get("civic_level") in ("A", "B", "C")
    return any(t.lower() in CLINICAL_TYPES for t in c.get("types", []))


def verify_report(report: dict, store: SourceStore, fact_ids: set[str]) -> dict:
    removed, stats = [], {"citations": 0, "verified": 0, "dropped": 0}

    def cits(lst):
        res = [check_citation(store, c) for c in (lst or [])]
        stats["citations"] += len(res)
        stats["verified"] += sum(r["verified"] for r in res)
        stats["dropped"] += sum(not r["verified"] for r in res)
        return [r for r in res if r["verified"]], [r for r in res if not r["verified"]]

    findings = []
    for f in report.get("findings", []):
        ok, bad = cits(f.get("citations"))
        f["citations"], f["dropped_citations"] = ok, bad
        f["relevance"]["fact_ids"] = [i for i in f["relevance"].get("fact_ids", []) if i in fact_ids]
        f.setdefault("status", "uncertain")
        f["entities"] = [e for e in f.get("entities", []) if e.get("name")][:12]
        names = {e["name"].lower() for e in f["entities"]}
        f["links"] = [l for l in f.get("links", []) if l.get("relation") and {l.get("from", "").lower(), l.get("to", "").lower()} <= names][:10]
        contra = []
        for cx in f.get("contradicting", []):
            cok, cbad = cits(cx.get("citations"))
            if cok:
                contra.append({**cx, "citations": cok})
        f["contradicting"] = contra
        if not ok:
            removed.append({"title": f.get("title"), "reason": "no quote matched its source", "dropped": bad})
            continue
        f["checks"] = []
        if f["category"] in ("clinical_evidence", "clinical_trial") and not any(_is_clinical(c) for c in ok):
            f["checks"].append("PubMed does not tag the cited papers as trials, reviews or observational studies; check each study's design before relying on it.")
        if all(c.get("preprint") for c in ok):
            f["checks"].append("Supported only by preprints, which are not peer reviewed.")
        findings.append(f)
    report["findings"] = findings

    trials = []
    for t in report.get("trials", []):
        nid = normalize_id(t.get("nct_id", ""))
        src = store.get(nid)
        if not src or src["kind"] != "trial":
            removed.append({"title": f"Trial {nid}", "reason": "registry record was not fetched in this run"})
            continue
        rec = src["meta"]
        crit = []
        for c in t.get("criteria", []):
            if quote_found(c.get("criterion", ""), rec.get("eligibility_criteria", "")):
                c["fact_ids"] = [i for i in c.get("fact_ids", []) if i in fact_ids]
                crit.append(c)
            else:
                stats["dropped"] += 1
        t["criteria"] = crit
        t["registry"] = {k: rec.get(k) for k in ("title", "status", "last_update", "phases", "sponsor", "conditions",
                                                 "interventions", "min_age", "max_age", "sex", "url", "central_contacts", "officials")}
        t["registry"]["locations"] = rec.get("locations", [])
        t["nct_id"] = nid
        trials.append(t)
    report["trials"] = trials
    report["removed"] = removed
    report["verification"] = stats
    return report
