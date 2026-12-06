"""Read-only research tools over public biomedical APIs, and the store of source text they fetched.

Every tool is read-only, time-bounded and cached on disk (`.cache/`, gitignored). Each record a tool returns is also
saved in the run's SourceStore under a citable id (PMID:…, NCT…, CIVIC:EID…, OT:…), with the exact text the API
returned. The verifier accepts a quote only if it is found in that stored text, so a citation can never point at a
source the agent did not actually read in this run.

Search queries leave this machine. `check_query` refuses anything that looks like an identifier (dates, long numbers,
e-mail addresses, or terms listed in data/private/deny_terms.txt).
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlencode

import httpx

from . import PRIVATE, ROOT

CACHE = ROOT / ".cache" / "second-look-research"
UA = "second-look-research/0.1 (research aid; read-only)"
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
CTGOV = "https://clinicaltrials.gov/api/v2/studies"
CIVIC = "https://civicdb.org/api/graphql"
OT = "https://api.platform.opentargets.org/api/v4/graphql"


class ToolError(Exception):
    pass


# ---------------- sources ----------------

class SourceStore:
    def __init__(self):
        self.sources: dict[str, dict] = {}

    def add(self, sid: str, kind: str, title: str, url: str, text: str, meta: dict | None = None):
        prev = self.sources.get(sid)
        if prev and len(prev["text"]) >= len(text):
            return
        self.sources[sid] = {"id": sid, "kind": kind, "title": title, "url": url, "text": text, "meta": meta or {}}

    def get(self, sid: str) -> dict | None:
        return self.sources.get(normalize_id(sid))


def normalize_id(sid: str) -> str:
    s = (sid or "").strip()
    m = re.fullmatch(r"(?i)(?:pmid[:\s]*)?(\d{5,9})", s)
    if m:
        return f"PMID:{m.group(1)}"
    m = re.fullmatch(r"(?i)nct\s*(\d{8})", s)
    if m:
        return f"NCT{m.group(1)}"
    m = re.fullmatch(r"(?i)civic[:\s]*(?:eid)?\s*(\d+)", s)
    if m:
        return f"CIVIC:EID{m.group(1)}"
    return s


# ---------------- query privacy ----------------

_ID_PATTERNS = [
    (re.compile(r"\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b"), "a date"),
    (re.compile(r"\b\d{7,}\b"), "a long number"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "an e-mail address"),
    (re.compile(r"(?i)\b(mrn|uhid|patient id|record no)\b"), "a record number"),
]


def _deny_terms() -> list[str]:
    f = PRIVATE / "deny_terms.txt"
    if not f.exists():
        return []
    return [t.strip().lower() for t in f.read_text(encoding="utf-8").splitlines() if t.strip() and not t.startswith("#")]


def check_query(*parts: str | None) -> None:
    text = " ".join(p for p in parts if p)
    for rx, what in _ID_PATTERNS:
        if rx.search(text):
            raise ToolError(f"Query refused: it looks like it contains {what}. Search with medical terms only.")
    low = text.lower()
    for t in _deny_terms():
        if t in low:
            raise ToolError("Query refused: it contains a term on the private deny list. Search with medical terms only.")


# ---------------- http ----------------

_last_ncbi = [0.0]
_ncbi_lock = threading.Lock()


def _get(url: str, *, method: str = "GET", body: dict | None = None, ttl: float = 86400, timeout: float = 25) -> bytes:
    key = hashlib.sha256((method + url + json.dumps(body, sort_keys=True)).encode()).hexdigest()[:24]
    f = CACHE / f"{key}.bin"
    if f.exists() and time.time() - f.stat().st_mtime < ttl:
        return f.read_bytes()
    for attempt in range(3):  # retry rate limits and server errors twice, honoring Retry-After
        if "ncbi.nlm.nih.gov" in url:  # NCBI asks for at most 3 requests a second without a key
            with _ncbi_lock:
                wait = 0.36 - (time.time() - _last_ncbi[0])
                if wait > 0:
                    time.sleep(wait)
                _last_ncbi[0] = time.time()
        try:
            with httpx.Client(timeout=timeout, headers={"User-Agent": UA}, follow_redirects=True) as c:
                r = c.post(url, json=body) if method == "POST" else c.get(url)
            if attempt < 2 and (r.status_code == 429 or r.status_code >= 500):
                ra = r.headers.get("retry-after", "")
                time.sleep(min(float(ra), 5) if ra.replace(".", "", 1).isdigit() else 1.0 + 1.5 * attempt)
                continue
            r.raise_for_status()
            break
        except httpx.HTTPError as e:
            raise ToolError(f"{type(e).__name__} from {url.split('?')[0]}: {e}") from None
    CACHE.mkdir(parents=True, exist_ok=True)
    f.write_bytes(r.content)
    return r.content


def _plain(s: str | None) -> str:
    """Titles from Europe PMC and PubMed can carry markup such as <i>NF1</i>; keep the words only."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s or "")).strip()


