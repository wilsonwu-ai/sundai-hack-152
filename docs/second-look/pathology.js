// Second Look pathology reader: which tests are on file, what each was looking for, what the result means, and
// which tests were never done. Pure functions over report text plus the profile from extract.js; no DOM, no network.
import { TESTS } from "./engine.js";

const has = (re) => (line) => re.test(line);
const say = (s) => () => s;

// One entry per test that can appear on a brain tumor report. `field` links an entry to the extractor's result so the
// quoted line is the one the reader used; otherwise the first line matching `spot` is quoted.
export const CATALOG = [
  { key: "he", group: "Microscope", name: "Microscope review of the tissue", field: "gbm_histology", spot: /microvascular proliferation|necrosis|nuclear atypia/i,
    looks: "What kind of tumor it is and how aggressive it looks: abnormal cells, dividing cells, new blood vessel growth and dead tissue.",
    read: (p, x) => p.gbm_histology === "no"
      ? `No new blood vessel growth and no dead tissue${x.grade ? `; the report calls it histological grade ${x.grade}` : ""}. By the tissue alone it looks lower than grade 4.`
      : p.gbm_histology === "yes" ? "New blood vessel growth or dead tissue was seen: grade 4 features on the slide." : x.grade ? `Histological grade ${x.grade}.` : "",
    rows: ["path-who2021-molecular"] },
  { key: "glial", group: "Stain", name: "Glial stains (GFAP, vimentin, OLIG2)", spot: /\b(?:GFAP|OLIG2)\b/i,
    looks: "Whether the tumor grows from glial cells, the support cells of the brain.",
    read: (p, x, line) => (/positiv/i.test(line) ? "Positive: the tumor is glial." : "") },
  { key: "idh_ihc", group: "Stain", name: "IDH1 R132H stain", spot: /IDH1\s*(?:p\.)?\s*R132H/i,
    looks: "The most common IDH change, by a quick stain. A negative stain does not rule out rarer IDH changes, so DNA sequencing follows.",
    read: (p, x, line) => (/negative/i.test(line) ? "Negative: the common IDH change is absent; sequencing decides." : /positive/i.test(line) ? "Positive: IDH-mutant." : "") },
  { key: "atrx", group: "Stain", name: "ATRX stain", field: "atrx", spot: /\bATRX\b/i,
    looks: "Loss of ATRX points toward an IDH-mutant astrocytoma.",
    read: (p, x) => (x.atrx === "retained" ? "Retained: no loss, so nothing here points toward an IDH-mutant astrocytoma. It does not prove IDH-wildtype by itself." : x.atrx === "lost" ? "Lost: points toward an IDH-mutant astrocytoma." : "") },
  { key: "p53", group: "Stain", name: "p53 stain", spot: /\bp53\b/i,
    looks: "Strong p53 staining suggests a TP53 change, common in IDH-mutant astrocytoma.",
    read: (p, x, line) => (/negative/i.test(line) ? "Negative: no strong staining. This does not rule out a TP53 change." : /positive|overexpress/i.test(line) ? "Positive." : "") },
  { key: "braf_ihc", group: "Stain", name: "BRAF V600E stain", field: "braf_v600e", spot: /BRAF\s*(?:p\.)?\s*V600E/i, target: true,
    fromDna: { group: "DNA", name: "BRAF V600E (DNA test)", looks: "One change that a drug can target, read from the tumor's DNA." },
    looks: "One change that a drug can target. A stain sees only V600E; other BRAF changes need DNA testing.",
    read: (p) => (p.braf_v600e === "no" ? "Negative: this target is absent." : p.braf_v600e === "yes" ? "Positive: a change that a drug can target." : ""),
    rows: ["gen-braf-roar"] },
  { key: "ki67", group: "Stain", name: "Ki-67 index", field: "ki67", spot: /Ki-?67/i,
    looks: "The share of cells in the growth cycle, a rough measure of how fast the tumor grows.",
    read: (p, x) => (x.ki67 != null ? `About ${x.ki67} in 100 cells were in the growth cycle. The stain marks any dividing cell, including some inflammatory cells.` : "") },
  { key: "nf", group: "Stain", name: "Neuron stain (phosphorylated NF)", spot: /phosphorylated NF|neurofilament/i,
    looks: "Abnormal neurons that would point to a malformation rather than a glioma.",
    read: (p, x, line) => (/no dysmorphic/i.test(line) ? "None seen." : "") },
  { key: "immune", group: "Stain", name: "Immune-cell stains (LCA, CD3, CD20, CD68)", spot: /\b(?:LCA|CD3|CD20|CD68)\b/,
    looks: "Which immune cells sit in the tissue.", read: say("Immune cells were labelled; see the report line.") },
  { key: "idh_seq", group: "DNA", name: "IDH1 and IDH2 sequencing", field: "idh", spot: /IDH[12]?\b[^\n]*(?:gene|wild|sequenc|R ?1[37]2)/i, needHow: /sequenc|result/,
    looks: "Settles IDH status, the first fork in the WHO 2021 rules.",
    read: (p) => (p.idh === "wildtype" ? "No mutation: IDH-wildtype. In an adult diffuse astrocytic glioma, this leads to the glioblastoma rules, which need one grade 4 feature: necrosis, new vessel growth, a TERT promoter mutation, EGFR amplification, or chromosome 7 gain with 10 loss." : p.idh === "mutant" ? "IDH-mutant: the astrocytoma or oligodendroglioma branch." : ""),
    rows: ["path-who2021-molecular", "path-cimpact3-criteria"] },
  { key: "tert", group: "DNA", name: "TERT promoter sequencing", field: "tert", spot: /\bTERT|C228|C250/i,
    looks: "A grade 4 marker: in an adult IDH-wildtype diffuse astrocytic glioma, a TERT promoter mutation alone means glioblastoma.",
    read: (p, x) => (p.tert === "mutant" ? `Mutant${x.tert_variant ? ` (${x.tert_variant})` : ""}.${p.idh === "wildtype" ? " With IDH-wildtype, this alone makes it glioblastoma, grade 4." : ""}` : p.tert === "wildtype" ? "No mutation." : ""),
    rows: ["path-cimpact3-criteria", "path-cimpact3-markers"] },
  { key: "egfr", group: "FISH or DNA", name: "EGFR amplification", field: "egfr_amp", spot: /\bEGFR\b/i,
    looks: "Another grade 4 marker, and a gene drugs have tried to target.",
    read: (p) => (p.egfr_amp === "no" ? `Not amplified.${p.tert === "mutant" ? " Not needed for the grade once TERT is mutant." : ""}` : p.egfr_amp === "yes" ? "Amplified: a grade 4 marker." : ""),
    rows: ["path-cimpact3-markers"] },
  { key: "chr7", group: "FISH or DNA", name: "Chromosome 7 gain and 10 loss", field: "chr7_10", spot: /chromosome 7/i, silent: true,
    looks: "The third grade 4 marker: extra copies of chromosome 7 with loss of chromosome 10.",
    read: (p) => (p.chr7_10 === "yes" ? "Present: a grade 4 marker." : p.chr7_10 === "no" ? "Absent." : "The method mentions chromosome 7, but no result is stated, and chromosome 10 is not reported."),
    rows: ["path-cimpact3-markers"] },
  { key: "mgmt", group: "DNA methylation", name: "MGMT promoter methylation", field: "mgmt", spot: /\bMGMT\b/i,
    looks: "Whether temozolomide, the standard chemotherapy, is likely to help.",
    read: (p, x) => {
      if (p.mgmt !== "methylated" && p.mgmt !== "unmethylated") return "";
      const pct = x.mgmt_pct != null ? `${x.mgmt_pct}%` : "";
      const cut = x.mgmt_cut != null ? `the lab's cut-off is ${x.mgmt_cut}%` : "";
      const detail = [pct, cut].filter(Boolean).join("; ");
      return p.mgmt === "methylated"
        ? `Methylated${detail ? ` (${detail})` : ""}. Predicts more benefit from temozolomide.`
        : `Unmethylated${detail ? ` (${detail})` : ""}. Temozolomide is expected to help less.`;
    },
    rows: ["path-mgmt-hegi2005"] },
  { key: "codel", group: "FISH", name: "1p/19q codeletion", field: "codel_1p19q", spot: /\b1p\b|\b19q\b/i,
    looks: "Whether this is an oligodendroglioma, which needs IDH-mutant plus loss of both 1p and 19q.",
    read: (p) => (p.codel_1p19q === "no" ? "Not codeleted: rules out oligodendroglioma." : p.codel_1p19q === "yes" ? "Codeleted." : "") },
  { key: "h3", group: "Stain", name: "H3 K27M", field: "h3k27m", spot: /\bH3\s*(?:p\.)?\s*K27M/i,
    looks: "A change that defines diffuse midline glioma.", read: (p) => (p.h3k27m === "no" ? "Negative." : p.h3k27m === "yes" ? "Positive." : "") },
  { key: "mmr", group: "Stain or DNA", name: "Mismatch repair", field: "mmr_deficient", spot: /MLH1|MSH2|MSH6|PMS2|mismatch[- ]repair|microsatellite/i, target: true,
    looks: "A DNA repair defect. An approved immunotherapy exists for such tumors after progression when there is no satisfactory alternative; when the defect is inherited, it can run in families.",
    read: (p) => (p.mmr_deficient === "yes" ? "Deficient." : p.mmr_deficient === "no" ? "Proficient (normal)." : ""), rows: ["imm-pembro-msi-approval"] },
  { key: "panel", group: "DNA and RNA", name: "Broad sequencing panel", field: "ngs_panel_done", spot: /foundation\s*one|tempus|caris|oncomine|trusight|tso\s*500|next[- ]generation sequencing|ngs panel/i, target: true, onlyIf: (p) => p.ngs_panel_done === "yes",
    looks: "Hundreds of genes at once: drug targets, fusions, mutation burden and repair defects.", read: say("Done; see the gene list in the report."), rows: ["gen-fda-panel-324"] },
];

