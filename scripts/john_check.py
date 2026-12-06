#!/usr/bin/env python3
"""Re-test candidate genes in a phased, assembly-based genome (written for John's case, Sundai Hack 152).

For each gene it reports the small variants inside it with their consequence on each copy (from the
bcftools/csq annotation that ships with the data), whether each call sits in the assembly's confident regions,
ClinVar's classification for the exact allele (from a local ClinVar VCF), the structural variants that touch it,
and whether both copies of the gene carry a damaging change, which is what a recessive disorder needs. When TNXB
is tested it also reads the RCCX region (C4, CYP21, TNX) for module deletions, such as the one that fuses TNXA to
TNXB.

Findings are hypotheses with their evidence, not a diagnosis. Runs offline on local files, standard library only.
Gene coordinates come from scripts/fetch_genes.py.

    python -I scripts/john_check.py --csq john.csq.vcf.gz --bed john.dip.bed --sv-assembly john.sv50.vcf.gz \\
        --sv-reads hifi=hifi.sniffles.vcf.gz --sv-reads ont=ont.sniffles.vcf.gz --clinvar clinvar.vcf.gz \\
        --annotation genes.json --genes ALDOB,TTN,TNXB --out out/john-check-1
"""
from __future__ import annotations

import argparse
import bisect
import gzip
import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

HIGH = {"stop_gained", "frameshift", "splice_acceptor", "splice_donor", "start_lost", "stop_lost"}
MODERATE = {"missense", "inframe_deletion", "inframe_insertion", "inframe_altering", "feature_elongation"}
RANK = {"none": 0, "low": 1, "moderate": 2, "high": 3}
RCCX = ("C4A", "CYP21A1P", "TNXA", "C4B", "CYP21A2", "TNXB")
MODULE_SV_MIN = 20_000  # an RCCX module is about 26 to 33 kb
SHIFT_WINDOW = 60  # bp searched for the same indel written at another position


# ----------------------------------------------------------------------------- reading


def open_text(path):
    p = str(path)
    if p.endswith((".gz", ".bgz")):
        return gzip.open(p, "rt", encoding="utf-8", errors="replace")
    return open(p, encoding="utf-8", errors="replace")


def parse_info(s: str) -> dict:
    out = {}
    if s in ("", "."):
        return out
    for kv in s.split(";"):
        k, sep, v = kv.partition("=")
        out[k] = v if sep else True
    return out


def parse_gt(gt: str):
    """'0|1' -> ([0, 1], True); '.|1' -> ([None, 1], True); '0/1' -> ([0, 1], False)."""
    alleles = [None if a in ("", ".") else int(a) for a in re.split(r"[|/]", gt or ".")]
    return alleles, "|" in (gt or "")


def sample_fields(f: list) -> dict:
    return dict(zip(f[8].split(":"), f[9].split(":"))) if len(f) >= 10 else {}


def strip_version(tx: str | None) -> str:
    return (tx or "").split(".")[0]


def iter_vcf(path, windows: dict, end_of=None):
    """Yield (fields, pos, end) for records that overlap a window. windows: chrom -> [(start, end)], 1-based."""
    with open_text(path) as fh:
        for line in fh:
            if line.startswith("#"):
                continue
            chrom = line.split("\t", 1)[0]
            wins = windows.get(chrom)
            if not wins:
                continue
            f = line.rstrip("\n").split("\t")
            pos = int(f[1])
            end = end_of(f, pos) if end_of else pos + max(len(f[3]), 1) - 1
            if any(s <= end and pos <= e for s, e in wins):
                yield f, pos, end


class Gene:
    def __init__(self, symbol: str, d: dict):
        self.symbol = symbol
        self.chrom, self.start, self.end, self.strand = d["chrom"], int(d["start"]), int(d["end"]), int(d["strand"])
        self.transcript = d.get("transcript")
        self.exons = [tuple(int(x) for x in e) for e in d.get("exons") or []]  # (number, start, end)
        self.cds = tuple(int(x) for x in d["cds"]) if d.get("cds") else None

    def coding_exons(self):
        if not self.cds:
            return []
        cs, ce = self.cds
        return [(n, max(s, cs), min(e, ce)) for n, s, e in self.exons if max(s, cs) <= min(e, ce)]

    def exon_at(self, pos: int):
        return next((n for n, s, e in self.exons if s <= pos <= e), None)

    def exons_hit(self, start: int, end: int, coding: bool = False):
        return [n for n, s, e in (self.coding_exons() if coding else self.exons) if s <= end and start <= e]

    def overlaps(self, start: int, end: int, flank: int = 0) -> bool:
        return start <= self.end + flank and self.start - flank <= end