def _clip(s: str | None, n: int) -> str:
    s = (s or "").strip()
    return s if len(s) <= n else s[: n - 1] + "…"


# ---------------- PubMed ----------------

def _year(y) -> int | None:
    if y in (None, ""):
        return None
    y = int(y)
    if not 1950 <= y <= time.localtime().tm_year:
        raise ToolError("since_year must be a year between 1950 and this year.")
    return y


def search_pubmed(store: SourceStore, query: str, max_results: int = 8, since_year: int | None = None) -> dict:
    check_query(query)
    n = max(1, min(int(max_results or 8), 15))
    params = {"db": "pubmed", "term": query, "retmode": "json", "retmax": n, "sort": "relevance", "tool": "second-look-research"}
    if _year(since_year):
        params.update({"datetype": "pdat", "mindate": str(_year(since_year)), "maxdate": "3000"})
    ids = json.loads(_get(f"{EUTILS}/esearch.fcgi?" + urlencode(params)))
    res = ids.get("esearchresult", {})
    idlist = res.get("idlist", [])
    if not idlist:
        return {"query": query, "total": int(res.get("count", 0)), "results": []}
    summ = json.loads(_get(f"{EUTILS}/esummary.fcgi?" + urlencode(
        {"db": "pubmed", "id": ",".join(idlist), "retmode": "json", "tool": "second-look-research"})))["result"]
    out = []
    for pid in idlist:
        d = summ.get(pid, {})
        out.append({"pmid": pid, "title": _plain(d.get("title")), "journal": d.get("source"), "year": (d.get("pubdate") or "")[:4],
                    "first_author": (d.get("authors") or [{}])[0].get("name"), "types": d.get("pubtype", [])})
    return {"query": query, "total": int(res.get("count", 0)), "results": out,
            "next": "Call get_pubmed_abstracts on the PMIDs worth reading; you can only quote abstracts you fetched."}


def _text(el) -> str:
    return "".join(el.itertext()).strip() if el is not None else ""


def get_pubmed_abstracts(store: SourceStore, pmids: list[str]) -> dict:
    ids = [normalize_id(p).removeprefix("PMID:") for p in (pmids or [])][:8]
    ids = [i for i in ids if i.isdigit()]
    if not ids:
        raise ToolError("Give one to eight numeric PMIDs.")
    root = ET.fromstring(_get(f"{EUTILS}/efetch.fcgi?" + urlencode(
        {"db": "pubmed", "id": ",".join(ids), "retmode": "xml", "tool": "second-look-research"})))
    out = []
    for art in root.iter("PubmedArticle"):
        pmid = _text(art.find(".//PMID"))
        title = _plain(_text(art.find(".//ArticleTitle")))
        parts = []
        for ab in art.findall(".//Abstract/AbstractText"):
            lab = ab.get("Label")
            parts.append(f"{lab}: {_text(ab)}" if lab else _text(ab))
        abstract = "\n".join(parts)
        authors = [f"{_text(a.find('LastName'))} {_text(a.find('Initials'))}".strip() for a in art.findall(".//AuthorList/Author")]
        year = _text(art.find(".//PubDate/Year")) or _text(art.find(".//PubDate/MedlineDate"))[:4]
        journal = _text(art.find(".//Journal/Title"))
        types = [_text(t) for t in art.findall(".//PublicationType")]
        store.add(f"PMID:{pmid}", "pubmed", title, f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/", f"{title}\n{abstract}",
                  {"year": year, "journal": journal, "authors": authors[:6], "types": types})
        out.append({"source_id": f"PMID:{pmid}", "title": title, "year": year, "journal": journal,
                    "first_authors": authors[:3], "types": types, "abstract": abstract or "(no abstract in PubMed)"})
    return {"articles": out}


