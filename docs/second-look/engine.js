// Second Look rule engine. Pure functions, no DOM, no network: the page and the tests share this file.
// A profile is a flat object of marker fields (see FIELDS). An evidence row carries an `applies` condition in a
// small JSON rule language. Every row is evaluated with three-valued logic: it applies, it does not apply, or it
// is undecided until a named test or question fills the unknown fields.

const yn = (test) => ({ values: ["yes", "no"], test });

export const FIELDS = {
  idh: { values: ["mutant", "wildtype"], test: "idh", label: "IDH1 and IDH2" },
  tert: { values: ["mutant", "wildtype"], test: "tert", label: "TERT promoter" },
  mgmt: { values: ["methylated", "unmethylated"], test: "mgmt", label: "MGMT promoter" },
  egfr_amp: { ...yn("panel"), label: "EGFR amplification" },
  egfrviii: { ...yn("panel"), label: "EGFRvIII" },
  chr7_10: { ...yn("copy"), label: "Chromosome 7 gain with 10 loss" },
  codel_1p19q: { ...yn("codel"), label: "1p/19q codeletion" },
  braf_v600e: { ...yn("braf"), label: "BRAF V600E" },
  braf_other: { ...yn("panel"), label: "Other BRAF changes" },
  h3k27m: { ...yn("h3"), label: "H3 K27M" },
  cdkn2ab_del: { ...yn("panel"), label: "CDKN2A/B deletion" },
  ntrk_fusion: { ...yn("panel"), label: "NTRK fusion" },
  fgfr_alt: { ...yn("panel"), label: "FGFR change" },
  met_alt: { ...yn("panel"), label: "MET change" },
  ret_fusion: { ...yn("panel"), label: "RET fusion" },
  pten_mut: { ...yn("panel"), label: "PTEN mutation" },
  mapk_alt: { ...yn("panel"), label: "MAPK pathway change" },
  tmb_high: { ...yn("panel"), label: "High tumor mutational burden" },
  mmr_deficient: { ...yn("mmr"), label: "Mismatch-repair deficiency" },
  germline_mmr_pole: { ...yn("germline"), label: "Inherited repair defect" },
  gbm_histology: { ...yn("histology"), label: "Necrosis or new vessel growth" },
  steroids: { ...yn("ask-steroids"), label: "On steroids" },
  ngs_panel_done: { ...yn("panel"), label: "Broad panel done" },
  methylation_array_done: { ...yn("array"), label: "Methylation profiling done" },
  germline_tested: { ...yn("germline"), label: "Germline testing done" },
  setting: { values: ["pre-rt", "chemoradiation", "maintenance", "recurrent"], test: "ask-setting", label: "Where in treatment" },
  resection: { values: ["gross-total", "subtotal", "biopsy"], test: "ask-resection", label: "Extent of surgery" },
  location: { values: ["hemispheric", "midline", "infratentorial"], test: "ask-location", label: "Tumor location" },
  region: { values: ["india", "us", "eu", "other"], test: "ask-region", label: "Where care happens" },
  age: { number: true, test: "ask-age", label: "Age" },
  kps: { number: true, test: "ask-kps", label: "Performance status (KPS)" },
};

// Marker fields shown in the profile panel, in reading order.
export const PROFILE_ORDER = [
  "idh", "tert", "mgmt", "egfr_amp", "chr7_10", "codel_1p19q", "braf_v600e", "h3k27m", "cdkn2ab_del",
  "braf_other", "ntrk_fusion", "fgfr_alt", "met_alt", "ret_fusion", "pten_mut", "tmb_high", "mmr_deficient",
  "germline_mmr_pole",
];

