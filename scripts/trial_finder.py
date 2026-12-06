#!/usr/bin/env python3
"""Find recruiting glioblastoma trials on ClinicalTrials.gov and show the eligibility lines that decide fit.

ClinicalTrials.gov has no structured fields for MGMT status, IDH status or the phase of care (before, during or
after chemoradiation), so this script reads each trial's eligibility text, labels what it can, and quotes the lines
that matter so a person can check them. The labels are a first filter, not a verdict: read the full record.

Only the search terms you pass are sent to ClinicalTrials.gov; no patient data. Standard library only.

    python -I scripts/trial_finder.py --setting newly-diagnosed --mgmt methylated --idh wildtype --out trials.md
    python -I scripts/trial_finder.py --country India --setting any
"""
from __future__ import annotations

import argparse
import json
import re
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

API = "https://clinicaltrials.gov/api/v2/studies"
KEY_TERMS = re.compile(
    r"MGMT|IDH|newly diagnosed|recurren|progressi|prior (?:radiation|radiotherapy|RT|systemic|therapy)|"
    r"complet\w* (?:of )?(?:standard )?(?:chemo)?radi|temozolomide|weeks? (?:after|from|since|of)",
    re.I)


def fetch(cond: str, term: str | None, country: str | None, page_token: str | None = None) -> dict:
    params = {"query.cond": cond, "filter.overallStatus": "RECRUITING", "pageSize": "100", "format": "json"}
    if term:
        params["query.term"] = term
    if country:
        params["query.locn"] = country
    if page_token:
        params["pageToken"] = page_token
    url = API + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/json"}), timeout=60) as r:
        return json.load(r)


def fetch_all(cond: str, term: str | None, country: str | None, max_pages: int = 5, fetcher=fetch) -> list:
    studies, token = [], None
    for _ in range(max_pages):
        page = fetcher(cond, term, country, token)
        studies.extend(page.get("studies", []))
        token = page.get("nextPageToken")
        if not token:
            break
    return studies


def summarize(study: dict) -> dict:
    p = study.get("protocolSection", {})
    ident, design = p.get("identificationModule", {}), p.get("designModule", {})
    elig = p.get("eligibilityModule", {})
    locs = p.get("contactsLocationsModule", {}).get("locations", []) or []
    arms = p.get("armsInterventionsModule", {}).get("interventions", []) or []
    text = elig.get("eligibilityCriteria", "") or ""
    return {
        "nct": ident.get("nctId", ""),
        "title": ident.get("briefTitle", ""),
        "phases": design.get("phases", []) or [],
        "countries": sorted({loc.get("country", "") for loc in locs if loc.get("country")}),
        "interventions": [a.get("name", "") for a in arms if a.get("name")],
        "min_age": elig.get("minimumAge", ""),
        "max_age": elig.get("maximumAge", ""),
        "eligibility": text,
    }


def _inclusion_exclusion(text: str):
    m = re.split(r"exclusion criteria\s*:?", text, maxsplit=1, flags=re.I)
    return m[0], (m[1] if len(m) > 1 else "")


def classify(s: dict) -> dict:
    """Heuristic labels from the eligibility text."""
    text = s["eligibility"]
    low = text.lower()
    inc, exc = (x.lower() for x in _inclusion_exclusion(text))
    title = s["title"].lower()

    if re.search(r"recurren|progressi", inc + " " + title) and "newly diagnosed" not in inc + " " + title:
        setting = "recurrent"
    elif re.search(r"newly diagnosed|new diagnosis", low + " " + title):
        setting = "newly diagnosed"
    else:
        setting = "unclear"

    if re.search(r"complet\w* (?:of )?(?:standard )?(?:chemo)?radi|after (?:completion of )?(?:chemo)?radiation|"
                 r"since completion of radi", inc):
        timing = "after chemoradiation"
    elif re.search(r"no prior (?:radiation|radiotherapy|rt|systemic|treatment)|not (?:been )?(?:previously )?"
                   r"(?:received|treated)", inc) or re.search(r"prior radi(?:ation|otherapy)", exc):
        timing = "before chemoradiation"
    elif setting == "recurrent":
        timing = "at recurrence"
    else:
        timing = "unclear"

    if "unmethylated" in inc and not re.search(r"(?<!un)methylated", inc.replace("unmethylated", "")):
        mgmt = "unmethylated only"
    elif re.search(r"(?<!un)methylated", inc) and "unmethylated" not in inc:
        mgmt = "methylated only"
    elif "mgmt" in low:
        mgmt = "any or unclear"
    else:
        mgmt = "not stated"

    if re.search(r"idh[- ]?(?:1|2)?[- ]?(?:wild[- ]?type|wt)", low):
        idh = "wildtype"
    elif re.search(r"idh[- ]?(?:1|2)?[- ]?mut", inc):
        idh = "mutant"
    else:
        idh = "not stated"
    return {"setting": setting, "timing": timing, "mgmt": mgmt, "idh": idh}