# ---------------- Europe PMC ----------------

def search_europe_pmc(store: SourceStore, query: str, max_results: int = 8, include_preprints: bool = True,
                      since_year: int | None = None) -> dict:
    check_query(query)
    q = query if include_preprints else f"({query}) NOT SRC:PPR"
    if _year(since_year):
        q = f"({q}) AND PUB_YEAR:[{_year(since_year)} TO 3000]"
    n = max(1, min(int(max_results or 8), 15))
    d = json.loads(_get(f"{EPMC}?" + urlencode({"query": q, "format": "json", "pageSize": n, "resultType": "core"})))
    out = []
    for r in d.get("resultList", {}).get("result", []):
        pmid = r.get("pmid")
        sid = f"PMID:{pmid}" if pmid else f"EPMC:{r.get('source')}:{r.get('id')}"
        abstract = re.sub(r"<[^>]+>", " ", r.get("abstractText") or "")
        abstract = re.sub(r"\s+", " ", abstract).strip()
        preprint = r.get("source") == "PPR"
        url = f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else f"https://europepmc.org/article/{r.get('source')}/{r.get('id')}"
        title = _plain(r.get("title"))
        if abstract:
            store.add(sid, "preprint" if preprint else "article", title, url, f"{title}\n{abstract}",
                      {"year": r.get("pubYear"), "journal": r.get("journalTitle"), "authors": [r.get("authorString", "")[:120]],
                       "types": (r.get("pubTypeList") or {}).get("pubType", []), "preprint": preprint})
        out.append({"source_id": sid, "title": title, "year": r.get("pubYear"), "journal": r.get("journalTitle"),
                    "preprint": preprint, "cited_by": r.get("citedByCount"),
                    "types": (r.get("pubTypeList") or {}).get("pubType", [])[:4],
                    "abstract": _clip(abstract, 1800) or "(no abstract)"})
    return {"query": query, "total": d.get("hitCount", 0), "results": out}


# ---------------- ClinicalTrials.gov ----------------

def search_trials(store: SourceStore, condition: str, term: str | None = None, statuses: list[str] | None = None,
                  country: str | None = None, max_results: int = 10, updated_since: str | None = None) -> dict:
    check_query(condition, term, country)
    if updated_since and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", updated_since):
        raise ToolError("updated_since must look like 2026-06-01.")
    allowed = {"RECRUITING", "NOT_YET_RECRUITING", "ENROLLING_BY_INVITATION", "ACTIVE_NOT_RECRUITING", "COMPLETED", "TERMINATED"}
    st = [s for s in (statuses or ["RECRUITING", "NOT_YET_RECRUITING"]) if s in allowed] or ["RECRUITING"]
    params = {"query.cond": condition, "filter.overallStatus": ",".join(st), "pageSize": max(1, min(int(max_results or 10), 20)),
              "fields": "NCTId,BriefTitle,OverallStatus,Phase,LastUpdatePostDate,Condition,InterventionName,LocationCountry"}
    if term:
        params["query.term"] = term
    if country:
        params["query.locn"] = country
    if updated_since:
        params["filter.advanced"] = f"AREA[LastUpdatePostDate]RANGE[{updated_since},MAX]"
    d = json.loads(_get(f"{CTGOV}?" + urlencode(params), ttl=6 * 3600))
    out = []
    for s in d.get("studies", []):
        p = s.get("protocolSection", {})
        locs = p.get("contactsLocationsModule", {}).get("locations", [])
        out.append({"nct_id": p.get("identificationModule", {}).get("nctId"),
                    "title": p.get("identificationModule", {}).get("briefTitle"),
                    "status": p.get("statusModule", {}).get("overallStatus"),
                    "phases": p.get("designModule", {}).get("phases", []),
                    "last_update": p.get("statusModule", {}).get("lastUpdatePostDateStruct", {}).get("date"),
                    "interventions": [i.get("name") for i in p.get("armsInterventionsModule", {}).get("interventions", [])][:6],
                    "countries": sorted({l.get("country") for l in locs if l.get("country")})[:12]})
    return {"condition": condition, "term": term, "statuses": st, "country": country, "updated_since": updated_since, "results": out,
            "next": "Call get_trial for any trial you discuss; eligibility must be read from its record."}