def load_annotation(path):
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    return {s: Gene(s, g) for s, g in d["genes"].items()}, d.get("source", "unknown")


class Regions:
    """Confident regions from a BED file (0-based, half-open), merged."""

    def __init__(self, path):
        raw = defaultdict(list)
        with open_text(path) as fh:
            for line in fh:
                if not line.strip() or line.startswith(("#", "track", "browser")):
                    continue
                c, s, e = line.split("\t")[:3]
                raw[c].append((int(s), int(e)))
        self.iv = {}
        for c, v in raw.items():
            merged = []
            for s, e in sorted(v):
                if merged and s <= merged[-1][1]:
                    merged[-1] = (merged[-1][0], max(merged[-1][1], e))
                else:
                    merged.append((s, e))
            self.iv[c] = merged
        self.starts = {c: [s for s, _ in v] for c, v in self.iv.items()}

    def contains(self, chrom: str, start: int, end: int) -> bool:
        """Whether 1-based inclusive [start, end] lies inside one region."""
        v = self.iv.get(chrom)
        if not v:
            return False
        i = bisect.bisect_right(self.starts[chrom], start - 1) - 1
        return i >= 0 and v[i][0] <= start - 1 and end <= v[i][1]

    def covered(self, chrom: str, start: int, end: int) -> int:
        """Bases of 1-based inclusive [start, end] inside regions."""
        v = self.iv.get(chrom, [])
        a, b = start - 1, end
        i = max(bisect.bisect_right(self.starts.get(chrom, []), a) - 1, 0)
        n = 0
        while i < len(v) and v[i][0] < b:
            n += max(0, min(v[i][1], b) - max(v[i][0], a))
            i += 1
        return n


# ----------------------------------------------------------------------------- ClinVar


def plp(sig: str) -> bool:
    s = sig.lower()
    return "pathogenic" in s and not s.startswith("conflicting") and "benign" not in s and "uncertain" not in s


def benign(sig: str) -> bool:
    return sig.lower().startswith(("benign", "likely_benign"))


def uncertain_sig(sig: str) -> bool:
    s = sig.lower()
    return "uncertain" in s or s.startswith("conflicting")


def stars(status: str) -> int:
    s = status.lower()
    if "practice_guideline" in s:
        return 4
    if "expert_panel" in s:
        return 3
    if "multiple_submitters" in s and "no_conflicts" in s:
        return 2
    return 1 if "criteria_provided" in s else 0


def conditions(clndn: str) -> list:
    out = [c.replace("_", " ") for c in clndn.split("|") if c]
    return [c for c in out if c.lower() not in ("not provided", "not specified")]


def load_clinvar(path, windows: dict):
    """Records inside the windows: exact-allele index, per-chromosome indel lists, P/LP list, file date."""
    exact, indels, plp_records, meta = {}, defaultdict(list), [], {}
    with open_text(path) as fh:
        for line in fh:
            if line.startswith("##"):
                if line.startswith("##fileDate="):
                    meta["fileDate"] = line.strip().split("=", 1)[1]
                continue
            if line.startswith("#"):
                continue
            c = line.split("\t", 1)[0]
            chrom = c if c.startswith("chr") else "chr" + c
            wins = windows.get(chrom)
            if not wins:
                continue
            f = line.rstrip("\n").split("\t")
            pos, ref = int(f[1]), f[3]
            end = pos + len(ref) - 1
            if not any(s <= end and pos <= e for s, e in wins):
                continue
            info = parse_info(f[7])
            base = {
                "id": f[2], "chrom": chrom, "pos": pos, "end": end, "ref": ref,
                "sig": str(info.get("CLNSIG", "")), "status": str(info.get("CLNREVSTAT", "")),
                "conditions": conditions(str(info.get("CLNDN", ""))), "type": str(info.get("CLNVC", "")),
                "freq": {k: info[k] for k in ("AF_EXAC", "AF_TGP", "AF_ESP") if k in info},
            }
            base["stars"] = stars(base["status"])
            for alt in f[4].split(","):
                if alt in (".", "*"):
                    continue
                r = dict(base, alt=alt)
                exact[(chrom, pos, ref, alt)] = r
                if len(ref) != len(alt):
                    indels[chrom].append(r)
                if plp(r["sig"]):
                    plp_records.append(r)
    index = {c: [r["pos"] for r in v] for c, v in indels.items()}
    return {"exact": exact, "indels": indels, "indel_pos": index, "plp": plp_records, "meta": meta}