// The test (or question) that fills each unknown field. kind "test" goes in the testing list; "ask" in questions.
export const TESTS = {
  panel: { kind: "test", name: "A broad DNA and RNA sequencing panel", detail: "Run on the tumor block that already exists. It reads hundreds of genes at once, including fusions, tumor mutational burden and other BRAF, FGFR, MET, NTRK and RET changes." },
  mmr: { kind: "test", name: "Mismatch-repair staining", detail: "Four stains (MLH1, MSH2, MSH6, PMS2) on the existing tumor block; a broad panel can also report it." },
  germline: { kind: "test", name: "Germline (inherited) testing", detail: "A blood or saliva test for inherited repair defects such as Lynch syndrome; relevant when the tumor shows a repair defect or the family history suggests one." },
  copy: { kind: "test", name: "Chromosome 7 and 10 copy-number test", detail: "Shown by a broad panel or a methylation array." },
  array: { kind: "test", name: "DNA methylation profiling", detail: "A tumor classifier run on the existing block; used as an aid to diagnosis." },
  codel: { kind: "test", name: "1p/19q codeletion test", detail: "FISH or array." },
  braf: { kind: "test", name: "BRAF V600E test", detail: "Staining or DNA." },
  h3: { kind: "test", name: "H3 K27M staining", detail: "Matters for tumors in the middle of the brain." },
  idh: { kind: "test", name: "IDH1 and IDH2 testing", detail: "Staining for the common change, then sequencing." },
  tert: { kind: "test", name: "TERT promoter sequencing", detail: "Two hotspots, C228T and C250T." },
  mgmt: { kind: "test", name: "MGMT promoter methylation test", detail: "Predicts benefit from temozolomide." },
  histology: { kind: "test", name: "Histology review", detail: "Whether the tissue shows necrosis or new blood vessel growth." },
  "ask-steroids": { kind: "ask", name: "What is the current steroid (dexamethasone) dose, and can it come down?" },
  "ask-setting": { kind: "ask", name: "Where exactly are we in treatment, and what comes next?" },
  "ask-resection": { kind: "ask", name: "How much of the tumor did surgery remove, according to the scan after surgery?" },
  "ask-location": { kind: "ask", name: "Where is the tumor: one hemisphere, the midline, or lower in the brain?" },
  "ask-region": { kind: "ask", name: "Where will care continue, and which centers nearby run brain tumor trials?" },
  "ask-age": { kind: "ask", name: "Age (some trials and regimens have age limits)." },
  "ask-kps": { kind: "ask", name: "What is the performance status score, and how is daily function now?" },
};

export const GRADE_WEIGHT = {
  approved: 5, guideline: 4, "rct-positive": 4, "rct-negative": 3, "single-arm": 2, observational: 2,
  "early-phase": 1, review: 1, registry: 1, preclinical: 0.5,
};

const isUnknown = (v) => v === undefined || v === null || v === "" || v === "unknown";

// Fill derived fields. A broad panel that was done and did not report a change counts as "no" for the genes it
// covers; nothing else is assumed.
export function normalizeProfile(raw) {
  const p = { ...raw };
  const panelFields = Object.keys(FIELDS).filter((f) => FIELDS[f].test === "panel" && f !== "ngs_panel_done");
  if (p.ngs_panel_done === "yes") {
    for (const f of panelFields) if (isUnknown(p[f])) p[f] = "no";
  }
  if (isUnknown(p.mapk_alt)) {
    if (p.braf_v600e === "yes" || p.braf_other === "yes") p.mapk_alt = "yes";
  }
  return p;
}