def get_trial(store: SourceStore, nct_id: str) -> dict:
    nid = normalize_id(nct_id)
    if not re.fullmatch(r"NCT\d{8}", nid):
        raise ToolError("Give an NCT number like NCT01234567.")
    s = json.loads(_get(f"{CTGOV}/{nid}", ttl=6 * 3600))
    p = s.get("protocolSection", {})
    ident, status = p.get("identificationModule", {}), p.get("statusModule", {})
    elig = p.get("eligibilityModule", {})
    desc = p.get("descriptionModule", {})
    cl = p.get("contactsLocationsModule", {})
    locs = [{"facility": l.get("facility"), "city": l.get("city"), "country": l.get("country"), "status": l.get("status")}
            for l in cl.get("locations", [])]
    contacts = [{"name": c.get("name"), "role": c.get("role"), "phone": c.get("phone"), "email": c.get("email")}
                for c in cl.get("centralContacts", [])]
    officials = [{"name": o.get("name"), "role": o.get("role"), "affiliation": o.get("affiliation")} for o in cl.get("overallOfficials", [])]
    rec = {"nct_id": nid, "title": ident.get("briefTitle"), "official_title": ident.get("officialTitle"),
           "status": status.get("overallStatus"), "last_update": status.get("lastUpdatePostDateStruct", {}).get("date"),
           "phases": p.get("designModule", {}).get("phases", []),
           "conditions": p.get("conditionsModule", {}).get("conditions", []),
           "interventions": [i.get("name") for i in p.get("armsInterventionsModule", {}).get("interventions", [])],
           "sponsor": p.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {}).get("name"),
           "min_age": elig.get("minimumAge"), "max_age": elig.get("maximumAge"), "sex": elig.get("sex"),
           "eligibility_criteria": elig.get("eligibilityCriteria", ""), "summary": desc.get("briefSummary", ""),
           "locations": locs, "central_contacts": contacts, "officials": officials,
           "url": f"https://clinicaltrials.gov/study/{nid}"}
    store.add(nid, "trial", rec["title"] or nid, rec["url"],
              "\n".join([rec["title"] or "", rec["official_title"] or "", rec["summary"], rec["eligibility_criteria"]]), rec)
    view = dict(rec)
    view["locations"] = locs[:30]
    view["n_locations"] = len(locs)
    view["summary"] = _clip(rec["summary"], 1500)
    view["source_id"] = nid
    return view


# ---------------- CIViC ----------------

_CIVIC_Q = """query($mp: String, $first: Int) { evidenceItems(molecularProfileName: $mp, status: ACCEPTED, first: $first) {
 totalCount nodes { id name evidenceLevel evidenceType evidenceDirection significance evidenceRating description
 disease { name } therapies { name } molecularProfile { name } source { citationId sourceType citation } } } }"""


