// Second Look MD: what is on file for a case. Pure functions, no DOM, no network.
// A document counts toward a category by its file name or its HEADER (the first lines, or a capitalised study
// title). A passing mention deep in another report ("MRI showed a lesion") never files a document as that study.

export const GROUPS = [["imaging", "Imaging"], ["path", "Pathology and molecular"], ["treat", "Treatment records"], ["notes", "Notes"], ["labs", "Labs"]];

export const CATEGORIES = [
  { key: "mri", group: "imaging", label: "MRI scans or reports" },
  { key: "ct", group: "imaging", label: "CT scans or reports" },
  { key: "pet", group: "imaging", label: "PET scans or reports" },
  { key: "xray", group: "imaging", label: "X-rays" },
  { key: "pathology", group: "path", label: "Pathology report" },
  { key: "molecular", group: "path", label: "Molecular or genetic tests" },
  { key: "surgery", group: "treat", label: "Surgery or operative note" },
  { key: "radiation", group: "treat", label: "Radiation records" },
  { key: "systemic", group: "treat", label: "Chemotherapy, immunotherapy or trials" },
  { key: "notes", group: "notes", label: "Clinic notes or discharge summary" },
  { key: "meds", group: "notes", label: "Medication list" },
  { key: "labs", group: "labs", label: "Blood tests" },
];

const IMAGING = ["mri", "ct", "pet", "xray"];
const SCAN_NOTE = "file name (scan images are listed, not read)";
const WHY_MAX = 140;

const trimWhy = (line) => String(line).replace(/\s+/g, " ").trim().slice(0, WHY_MAX);

export function scanKind(name) {
  const n = String(name || "").toLowerCase().trim();
  if (/\.(dcm|dicom|nii)$/.test(n) || /\.nii\.gz$/.test(n)) return "scan";
  if (/\.zip$/.test(n) && /(^|[^a-z])(mri|ct|pet|dicom|scan)s?([^a-z]|$)/.test(n)) return "scan";
  return null;
}

// ---- patterns -------------------------------------------------------------------------------------------------
// Acronyms are case-sensitive with word boundaries so "CT" never matches "ACT" or "Ct".
const P = {
  mri: /\bMRI\b|\bMR (?:brain|head|spine|cervical|thoracic|lumbar)\b|magnetic resonance/i,
  ct: /\bCT\b|computed tomography|\bCAT scan\b/,
  pet: /\bPET\b|\bPET-CT\b|positron emission|\bFDG\b/,
  xray: /\bx[- ]?rays?\b|\bradiographs?\b|\bchest film\b/i,
  surgery: /\b(?:operative (?:note|report)|op note|operation (?:note|report)|surgery (?:note|report)|surgical (?:note|report)|craniotomy|resection (?:note|report)|brief operative)\b/i,
  radiation: /\b(?:radiation|radiotherapy|proton (?:therapy|beam|radiation)|IMRT|radiosurgery|stereotactic radio\w*)\b/i,
  notes: /\b(?:clinic (?:note|letter)|progress note|discharge summary|consult(?:ation)? note|oncology note|visit note|office visit|SOAP note)\b/i,
  meds: /\b(?:medication list|medications|current meds|medication reconciliation)\b/i,
  labs: /\b(?:CBC|complete blood count|blood tests?|blood work|laboratory|lab results?|metabolic panel|chemistry panel)\b/i,
  pathology: /\bpatholog(?:y|ic)\b|histolog|biopsy report|neuropatholog|microscopic description/i,
};
// Body patterns for categories that a stated result or order proves wherever it sits in the text.
const DRUGS = /\b(?:temozolomide|temodar|lomustine|ccnu|bevacizumab|avastin|nivolumab|pembrolizumab|dabrafenib|trametinib|vorasidenib|carmustine)\b/i;
const SYSTEMIC_WORDS = /\b(?:chemotherapy|immunotherapy|chemoradiation|trial enrol(?:l)?ment|enrolled in (?:a|the) (?:clinical )?trial)\b/i;
const DOSE = /\d|\b(?:mg|cycles?|daily|twice|dose|weekly)\b/i;
const MED_DRUGS = /\b(?:dexamethasone|decadron|levetiracetam|keppra|lacosamide|ondansetron)\b/i;
const LAB_CS = /\b(?:CBC|WBC|ALT|AST)\b/;
const LAB_CI = /\b(?:platelets?|hemoglobin|haemoglobin|creatinine)\b/i;
const MARKER_CS = /\b(?:IDH[12]?|MGMT|TERTp?|BRAF|EGFR|ATRX|FISH)\b/;
const MARKER_CI = /\bsequencing\b|\bmethylation\b|\b1p\s*(?:\/|and)?\s*19q\b/i;
const RESULT_WORD = /\b(?:mutant|mutated|mutation|wild-?type|methylated|unmethylated|negative|positive|amplif\w+|retained|deleted|deletion|codelet\w+|co-?deleted|observed|detected|no evidence|result|results|fusion|gain|loss|intact)\b|\d\s*%/i;