def trim(pos: int, ref: str, alt: str):
    """Drop shared trailing then leading bases, keeping one, as a normaliser would without a reference."""
    while len(ref) > 1 and len(alt) > 1 and ref[-1] == alt[-1]:
        ref, alt = ref[:-1], alt[:-1]
    while len(ref) > 1 and len(alt) > 1 and ref[0] == alt[0]:
        ref, alt, pos = ref[1:], alt[1:], pos + 1
    return pos, ref, alt


def indel_signature(pos: int, ref: str, alt: str):
    pos, ref, alt = trim(pos, ref, alt)
    if len(ref) == 1 and len(alt) > 1 and ref[0] == alt[0]:
        return "ins", pos, alt[1:]
    if len(alt) == 1 and len(ref) > 1 and ref[0] == alt[0]:
        return "del", pos, ref[1:]
    return None


def same_shifted_indel(a, b, window: int = SHIFT_WINDOW) -> bool:
    """Two indels that delete or insert the same sequence up to rotation, close together: the same event written
    at different places in a repeat. Without the reference sequence this is a strong hint, not a proof."""
    if not a or not b or a[0] != b[0] or len(a[2]) != len(b[2]) or abs(a[1] - b[1]) > window:
        return False
    s = a[2]
    return any(s[i:] + s[:i] == b[2] for i in range(len(s)))


def match_clinvar(cv: dict, chrom: str, pos: int, ref: str, alt: str):
    r = cv["exact"].get((chrom, pos, ref, alt))
    if r:
        return r, "exact"
    t = trim(pos, ref, alt)
    if t != (pos, ref, alt):
        r = cv["exact"].get((chrom,) + t)
        if r:
            return r, "exact after trimming"
    if len(ref) == len(alt) > 1:
        for i, (a, b) in enumerate(zip(ref, alt)):
            if a != b and (r := cv["exact"].get((chrom, pos + i, a, b))):
                return r, "one base of a multi-base change"
    sig = indel_signature(pos, ref, alt)
    if sig:
        lst, ps = cv["indels"].get(chrom, []), cv["indel_pos"].get(chrom, [])
        lo, hi = bisect.bisect_left(ps, pos - SHIFT_WINDOW), bisect.bisect_right(ps, pos + SHIFT_WINDOW)
        for r in lst[lo:hi]:
            if same_shifted_indel(sig, indel_signature(r["pos"], r["ref"], r["alt"])):
                return r, "same indel at a shifted position"
    return None, None


# ----------------------------------------------------------------------------- small variants


def impact_of(term: str) -> str:
    return "high" if term in HIGH else "moderate" if term in MODERATE else "low"


def bcsq_entries(info: dict) -> list:
    raw = info.get("BCSQ")
    if not raw or raw is True:
        return []
    out = []
    for e in raw.split(","):
        if e.startswith("@"):  # the codon is shared with the variant at this position; consequence reported there
            out.append({"consequence": "shared codon", "ref_pos": e[1:], "gene": None, "transcript": "",
                        "aa": "", "dna": "", "impact": "none"})
            continue
        p = e.split("|")
        c = p[0]
        impact = "none" if c.startswith("*") else max((impact_of(t) for t in c.split("&")), key=RANK.get)
        out.append({"consequence": c, "gene": p[1] if len(p) > 1 else "", "transcript": p[2] if len(p) > 2 else "",
                     "aa": p[5] if len(p) > 5 else "", "dna": p[6] if len(p) > 6 else "", "impact": impact})
    return out


def entry_copies(i: int, entry: dict, mask: int, alleles: list, alts: list):
    """Copies (1, 2) carrying consequence i. FORMAT/BCSQ interleaves the haplotypes: bit 2i is the first copy,
    bit 2i+1 the second. A mask indexes a limited number of consequences, and every listed consequence applies
    to at least one copy, so an entry with no bit set is assigned from the genotype instead."""
    copies = [h for h in (1, 2) if mask >> (2 * i + h - 1) & 1]
    if copies:
        return copies, "bitmask"
    m = re.match(r"^\d+([A-Za-z]+)>([A-Za-z]+)$", entry.get("dna") or "")
    k = alts.index(m.group(2)) + 1 if m and m.group(2) in alts else None
    return [h for h, a in zip((1, 2), alleles) if a not in (None, 0) and (k is None or a == k)], "genotype"


def headline(entries: list, canonical: str | None):
    """The worst consequence on the canonical transcript, else the worst on any transcript of the gene.
    The flag is None when no entry names a transcript (gene-level consequences such as intron)."""
    if not entries:
        return None, False
    worst = lambda pool: max(pool, key=lambda e: RANK[e["impact"]])  # noqa: E731
    if not any(e["transcript"] for e in entries):
        return worst(entries), None
    canon = [e for e in entries if strip_version(e["transcript"]) == strip_version(canonical)]
    return worst(canon or entries), bool(canon)