def civic_evidence(store: SourceStore, gene: str, disease_contains: str | None = None, max_results: int = 12) -> dict:
    check_query(gene, disease_contains)
    if not re.fullmatch(r"[A-Za-z0-9-]{2,15}", gene or ""):
        raise ToolError("Give a gene symbol such as NF1.")
    d = json.loads(_get(CIVIC, method="POST", body={"query": _CIVIC_Q, "variables": {"mp": gene.upper(), "first": 100}}))
    if d.get("errors"):
        raise ToolError(f"CIViC: {d['errors'][0].get('message')}")
    nodes = d["data"]["evidenceItems"]["nodes"]
    nodes = [n for n in nodes if re.search(rf"\b{re.escape(gene.upper())}\b", n["molecularProfile"]["name"].upper())]
    diseases = sorted({n["disease"]["name"] for n in nodes if n.get("disease")})
    if disease_contains:
        nodes = [n for n in nodes if n.get("disease") and disease_contains.lower() in n["disease"]["name"].lower()]
    nodes.sort(key=lambda n: ("ABCDE".find(n.get("evidenceLevel") or "E"), -(n.get("evidenceRating") or 0)))
    out = []
    for n in nodes[: max(1, min(int(max_results or 12), 25))]:
        sid = f"CIVIC:{n['name']}"
        src = n.get("source") or {}
        cite = f"{src.get('citation')} (PMID {src.get('citationId')})" if src.get("sourceType") == "PUBMED" else src.get("citation")
        store.add(sid, "civic", f"CIViC {n['name']}: {n['molecularProfile']['name']} in {(n.get('disease') or {}).get('name')}",
                  f"https://civicdb.org/evidence/{n['id']}/summary", n.get("description") or "",
                  {"level": n.get("evidenceLevel"), "type": n.get("evidenceType"), "citation": cite})
        out.append({"source_id": sid, "molecular_profile": n["molecularProfile"]["name"],
                    "disease": (n.get("disease") or {}).get("name"), "therapies": [t["name"] for t in n.get("therapies", [])],
                    "level": n.get("evidenceLevel"), "type": n.get("evidenceType"), "direction": n.get("evidenceDirection"),
                    "significance": n.get("significance"), "rating": n.get("evidenceRating"), "citation": cite,
                    "description": _clip(n.get("description"), 900)})
    return {"gene": gene.upper(), "diseases_with_evidence": diseases, "filter": disease_contains, "results": out,
            "note": "CIViC levels: A validated, B clinical, C case study, D preclinical, E inferential."}


# ---------------- Open Targets ----------------

_OT_Q = """query($id: String!) { target(ensemblId: $id) { approvedSymbol approvedName
 tractability { label modality value }
 drugAndClinicalCandidates { count rows { maxClinicalStage drug { name mechanismsOfAction { rows { mechanismOfAction } } }
 diseases { disease { name } } } } } }"""


def open_targets_target(store: SourceStore, gene: str) -> dict:
    check_query(gene)
    s = json.loads(_get(OT, method="POST", body={"query": "query($q: String!) { search(queryString: $q, entityNames: [\"target\"]) { hits { id name } } }",
                                                 "variables": {"q": gene}}))
    hits = [h for h in s["data"]["search"]["hits"] if h["name"].upper() == gene.upper()]
    if not hits:
        raise ToolError(f"Open Targets has no target named {gene}.")
    ens = hits[0]["id"]
    d = json.loads(_get(OT, method="POST", body={"query": _OT_Q, "variables": {"id": ens}}))
    if d.get("errors"):
        raise ToolError(f"Open Targets: {d['errors'][0].get('message')}")
    t = d["data"]["target"]
    tract = [f"{x['label']} ({x['modality']})" for x in t.get("tractability", []) if x.get("value")]
    rows = (t.get("drugAndClinicalCandidates") or {}).get("rows", [])
    drugs = [{"drug": r["drug"]["name"], "max_stage": r.get("maxClinicalStage"),
              "mechanism": ((r["drug"].get("mechanismsOfAction") or {}).get("rows") or [{}])[0].get("mechanismOfAction"),
              "diseases": [x["disease"]["name"] for x in (r.get("diseases") or [])][:4]} for r in rows[:20]]
    text = (f"{t['approvedSymbol']} ({t['approvedName']}). Tractability flags: {', '.join(tract) or 'none'}. "
            f"Drugs or candidates acting on this target: "
            + "; ".join(f"{x['drug']} ({x['max_stage']}; {x['mechanism']}) for {', '.join(x['diseases'])}" for x in drugs))
    sid = f"OT:{t['approvedSymbol']}"
    store.add(sid, "opentargets", f"Open Targets: {t['approvedSymbol']}", f"https://platform.opentargets.org/target/{ens}", text, {})
    return {"source_id": sid, "symbol": t["approvedSymbol"], "name": t["approvedName"], "ensembl": ens,
            "tractability_true": tract, "drugs_on_target": drugs, "n_drug_rows": (t.get("drugAndClinicalCandidates") or {}).get("count"),
            "note": "Drugs listed act on this protein directly. A lost tumor suppressor (such as NF1) is usually approached through its pathway, not the protein."}