def key_lines(text: str, limit: int = 4) -> list:
    lines = [re.sub(r"\s+", " ", ln).strip(" *-•") for ln in re.split(r"[\n\r]+", text)]
    hits = [ln for ln in lines if ln and KEY_TERMS.search(ln)]
    return [ln if len(ln) <= 220 else ln[:217] + "..." for ln in hits[:limit]]


def keep(labels: dict, setting: str, mgmt: str, idh: str) -> bool:
    if setting != "any" and labels["setting"] not in (setting.replace("-", " "), "unclear"):
        return False
    if mgmt == "methylated" and labels["mgmt"] == "unmethylated only":
        return False
    if mgmt == "unmethylated" and labels["mgmt"] == "methylated only":
        return False
    if idh == "wildtype" and labels["idh"] == "mutant":
        return False
    if idh == "mutant" and labels["idh"] == "wildtype":
        return False
    return True


def render(rows: list, args) -> str:
    out = [f"# Recruiting glioblastoma trials, ClinicalTrials.gov, {date.today().isoformat()}", "",
           f"Filters: setting {args.setting}, MGMT {args.mgmt}, IDH {args.idh}"
           f"{', location ' + args.country if args.country else ''}. Labels come from the eligibility text and are "
           "a first filter: read each record in full and confirm with the treating team.", "",
           "| Trial | Phase | Countries | Entry timing | MGMT | Key eligibility lines |",
           "| --- | --- | --- | --- | --- | --- |"]
    for s, lab in rows:
        lines = "<br>".join(x.replace("|", "/") for x in key_lines(s["eligibility"])) or "(none matched)"
        phase = ", ".join(p.replace("PHASE", "Phase ").replace("EARLY_", "Early ") for p in s["phases"]) or "n/a"
        countries = ", ".join(s["countries"][:6]) + (" +" if len(s["countries"]) > 6 else "")
        out.append(f"| [{s['nct']}](https://clinicaltrials.gov/study/{s['nct']}): {s['title'].replace('|', '/')} | "
                   f"{phase} | {countries or 'n/a'} | {lab['timing']} | {lab['mgmt']} | {lines} |")
    out += ["", f"{len(rows)} trials listed."]
    return "\n".join(out) + "\n"


def main(argv=None, fetcher=fetch) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--condition", default="glioblastoma")
    ap.add_argument("--term", default=None, help="extra search words, e.g. temozolomide")
    ap.add_argument("--country", default=None, help="location filter, e.g. India")
    ap.add_argument("--setting", default="newly-diagnosed", choices=["newly-diagnosed", "recurrent", "any"])
    ap.add_argument("--mgmt", default="any", choices=["methylated", "unmethylated", "any"])
    ap.add_argument("--idh", default="wildtype", choices=["wildtype", "mutant", "any"])
    ap.add_argument("--out", default=None, help="write Markdown here instead of printing")
    a = ap.parse_args(argv)
    studies = [summarize(s) for s in fetch_all(a.condition, a.term, a.country, fetcher=fetcher)]
    rows = [(s, lab) for s in studies if keep(lab := classify(s), a.setting, a.mgmt, a.idh)]
    order = {"after chemoradiation": 0, "unclear": 1, "before chemoradiation": 2, "at recurrence": 3}
    rows.sort(key=lambda r: (order.get(r[1]["timing"], 9), r[0]["nct"]))
    text = render(rows, a)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")
        print(f"{len(rows)} of {len(studies)} recruiting trials kept; written to {a.out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