def protein(aa: str) -> str:
    m = re.match(r"^(\d+)([A-Z*]+)>(\d+)([A-Z*]+)$", aa or "")
    if m:
        return f"p.{m.group(2)}{m.group(1)}{m.group(4)}"
    m = re.match(r"^(\d+)([A-Z*]+)$", aa or "")
    return f"p.{m.group(2)}{m.group(1)}=" if m else (aa or "")


def classify(call: dict):
    sig = (call.get("clinvar") or {}).get("sig", "")
    if plp(sig):
        return "damaging", "ClinVar " + sig.replace("_", " ")
    if benign(sig):
        return "benign", "ClinVar " + sig.replace("_", " ")
    if call["impact"] == "high" and call["canonical"]:
        return "damaging", call["consequence"]
    if call["impact"] == "high":
        return "uncertain", call["consequence"] + " on a non-canonical transcript only"
    if call["impact"] == "moderate":
        return "uncertain", call["consequence"]
    if uncertain_sig(sig):
        return "uncertain", "ClinVar " + sig.replace("_", " ")
    return "other", call["consequence"]


def read_calls(path, genes: list, flank: int, regions: Regions, cv: dict) -> list:
    windows = defaultdict(list)
    for g in genes:
        windows[g.chrom].append((g.start - flank, g.end + flank))
    calls = []
    for f, pos, end in iter_vcf(path, windows):
        chrom, ref, alts = f[0], f[3], f[4].split(",")
        smp = sample_fields(f)
        alleles, phased = parse_gt(smp.get("GT", "."))
        entries = bcsq_entries(parse_info(f[7]))
        m = smp.get("BCSQ", "0").split(",")[0]
        mask = int(m) if m.lstrip("-").isdigit() else 0
        placed = [entry_copies(i, e, mask, alleles, alts) for i, e in enumerate(entries)]
        for k, alt in enumerate(alts, start=1):
            if alt in ("*", "."):
                continue
            copies = [h for h, a in zip((1, 2), alleles) if a == k]
            if not copies:
                continue
            for g in genes:
                if g.chrom != chrom or not g.overlaps(pos, end):
                    continue
                mine = [(e, c, how) for e, (c, how) in zip(entries, placed)
                        if e.get("gene") == g.symbol and set(c) & set(copies)]
                best, canonical = headline([e for e, _, _ in mine], g.transcript)
                worst_any = max((e for e, _, _ in mine), key=lambda e: RANK[e["impact"]], default=None)
                rec, how = match_clinvar(cv, chrom, pos, ref, alt)
                call = {
                    "gene": g.symbol, "chrom": chrom, "pos": pos, "ref": ref, "alt": alt,
                    "size": len(alt) - len(ref), "copies": copies, "gt": smp.get("GT", "."), "phased": phased,
                    "filter": f[6], "confident": regions.contains(chrom, pos, pos + len(ref) - 1),
                    "consequence": best["consequence"] if best else "not annotated",
                    "impact": best["impact"] if best else "none",
                    "transcript": best["transcript"] if best else "", "canonical": canonical,
                    "protein": protein(best["aa"]) if best else "", "exon": g.exon_at(pos),
                    "assigned_by": sorted({how for _, _, how in mine}),
                    "worst_any_transcript": (f"{worst_any['consequence']} ({worst_any['transcript']})"
                                             if worst_any and best and RANK[worst_any["impact"]] > RANK[best["impact"]]
                                             else ""),
                    "shared_codon_with": [e["ref_pos"] for e in entries if e.get("consequence") == "shared codon"],
                    "clinvar": dict(rec, match=how) if rec else None,
                }
                call["class"], call["reason"] = classify(call)
                calls.append(call)
    return calls


# ----------------------------------------------------------------------------- structural variants


def _sniffles_end(f, pos):
    info = parse_info(f[7])
    if info.get("SVTYPE") in ("INS", "BND"):
        return pos
    try:
        return int(info.get("END", pos))
    except (TypeError, ValueError):
        return pos