// Lines of the report that describe each catalogued test, with the reading. `found` is extractProfile().found.
export function testsOnFile(text, found, profile) {
  text = String(text || "").replace(/\r/g, "").replace(/[^\S\n]+/g, " ");
  const lines = text.split(/\n+/).map((l) => l.replace(/\s+/g, " ").trim()).filter(Boolean);
  const x = Object.fromEntries(Object.entries(found).map(([k, v]) => [k, v.value]));
  const cut = text.match(/cut ?off\s*>?\s*(\d{1,2})\s*%[^\n]*methylat/i);
  if (cut) x.mgmt_cut = Number(cut[1]);
  const tv = text.match(/\b(C228|C250)T?\s*[-:–]?\s*mutation is observed/i);
  if (tv && !x.tert_variant) x.tert_variant = tv[1].toUpperCase() + "T";
  const out = [];
  for (const t of CATALOG) {
    if (t.onlyIf && !t.onlyIf(profile)) continue;
    let line = "";
    const f = t.field && found[t.field];
    if (f && (!t.needHow || t.needHow.test(f.how))) line = f.line;
    if (!line) line = lines.find((l) => t.spot.test(l)) || "";
    if (!line) continue;
    if (t.key === "idh_seq" && !/sequenc|wild[- ]?type|mutation is observed/i.test(line)) continue;
    const reading = t.read(profile, x, line);
    if (!reading && !t.silent) continue;
    const dna = t.fromDna && f && !/stain/i.test(f.how) ? t.fromDna : {};
    out.push({ key: t.key, group: t.group, name: t.name, looks: t.looks, ...dna, line, reading, rows: t.rows || [], target: !!t.target });
  }
  return out;
}