const lines = (text) => String(text || "").replace(/\r/g, "").split("\n").map((l) => l.trim()).filter(Boolean);

// A header line is a short title, not a sentence about the history.
const SENTENCE = /\b(?:showed|shows|show|revealed|demonstrated|noted|history|indication|consistent|performed|was|were|is|are)\b/i;
const isTitleLine = (l) => l.length <= 90 && !SENTENCE.test(l);
const isCaps = (l) => {
  const letters = l.replace(/[^A-Za-z]/g, "");
  return letters.length >= 6 && letters === letters.toUpperCase() && l.length <= 120;
};

function headerLines(text) {
  const ls = lines(text);
  // Each of the first lines is cut into sentences, so "Pathology report. MRI showed a lesion." keeps its title.
  const head = ls.slice(0, 3).flatMap((l) => l.split(/(?<=[.!?])\s+/)).filter(isTitleLine);
  const caps = ls.slice(3).filter((l) => isCaps(l));
  return [...head, ...caps];
}

// Name patterns: case-insensitive, bounded by non-letters so "act.pdf" is not CT.
const word = (w) => new RegExp(`(?<![a-z])(?:${w})(?![a-z])`, "i");
const NAME = {
  mri: word("mri|mr brain|magnetic resonance"),
  ct: word("ct|cat scan|computed tomography"),
  pet: word("pet|positron"),
  xray: word("x-?rays?|radiographs?"),
  pathology: word("patholog\\w*|neuropatholog\\w*|histolog\\w*|biops\\w*"),
  molecular: word("molecular|genetic|genomic|ngs|fish|mgmt|idh1?2?|tert|braf|egfr|sequencing|methylation"),
  surgery: word("operative|op[ _-]?note|craniotomy|surgery|surgical[ _-]?(?:note|report)"),
  radiation: word("radiation|radiotherapy|proton|imrt|radiosurgery"),
  systemic: word("chemo\\w*|immunotherapy|temozolomide|bevacizumab|lomustine|nivolumab|pembrolizumab|trial"),
  notes: word("clinic[ _-]?(?:note|letter)|progress[ _-]?note|discharge|consult\\w*|visit[ _-]?note"),
  meds: word("medications?|meds|medication[ _-]?list"),
  labs: word("cbc|labs?|blood[ _-]?(?:test|work)s?|bloods"),
};
// Radiation records: "surgical pathology" in a name or title must not read as surgery.
const SURGICAL_PATHOLOGY = /surgical[ _-]?patholog/i;

function imagingFromName(name) {
  const out = [];
  for (const k of IMAGING) if (NAME[k].test(name)) out.push(k);
  return out;
}

export function classifyDoc({ name = "", text = "", kind = "" } = {}) {
  const found = new Map();
  const add = (key, why) => {
    if (!found.has(key)) found.set(key, why);
  };
  const nm = String(name || "");

  // Scan images: listed by file name only, never read.
  if (kind === "scan" || scanKind(nm)) {
    const mods = imagingFromName(nm);
    for (const k of mods.length ? mods : ["mri"]) add(k, SCAN_NOTE);
    return order(found);
  }

  // File name.
  for (const k of IMAGING) if (NAME[k].test(nm)) add(k, "file name");
  for (const k of ["pathology", "molecular", "surgery", "radiation", "systemic", "notes", "meds", "labs"]) {
    if (!NAME[k].test(nm)) continue;
    if (k === "surgery" && SURGICAL_PATHOLOGY.test(nm) && !/operative|craniotomy|op[ _-]?note/i.test(nm)) continue;
    add(k, "file name");
  }

  // Header: the first title lines and capitalised study titles.
  const head = headerLines(text);
  for (const l of head) {
    for (const k of IMAGING) if (P[k].test(l)) add(k, trimWhy(l));
  }
  const imagingDoc = IMAGING.some((k) => found.has(k));
  for (const l of head) {
    if (imagingDoc) break;
    if (P.pathology.test(l)) add("pathology", trimWhy(l));
    if (P.surgery.test(l) && !SURGICAL_PATHOLOGY.test(l)) add("surgery", trimWhy(l));
    if (P.radiation.test(l)) add("radiation", trimWhy(l));
    if (P.notes.test(l)) add("notes", trimWhy(l));
    if (P.meds.test(l)) add("meds", trimWhy(l));
    if (P.labs.test(l)) add("labs", trimWhy(l));
    if (DRUGS.test(l) || SYSTEMIC_WORDS.test(l)) add("systemic", trimWhy(l));
    if (MED_DRUGS.test(l)) add("meds", trimWhy(l));
  }

  // An imaging report is an imaging report: nothing in its clinical history files it as pathology or labs.
  if (!imagingDoc) {
    for (const l of lines(text)) {
      if (!found.has("pathology") && /\b(?:neuropatholog\w*|histopatholog\w*|surgical patholog\w*|microscopic description)\b/i.test(l)) add("pathology", trimWhy(l));
      if (!found.has("molecular") && (MARKER_CS.test(l) || MARKER_CI.test(l)) && RESULT_WORD.test(l)) add("molecular", trimWhy(l));
      if (!found.has("systemic") && ((DRUGS.test(l) && DOSE.test(l)) || SYSTEMIC_WORDS.test(l) && DOSE.test(l))) add("systemic", trimWhy(l));
      if (!found.has("meds") && MED_DRUGS.test(l) && DOSE.test(l)) add("meds", trimWhy(l));
      if (!found.has("labs") && (LAB_CS.test(l) || LAB_CI.test(l)) && /\d/.test(l)) add("labs", trimWhy(l));
    }
  }
  return order(found);
}