def read_svs(assembly, reads: list, windows: dict) -> list:
    svs = []
    if assembly:
        for f, pos, end in iter_vcf(assembly, windows):
            smp = sample_fields(f)
            alleles, phased = parse_gt(smp.get("GT", "."))
            ref = f[3]
            for k, alt in enumerate(f[4].split(","), start=1):
                if alt in ("*", "."):
                    continue
                copies = [h for h, a in zip((1, 2), alleles) if a == k]
                if not copies:
                    continue
                d = len(alt) - len(ref)
                svs.append({"source": "assembly", "type": "INS" if d > 0 else "DEL" if d < 0 else "COMPLEX",
                            "chrom": f[0], "pos": pos, "end": end if d <= 0 else pos, "size": abs(d) or len(ref),
                            "copies": copies, "gt": smp.get("GT", "."), "phased": phased, "filter": f[6],
                            "support": None})
    for name, path in reads:
        for f, pos, end in iter_vcf(path, windows, end_of=_sniffles_end):
            info = parse_info(f[7])
            smp = sample_fields(f)
            alleles, phased = parse_gt(smp.get("GT", "."))
            if not any(a not in (None, 0) for a in alleles):
                continue
            try:
                size = abs(int(float(info.get("SVLEN", 0))))
            except (TypeError, ValueError):
                size = 0
            svs.append({"source": name, "type": str(info.get("SVTYPE", "?")), "chrom": f[0], "pos": pos, "end": end,
                        "size": size or (end - pos + 1), "gt": smp.get("GT", "."), "phased": phased,
                        "copies": [h for h, a in zip((1, 2), alleles) if a not in (None, 0)] if phased else [],
                        "filter": f[6], "support": info.get("SUPPORT"), "af": info.get("AF"),
                        "precise": bool(info.get("PRECISE"))})
    return svs


def locate(pos: int, rccx: dict) -> str:
    inside = [s for s, g in rccx.items() if g.start <= pos <= g.end]
    if inside:
        return "/".join(inside)
    before = [s for s, g in rccx.items() if g.end < pos]
    after = [s for s, g in rccx.items() if g.start > pos]
    left = max(before, key=lambda s: rccx[s].end, default="start")
    right = min(after, key=lambda s: rccx[s].start, default="end")
    return f"between {left} and {right}"


def classify_module_sv(sv: dict, rccx: dict) -> str:
    left, right = locate(sv["pos"], rccx), locate(sv["end"], rccx)
    if sv["type"] in ("INS", "DUP"):
        return f"about {sv['size'] / 1000:.1f} kb gained at {left}: possibly an extra RCCX module"
    if sv["type"] != "DEL":
        return f"{sv['type']} from {left} to {right}"
    if "TNXA" in left and "TNXB" in right:
        return ("TNXA/TNXB fusion: the deletion removes C4B and CYP21A2, and TNXB's 3' end now comes from the "
                "TNXA pseudogene")
    if "CYP21A1P" in left and "CYP21A2" in right:
        return "CYP21A1P/CYP21A2 fusion: removes C4B; CYP21A2 becomes a pseudogene fusion; TNXB intact"
    if "C4A" in left and "C4B" in right:
        return "one RCCX module fewer, with a C4A/C4B hybrid; CYP21A2 and TNXB intact"
    return f"deletion from {left} to {right}"


# ----------------------------------------------------------------------------- per gene


def coverage(g: Gene, regions: Regions):
    exons = g.coding_exons() or [(n, s, e) for n, s, e in g.exons]
    total = sum(e - s + 1 for _, s, e in exons)
    per = [(n, regions.covered(g.chrom, s, e), e - s + 1) for n, s, e in exons]
    covered = sum(c for _, c, _ in per)
    return {"bases": total, "covered": covered, "fraction": covered / total if total else 0.0,
            "exons_not_fully_covered": [{"exon": n, "covered": c, "bases": b} for n, c, b in per if c < b]}


def sv_effect(sv: dict, g: Gene) -> dict:
    coding = g.exons_hit(sv["pos"], sv["end"], coding=True)
    exons = g.exons_hit(sv["pos"], sv["end"])
    if sv["type"] in ("DEL", "COMPLEX") and coding:
        cls = "damaging"
    elif coding:
        cls = "uncertain"
    else:
        cls = "other"
    return {"exons": exons, "coding_exons": coding, "class": cls}


def verdict(damaging: dict, uncertain: dict) -> str:
    d1, d2, u1, u2 = damaging[1], damaging[2], uncertain[1], uncertain[2]
    if d1 and d2:
        return "Both copies carry a damaging change."
    if (d1 and u2) or (d2 and u1):
        return "One copy carries a damaging change; the other has only uncertain changes. Needs review."
    if d1 or d2:
        return "One copy carries a damaging change; the other has none (a carrier pattern for a recessive gene)."
    if u1 and u2:
        return "Uncertain changes on both copies; none is clearly damaging."
    return "No damaging change found in the confident sequence."


def short_change(c: dict) -> str:
    ref, alt = c["ref"], c["alt"]
    if len(ref) > 12 or len(alt) > 12:
        return f"{'del' if c['size'] < 0 else 'ins'} {abs(c['size'])} bp"
    return f"{ref}>{alt}"


