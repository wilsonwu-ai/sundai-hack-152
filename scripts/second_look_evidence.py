"""Evidence anchor for Second Look: fetch each source and check every quote against it, in code.

    python -I scripts/second_look_evidence.py fetch 15758009 29260225 ...   # cache PubMed records (title, authors, abstract)
    python -I scripts/second_look_evidence.py grep 29260225 "survival|20.9"  # print abstract sentences that match
    python -I scripts/second_look_evidence.py check docs/second-look/data/evidence.json [--write]

A quote passes when, after normalizing case, whitespace, dashes and quote marks, it appears verbatim in the source
text: the PubMed abstract for rows with a PMID, otherwise the page at `url` (HTML stripped, PDFs via pdftotext,
ClinicalTrials.gov through its public API). A PMID also has to match the citation's first author and year, which
catches a wrong PMID that happens to hold a similar sentence. Only PMIDs and public URLs leave this machine.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import re
import subprocess
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache" / "second-look"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"


def _get(url: str, timeout: int = 40) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def normalize(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    s = s.replace("·", ".")  # Lancet abstracts print decimals with a middle dot
    s = s.replace("≤", "<=").replace("≥", ">=")
    s = re.sub(r"[‐-―−]", "-", s)
    s = re.sub(r"[‘’‚‛`]", "'", s)
    s = re.sub(r"[“”„\"]", "", s)
    s = s.lower()
    s = re.sub(r"[^a-z0-9%.<>=+/'-]+", " ", s)
    s = re.sub(r"\s*([./%-])\s*", r"\1", s)
    return re.sub(r"\s+", " ", s).strip(" .")


# ---------- PubMed ----------

def fetch_pubmed(pmids: list[str]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    todo = []
    for p in pmids:
        f = CACHE / "pubmed" / f"{p}.json"
        if f.exists():
            out[p] = json.loads(f.read_text())
        else:
            todo.append(p)
    for i in range(0, len(todo), 40):
        chunk = todo[i:i + 40]
        q = urllib.parse.urlencode({"db": "pubmed", "id": ",".join(chunk), "retmode": "xml", "tool": "second-look-check"})
        root = ET.fromstring(_get(f"{EUTILS}?{q}"))
        for art in root.iter("PubmedArticle"):
            pmid = art.findtext(".//MedlineCitation/PMID")
            title = "".join(art.find(".//ArticleTitle").itertext()) if art.find(".//ArticleTitle") is not None else ""
            parts = []
            for a in art.findall(".//Abstract/AbstractText"):
                txt = "".join(a.itertext()).strip()
                label = a.get("Label")
                parts.append(f"{label}: {txt}" if label else txt)
            first = art.find(".//AuthorList/Author")
            last = first.findtext("LastName") if first is not None else (first.findtext("CollectiveName") if first is not None else "")
            year = art.findtext(".//JournalIssue/PubDate/Year") or (art.findtext(".//JournalIssue/PubDate/MedlineDate") or "")[:4]
            journal = art.findtext(".//Journal/ISOAbbreviation") or ""
            rec = {"pmid": pmid, "title": title, "first_author": last or "", "year": year, "journal": journal, "abstract": " ".join(parts)}
            (CACHE / "pubmed").mkdir(parents=True, exist_ok=True)
            (CACHE / "pubmed" / f"{pmid}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1))
            out[pmid] = rec
        time.sleep(0.4)
    return out


# ---------- Web pages ----------

def _strip_html(b: bytes) -> str:
    s = b.decode("utf-8", "replace")
    s = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    return html.unescape(s)


def fetch_url(url: str) -> str:
    key = hashlib.sha256(url.encode()).hexdigest()[:20]
    f = CACHE / "web" / f"{key}.txt"
    if f.exists():
        return f.read_text()
    m = re.search(r"clinicaltrials\.gov/(?:study|ct2/show)/(NCT\d{8})", url)
    if m:
        data = json.loads(_get(f"https://clinicaltrials.gov/api/v2/studies/{m.group(1)}"))
        text = json.dumps(data, ensure_ascii=False)
        text = text.replace("\\n", " ").replace('\\"', '"')
    else:
        b = _get(url)
        if b[:5] == b"%PDF-":
            tmp = CACHE / "web" / f"{key}.pdf"
            tmp.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_bytes(b)
            text = subprocess.run(["pdftotext", "-q", str(tmp), "-"], capture_output=True, text=True).stdout
        else:
            text = _strip_html(b)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)
    return text


# ---------- Checking ----------

def _surname(cite: str) -> str:
    m = re.match(r"\s*([A-Z][A-Za-z'\-]+)", cite or "")
    return m.group(1).lower() if m else ""


def check_rows(rows: list[dict]) -> list[dict]:
    pmids = sorted({r["source"]["pmid"] for r in rows if r.get("source", {}).get("pmid")})
    recs = fetch_pubmed(pmids) if pmids else {}
    today = dt.date.today().isoformat()
    for r in rows:
        src = r.get("source", {})
        if src.get("checked_in") == "browser":
            # PMC and NCBI Bookshelf answer scripted fetches with a reCAPTCHA. These quotes were matched
            # against the page text in a browser with normalize(); the recorded result is kept as written.
            r["check"] = r.get("check") or {"quote": False, "meta": None, "how": "browser check missing", "on": today}
            continue
        res = {"quote": False, "meta": None, "how": "", "on": today}
        try:
            if src.get("pmid"):
                rec = recs.get(src["pmid"])
                if not rec:
                    res["how"] = "PMID not found"
                else:
                    text = rec["title"] + " " + rec["abstract"]
                    res["quote"] = normalize(r["quote"]) in normalize(text)
                    sur, yr = rec["first_author"].lower(), rec["year"]
                    cite = (src.get("cite") or "").lower()
                    res["meta"] = bool(sur) and sur.split()[0] in cite and (not yr or yr in cite)
                    res["how"] = f"PubMed abstract {src['pmid']} ({rec['first_author']} {rec['year']}, {rec['journal']})"
            elif src.get("url"):
                text = fetch_url(src["url"])
                res["quote"] = normalize(r["quote"]) in normalize(text)
                res["how"] = "page text: " + src["url"]
            else:
                res["how"] = "no source"
        except Exception as e:  # network or parse failure: the row stays unchecked
            res["how"] = f"fetch failed: {type(e).__name__}"
        r["check"] = res
    return rows


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    cmd = argv[0]
    if cmd == "fetch":
        recs = fetch_pubmed(argv[1:])
        for p in argv[1:]:
            rec = recs.get(p)
            print(p, "MISSING" if not rec else f"{rec['first_author']} {rec['year']} {rec['journal']} | {rec['title'][:90]} | abstract {len(rec['abstract'])} chars")
        return 0
    if cmd == "grep":
        rec = fetch_pubmed([argv[1]]).get(argv[1])
        if not rec:
            print("missing")
            return 1
        pat = re.compile(argv[2], re.I)
        for s in re.split(r"(?<=[.;])\s+", rec["title"] + ". " + rec["abstract"]):
            if pat.search(s):
                print("-", s.strip())
        return 0
    if cmd == "url":
        t = fetch_url(argv[1])
        pat = re.compile(argv[2], re.I) if len(argv) > 2 else None
        for s in re.split(r"(?<=[.;])\s+", re.sub(r"\s+", " ", t)):
            if pat is None or pat.search(s):
                print("-", s.strip()[:400])
        return 0
    if cmd == "check":
        path = Path(argv[1])
        data = json.loads(path.read_text())
        rows = check_rows(data["rows"])
        bad = [r for r in rows if not r["check"]["quote"] or r["check"]["meta"] is False]
        for r in rows:
            c = r["check"]
            flag = "ok " if c["quote"] and c["meta"] is not False else "BAD"
            print(f"{flag} {r['id']:<44} quote={c['quote']!s:<5} meta={c['meta']!s:<5} {c['how'][:90]}")
        print(f"{len(rows) - len(bad)}/{len(rows)} rows pass")
        if "--write" in argv:
            path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
        return 0 if not bad else 1
    print("unknown command", cmd)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
