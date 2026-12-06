#!/usr/bin/env python3
"""consensus_cli: search the Consensus paper index from the command line (stdlib only).

The key is read from the CONSENSUS_API_KEY environment variable or from ~/.config/consensus/api_key
(create one at https://consensus.app/api-mcp/). It is sent only to api.consensus.app and never printed.

  python3 scripts/consensus_cli.py search "tumor treating fields newly diagnosed glioblastoma" --n 5 --medical
  python3 scripts/consensus_cli.py search "..." --json            # raw JSON results
  python3 scripts/consensus_cli.py batch questions.json --out docs/md/data/consensus.json

A batch file is {"items": [{"id", "question", "query", "when": {"field": ["value", ...]}}]}. The output keeps only
paper metadata and Consensus's one-line takeaway per paper: no abstracts, and nothing about any patient.
Only the query text leaves this machine.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

API = "https://api.consensus.app/v1/search"
KEY_FILE = Path.home() / ".config" / "consensus" / "api_key"


def api_key():
    key = os.environ.get("CONSENSUS_API_KEY", "").strip()
    if not key and KEY_FILE.exists():
        key = KEY_FILE.read_text(encoding="utf-8").strip()
    if not key:
        sys.exit("No Consensus API key: set CONSENSUS_API_KEY or write it to ~/.config/consensus/api_key")
    return key


def search(query, n=5, medical=True, human=True, year_min=None, exclude_preprints=True):
    params = {"query": query, "page_size": n}
    if medical:
        params["medical_mode"] = "true"
    if human:
        params["human"] = "true"
    if exclude_preprints:
        params["exclude_preprints"] = "true"
    if year_min:
        params["year_min"] = year_min
    req = urllib.request.Request(f"{API}?{urllib.parse.urlencode(params)}", headers={"x-api-key": api_key(), "accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:300]
        sys.exit(f"Consensus API error {e.code}: {body}")


def slim(paper):
    """Keep only what a reader needs to find and judge the paper."""
    keep = {
        "title": paper.get("title") or "",
        "year": paper.get("publish_year"),
        "journal": paper.get("journal_name") or "",
        "url": paper.get("url") or (f"https://doi.org/{paper['doi']}" if paper.get("doi") else ""),
        "doi": paper.get("doi") or "",
        "takeaway": paper.get("takeaway") or "",
        "study_type": paper.get("study_type") or "",
        "sample_size": paper.get("sample_size"),
        "citations": paper.get("citation_count"),
    }
    return {k: v for k, v in keep.items() if v not in (None, "")}


def show(results):
    for i, p in enumerate(results, 1):
        bits = [str(p.get("year", "")), p.get("journal", ""), p.get("study_type", "")]
        if p.get("sample_size"):
            bits.append(f"n={p['sample_size']}")
        if p.get("citations") is not None:
            bits.append(f"{p['citations']} citations")
        print(f"{i}. {p.get('title', '')}")
        print(f"   {' | '.join(b for b in bits if b)}")
        if p.get("takeaway"):
            print(f"   Takeaway (Consensus): {p['takeaway']}")
        if p.get("url"):
            print(f"   {p['url']}")


def main():
    ap = argparse.ArgumentParser(description="Search Consensus from the command line.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search", help="one query")
    s.add_argument("query")
    s.add_argument("--n", type=int, default=5)
    s.add_argument("--medical", action="store_true", help="top medical journals and guidelines only")
    s.add_argument("--year-min", type=int)
    s.add_argument("--json", action="store_true")
    b = sub.add_parser("batch", help="many queries into one JSON file")
    b.add_argument("file")
    b.add_argument("--out", required=True)
    b.add_argument("--n", type=int, default=3)
    args = ap.parse_args()

    if args.cmd == "search":
        data = search(args.query, n=args.n, medical=args.medical, year_min=args.year_min)
        results = [slim(p) for p in data.get("results", [])]
        print(json.dumps(results, indent=2, ensure_ascii=False)) if args.json else show(results)
        return

    spec = json.loads(Path(args.file).read_text(encoding="utf-8"))
    out = {"version": 1, "retrieved": date.today().isoformat(), "source": "Consensus search API (api.consensus.app/v1/search), medical mode, human studies, peer reviewed", "items": []}
    for i, item in enumerate(spec["items"]):
        if i:
            time.sleep(1.2)
        data = search(item["query"], n=args.n, medical=True)
        papers = [slim(p) for p in data.get("results", [])][: args.n]
        out["items"].append({"id": item["id"], "question": item["question"], "query": item["query"], "when": item.get("when", {}), "papers": papers})
        print(f"{item['id']}: {len(papers)} papers", file=sys.stderr)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {args.out}: {len(out['items'])} questions", file=sys.stderr)


if __name__ == "__main__":
    main()