// Three-valued evaluation: true, false, or null (undecided). `unknown` collects the fields that left it undecided.
export function evalCond(c, p, unknown = new Set()) {
  if (c === undefined || c === null || c.always === true) return true;
  if (Array.isArray(c.all)) {
    let r = true;
    for (const x of c.all) {
      const v = evalCond(x, p, unknown);
      if (v === false) return false;
      if (v === null) r = null;
    }
    return r;
  }
  if (Array.isArray(c.any)) {
    let r = false;
    for (const x of c.any) {
      const v = evalCond(x, p, unknown);
      if (v === true) return true;
      if (v === null) r = null;
    }
    return r;
  }
  if (c.not !== undefined) {
    const v = evalCond(c.not, p, unknown);
    return v === null ? null : !v;
  }
  if (typeof c.f === "string") {
    if (!(c.f in FIELDS)) throw new Error("unknown field in rule: " + c.f);
    const v = p[c.f];
    if (isUnknown(v)) { unknown.add(c.f); return null; }
    if (Array.isArray(c.in)) return c.in.includes(v);
    if (c.lte !== undefined) return Number(v) <= c.lte;
    if (c.gte !== undefined) return Number(v) >= c.gte;
    if (c.eq !== undefined) return v === c.eq;
  }
  throw new Error("bad rule: " + JSON.stringify(c));
}

// Check a rule's shape and vocabulary without evaluating it. Returns a list of problems.
export function lintCond(c, path = "applies") {
  const out = [];
  if (c === null || typeof c !== "object") return [path + ": not an object"];
  if (c.always === true) return out;
  const keys = Object.keys(c);
  if (c.all || c.any) {
    const arr = c.all || c.any;
    if (!Array.isArray(arr) || !arr.length) out.push(path + ": empty all/any");
    else arr.forEach((x, i) => out.push(...lintCond(x, `${path}.${c.all ? "all" : "any"}[${i}]`)));
    return out;
  }
  if (c.not) return lintCond(c.not, path + ".not");
  if (typeof c.f !== "string") return [path + ": no field: " + JSON.stringify(c)];
  const spec = FIELDS[c.f];
  if (!spec) return [path + ": unknown field " + c.f];
  if (Array.isArray(c.in)) {
    if (spec.number) out.push(path + ": 'in' on a number field " + c.f);
    for (const v of c.in) if (!spec.values?.includes(v)) out.push(`${path}: value ${v} not allowed for ${c.f}`);
  } else if (c.lte !== undefined || c.gte !== undefined) {
    if (!spec.number) out.push(path + ": lte/gte on a non-number field " + c.f);
  } else if (c.eq === undefined) {
    out.push(path + ": no operator for " + c.f);
  }
  if (keys.some((k) => !["f", "in", "lte", "gte", "eq"].includes(k))) out.push(path + ": extra keys " + keys.join(","));
  return out;
}

// WHO 2021 integrated diagnosis for an adult diffuse glioma, from the markers alone.
export function classify(raw) {
  const p = normalizeProfile(raw);
  if (p.idh === "mutant") {
    if (p.codel_1p19q === "yes") return { label: "Oligodendroglioma, IDH-mutant and 1p/19q-codeleted", reasons: ["IDH mutation", "1p/19q codeletion"], needs: [], gbm: false };
    if (isUnknown(p.codel_1p19q)) return { label: "IDH-mutant diffuse glioma: the 1p/19q result decides astrocytoma or oligodendroglioma", reasons: ["IDH mutation"], needs: ["codel"], gbm: false };
    return { label: "Astrocytoma, IDH-mutant", reasons: ["IDH mutation", "1p/19q intact"], needs: isUnknown(p.cdkn2ab_del) ? ["panel"] : [], gbm: false };
  }
  if (isUnknown(p.idh)) return { label: "IDH status is needed before the tumor can be classified", reasons: [], needs: ["idh"], gbm: false };
  if (p.h3k27m === "yes" && p.location === "midline") return { label: "Diffuse midline glioma, H3 K27-altered", reasons: ["H3 K27M in a midline tumor"], needs: [], gbm: false };
  const crit = [];
  if (p.gbm_histology === "yes") crit.push("necrosis or new blood vessel growth on histology");
  if (p.tert === "mutant") crit.push("TERT promoter mutation");
  if (p.egfr_amp === "yes") crit.push("EGFR amplification");
  if (p.chr7_10 === "yes") crit.push("gain of chromosome 7 with loss of chromosome 10");
  if (crit.length) {
    const lowerLooking = p.gbm_histology === "no";
    return {
      label: "Glioblastoma, IDH-wildtype, CNS WHO grade 4",
      reasons: crit,
      note: lowerLooking ? "The tissue itself looks lower grade; under WHO 2021, a TERT promoter mutation in an IDH-wildtype diffuse astrocytic glioma is enough to call it grade 4." : "",
      needs: [],
      gbm: true,
    };
  }
  const needs = [];
  for (const [f, t] of [["tert", "tert"], ["egfr_amp", "panel"], ["chr7_10", "copy"], ["gbm_histology", "histology"]]) {
    if (isUnknown(p[f]) && !needs.includes(t)) needs.push(t);
  }
  if (needs.length) return { label: "IDH-wildtype diffuse glioma: grade 4 criteria undecided", reasons: [], needs, gbm: null };
  return { label: "IDH-wildtype diffuse glioma without the grade 4 molecular features", reasons: [], needs: ["array"], gbm: false };
}

