// Runs the Second Look MD answer modules (onepager.js, literature.js) under node and prints one JSON object.
// No network: the literature calls use the saved fixtures through a fake fetch.
import { readFileSync } from "node:fs";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, join } from "node:path";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const imp = (rel) => import(pathToFileURL(join(ROOT, rel)).href);
const O = await imp("docs/md/onepager.js");
const L = await imp("docs/md/literature.js");
const json = (rel) => JSON.parse(readFileSync(join(ROOT, rel), "utf8"));
const ev = json("docs/second-look/data/evidence.json");
const c3 = json("docs/second-look/data/case3.json");
const epmc = json("tests/fixtures/md/europepmc.json");
const ctgov = json("tests/fixtures/md/ctgov.json");
const sample = readFileSync(join(ROOT, "docs/md/samples/SYNTHETIC-mri-brain-report.txt"), "utf8");

const docs = c3.reports.map((r) => ({ text: r.lines.join("\n") }));
const out = {};

// ---- the demo case ----
const base = O.analyze({ docs, caseData: c3, rows: ev.rows });
const op = O.compose(base, { caseData: c3, docCount: docs.length });
out.demo = op;
out.demoText = O.plainText(op, { version: "v1", time: "14:05" });
out.demoProfile = base.result.profile;
out.demoQuery = L.buildQuery(base.result.profile);

// The patient's first name never appears in the output. The check runs here so the name is never printed.
const label = String(c3.label || "");
out.nameLeak = !!label && (JSON.stringify([op, out.demoText]).toLowerCase().includes(label.toLowerCase()));

// ---- what-if: MGMT unmethylated, with the demo case as the parent ----
const child = O.analyze({ docs, overrides: { mgmt: "unmethylated" }, caseData: c3, rows: ev.rows });
const opChild = O.compose(child, { caseData: c3, parent: base, whatifs: [{ id: "mgmt-unmeth", label: "MGMT unmethylated" }], docCount: docs.length });
out.mgmtUnmeth = {
  changes: opChild.changes,
  headline: opChild.bottom.headline,
  findingsWhatif: opChild.findings.filter((f) => f.kind === "whatif"),
  sentence: opChild.changes.sentence,
};
// progression what-if
const prog = O.analyze({ docs, overrides: { setting: "recurrent" }, caseData: c3, rows: ev.rows });
const opProg = O.compose(prog, { caseData: c3, parent: base, whatifs: ["True progression"], docCount: docs.length });
out.progression = { changes: { ...opProg.changes, nowApplies: opProg.changes.nowApplies.length, noLonger: opProg.changes.noLonger.length }, findings: opProg.findings, query: L.buildQuery(prog.result.profile) };

// ---- describeDiff / diffResults on edges ----
const same = O.diffResults(base.result, base.result);
out.sameDiff = { dxChanged: same.dxChanged, sentence: O.describeDiff(same) };
out.describe = {
  one: O.describeDiff({ dxChanged: false, nowApplies: [{}], noLonger: [], nowUndecided: [], decided: [] }),
  both: O.describeDiff({ dxChanged: false, nowApplies: [{}, {}, {}], noLonger: [{}, {}], nowUndecided: [], decided: [] }),
  dx: O.describeDiff({ dxChanged: true, dxFrom: "A", dxTo: "B", nowApplies: [], noLonger: [], nowUndecided: [], decided: [] }),
};

// ---- the synthetic MRI sample added as a second document ----
const withMri = O.analyze({ docs: [...docs, { text: sample }], caseData: c3, rows: ev.rows });
const opMri = O.compose(withMri, { caseData: c3, docCount: docs.length + 1 });
out.withMri = { headline: opMri.bottom.headline, confidence: opMri.bottom.confidence, symptoms: opMri.findings.filter((f) => f.kind === "symptom").map((f) => f.text) };

