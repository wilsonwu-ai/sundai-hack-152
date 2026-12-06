"""Second Look Research: a patient-aware research agent that runs on a local server.

One orchestrator plans, searches PubMed, Europe PMC, ClinicalTrials.gov, CIViC and Open Targets, and writes a
structured report. Code then checks every quoted excerpt against the source text the tools actually fetched,
fills trial registry facts from the registry record, and drops anything it cannot match.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CASE = ROOT / "docs" / "second-look" / "data" / "case3.json"
PRIVATE = ROOT / "data" / "private"  # gitignored: the research notebook lives here
