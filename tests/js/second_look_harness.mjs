// Runs the Second Look engine, reader and pathology code exactly as the page does, and prints JSON for pytest.
import { readFileSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, join } from "node:path";

const SL = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "docs", "second-look");
const imp = (f) => import(pathToFileURL(join(SL, f)).href);
const E = await imp("engine.js");
const { extractProfile } = await imp("extract.js");
const P = await imp("pathology.js");
const ev = JSON.parse(readFileSync(join(SL, "data", "evidence.json"), "utf8"));
const c3 = JSON.parse(readFileSync(join(SL, "data", "case3.json"), "utf8"));

function full(text, overrides = {}) {
  const x = extractProfile(text);
  const res = E.evaluate({ ...x.profile, ...overrides }, ev.rows);
  const onFile = P.testsOnFile(text, x.found, res.profile);
  const status = Object.fromEntries(res.rows.map((r) => [r.id, r.status]));
  return {
    profile: res.profile, found: Object.fromEntries(Object.entries(x.found).map(([k, v]) => [k, v.value])), conflicts: x.conflicts,
    diagnosis: res.diagnosis, status, gaps: res.gaps.map((g) => g.test),
    onFile: onFile.map((t) => ({ key: t.key, name: t.name, group: t.group, reading: t.reading, target: t.target })), purpose: P.purpose(onFile),
    notDone: P.notDone(res).map((n) => n.test), questions: E.questions(res, 10).map((q) => q.id),
  };
}

const caseText = c3.reports.map((r) => r.lines.join("\n")).join("\n\n");
const SAMPLE = `Age: 58 years
Specimen: right frontal lobe
There is no microvascular proliferation or necrosis. Histological grade 3.
Results: Tumor is IDH-wildtype
TERT promoter: no mutation detected
EGFR: not amplified
Next-generation sequencing panel: BRAF V600E mutation detected. TMB 2 mut/Mb. Microsatellite stable.
Interpretation: MGMT promoter unmethylated.`;
const TRICKY = `Observation: No mutation is observed in IDH1 gene.
No mutation is observed in IDH2 gene.
A cut off > 30% is considered as methylated MGMT promoter.
RESULT: Tumour shows 12% methylation of MGMT promoter.
Interpretation: MGMT promoter- Unmethylated.
Result: Tumor is 1p and 19q non-codeleted.
H3 K27M - negative
Specimen: thalamus`;

// Negated lines a lab report really carries, with the runs of spaces a PDF text layer adds.
const NEGATED = [
  "EGFR:   not   amplified",
  "TERT promoter: C228T not detected",
  "BRAF V600E: no mutation detected",
  "CDKN2A/B: no homozygous deletion",
  "MSI-H: negative",
  "MLH1, MSH2, MSH6 and PMS2: no loss of expression",
  "No necrosis is seen.",
  "Specimen: left frontal lobe; no midline shift",
  "Next-generation  sequencing was not performed.",
  "Methylation profiling is recommended.",
].join("\n");
// The same markers stated as present, so the guard cannot pass by reading nothing.
const POSITIVE = [
  "EGFR amplification is detected by FISH",
  "TERT promoter C228T mutation detected",
  "Next-generation  sequencing panel:  BRAF V600E mutation  detected.",
  "CDKN2A/B homozygous deletion",
  "MLH1 and PMS2: loss of nuclear expression; MSH2 and MSH6: retained",
  "Necrosis is present.",
  "Specimen: thalamus, stereotactic biopsy",
].join("\n");
const RETAINED = "MLH1, MSH2, MSH6 and PMS2: retained (intact nuclear expression)";

const out = {
  lint: ev.rows.flatMap((r) => E.lintCond(r.applies).map((p) => `${r.id}: ${p}`)),
  fields: Object.keys(E.FIELDS),
  case3: full(caseText, c3.overrides),
  sample: full(SAMPLE),
  tricky: full(TRICKY),
  form_idh_mutant: full("", { idh: "mutant", codel_1p19q: "yes" }),
  form_idh_only: full("", { idh: "mutant" }),
  form_idh_intact: full("", { idh: "mutant", codel_1p19q: "no" }),
  form_midline: full("", { idh: "wildtype", h3k27m: "yes", location: "midline" }),
  form_empty: full(""),
  negated: full(NEGATED),
  positive: full(POSITIVE),
  retained: full(RETAINED),
};
process.stdout.write(JSON.stringify(out));