// ---- no case data, a bare report ----
const bare = O.analyze({ docs: [{ text: "Patient has headaches and seizure.\nNo numbness.\nIDH-wildtype glioma." }], rows: ev.rows });
const opBare = O.compose(bare, { docCount: 1 });
out.bare = { headline: opBare.bottom.headline, symptoms: opBare.findings.filter((f) => f.kind === "symptom").map((f) => f.text), sources: opBare.findings.map((f) => f.source), questions: opBare.questions.length, why: opBare.bottom.why };
const empty = O.analyze({ docs: [], rows: ev.rows });
const opEmpty = O.compose(empty, { docCount: 0 });
out.empty = { headline: opEmpty.bottom.headline, why: opEmpty.bottom.why, confidence: opEmpty.bottom.confidence, consider: opEmpty.consider.length };

// ---- consensus ----
const data = { version: 1, retrieved: "2026-12-06", source: "test", items: [
  { id: "a", question: "Always", when: {}, papers: [] },
  { id: "b", question: "Wildtype", when: { idh: ["wildtype"] }, papers: [] },
  { id: "c", question: "Mutant", when: { idh: ["mutant"] }, papers: [] },
  { id: "d", question: "Wildtype and unmethylated", when: { idh: ["wildtype"], mgmt: ["unmethylated"] }, papers: [] },
  { id: "e", question: "Unknown field", when: { braf_other: ["yes"] }, papers: [] },
] };
// The shipped Consensus file against IDH-mutant cases (synthetic profiles; no patient data).
const real = json("docs/md/data/consensus.json");
const ids = (p) => O.consensusFor(p, real, 6).map((i) => i.id);
out.consensusReal = {
  demo: ids(base.result.profile),
  astro3: ids({ idh: "mutant", codel_1p19q: "no", grade: 3, mgmt: "methylated" }),
  astro2: ids({ idh: "mutant", codel_1p19q: "no", grade: 2 }),
  oligo3: ids({ idh: "mutant", codel_1p19q: "yes", grade: 3 }),
  idhOnly: ids({ idh: "mutant" }),
};
out.consensus = {
  demo: O.consensusFor(base.result.profile, data).map((i) => i.id),
  unmeth: O.consensusFor(child.result.profile, data).map((i) => i.id),
  max1: O.consensusFor(base.result.profile, data, 1).map((i) => i.id),
  nullData: O.consensusFor(base.result.profile, null),
};

// ---- literature ----
const papers = L.parseEuropePmc(epmc);
const trials = L.parseTrials(ctgov);
out.lit = {
  papers, trials,
  epmcUrl: L.europePmcUrl("glioblastoma IDH-wildtype", 5),
  trialsUrl: L.trialsUrl("glioblastoma IDH-wildtype", 3),
  parseEmpty: [L.parseEuropePmc(null), L.parseEuropePmc({}), L.parseTrials(null), L.parseTrials({ studies: "x" })],
  queries: {
    unmethRecurrent: L.buildQuery({ idh: "wildtype", mgmt: "methylated", setting: "recurrent", tert: "mutant", gbm_histology: "yes" }),
    empty: L.buildQuery({}),
    idhMutant: L.buildQuery({ idh: "mutant", codel_1p19q: "yes" }),
    long: L.buildQuery({ idh: "wildtype", tert: "mutant", mgmt: "unmethylated", setting: "recurrent", egfr_amp: "yes", braf_v600e: "yes", h3k27m: "yes", tmb_high: "yes", mmr_deficient: "yes" }),
  },
};

const calls = [];
const okFetch = async (url) => {
  calls.push(url);
  const body = url.includes("ebi.ac.uk") ? epmc : ctgov;
  return { ok: true, json: async () => body };
};
const both = await L.search("glioblastoma IDH-wildtype", { fetchImpl: okFetch, n: 5 });
const failTrials = await L.search("glioma", { fetchImpl: async (url) => {
  if (url.includes("clinicaltrials.gov")) throw new Error("offline");
  return { ok: true, json: async () => epmc };
} });
const failAll = await L.search("glioma", { fetchImpl: async () => ({ ok: false, json: async () => ({}) }) });
out.search = {
  sent: both.sent, papers: both.papers.length, trials: both.trials.length, errors: both.errors, urls: calls,
  failTrials: { papers: failTrials.papers.length, trials: failTrials.trials.length, errors: failTrials.errors },
  failAll: { papers: failAll.papers.length, trials: failAll.trials.length, errors: failAll.errors },
};

console.log(JSON.stringify(out));