def gene_report(g: Gene, calls: list, svs: list, cv: dict, regions: Regions, flank: int) -> dict:
    mine = [c for c in calls if c["gene"] == g.symbol]
    damaging, uncertain = {1: [], 2: []}, {1: [], 2: []}
    for c in mine:
        target = damaging if c["class"] == "damaging" else uncertain if c["class"] == "uncertain" else None
        if target is not None:
            for h in c["copies"]:
                target[h].append(f"{c['chrom']}:{c['pos']} {short_change(c)} ({c['reason']})")
    gene_svs = []
    for sv in svs:
        if sv["chrom"] != g.chrom or not g.overlaps(sv["pos"], sv["end"], flank):
            continue
        eff = sv_effect(sv, g)
        gene_svs.append(dict(sv, **eff))
        if sv["source"] == "assembly" and eff["class"] in ("damaging", "uncertain"):
            target = damaging if eff["class"] == "damaging" else uncertain
            for h in sv["copies"]:
                target[h].append(f"{sv['chrom']}:{sv['pos']} {sv['type']} {sv['size']} bp, coding exons "
                                 f"{','.join(map(str, eff['coding_exons']))} (assembly)")
    carried_ids = {c["clinvar"]["id"] for c in mine if c["clinvar"]}
    plp_in_gene = [r for r in cv["plp"] if r["chrom"] == g.chrom and g.start <= r["pos"] <= g.end]
    seen, plp_unique = set(), []
    for r in plp_in_gene:
        if r["id"] not in seen:
            seen.add(r["id"])
            plp_unique.append(r)
    conf = sum(1 for r in plp_unique if r["id"] not in carried_ids and regions.contains(r["chrom"], r["pos"], r["end"]))
    cond = Counter(c for r in plp_unique for c in r["conditions"])
    other = Counter(c["consequence"] for c in mine if c["class"] == "other")
    return {
        "gene": g.symbol, "chrom": g.chrom, "start": g.start, "end": g.end, "strand": g.strand,
        "transcript": g.transcript, "n_exons": len(g.exons), "coverage": coverage(g, regions),
        "verdict": verdict(damaging, uncertain),
        "damaging": {str(k): sorted(set(v)) for k, v in damaging.items()},
        "uncertain": {str(k): sorted(set(v)) for k, v in uncertain.items()},
        "calls": [c for c in mine if c["class"] in ("damaging", "uncertain")],
        "benign_calls": [c for c in mine if c["class"] == "benign"],
        "other_calls": dict(other.most_common()),
        "n_calls": len(mine),
        "clinvar_plp": {"records": len(plp_unique), "carried": sorted(carried_ids & {r["id"] for r in plp_unique}),
                        "reference_in_confident_regions": conf,
                        "outside_confident_regions": len(plp_unique) - conf - len(carried_ids & seen),
                        "top_conditions": cond.most_common(5)},
        "svs": gene_svs,
    }


# ----------------------------------------------------------------------------- report


def _cv_cell(c: dict) -> str:
    r = c.get("clinvar")
    if not r:
        return "not in ClinVar"
    cond = "; ".join(r["conditions"][:2])
    m = "" if r["match"] == "exact" else f", {r['match']}"
    return f"{r['sig'].replace('_', ' ')} ({r['stars']} star{'s' if r['stars'] != 1 else ''}{m}) {cond} [{r['id']}]"