# ---------------- registry for the agent ----------------

def _schema(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


TOOLS = {
    "search_pubmed": (search_pubmed, "Search PubMed. Returns PMIDs, titles, years and publication types, not abstracts. Use MeSH-style medical terms only.",
                      _schema({"query": {"type": "string"}, "max_results": {"type": "integer"}, "since_year": {"type": "integer"}}, ["query"])),
    "get_pubmed_abstracts": (get_pubmed_abstracts, "Fetch full PubMed abstracts for up to 8 PMIDs. Only text fetched here or by search_europe_pmc can be quoted.",
                             _schema({"pmids": {"type": "array", "items": {"type": "string"}}}, ["pmids"])),
    "search_europe_pmc": (search_europe_pmc, "Search Europe PMC (journals and preprints), returning abstracts. Preprints are flagged and are not peer reviewed.",
                          _schema({"query": {"type": "string"}, "max_results": {"type": "integer"}, "include_preprints": {"type": "boolean"},
                                   "since_year": {"type": "integer"}}, ["query"])),
    "search_trials": (search_trials, "Search ClinicalTrials.gov. condition e.g. 'glioblastoma'; term narrows (e.g. 'NF1', 'MEK inhibitor', 'newly diagnosed'); statuses from RECRUITING, NOT_YET_RECRUITING, ENROLLING_BY_INVITATION, ACTIVE_NOT_RECRUITING, COMPLETED, TERMINATED; country optional; updated_since (YYYY-MM-DD) finds recently updated records.",
                      _schema({"condition": {"type": "string"}, "term": {"type": "string"}, "statuses": {"type": "array", "items": {"type": "string"}},
                               "country": {"type": "string"}, "max_results": {"type": "integer"},
                               "updated_since": {"type": "string", "description": "YYYY-MM-DD: only records updated since"}}, ["condition"])),
    "get_trial": (get_trial, "Fetch one ClinicalTrials.gov record: status, last update, eligibility criteria text, sites, official contacts.",
                  _schema({"nct_id": {"type": "string"}}, ["nct_id"])),
    "civic_evidence": (civic_evidence, "CIViC curated clinical evidence for a gene's variants (levels A-E). Also lists which diseases the evidence is in; check disease match before applying it.",
                       _schema({"gene": {"type": "string"}, "disease_contains": {"type": "string"}, "max_results": {"type": "integer"}}, ["gene"])),
    "open_targets_target": (open_targets_target, "Open Targets: a gene's tractability flags and drugs or clinical candidates acting on it.",
                            _schema({"gene": {"type": "string"}}, ["gene"])),
}

SOURCE_LABEL = {"search_pubmed": "PubMed", "get_pubmed_abstracts": "PubMed", "search_europe_pmc": "Europe PMC",
                "search_trials": "ClinicalTrials.gov", "get_trial": "ClinicalTrials.gov", "civic_evidence": "CIViC",
                "open_targets_target": "Open Targets"}


def tool_defs() -> list[dict]:
    return [{"name": n, "description": d, "input_schema": s} for n, (_, d, s) in TOOLS.items()]


def run_tool(store: SourceStore, name: str, args: dict) -> dict:
    if name not in TOOLS:
        raise ToolError(f"No tool named {name}.")
    fn, _, schema = TOOLS[name]
    if not isinstance(args, dict):
        raise ToolError("Tool input must be an object.")
    missing = [k for k in schema["required"] if k not in args]
    extra = [k for k in args if k not in schema["properties"]]
    if missing or extra:
        raise ToolError(f"Bad input: missing {missing}, unexpected {extra}.")
    return fn(store, **args)