// What the existing tests were for: the honest summary that frames everything after it.
// A line that only names a test, with no result stated, is not a result.
export const realResults = (onFile) => onFile.filter((t) => t.key !== "chr7" || !/no result/.test(t.reading));
const TYPE_KEYS = new Set(["he", "idh_ihc", "idh_seq", "tert", "egfr", "chr7", "codel", "h3", "atrx", "p53"]);
export function purpose(onFile) {
  const real = realResults(onFile);
  const targets = real.filter((t) => t.target);
  const n = real.length;
  if (!n) return "";
  const qs = [];
  if (real.some((t) => TYPE_KEYS.has(t.key))) qs.push("what exactly this tumor is (its type and grade)");
  if (real.some((t) => t.key === "mgmt")) qs.push("whether temozolomide is likely to help");
  const count = `${n} test result${n === 1 ? " is" : "s are"} on file.`;
  const they = n === 1 ? "It answers" : "They answer";
  const lead = qs.length === 2 ? `${count} Together they answer two questions: ${qs[0]}, and ${qs[1]}.` : qs.length === 1 ? `${count} ${they} one question: ${qs[0]}.` : count;
  if (n === 1) return `${lead} ${targets.length ? `It looked for a change that a drug can target: ${targets[0].name}.` : "It did not look for a change that a drug can target."}`;
  if (!targets.length) return `${lead} None of them looked for a change that a drug can target.`;
  const names = targets.map((t) => t.name).join(", ");
  return `${lead} Only ${targets.length === 1 ? "one" : targets.length} looked for a change that a drug can target: ${names}.`;
}

// Tests that were never done, in the order that matters, with what each would look for and what it could change.
export function notDone(result) {
  const p = result.profile;
  const out = [];
  for (const need of result.diagnosis.needs || []) {
    if (TESTS[need]?.kind === "test") out.push({ test: need, name: TESTS[need].name, detail: `${TESTS[need].detail} It decides the diagnosis.`, rows: [], weight: 50 });
  }
  for (const g of result.gaps) {
    if (out.some((o) => o.test === g.test)) continue;
    if (g.kind !== "test") continue;
    out.push({ test: g.test, name: g.name, detail: g.detail, rows: g.rows, weight: g.weight });
  }
  if (p.methylation_array_done === "no" && !out.some((o) => o.test === "array")) {
    const rows = result.rows.filter((r) => r.status === "applies" && r.applies && JSON.stringify(r.applies).includes("methylation_array_done")).map((r) => r.id);
    out.push({ test: "array", name: TESTS.array.name, detail: TESTS.array.detail, rows, weight: 1 });
  }
  if (p.idh === "wildtype" && p.tert === "mutant" && (p.chr7_10 === undefined || p.chr7_10 === "unknown")) {
    out.push({ test: "copy", name: TESTS.copy.name, detail: "Not needed for the diagnosis once TERT is mutant; a broad panel or methylation profiling reports it anyway.", rows: [], weight: 0 });
  }
  return out;
}