def render(res: dict) -> str:
    L = []
    w = L.append
    w(f"# John check: {', '.join(g['gene'] for g in res['genes'])}\n")
    w("**Private. Derived from John's genome: never commit, post or share outside the case team.** Findings are "
      "hypotheses with their evidence, not a diagnosis.\n")
    m = res["meta"]
    w(f"Run {m['run_at']} | ClinVar {m['clinvar_date']} (local file) | {m['annotation']} | canonical transcripts | "
      f"flank {m['flank']} bp | copy 1 and copy 2 are the assembly's haplotypes\n")
    w("## Summary\n")
    w("| Gene | Coding bases in confident regions | Damaging (copy 1 / copy 2) | Uncertain (copy 1 / copy 2) | Verdict |")
    w("| --- | --- | --- | --- | --- |")
    for g in res["genes"]:
        cov = g["coverage"]
        w(f"| {g['gene']} | {cov['covered']:,} of {cov['bases']:,} ({100 * cov['fraction']:.0f}%) | "
          f"{len(g['damaging']['1'])} / {len(g['damaging']['2'])} | {len(g['uncertain']['1'])} / "
          f"{len(g['uncertain']['2'])} | {g['verdict']} |")
    w("")
    for g in res["genes"]:
        cov = g["coverage"]
        w(f"## {g['gene']}\n")
        w(f"{g['chrom']}:{g['start']:,}-{g['end']:,} ({'+' if g['strand'] > 0 else '-'} strand), transcript "
          f"{g['transcript']}, {g['n_exons']} exons. Confident regions cover {cov['covered']:,} of {cov['bases']:,} "
          f"coding bases ({100 * cov['fraction']:.1f}%).")
        if cov["exons_not_fully_covered"]:
            ex = ", ".join(f"{e['exon']} ({e['covered']}/{e['bases']})" for e in cov["exons_not_fully_covered"][:20])
            w(f"Exons not fully covered (exon: covered/bases): {ex}.")
        w(f"\n**Verdict:** {g['verdict']}\n")
        for label in ("damaging", "uncertain"):
            for k in ("1", "2"):
                for item in g[label][k]:
                    w(f"- {label}, copy {k}: {item}")
        w("")
        if g["calls"]:
            w("| Position | Change | Copy | Consequence (transcript) | Protein | Exon | Confident | Filter | ClinVar |")
            w("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
            for c in sorted(g["calls"], key=lambda c: c["pos"]):
                cons = c["consequence"] + (" (non-canonical)" if c["canonical"] is False else "")
                if c["worst_any_transcript"]:
                    cons += f"; worst elsewhere: {c['worst_any_transcript']}"
                if "genotype" in c["assigned_by"]:
                    cons += "; copy from genotype"
                w(f"| {c['chrom']}:{c['pos']:,} | {short_change(c)} | {','.join(map(str, c['copies']))} ({c['gt']}) | "
                  f"{cons} | {c['protein']} | {c['exon'] or ''} | {'yes' if c['confident'] else 'NO'} | {c['filter']} | "
                  f"{_cv_cell(c)} |")
            w("")
        oc = ", ".join(f"{k} {v}" for k, v in g["other_calls"].items())
        w(f"ClinVar benign or likely benign calls: {len(g['benign_calls'])} (listed in results.json). Other calls, "
          f"without a damaging consequence or a ClinVar record: {sum(g['other_calls'].values())} ({oc or 'none'}).\n")
        p = g["clinvar_plp"]
        w(f"**ClinVar pathogenic or likely pathogenic records in the gene:** {p['records']}. John carries "
          f"{len(p['carried'])}{' (' + ', '.join(p['carried']) + ')' if p['carried'] else ''}. Of the rest, "
          f"{p['reference_in_confident_regions']} sit in confident regions where John matches the reference, and "
          f"{p['outside_confident_regions']} are outside confident regions (not assessable here).")
        if p["top_conditions"]:
            w("Conditions named on those records: " + "; ".join(f"{c} ({n})" for c, n in p["top_conditions"]) + ".\n")
        if g["svs"]:
            w("| Source | Type | Start | End | Size | Copy / GT | Filter | Reads | Exons hit (coding) |")
            w("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
            for sv in sorted(g["svs"], key=lambda s: (s["pos"], s["source"])):
                ex = ",".join(map(str, sv["exons"])) or "none"
                cx = ",".join(map(str, sv["coding_exons"])) or "none"
                cp = ",".join(map(str, sv["copies"])) or "unphased"
                w(f"| {sv['source']} | {sv['type']} | {sv['pos']:,} | {sv['end']:,} | {sv['size']:,} | {cp} ({sv['gt']}) | "
                  f"{sv['filter']} | {sv.get('support') or ''} | {ex} ({cx}) |")
            w("")
        else:
            w(f"No structural variant touches the gene or its {res['meta']['flank']} bp flanks in any callset.\n")
    if res.get("rccx") is not None:
        r = res["rccx"]
        w("## RCCX module (C4, CYP21, TNX)\n")
        w(f"Window {r['chrom']}:{r['start']:,}-{r['end']:,}; confident regions cover {100 * r['coverage']:.1f}% of it. "
          f"Structural variants of {MODULE_SV_MIN // 1000} kb or more change how many C4-CYP21-TNX modules a copy "
          "carries.\n")
        if r["events"]:
            for e in r["events"]:
                cp = ",".join(map(str, e["copies"])) or "unphased"
                w(f"- {e['source']}: {e['type']} {e['chrom']}:{e['pos']:,}-{e['end']:,} ({e['size']:,} bp), copy {cp} "
                  f"({e['gt']}), filter {e['filter']}{', reads ' + str(e['support']) if e.get('support') else ''}: "
                  f"{e['meaning']}")
        else:
            w("- No module-sized event in any callset: both copies look like the reference's two modules, as far as "
              "these callsets can tell.")
        w("")
    w("## Caveats\n")
    for line in res["caveats"]:
        w(f"- {line}")
    return "\n".join(L) + "\n"


CAVEATS = [
    "GRCh38 coordinates. Consequences come from the haplotype-aware bcftools/csq annotation shipped with the data; "
    "the canonical transcript is Ensembl's. Where a consequence's copy could not be read from the annotation bitmask, "
    "it was taken from the genotype (marked in the table).",
    "Copy 1 and copy 2 are the assembly's haplotypes. They are consistent along a contig; whether they are the "
    "mother's and father's copies is not known here.",
    "Outside the confident regions a missing call does not mean John matches the reference.",
    "ClinVar matching is exact for single-base changes. An indel also matches when the same sequence is deleted or "
    "inserted a few bases away (no reference genome is used to normalise); such matches are marked.",
    "No population frequencies (gnomAD) are used. A missense change without a ClinVar record is listed as "
    "uncertain, not as damaging.",
    "Read-based structural variant calls are unphased unless marked, so they are listed but not assigned to a copy.",
    "A damaging change on one copy matters for dominant conditions too. Recessive conditions need both copies.",
]


def run(args) -> dict:
    genes_all, source = load_annotation(args.annotation)
    wanted = [s.strip() for s in args.genes.split(",") if s.strip()]
    missing = [s for s in wanted if s not in genes_all]
    if missing:
        raise SystemExit(f"genes not in the annotation file: {missing}")
    genes = [genes_all[s] for s in wanted]
    regions = Regions(args.bed)
    windows = defaultdict(list)
    for g in genes:
        windows[g.chrom].append((g.start - args.flank, g.end + args.flank))
    rccx = {s: genes_all[s] for s in RCCX if s in genes_all} if "TNXB" in wanted else {}
    if rccx:
        chrom = genes_all["TNXB"].chrom
        r_start = min(g.start for g in rccx.values()) - args.flank
        r_end = max(g.end for g in rccx.values()) + args.flank
        windows[chrom].append((r_start, r_end))
    cv = load_clinvar(args.clinvar, windows)
    calls = read_calls(args.csq, genes, args.flank, regions, cv)
    reads = []
    for item in args.sv_reads:
        name, sep, path = item.partition("=")
        reads.append((name, path) if sep else (Path(item).name.split(".")[0], item))
    svs = read_svs(args.sv_assembly, reads, windows)
    res = {
        "meta": {"run_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                 "clinvar_date": cv["meta"].get("fileDate", "unknown"), "annotation": source, "flank": args.flank,
                 "inputs": {k: str(v) for k, v in vars(args).items() if k not in ("out",)}},
        "genes": [gene_report(g, calls, svs, cv, regions, args.flank) for g in genes],
        "rccx": None,
        "caveats": CAVEATS,
    }
    if rccx:
        events = []
        for sv in svs:
            if sv["chrom"] == chrom and sv["size"] >= MODULE_SV_MIN and sv["pos"] <= r_end and r_start <= sv["end"]:
                events.append(dict(sv, meaning=classify_module_sv(sv, rccx)))
        span = (r_start, r_end)
        res["rccx"] = {"chrom": chrom, "start": span[0], "end": span[1], "events": events,
                       "coverage": regions.covered(chrom, *span) / (span[1] - span[0] + 1)}
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--csq", required=True, help="phased small variants with bcftools/csq annotation (VCF)")
    ap.add_argument("--bed", required=True, help="confident regions (BED)")
    ap.add_argument("--sv-assembly", default=None, help="assembly-based structural variants (phased VCF)")
    ap.add_argument("--sv-reads", action="append", default=[], metavar="NAME=PATH",
                    help="read-based structural variant VCF (Sniffles); repeatable")
    ap.add_argument("--clinvar", required=True, help="ClinVar VCF, GRCh38")
    ap.add_argument("--annotation", required=True, help="gene JSON from scripts/fetch_genes.py")
    ap.add_argument("--genes", required=True, help="comma-separated gene symbols")
    ap.add_argument("--flank", type=int, default=2000)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    out = Path(a.out)
    if out.exists():
        raise SystemExit(f"refusing to overwrite {out}: choose a new --out")
    res = run(a)
    out.mkdir(parents=True)
    (out / "results.json").write_text(json.dumps(res, indent=1, default=str) + "\n", encoding="utf-8")
    (out / "report.md").write_text(render(res), encoding="utf-8")
    for g in res["genes"]:
        print(f"{g['gene']}: {g['verdict']}")
    print(f"report: {out / 'report.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