function order(found) {
  return CATEGORIES.filter((c) => found.has(c.key)).map((c) => ({ key: c.key, why: found.get(c.key) }));
}

// Categories MENTIONED anywhere in free text (the demo timeline): a mention is enough, no result needed.
const MENTION = {
  mri: /\bMRI\b|magnetic resonance/i,
  ct: /\bCT\b|computed tomography/,
  pet: /\bPET\b|positron emission/,
  xray: /\bx[- ]?rays?\b/i,
  pathology: /\bpatholog\w*|\bbiops\w*|\bhistolog\w*/i,
  molecular: /\bmolecular\b|\bgenetic\b|\bsequencing\b|\bFISH\b|\bMGMT\b|\bIDH\b|\bmethylation\b|\bNGS\b/i,
  surgery: /\b(?:surgery|surgical|craniotomy|resection|resected|operation)\b/i,
  radiation: /\b(?:radiation|radiotherapy|proton|IMRT|radiosurgery|chemoradiation)\b/i,
  systemic: new RegExp(DRUGS.source + "|" + SYSTEMIC_WORDS.source + "|\\bchemo\\b", "i"),
  notes: /\b(?:discharge summary|clinic notes?)\b/i,
  meds: /\b(?:medications?|dexamethasone|levetiracetam|steroids?)\b/i,
  labs: /\b(?:blood tests?|blood work|labs|CBC|platelets?)\b/i,
};

export function mentions(text) {
  const found = new Map();
  const parts = String(text || "").split(/\n|(?<=[.!?])\s+/).map((l) => l.trim()).filter(Boolean);
  for (const l of parts) {
    for (const c of CATEGORIES) {
      if (!found.has(c.key) && MENTION[c.key].test(l)) found.set(c.key, trimWhy(l));
    }
  }
  return order(found);
}

export function checklistState(docs, notNeeded = [], mentioned = []) {
  const skip = new Set(Array.isArray(notNeeded) ? notNeeded : []);
  const said = new Map((mentioned || []).map((m) => [m.key, m.why]));
  const rows = CATEGORIES.map((c) => {
    const files = [];
    let why = null;
    for (const d of docs || []) {
      const hit = (d.categories || []).find((x) => x.key === c.key);
      if (!hit) continue;
      if (!files.includes(d.name)) files.push(d.name);
      if (why === null) why = hit.why;
    }
    const status = files.length ? "on-file" : skip.has(c.key) ? "not-needed" : "missing";
    return { key: c.key, group: c.group, label: c.label, status, files, why, mentioned: said.has(c.key) ? said.get(c.key) : null };
  });
  const notNeededCount = rows.filter((r) => r.status === "not-needed").length;
  return {
    rows,
    onFile: rows.filter((r) => r.status === "on-file").length,
    needed: CATEGORIES.length - notNeededCount,
    missingKeys: rows.filter((r) => r.status === "missing").map((r) => r.key),
  };
}

const lowerFirst = (label) => (/^[A-Z]{2,}/.test(label) ? label : label.charAt(0).toLowerCase() + label.slice(1));

export function missingLine(state) {
  const names = state.rows.filter((r) => r.status === "missing").map((r) => lowerFirst(r.label));
  if (!names.length) return "Every item is on file.";
  const MAX = 4;
  const shown = names.slice(0, MAX);
  if (names.length > MAX) shown.push(`${names.length - MAX} more`);
  const body = shown.length === 1 ? shown[0] : shown.slice(0, -1).join(", ") + " and " + shown[shown.length - 1];
  return `Missing: ${body}.`;
}
