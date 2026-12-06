"""Fetch gene and canonical-transcript coordinates (GRCh38) from the Ensembl REST API.

Only gene symbols are sent. The output is public annotation for scripts/john_check.py, which itself never
touches the network.

    python -I scripts/fetch_genes.py ALDOB TTN TNXB CYP21A2 C4A C4B TNXA CYP21A1P --out data/annotation/genes.json
"""
from __future__ import annotations

import argparse
import json
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

API = "https://rest.ensembl.org"


def _get(path: str):
    req = urllib.request.Request(API + path, headers={"Content-Type": "application/json"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (400, 404):
                return None
            if e.code != 429 and e.code < 500:
                raise
        except urllib.error.URLError:
            pass
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Ensembl request failed after retries: {path}")


def gene_entry(d: dict) -> dict:
    """One gene from a /lookup/symbol?expand=1 response. Exons come in transcript order, numbered from 1."""
    entry = {
        "gene_id": d["id"],
        "chrom": "chr" + str(d["seq_region_name"]),
        "start": int(d["start"]),
        "end": int(d["end"]),
        "strand": int(d["strand"]),
        "biotype": d.get("biotype"),
        "assembly": d.get("assembly_name"),
    }
    canon = next((t for t in d.get("Transcript") or [] if t.get("is_canonical")), None)
    if canon:
        exons = sorted(([int(e["start"]), int(e["end"])] for e in canon.get("Exon") or []),
                       reverse=entry["strand"] < 0)
        entry["transcript"] = canon["id"]
        entry["exons"] = [[i + 1, s, e] for i, (s, e) in enumerate(exons)]
        tl = canon.get("Translation")
        if tl:
            entry["cds"] = [int(tl["start"]), int(tl["end"])]
    return entry


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("symbols", nargs="+")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    info = _get("/info/data") or {}
    genes, missing = {}, []
    for sym in a.symbols:
        d = _get(f"/lookup/symbol/homo_sapiens/{sym}?expand=1")
        if not d or str(d.get("seq_region_name")) not in {str(i) for i in range(1, 23)} | {"X", "Y", "MT"}:
            missing.append(sym)
            continue
        genes[sym] = gene_entry(d)
    out = {
        "source": f"Ensembl REST /lookup/symbol, release {info.get('releases', ['?'])[0]}",
        "fetched": date.today().isoformat(),
        "missing": missing,
        "genes": genes,
    }
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(f"{len(genes)} genes written to {a.out}; not found: {missing or 'none'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
