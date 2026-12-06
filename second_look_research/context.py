"""The patient context the agent works from, built from the shared report lines with provenance on every fact.

Status of each fact:
  confirmed    the value is stated in a report line, quoted in `source.line`
  derived      follows from confirmed facts by a published rule (the rule is named)
  reported     from the family's timeline or the user's own notes, not from a report
  conflicting  sources disagree; both values are given
  unknown      not in anything shared; `note` says what would settle it

A fact is `confirmed` only if its line is found in the case file at build time, so a case file without the DNA
panel gives NF1 status `unknown`, never a remembered value. Nothing here holds a name, record number or place.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import CASE

# (id, label, report-title fragment, line pattern, value, note)
CONFIRMED = [
    ("histology", "Histology", "Neuropathology", r"Impression: Diffuse high grade glioma",
     "Diffuse high-grade glioma, NOS, histological grade 3 (parietal and sensory cortex)",
     "Grade from the microscope alone; no microvascular proliferation or necrosis was seen."),
    ("idh", "IDH1/IDH2", "IDH sequencing", r"Tumor is IDH-wildtype", "IDH-wildtype (Sanger, IDH1 R132 and IDH2 R172)",
     "IDH1 R132H immunostain was also negative."),
    ("tert", "TERT promoter", "TERT promoter", r"Tumor is TERTp-mutant", "TERT promoter mutant (C228T)",
     "The DNA panel also lists TERT c.-124C>T, the same C228T change."),
    ("egfr_amp", "EGFR amplification", "EGFR", r"No evidence of EGFR amplification", "Not amplified (FISH)", ""),
    ("mgmt", "MGMT promoter", "MGMT", r"Tumour shows 40% methylation", "Methylated: 40% by MSRE-qPCR, lab cut-off >30%",
     "Different labs and assays use different cut-offs."),
    ("codel", "1p/19q", "1p/19q", r"non-codeleted", "Not codeleted (FISH ratios 0.88 and 0.89; deletion below 0.8)", ""),
    ("atrx", "ATRX", "Neuropathology", r"ATRX - retained", "Retained (immunostain)", ""),
    ("p53", "p53", "Neuropathology", r"p53 - negative", "Negative (immunostain)", ""),
    ("braf_v600e", "BRAF V600E", "Neuropathology", r"BRAF p.V600E - negative", "Negative (immunostain)",
     "An immunostain for V600E only; other BRAF changes are not covered by it."),
    ("ki67", "Ki-67", "Neuropathology", r"Ki67 labelling index is 8%", "8% in cellular areas", ""),
    ("inflammation", "Immune cells in the tumor tissue", "Neuropathology", r"CD3, CD20 - labels",
     "Lymphocytes present, CD3 (T cell) predominant",
     "The report suggests some may relate to the earlier surgical site."),
    ("nf1_variants", "NF1", "DNA sequencing panel", r"NF1 c\.1381C>T",
     "Two truncating variants: p.Arg461Ter (nonsense, VAF 12.4%) and p.Tyr2285ThrfsTer5 (frameshift, VAF 12.3%), both Tier I",
     "Both disable the protein if expressed. See nf1_biallelic for what is not established."),
    ("egfr_mut", "EGFR point change", "DNA sequencing panel", r"EGFR c\.866C>T", "p.Ala289Val (missense), VAF 4.6%, Tier II",
     "Present in a small share of reads; how many tumor cells carry it is not known."),
    ("tmb", "Tumor mutation burden", "DNA sequencing panel", r"Tumour Mutation Burden: 4\.75", "4.75 mutations/Mb (low)", ""),
    ("msi", "Microsatellite status", "DNA sequencing panel", r"Microsatellite Stable", "Stable (MSS)", ""),
    ("gim", "Genomic instability metric", "DNA sequencing panel", r"Genomic Instability Metric: 3", "3 (low)", ""),
    ("cdkn2a", "CDKN2A/B", "CDKN2A/B", r"No evidence of homozygous deletion", "No homozygous deletion (FISH)", ""),
]

# Things a reader may be tempted to assume. Each stays unknown until a record settles it.
NOT_ESTABLISHED = [
    ("nf1_biallelic", "NF1: both copies lost?",
     "Two truncating variants at similar allele fractions (12.4%, 12.3%) are consistent with each copy carrying one, but the "
     "report gives no phasing, no NF1 copy number and no tumor purity, so biallelic loss is not established.",
     "Ask the lab whether the two NF1 variants are on different copies (phasing) and the sample's tumor content."),
    ("nf1_germline", "NF1: germline or tumor-only?",
     "The panel reports tumor findings; whether either NF1 variant is inherited is not stated.",
     "Ask whether a normal (blood) comparison was run, and whether genetic counselling is advised."),
    ("mapk_activity", "RAS/MAPK pathway activity",
     "No functional or expression test of the pathway is reported; NF1 truncation alone does not measure it.", ""),
    ("purity", "Tumor content of the sequenced sample", "Not reported, so allele fractions cannot be turned into cell fractions.", ""),
    ("chr7_10", "Chromosome 7 gain / 10 loss",
     "The FISH assay defines chromosome 7 gain but its observation reports only EGFR amplification status; chromosome 10 is not reported.",
     "Ask whether +7/-10 was assessed."),
    ("panel_genes", "Genes covered by the panel",
     "The gene list is not shared. A gene absent from the variant table is not proven unaltered (for example PTEN, PDGFRA, PIK3CA, fusions).",
     "Ask for the panel's gene list and whether RNA fusions were tested."),
    ("integrated_dx", "Integrated diagnosis as signed out", "Whether the treating team issued a WHO 2021 integrated diagnosis is not in the shared reports.", ""),
    ("current_status", "Current disease status",
     "The first MRI after radiation is due in December 2026. Progression and treatment effect (pseudoprogression) cannot be judged from what is shared.", ""),
    ("maintenance_tmz", "Monthly temozolomide", "Whether maintenance temozolomide has started is not in the shared reports.", ""),
    ("trial_eligibility", "Trial eligibility", "Not assessed by anyone. Any trial here is a lead to ask about, never a confirmed match.", ""),
]


def _lines(case: dict):
    for r in case.get("reports", []):
        for i, line in enumerate(r.get("lines", [])):
            yield r, i, line


def build(case_path: Path = CASE, user_notes: dict | None = None) -> dict:
    case = json.loads(Path(case_path).read_text(encoding="utf-8"))
    facts = []
    for fid, label, title, pat, value, note in CONFIRMED:
        hit = next(((r, i, l) for r, i, l in _lines(case) if title.lower() in r["title"].lower() and re.search(pat, l)), None)
        if hit:
            r, i, l = hit
            facts.append({"id": fid, "label": label, "value": value, "status": "confirmed", "note": note,
                          "source": {"report": r["title"], "when": r.get("when"), "line": l}})
        else:
            facts.append({"id": fid, "label": label, "value": None, "status": "unknown",
                          "note": "Not in the shared reports.", "source": None})
    byid = {f["id"]: f for f in facts}

    if byid["idh"]["status"] == "confirmed" and byid["tert"]["status"] == "confirmed":
        facts.append({"id": "who_2021", "label": "WHO 2021 reading", "status": "derived",
                      "value": "Glioblastoma, IDH-wildtype, CNS WHO grade 4 (by molecular criterion: TERT promoter mutation)",
                      "note": "WHO CNS5 (2021): an IDH-wildtype diffuse astrocytic glioma with a TERT promoter mutation is graded 4 "
                              "even when the tissue looks grade 3. Confirm the team's own integrated diagnosis.",
                      "source": {"rule": "WHO CNS5 2021", "from": ["idh", "tert"]}})

    age_notes = (case.get("override_notes") or {}).get("age", "")
    if "63" in age_notes and "64" in age_notes:
        facts.append({"id": "age", "label": "Age", "status": "conflicting", "value": "64 in most reports, 63 in some",
                      "note": age_notes, "source": {"report": "case summary"}})
    elif (case.get("overrides") or {}).get("age"):
        facts.append({"id": "age", "label": "Age", "status": "reported", "value": str(case["overrides"]["age"]), "note": "",
                      "source": {"report": "case summary"}})
    facts.append({"id": "sex", "label": "Sex", "status": "reported", "value": "Female", "note": "",
                  "source": {"report": "case summary"}})

    for i, t in enumerate(case.get("timeline", [])):
        facts.append({"id": f"timeline_{i}", "label": f"Timeline, {t['when']}", "status": "reported", "value": t["what"],
                      "note": "From the family's month-level timeline.", "source": {"report": "family timeline"}})

    for fid, label, note, ask in NOT_ESTABLISHED:
        facts.append({"id": fid, "label": label, "status": "unknown", "value": None, "note": note, "ask": ask, "source": None})
    for i, u in enumerate(case.get("unknown_notes", [])):
        facts.append({"id": f"unknown_{i}", "label": u, "status": "unknown", "value": None,
                      "note": "Not in the shared reports.", "source": None})

    for key, val in sorted((user_notes or {}).items()):
        if val and str(val).strip():
            facts.append({"id": f"user_{key}", "label": key.replace("_", " ").capitalize(), "status": "reported",
                          "value": str(val).strip()[:300], "note": "Entered by the user in the research workspace.",
                          "source": {"report": "user"}})

    return {"case_id": case.get("id"), "label": case.get("label"), "consent": case.get("consent"),
            "summary": case.get("summary"), "facts": facts}


def for_model(ctx: dict) -> str:
    """The text sent to the model provider: facts only, with ids the report must cite. The case's public label (which
    carries a first name) is left out; the model never needs it."""
    out = [f"Case: de-identified patient. {ctx['summary']}", ""]
    for f in ctx["facts"]:
        v = f["value"] if f["value"] is not None else "UNKNOWN"
        extra = f" | note: {f['note']}" if f.get("note") else ""
        src = f["source"] or {}
        where = f" | source: {src.get('report')}: \"{src['line']}\"" if src.get("line") else ""
        out.append(f"[{f['id']}] ({f['status']}) {f['label']}: {v}{extra}{where}")
    return "\n".join(out)