// Evaluate every row against a profile. Returns rows with status, plus ranked gaps (tests and questions).
export function evaluate(raw, rows) {
  const p = normalizeProfile(raw);
  const out = rows.map((r) => {
    const unknown = new Set();
    const v = evalCond(r.applies, p, unknown);
    const status = v === true ? "applies" : v === false ? "not-applicable" : "undecided";
    const tests = status === "undecided" ? [...new Set([...unknown].map((f) => FIELDS[f].test))] : [];
    return { ...r, status, unknown: status === "undecided" ? [...unknown] : [], tests };
  });
  const gapMap = new Map();
  for (const r of out) {
    for (const t of r.tests) {
      const g = gapMap.get(t) || { test: t, ...TESTS[t], rows: [], weight: 0 };
      g.rows.push(r.id);
      g.weight += GRADE_WEIGHT[r.grade] ?? 1;
      gapMap.set(t, g);
    }
  }
  const gaps = [...gapMap.values()].sort((a, b) => b.weight - a.weight || b.rows.length - a.rows.length);
  return { profile: p, diagnosis: classify(p), rows: out, gaps };
}

// Questions to bring: time-sensitive first, then by evidence grade; one per row, deduplicated, capped.
export function questions(result, cap = 10) {
  const seen = new Set();
  const pool = result.rows
    .filter((r) => r.ask && r.status !== "not-applicable")
    .map((r) => ({ id: r.id, text: r.ask, urgent: !!r.time_sensitive && r.status === "applies", w: GRADE_WEIGHT[r.grade] ?? 1, applies: r.status === "applies" }))
    .sort((a, b) => (b.urgent - a.urgent) || (b.applies - a.applies) || (b.w - a.w));
  const out = [];
  for (const q of pool) {
    const key = q.text.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(q);
    if (out.length >= cap) break;
  }
  return out;
}

// A deterministic seat note for any profile, used when no researched note exists for that patient.
export function autoSeatNote(result, seat) {
  const mine = result.rows.filter((r) => r.seat === seat);
  const applies = mine.filter((r) => r.status === "applies").sort((a, b) => (GRADE_WEIGHT[b.grade] ?? 1) - (GRADE_WEIGHT[a.grade] ?? 1));
  const undecided = mine.filter((r) => r.status === "undecided");
  const tests = [...new Set(undecided.flatMap((r) => r.tests))].filter((t) => TESTS[t]?.kind === "test");
  return {
    headline: applies.length
      ? `${applies.length} of ${mine.length} findings from this seat apply; ${undecided.length} wait on a test or a question.`
      : `None of this seat's ${mine.length} findings apply yet; ${undecided.length} wait on a test or a question.`,
    bullets: applies.slice(0, 3).map((r) => ({ text: r.claim, rows: [r.id] })),
    missing: tests.map((t) => TESTS[t].name),
    time_sensitive: applies.filter((r) => r.time_sensitive).map((r) => r.time_sensitive),
    dissent: "",
  };
}
